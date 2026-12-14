import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import parser  # noqa: E402
from src.parser import InputValidationError, parse_python_source, scrub_secrets  # noqa: E402


def parse_text(source: str) -> dict:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "module.py"
        path.write_text(source, encoding="utf-8")
        return parse_python_source(path)


class ScrubberPreservesDocumentationTests(unittest.TestCase):
    def test_args_entries_for_credential_names_are_preserved(self):
        for text in (
            "token: the parsing token returned by the lexer",
            "password: str, the user's password",
            "secret_key: Key used for signing",
            "Args:\n    api_key: The key issued to the client.",
            "token: abc12345 is not at the end of the line",
        ):
            with self.subTest(text=text):
                self.assertEqual(scrub_secrets(text), text)

    def test_prose_and_placeholders_are_preserved(self):
        for text in (
            "Use a Bearer token for authentication.",
            "Pass password=None to disable authentication.",
            "Set password=<your-password> before running.",
            "Reads ${PASSWORD} from the environment.",
        ):
            with self.subTest(text=text):
                self.assertEqual(scrub_secrets(text), text)

    def test_real_secrets_are_still_redacted(self):
        cases = {
            "api_key=abc12345": "abc12345",
            'password="quoted secret"': "quoted secret",
            "token: abc12345": "abc12345",
            "secret_key: 'hunter2-value'": "hunter2-value",
            '{"password": "hunter2"}': "hunter2",
            "Authorization: Bearer eyJabc.def_ghi.signature": "eyJabc",
            "Authorization Bearer secret-token": "secret-token",
            "ghp_1234567890abcdefghijklmn": "ghp_1234",
            "sk-" + "a" * 24: "aaaaaaaa",
            "-----BEGIN PRIVATE KEY-----\nMIIB\n-----END PRIVATE KEY-----": "MIIB",
        }
        for text, secret in cases.items():
            with self.subTest(text=text):
                scrubbed = scrub_secrets(text)
                self.assertNotIn(secret, scrubbed)
                self.assertIn("[REDACTED]", scrubbed)

    def test_scrubbing_is_idempotent(self):
        once = scrub_secrets("password=hunter2 and Bearer abc-123")
        self.assertEqual(scrub_secrets(once), once)

    def test_docstring_args_survive_extraction(self):
        result = parse_text(
            "def login(token, password):\n"
            "    '''Log in.\n\n"
            "    Args:\n"
            "        token: The session token.\n"
            "        password: str, the user's password.\n"
            "    '''\n"
        )
        docstring = result["symbols"][0]["docstring"]
        self.assertIn("token: The session token.", docstring)
        self.assertIn("password: str, the user's password.", docstring)
        self.assertNotIn("[REDACTED]", docstring)

    def test_hardcoded_credential_defaults_are_redacted(self):
        result = parse_text('def connect(host, password: str = "hunter2", retries: int = 3): ...\n')
        function = result["symbols"][0]
        self.assertNotIn("hunter2", function["signature"])
        defaults = {p["name"]: p["default"] for p in function["parameters"]}
        self.assertEqual(defaults, {"host": None, "password": "[REDACTED]", "retries": "3"})


class DepthAndComplexityTests(unittest.TestCase):
    def test_deeply_nested_expression_is_rejected(self):
        with self.assertRaisesRegex(InputValidationError, "nesting exceeds"):
            parse_text("x = " + "[" * 150 + "]" * 150 + "\n")

    def test_nesting_at_the_limit_is_accepted(self):
        parse_text("x = " + "[" * 50 + "]" * 50 + "\n")

    def test_parser_nesting_limit_is_reported_not_raised(self):
        with self.assertRaises(InputValidationError):
            parse_text("x = " + "[" * 5000 + "]" * 5000 + "\n")

    def test_long_binary_operation_chain_is_rejected(self):
        with self.assertRaises(InputValidationError):
            parse_text("x = " + " + ".join(["1"] * 20000) + "\n")

    def test_node_count_limit(self):
        original = parser.MAX_AST_NODES
        parser.MAX_AST_NODES = 50
        try:
            with self.assertRaisesRegex(InputValidationError, "nodes"):
                parse_text("x = [" + ", ".join(["1"] * 100) + "]\n")
        finally:
            parser.MAX_AST_NODES = original

    def test_line_limit_is_enforced_before_parsing(self):
        original = parser.MAX_FILE_LINES
        parser.MAX_FILE_LINES = 10
        try:
            with self.assertRaisesRegex(InputValidationError, "lines"):
                parse_text("pass\n" * 20)
        finally:
            parser.MAX_FILE_LINES = original


class ExtractionTests(unittest.TestCase):
    def test_structured_parameters_and_returns(self):
        result = parse_text(
            "async def run(a, b: int = 2, /, c=3, *args, d: str, **kw) -> bool:\n"
            "    '''Run.'''\n"
        )
        function = result["symbols"][0]
        self.assertTrue(function["is_async"])
        self.assertEqual(function["returns"], "bool")
        self.assertEqual(
            [(p["name"], p["kind"]) for p in function["parameters"]],
            [
                ("a", "positional_only"),
                ("b", "positional_only"),
                ("c", "positional_or_keyword"),
                ("args", "var_positional"),
                ("d", "keyword_only"),
                ("kw", "var_keyword"),
            ],
        )
        self.assertEqual(
            function["signature"],
            "async def run(a, b: int = 2, /, c = 3, *args, d: str, **kw) -> bool",
        )

    def test_keyword_only_marker_without_varargs(self):
        function = parse_text("def f(a, *, b=1): ...\n")["symbols"][0]
        self.assertEqual(function["signature"], "def f(a, *, b = 1)")

    def test_class_fields_are_extracted(self):
        result = parse_python_source(ROOT / "src" / "api_models.py")
        health = next(s for s in result["symbols"] if s["name"] == "HealthResponse")
        self.assertEqual(
            [(f["name"], f["annotation"]) for f in health["fields"]],
            [("status", "str"), ("message", "str")],
        )

    def test_private_fields_and_methods_are_excluded(self):
        result = parse_text(
            "class A:\n    _hidden: int\n    shown: int = 1\n    def _p(self): ...\n    def q(self): ...\n"
        )
        cls = result["symbols"][0]
        self.assertEqual([f["name"] for f in cls["fields"]], ["shown"])
        self.assertEqual([m["name"] for m in cls["methods"]], ["q"])

    def test_the_parser_can_analyze_itself(self):
        result = parse_python_source(ROOT / "src" / "parser.py")
        names = {symbol["name"] for symbol in result["symbols"]}
        self.assertIn("parse_python_source", names)


if __name__ == "__main__":
    unittest.main()
