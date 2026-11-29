#!/usr/bin/env python3
"""Safely extract public Python API metadata using the built-in AST module.

This script never imports or executes source code.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Iterable


MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_AST_NODES = 100_000
MAX_NESTING_DEPTH = 100
MANAGED_START = "<!-- doc-sync:managed-start -->"
MANAGED_END = "<!-- doc-sync:managed-end -->"

SECRET_PATTERNS = (
    re.compile(
        r"(?i)\b(?:AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AZURE_CLIENT_SECRET|"
        r"GITHUB_TOKEN|GITLAB_TOKEN|NPM_TOKEN|CLIENT_SECRET|ACCESS_TOKEN|AUTH_TOKEN|"
        r"API[_ -]?KEY|SECRET(?:[_ -]?KEY)?|PASSWORD|PASSWD|PWD|TOKEN)\b"
        r"(\s*[:=]\s*)(?:(['\"])[^\r\n]*?\2|[^\s,;}\]\)]+)"
    ),
    re.compile(r"(?i)\bBEARER\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(
        r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
        r"glpat-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{20,}|"
        r"xox[baprs]-[A-Za-z0-9-]{10,}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b"
    ),
    re.compile(
        r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----.*?"
        r"-----END (?:[A-Z]+ )?PRIVATE KEY-----",
        re.DOTALL,
    ),
)


class InputValidationError(ValueError):
    """Raised when source input exceeds repository safety limits."""


def scrub_secrets(text: str) -> str:
    """Replace secret-like values before text can leave the parser boundary."""
    scrubbed = text
    secret_assignment = SECRET_PATTERNS[0]

    def redact_assignment(match: re.Match[str]) -> str:
        separator = match.group(1)
        separator_offset = match.start(1) - match.start(0)
        return match.group(0)[:separator_offset] + separator + "[REDACTED]"

    scrubbed = secret_assignment.sub(redact_assignment, scrubbed)
    scrubbed = SECRET_PATTERNS[1].sub("Bearer [REDACTED]", scrubbed)
    scrubbed = SECRET_PATTERNS[2].sub("[REDACTED]", scrubbed)
    scrubbed = SECRET_PATTERNS[3].sub("[REDACTED]", scrubbed)
    return scrubbed


def scrub_report_value(value: object) -> object:
    """Scrub every string emitted in a JSON report."""
    if isinstance(value, str):
        return scrub_secrets(value)
    if isinstance(value, list):
        return [scrub_report_value(item) for item in value]
    if isinstance(value, dict):
        return {
            scrub_secrets(str(key)): scrub_report_value(item)
            for key, item in value.items()
        }
    return value


def validate_source(path: Path) -> str:
    """Read and validate a source file without executing it."""
    try:
        if not path.is_file():
            raise InputValidationError(f"source file does not exist: {path}")
    except OSError as exc:
        raise InputValidationError(f"cannot inspect source file: {path}: {exc}") from exc
    if path.suffix != ".py":
        raise InputValidationError(f"unsupported source type: {path}")

    try:
        size = path.stat().st_size
    except OSError as exc:
        raise InputValidationError(f"cannot inspect source file: {path}: {exc}") from exc
    if size > MAX_FILE_BYTES:
        raise InputValidationError(
            f"source file exceeds {MAX_FILE_BYTES} bytes: {path}"
        )

    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise InputValidationError(f"source file is not UTF-8: {path}") from exc
    except OSError as exc:
        raise InputValidationError(f"cannot read source file: {path}: {exc}") from exc


def max_ast_depth(node: ast.AST) -> int:
    deepest = 0
    pending = [(node, 0)]
    while pending:
        current, depth = pending.pop()
        deepest = max(deepest, depth)
        if deepest > MAX_NESTING_DEPTH:
            break
        pending.extend((child, depth + 1) for child in ast.iter_child_nodes(current))
    return deepest


def format_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Return a source-like signature without evaluating annotations or defaults."""
    arguments = node.args
    parts: list[str] = []

    positional = list(arguments.posonlyargs) + list(arguments.args)
    posonly_count = len(arguments.posonlyargs)
    defaults = [None] * (len(positional) - len(arguments.defaults)) + list(arguments.defaults)

    for index, argument in enumerate(positional):
        name = argument.arg
        rendered = name
        if argument.annotation:
            rendered += f": {ast.unparse(argument.annotation)}"
        default = defaults[index]
        if default is not None:
            rendered += f" = {ast.unparse(default)}"
        parts.append(rendered)

    if posonly_count:
        if posonly_count <= len(parts):
            parts.insert(posonly_count, "/")

    if arguments.vararg:
        rendered = f"*{arguments.vararg.arg}"
        if arguments.vararg.annotation:
            rendered += f": {ast.unparse(arguments.vararg.annotation)}"
        parts.append(rendered)
    elif arguments.kwonlyargs:
        parts.append("*")

    for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults):
        rendered = argument.arg
        if argument.annotation:
            rendered += f": {ast.unparse(argument.annotation)}"
        if default is not None:
            rendered += f" = {ast.unparse(default)}"
        parts.append(rendered)

    if arguments.kwarg:
        rendered = f"**{arguments.kwarg.arg}"
        if arguments.kwarg.annotation:
            rendered += f": {ast.unparse(arguments.kwarg.annotation)}"
        parts.append(rendered)

    signature = ", ".join(parts)
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    rendered_signature = f"{prefix} {node.name}({signature})"
    if node.returns:
        rendered_signature += f" -> {ast.unparse(node.returns)}"
    return rendered_signature


