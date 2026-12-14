#!/usr/bin/env python3
"""Command-line entry point for safe Python API metadata extraction.

The parsing logic lives in ``src/parser.py``. This script never imports or
executes the source code it inspects.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.parser import (  # noqa: E402
    InputValidationError,
    iter_python_files,
    parse_python_source,
    scrub_report_value,
    scrub_secrets,
    validate_source,
)

__all__ = [
    "InputValidationError",
    "MANAGED_END",
    "MANAGED_START",
    "generate_markdown",
    "iter_python_files",
    "main",
    "parse_python_source",
    "render_markdown_report",
    "scrub_report_value",
    "scrub_secrets",
    "update_managed_markdown",
    "validate_source",
]

MANAGED_START = "<!-- doc-sync:managed-start -->"
MANAGED_END = "<!-- doc-sync:managed-end -->"


def generate_markdown(report: dict[str, object]) -> str:
    """Render a deterministic, scrubbed Markdown API summary."""
    report = scrub_report_value(report)
    if not isinstance(report, dict):
        raise InputValidationError("Markdown report must be a JSON object")

    files = report.get("files", [])
    if not isinstance(files, list):
        raise InputValidationError("Markdown report 'files' must be a list")

    lines = ["## Generated API Summary", ""]
    if not files:
        lines.append("_No public Python API symbols were found._")
        lines.append("")

    for file_metadata in files:
        if not isinstance(file_metadata, dict):
            continue
        path = str(file_metadata.get("path", ""))
        lines.append(f"### `{path}`")
        lines.append("")

        module_docstring = file_metadata.get("module_docstring")
        if isinstance(module_docstring, str) and module_docstring:
            lines.extend([module_docstring, ""])

        symbols = file_metadata.get("symbols", [])
        if not isinstance(symbols, list):
            symbols = []
        for symbol in symbols:
            if not isinstance(symbol, dict):
                continue
            name = str(symbol.get("name", ""))
            kind = str(symbol.get("kind", ""))
            lines.append(f"#### {kind.title()} `{name}`")
            lines.append("")

            if kind == "function":
                signature = symbol.get("signature")
                if isinstance(signature, str):
                    lines.extend(["```python", signature, "```", ""])
            elif kind == "class":
                methods = symbol.get("methods", [])
                if isinstance(methods, list):
                    public_methods = [
                        method for method in methods if isinstance(method, dict)
                    ]
                    if public_methods:
                        lines.append("**Methods**")
                        lines.append("")

            docstring = symbol.get("docstring")
            if isinstance(docstring, str) and docstring:
                lines.extend([docstring, ""])

            if kind == "class":
                methods = symbol.get("methods", [])
                if isinstance(methods, list):
                    for method in methods:
                        if not isinstance(method, dict):
                            continue
                        method_name = str(method.get("name", ""))
                        lines.append(f"##### `{method_name}`")
                        lines.append("")
                        signature = method.get("signature")
                        if isinstance(signature, str):
                            lines.extend(["```python", signature, "```", ""])
                        method_docstring = method.get("docstring")
                        if isinstance(method_docstring, str) and method_docstring:
                            lines.extend([method_docstring, ""])

    return "\n".join(lines).rstrip() + "\n"


def render_markdown_report(report: dict[str, object]) -> str:
    """Compatibility alias for deterministic Markdown report rendering."""
    return generate_markdown(report)


def update_managed_markdown(existing: str, report: dict[str, object]) -> str:
    """Replace only the managed Markdown section, preserving manual prose."""
    start_count = existing.count(MANAGED_START)
    end_count = existing.count(MANAGED_END)
    if start_count != end_count:
        raise InputValidationError("Markdown has mismatched managed markers")
    if start_count > 1:
        raise InputValidationError("Markdown contains ambiguous managed sections")
    if start_count == 1:
        start = existing.index(MANAGED_START)
        end = existing.index(MANAGED_END)
        if end < start:
            raise InputValidationError("Markdown has managed markers in reverse order")

    generated = generate_markdown(report).strip()
    section = f"{MANAGED_START}\n{generated}\n{MANAGED_END}"
    if start_count == 1:
        start = existing.index(MANAGED_START)
        end = existing.index(MANAGED_END, start) + len(MANAGED_END)
        return existing[:start] + section + existing[end:]

    separator = "\n\n" if existing.strip() else ""
    return existing.rstrip() + separator + section + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Safely extract public Python API metadata using AST parsing."
    )
    parser.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="Python files or directories to inspect.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional JSON output file. If omitted, writes to stdout.",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="Pretty-print JSON output.",
    )
    parser.add_argument(
        "--markdown-output",
        type=Path,
        help="Optional Markdown file to update within doc-sync managed markers.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    results: list[dict[str, object]] = []
    errors: list[dict[str, str]] = []
    seen: set[Path] = set()

    paths: list[Path] = []
    for input_path in args.paths:
        try:
            for path in iter_python_files([input_path]):
                resolved = path.resolve(strict=False)
                if resolved not in seen:
                    seen.add(resolved)
                    paths.append(path)
        except (InputValidationError, OSError) as exc:
            errors.append(
                {"path": input_path.as_posix(), "error": scrub_secrets(str(exc))}
            )

    for path in paths:
        try:
            results.append(parse_python_source(path))
        except InputValidationError as exc:
            errors.append({"path": path.as_posix(), "error": scrub_secrets(str(exc))})
        except (OSError, RecursionError, MemoryError, ValueError) as exc:
            errors.append(
                {
                    "path": path.as_posix(),
                    "error": scrub_secrets(f"unable to parse source: {exc}"),
                }
            )

    report = scrub_report_value({"files": results, "errors": errors})
    text = json.dumps(report, indent=2 if args.pretty else None)

    if args.output:
        try:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text + "\n", encoding="utf-8")
        except OSError as exc:
            sys.stderr.write(
                f"error: cannot write output file {args.output}: {scrub_secrets(str(exc))}\n"
            )
            return 1
    else:
        sys.stdout.write(text + "\n")

    if args.markdown_output:
        try:
            if args.markdown_output.is_file():
                existing = args.markdown_output.read_text(encoding="utf-8")
            else:
                existing = ""
            updated = update_managed_markdown(existing, report)
            args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
            args.markdown_output.write_text(updated, encoding="utf-8")
        except (OSError, UnicodeDecodeError, InputValidationError) as exc:
            sys.stderr.write(
                f"error: cannot update Markdown file {args.markdown_output}: "
                f"{scrub_secrets(str(exc))}\n"
            )
            return 1

    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
