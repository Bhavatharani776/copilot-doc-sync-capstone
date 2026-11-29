import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.sync_docs import (  # noqa: E402
    MANAGED_END,
    MANAGED_START,
    InputValidationError,
    generate_markdown,
    iter_python_files,
    main,
    parse_python_source,
    scrub_report_value,
    scrub_secrets,
    update_managed_markdown,
    validate_source,
)


def write_source(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


def test_parse_module_class_function_and_async_docstrings(tmp_path):
    path = write_source(
        tmp_path,
        "api.py",
        '''"""API module."""

async def public_async(value: int, *, retry: bool = True) -> str:
    """Return an asynchronous value."""
    return str(value)

class Public:
    """Public service."""

    def get(self, item: str = "all") -> dict[str, str]:
        """Return one item."""
        return {"item": item}
''',
    )

    report = parse_python_source(path)

    assert report["module_docstring"] == "API module."
    symbols = {item["name"]: item for item in report["symbols"]}
    assert symbols["public_async"]["kind"] == "function"
    assert "async def public_async" in symbols["public_async"]["signature"]
    assert "retry: bool = True" in symbols["public_async"]["signature"]
    assert symbols["Public"]["docstring"] == "Public service."
    assert symbols["Public"]["methods"][0]["name"] == "get"
    assert "self" in symbols["Public"]["methods"][0]["signature"]


def test_positional_only_and_variadic_signatures_are_preserved(tmp_path):
    path = write_source(
        tmp_path,
        "signature.py",
        """def example(first: int, second: str = 'x', /, *values: float,
                    flag: bool = False, **options: object) -> tuple:
    '''Example.'''
    return ()
""",
    )

    signature = parse_python_source(path)["symbols"][0]["signature"]

    assert "first: int" in signature
    assert "/," in signature
    assert "*values: float" in signature
    assert "flag: bool = False" in signature
    assert "**options: object" in signature
    assert "-> tuple" in signature


def test_private_and_dunder_symbols_are_excluded(tmp_path):
    path = write_source(
        tmp_path,
        "visibility.py",
        """def public():
    '''Visible.'''

def _private():
    '''Hidden.'''

class Public:
    '''Visible.'''
    def visible(self):
        '''Visible.'''
    def _hidden(self):
        '''Hidden.'''

class _Private:
    pass
""",
    )

    result = parse_python_source(path)

    assert [symbol["name"] for symbol in result["symbols"]] == ["public", "Public"]
    assert [method["name"] for method in result["symbols"][1]["methods"]] == ["visible"]


def test_source_without_docstrings_has_none_values(tmp_path):
    path = write_source(tmp_path, "plain.py", "def public():\n    return 1\n")

    result = parse_python_source(path)

    assert result["module_docstring"] is None
    assert result["symbols"][0]["docstring"] is None


def test_parser_does_not_execute_source(tmp_path):
    marker = tmp_path / "executed.txt"
    path = write_source(
        tmp_path,
        "unsafe.py",
        f"open({str(marker)!r}, 'w').write('unsafe')\n"
        "def safe():\n"
        "    '''Safe.'''\n",
    )

    parse_python_source(path)

    assert not marker.exists()


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("api_key=abc123", "api_key=abc123"),
        ('password="correct horse"', "password=\"correct horse\""),
        ("Authorization: Bearer eyJabc.def_ghi.signature", "eyJabc"),
        ("ghp_" + ("a" * 24), "ghp_"),
        ("sk-" + ("a" * 24), "sk-"),
        ("glpat-" + ("a" * 24), "glpat-"),
    ],
)
def test_secret_scrubbing_removes_values(source, expected):
    scrubbed = scrub_secrets(source)

    assert "[REDACTED]" in scrubbed
    assert expected not in scrubbed


def test_private_key_and_jwt_are_scrubbed():
    source = (
        "-----BEGIN PRIVATE KEY-----\nprivate-data\n-----END PRIVATE KEY----- "
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.signature"
    )

    scrubbed = scrub_secrets(source)

    assert "private-data" not in scrubbed
    assert "eyJhbGci" not in scrubbed


def test_report_scrubbing_is_recursive():
    report = {
        "files": [{"docstring": "token=top-secret", "nested": ["Bearer bottom-secret"]}],
    }

    scrubbed = scrub_report_value(report)

    assert "top-secret" not in scrubbed["files"][0]["docstring"]
    assert "bottom-secret" not in scrubbed["files"][0]["nested"][0]