def public_symbol(node: ast.AST) -> bool:
    name = getattr(node, "name", "")
    return isinstance(name, str) and not name.startswith("_")


def extract_function(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, object]:
    docstring = ast.get_docstring(node, clean=True)
    return {
        "kind": "function",
        "name": scrub_secrets(node.name),
        "signature": scrub_secrets(format_signature(node)),
        "docstring": scrub_secrets(docstring) if docstring else None,
        "line": node.lineno,
    }


def extract_class(node: ast.ClassDef) -> dict[str, object]:
    docstring = ast.get_docstring(node, clean=True)
    methods: list[dict[str, object]] = []
    for child in node.body:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and public_symbol(child):
            methods.append(extract_function(child))

    return {
        "kind": "class",
        "name": scrub_secrets(node.name),
        "docstring": scrub_secrets(docstring) if docstring else None,
        "line": node.lineno,
        "methods": methods,
    }


def parse_python_source(path: Path) -> dict[str, object]:
    """Parse one UTF-8 Python file and return public API metadata."""
    source = validate_source(path)

    try:
        tree = ast.parse(source, filename=str(path), mode="exec")
    except SyntaxError as exc:
        raise InputValidationError(
            f"syntax error in {path}:{exc.lineno}: {exc.msg}"
        ) from exc

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > MAX_AST_NODES:
        raise InputValidationError(
            f"AST exceeds {MAX_AST_NODES} nodes: {path}"
        )
    if max_ast_depth(tree) > MAX_NESTING_DEPTH:
        raise InputValidationError(
            f"AST nesting exceeds {MAX_NESTING_DEPTH}: {path}"
        )

    module_docstring = ast.get_docstring(tree, clean=True)
    symbols: list[dict[str, object]] = []

    for node in tree.body:
        if isinstance(node, ast.ClassDef) and public_symbol(node):
            symbols.append(extract_class(node))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and public_symbol(node):
            symbols.append(extract_function(node))

    return {
        "path": scrub_secrets(str(path.as_posix())),
        "module_docstring": scrub_secrets(module_docstring) if module_docstring else None,
        "symbols": symbols,
    }


def iter_python_files(paths: Iterable[Path]) -> Iterable[Path]:
    seen: set[Path] = set()
    for path in paths:
        try:
            is_file = path.is_file()
            is_dir = path.is_dir()
        except OSError as exc:
            raise InputValidationError(f"cannot inspect input path: {path}: {exc}") from exc

        if is_file:
            if path.suffix == ".py":
                try:
                    resolved = path.resolve(strict=False)
                except OSError as exc:
                    raise InputValidationError(f"cannot resolve input path: {path}: {exc}") from exc
                if resolved not in seen:
                    seen.add(resolved)
                    yield path
        elif is_dir:
            try:
                candidates = sorted(path.rglob("*.py"))
            except OSError as exc:
                raise InputValidationError(f"cannot search input directory: {path}: {exc}") from exc
            for candidate in candidates:
                if any(part.startswith(".") or part == "__pycache__" for part in candidate.parts):
                    continue
                try:
                    resolved = candidate.resolve(strict=False)
                except OSError as exc:
                    raise InputValidationError(
                        f"cannot resolve input path: {candidate}: {exc}"
                    ) from exc
                if resolved not in seen:
                    seen.add(resolved)
                    yield candidate
        else:
            raise InputValidationError(f"input path does not exist: {path}")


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

    try:
        paths = list(iter_python_files(args.paths))
    except InputValidationError as exc:
        paths = []
        errors.append({"path": "", "error": scrub_secrets(str(exc))})

    for path in paths:
        try:
            results.append(parse_python_source(path))
        except InputValidationError as exc:
            errors.append({"path": str(path.as_posix()), "error": scrub_secrets(str(exc))})
        except (OSError, RecursionError, MemoryError, ValueError) as exc:
            errors.append(
                {
                    "path": str(path.as_posix()),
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
            scrubbed_error = scrub_secrets(str(exc))
            sys.stderr.write(f"error: cannot write output file {args.output}: {scrubbed_error}\n")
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
            scrubbed_error = scrub_secrets(str(exc))
            sys.stderr.write(
                f"error: cannot update Markdown file {args.markdown_output}: "
                f"{scrubbed_error}\n"
            )
            return 1

    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
