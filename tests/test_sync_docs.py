import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.sync_docs import (  # noqa: E402
    InputValidationError,
    parse_python_source,
    scrub_secrets,
)


class SyncDocsTests(unittest.TestCase):
    def test_extracts_docstrings_classes_and_signatures(self):
        result = parse_python_source(ROOT / "src" / "calculator.py")

        symbols = {symbol["name"]: symbol for symbol in result["symbols"]}
        self.assertIn("add", symbols)
        self.assertIn("Calculator", symbols)
        self.assertIn("left: int", symbols["add"]["signature"])
        self.assertIn("sum", symbols["add"]["docstring"])
        self.assertEqual(symbols["Calculator"]["kind"], "class")
        self.assertEqual(
            symbols["Calculator"]["methods"][0]["name"],
            "multiply",
        )

    def test_private_symbols_are_excluded(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private.py"
            path.write_text(
                "def public():\n"
                "    '''Public.'''\n"
                "\n"
                "def _private():\n"
                "    '''Private.'''\n"
                "\n"
                "class Public:\n"
                "    pass\n"
                "\n"
                "class _Private:\n"
                "    pass\n",
                encoding="utf-8",
            )
            result = parse_python_source(path)
            names = [symbol["name"] for symbol in result["symbols"]]
            self.assertEqual(names, ["public", "Public"])

    def test_secret_values_are_scrubbed(self):
        scrubbed = scrub_secrets(
            'api_key=abc12345; password="quoted secret"; '
            "Authorization Bearer secret-token; ghp_1234567890abcdefghijklmn"
        )
        self.assertIn("[REDACTED]", scrubbed)
        self.assertNotIn("abc12345", scrubbed)
        self.assertNotIn("quoted secret", scrubbed)
        self.assertNotIn("secret-token", scrubbed)
        self.assertNotIn("ghp_", scrubbed)

    def test_does_not_execute_source_code(self):
        with tempfile.TemporaryDirectory() as directory:
            marker = Path(directory) / "executed.txt"
            path = Path(directory) / "unsafe.py"
            path.write_text(
                f"open({str(marker)!r}, 'w').write('unsafe')\n"
                "def documented():\n"
                "    '''Safe docstring.'''\n",
                encoding="utf-8",
            )
            parse_python_source(path)
            self.assertFalse(marker.exists())

    def test_rejects_syntax_errors_and_oversized_files(self):
        with tempfile.TemporaryDirectory() as directory:
            invalid = Path(directory) / "invalid.py"
            invalid.write_text("def broken(\n", encoding="utf-8")
            with self.assertRaises(InputValidationError):
                parse_python_source(invalid)

            missing = Path(directory) / "missing.py"
            with self.assertRaises(InputValidationError):
                parse_python_source(missing)

            oversized = Path(directory) / "oversized.py"
            oversized.write_text("x = '" + ("a" * 3000000) + "'", encoding="utf-8")
            with self.assertRaises(InputValidationError):
                parse_python_source(oversized)

    def test_missing_docstrings_and_fields_are_reported_as_null(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "minimal.py"
            path.write_text("def undocumented(value):\n" "    return value\n", encoding="utf-8")

            result = parse_python_source(path)
            symbol = result["symbols"][0]
            self.assertIsNone(symbol["docstring"])
            self.assertIn("value", symbol["signature"])
            self.assertNotIn("Not Found", json.dumps(result))

    def test_cli_writes_json_report(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "sync_docs.py"),
                    str(ROOT / "src"),
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 0)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(report["files"]), 2)
            self.assertEqual(report["errors"], [])

    def test_cli_continues_after_a_missing_input(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            missing = Path(directory) / "missing"
            completed = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "scripts" / "sync_docs.py"),
                    str(ROOT / "src" / "calculator.py"),
                    str(missing),
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 1)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(len(report["files"]), 1)
            self.assertEqual(report["errors"][0]["path"], str(missing.as_posix()))


if __name__ == "__main__":
    unittest.main()