def test_markdown_generation_contains_file_symbols_and_scrubs(tmp_path):
    path = write_source(
        tmp_path,
        "calculator.py",
        '''"""Calculator api_key=should-not-leak."""

def add(left: int, right: int) -> int:
    """Return the sum of left and right."""
    return left + right

class Calculator:
    """Perform calculations."""

    def multiply(self, left: float, right: float) -> float:
        """Return the product."""
        return left * right
''',
    )
    report = {"files": [parse_python_source(path)], "errors": []}

    markdown = generate_markdown(report)

    assert "### `" in markdown
    assert "#### Function `add`" in markdown
    assert "def add(left: int, right: int) -> int" in markdown
    assert "#### Class `Calculator`" in markdown
    assert "##### `multiply`" in markdown
    assert "should-not-leak" not in markdown
    assert "[REDACTED]" in markdown


def test_managed_markdown_preserves_manual_content_and_is_idempotent():
    existing = (
        "# API\n\nManual introduction.\n\n"
        f"{MANAGED_START}\nold content\n{MANAGED_END}\n\nManual footer.\n"
    )
    report = {"files": [], "errors": []}

    first = update_managed_markdown(existing, report)
    second = update_managed_markdown(first, report)

    assert "Manual introduction." in first
    assert "Manual footer." in first
    assert "old content" not in first
    assert first == second


def test_managed_markdown_appends_markers_when_missing():
    report = {"files": [], "errors": []}

    result = update_managed_markdown("# Manual\n", report)

    assert result.startswith("# Manual")
    assert MANAGED_START in result
    assert MANAGED_END in result
    assert "No public Python API symbols" in result


@pytest.mark.parametrize(
    "markdown",
    [
        MANAGED_START,
        MANAGED_END,
        f"{MANAGED_END}\n{MANAGED_START}",
        f"{MANAGED_START}\n{MANAGED_START}\n{MANAGED_END}\n{MANAGED_END}",
    ],
)
def test_malformed_managed_markers_are_rejected(markdown):
    with pytest.raises(InputValidationError):
        update_managed_markdown(markdown, {"files": [], "errors": []})


def test_syntax_error_reports_location(tmp_path):
    path = write_source(tmp_path, "broken.py", "def broken(\n")

    with pytest.raises(InputValidationError, match=r"syntax error.*broken\.py"):
        parse_python_source(path)


def test_missing_file_and_unsupported_extension_are_rejected(tmp_path):
    missing = tmp_path / "missing.py"
    unsupported = tmp_path / "source.txt"
    unsupported.write_text("text", encoding="utf-8")

    with pytest.raises(InputValidationError, match="does not exist"):
        parse_python_source(missing)
    with pytest.raises(InputValidationError, match="unsupported"):
        parse_python_source(unsupported)


def test_oversized_and_invalid_utf8_sources_are_rejected(tmp_path):
    oversized = tmp_path / "oversized.py"
    oversized.write_text("x = '" + ("a" * (2 * 1024 * 1024 + 1)) + "'", encoding="utf-8")
    invalid = tmp_path / "invalid.py"
    invalid.write_bytes(b"\xff\xfe")

    with pytest.raises(InputValidationError, match="exceeds"):
        parse_python_source(oversized)
    with pytest.raises(InputValidationError, match="UTF-8"):
        parse_python_source(invalid)


def test_validate_source_returns_utf8_text(tmp_path):
    path = write_source(tmp_path, "valid.py", "def valid():\n    pass\n")

    assert "def valid" in validate_source(path)


def test_iter_python_files_deduplicates_and_skips_hidden(tmp_path):
    (tmp_path / ".hidden").mkdir()
    hidden = write_source(tmp_path / ".hidden", "hidden.py", "def hidden(): pass")
    visible = write_source(tmp_path, "visible.py", "def visible(): pass")

    paths = list(iter_python_files([tmp_path, visible]))

    assert visible in paths
    assert hidden not in paths
    assert len(paths) == len(set(paths))


def test_cli_writes_json_and_markdown_reports(tmp_path):
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    write_source(source_dir, "api.py", "def public():\n    '''Public.'''\n")
    json_output = tmp_path / "report.json"
    markdown_output = tmp_path / "api.md"

    exit_code = main(
        [
            str(source_dir),
            "--pretty",
            "--output",
            str(json_output),
            "--markdown-output",
            str(markdown_output),
        ]
    )

    assert exit_code == 0
    report = json.loads(json_output.read_text(encoding="utf-8"))
    assert report["errors"] == []
    assert len(report["files"]) == 1
    markdown = markdown_output.read_text(encoding="utf-8")
    assert MANAGED_START in markdown
    assert "#### Function `public`" in markdown
    assert MANAGED_END in markdown


def test_cli_continues_after_one_invalid_file(tmp_path):
    valid = write_source(tmp_path, "valid.py", "def public():\n    pass\n")
    invalid = write_source(tmp_path, "invalid.py", "def broken(\n")

    exit_code = main([str(valid), str(invalid)])

    assert exit_code == 1


def test_cli_rejects_missing_input(tmp_path, capsys):
    exit_code = main([str(tmp_path / "missing")])

    assert exit_code == 1
    assert '"errors"' in capsys.readouterr().out
