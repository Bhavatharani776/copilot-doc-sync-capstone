"""Safely extract public Python API metadata using the built-in AST module.

Source files are parsed with ``ast.parse`` and never imported or executed.
Every string that leaves this module passes through ``scrub_secrets``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Iterable

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FILE_LINES = 50_000
MAX_AST_NODES = 100_000
MAX_NESTING_DEPTH = 100

_SECRET_KEY_NAMES = (
    r"AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AZURE_CLIENT_SECRET|"
    r"GITHUB_TOKEN|GITLAB_TOKEN|NPM_TOKEN|CLIENT_SECRET|ACCESS_TOKEN|AUTH_TOKEN|"
    r"API[_ -]?KEY|SECRET(?:[_ -]?KEY)?|PASSWORD|PASSWD|PWD|TOKEN"
)

_ASSIGNMENT = re.compile(
    r"(?i)\b(?P<key>" + _SECRET_KEY_NAMES + r")\b[\"']?(?P<sep>\s*[:=]\s*)"
    r"(?P<value>(?P<quote>['\"]).*?(?P=quote)|[^\s,;}\]\)]+)"
)
_BEARER = re.compile(r"(?i)\bBEARER\s+(?P<value>[A-Za-z0-9._~+/=-]+)")
_TOKEN_LITERAL = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"glpat-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{10,}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b"
)
_PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----.*?-----END (?:[A-Z]+ )?PRIVATE KEY-----",
    re.DOTALL,
)
_SECRET_PARAM_NAME = re.compile(r"(?i)api[_-]?key|secret|passw(?:or)?d|pwd|token")
_NON_SECRET_LITERALS = frozenset({"None", "True", "False", "null", "true", "false"})
_END_OF_LINE = re.compile(r"[ \t]*[.,;]?[ \t]*\r?")


class InputValidationError(ValueError):
    """Raised when source input exceeds repository safety limits."""


def _is_secret_assignment(match: re.Match[str]) -> bool:
    value = match["value"]
    if value.startswith("[REDACTED"):
        return False
    if "=" in match["sep"]:
        return value not in _NON_SECRET_LITERALS and not value.startswith(("<", "$", "{", "%"))
    if match["quote"]:
        return True
    # A bare "name: value" is usually an Args entry; only a token-like value ending the line counts.
    rest = match.string[match.end():].split("\n", 1)[0]
    return (
        len(value) >= 8
        and any(char.isdigit() for char in value)
        and _END_OF_LINE.fullmatch(rest) is not None
    )


def _redact_assignment(match: re.Match[str]) -> str:
    if not _is_secret_assignment(match):
        return match.group(0)
    return match.group(0)[: match.start("value") - match.start(0)] + "[REDACTED]"


def _redact_bearer(match: re.Match[str]) -> str:
    value = match["value"]
    if value.isalpha() and len(value) < 20:
        return match.group(0)
    return "Bearer [REDACTED]"


def scrub_secrets(text: str) -> str:
    """Replace secret-like values while preserving ordinary documentation prose."""
    scrubbed = _ASSIGNMENT.sub(_redact_assignment, text)
    scrubbed = _BEARER.sub(_redact_bearer, scrubbed)
    scrubbed = _TOKEN_LITERAL.sub("[REDACTED]", scrubbed)
    return _PRIVATE_KEY.sub("[REDACTED]", scrubbed)


def scrub_report_value(value: object) -> object:
    """Scrub every string in a JSON-serializable report."""
    if isinstance(value, str):
        return scrub_secrets(value)
    if isinstance(value, list):
        return [scrub_report_value(item) for item in value]
    if isinstance(value, dict):
        return {scrub_secrets(str(key)): scrub_report_value(item) for key, item in value.items()}
    return value


def validate_source(path: Path) -> str:
    """Read and validate a source file without executing it."""
    try:
        if not path.is_file():
            raise InputValidationError(f"source file does not exist: {path}")
        size = path.stat().st_size
    except OSError as exc:
        raise InputValidationError(f"cannot inspect source file: {path}: {exc}") from exc
    if path.suffix != ".py":
        raise InputValidationError(f"unsupported source type: {path}")
    if size > MAX_FILE_BYTES:
        raise InputValidationError(f"source file exceeds {MAX_FILE_BYTES} bytes: {path}")

    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise InputValidationError(f"source file is not UTF-8: {path}") from exc
    except OSError as exc:
        raise InputValidationError(f"cannot read source file: {path}: {exc}") from exc

    if source.count("\n") + 1 > MAX_FILE_LINES:
        raise InputValidationError(f"source file exceeds {MAX_FILE_LINES} lines: {path}")
    return source


def check_complexity(tree: ast.AST, path: Path | str = "<source>") -> None:
    """Reject trees that exceed node-count or nesting limits.

    The walk is iterative and stops at the first violation, so a hostile file
    costs at most ``MAX_AST_NODES`` visits.
    """
    nodes = 0
    pending: list[tuple[ast.AST, int]] = [(tree, 0)]
    while pending:
        node, depth = pending.pop()
        nodes += 1
        if nodes > MAX_AST_NODES:
            raise InputValidationError(f"AST exceeds {MAX_AST_NODES} nodes: {path}")
        if depth > MAX_NESTING_DEPTH:
            raise InputValidationError(f"AST nesting exceeds {MAX_NESTING_DEPTH}: {path}")
        pending.extend((child, depth + 1) for child in ast.iter_child_nodes(node))


def _parse_tree(source: str, path: Path) -> ast.Module:
    try:
        return ast.parse(source, filename=str(path), mode="exec")
    except RecursionError as exc:
        raise InputValidationError(f"source nesting is too deep to parse: {path}") from exc
    except MemoryError as exc:
        raise InputValidationError(f"source is too complex to parse: {path}") from exc
    except (SyntaxError, ValueError) as exc:
        line = getattr(exc, "lineno", None)
        message = getattr(exc, "msg", str(exc))
        location = f"{path}:{line}" if line else str(path)
        raise InputValidationError(f"syntax error in {location}: {message}") from exc


def _render_default(name: str, default: ast.expr) -> str:
    # A literal default on a credential-named parameter is a likely hard-coded secret.
    if (
        _SECRET_PARAM_NAME.search(name)
        and isinstance(default, ast.Constant)
        and isinstance(default.value, (str, bytes))
        and default.value
    ):
        return "[REDACTED]"
    return ast.unparse(default)


def _parameter(arg: ast.arg, kind: str, default: ast.expr | None) -> dict[str, object]:
    return {
        "name": arg.arg,
        "kind": kind,
        "annotation": scrub_secrets(ast.unparse(arg.annotation)) if arg.annotation else None,
        "default": scrub_secrets(_render_default(arg.arg, default)) if default else None,
    }


def extract_parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[dict[str, object]]:
    """Return parameters in declaration order with annotations and defaults."""
    arguments = node.args
    positional = [*arguments.posonlyargs, *arguments.args]
    defaults = [None] * (len(positional) - len(arguments.defaults)) + list(arguments.defaults)
    parameters = [
        _parameter(
            arg,
            "positional_only" if index < len(arguments.posonlyargs) else "positional_or_keyword",
            default,
        )
        for index, (arg, default) in enumerate(zip(positional, defaults))
    ]
    if arguments.vararg:
        parameters.append(_parameter(arguments.vararg, "var_positional", None))
    parameters.extend(
        _parameter(arg, "keyword_only", default)
        for arg, default in zip(arguments.kwonlyargs, arguments.kw_defaults)
    )
    if arguments.kwarg:
        parameters.append(_parameter(arguments.kwarg, "var_keyword", None))
    return parameters


def format_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """Return a source-like signature without evaluating annotations or defaults."""
    parts: list[str] = []
    keyword_marker_added = False
    for parameter in extract_parameters(node):
        kind = parameter["kind"]
        rendered = str(parameter["name"])
        if kind == "var_positional":
            rendered = "*" + rendered
            keyword_marker_added = True
        elif kind == "var_keyword":
            rendered = "**" + rendered
        elif kind == "keyword_only" and not keyword_marker_added:
            parts.append("*")
            keyword_marker_added = True
        if parameter["annotation"]:
            rendered += f": {parameter['annotation']}"
        if parameter["default"] is not None:
            rendered += f" = {parameter['default']}"
        parts.append(rendered)

    if node.args.posonlyargs:
        parts.insert(len(node.args.posonlyargs), "/")

    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    signature = f"{prefix} {node.name}({', '.join(parts)})"
    if node.returns:
        signature += f" -> {ast.unparse(node.returns)}"
    return signature


def public_symbol(node: ast.AST) -> bool:
    name = getattr(node, "name", "")
    return isinstance(name, str) and not name.startswith("_")


def extract_function(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, object]:
    docstring = ast.get_docstring(node, clean=True)
    return {
        "kind": "function",
        "name": scrub_secrets(node.name),
        "is_async": isinstance(node, ast.AsyncFunctionDef),
        "signature": scrub_secrets(format_signature(node)),
        "parameters": extract_parameters(node),
        "returns": scrub_secrets(ast.unparse(node.returns)) if node.returns else None,
        "docstring": scrub_secrets(docstring) if docstring else None,
        "line": node.lineno,
    }


def extract_class(node: ast.ClassDef) -> dict[str, object]:
    docstring = ast.get_docstring(node, clean=True)
    methods: list[dict[str, object]] = []
    fields: list[dict[str, object]] = []
    for child in node.body:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and public_symbol(child):
            methods.append(extract_function(child))
        elif (
            isinstance(child, ast.AnnAssign)
            and isinstance(child.target, ast.Name)
            and not child.target.id.startswith("_")
        ):
            name = child.target.id
            fields.append(
                {
                    "name": scrub_secrets(name),
                    "annotation": scrub_secrets(ast.unparse(child.annotation)),
                    "default": scrub_secrets(_render_default(name, child.value))
                    if child.value
                    else None,
                    "line": child.lineno,
                }
            )

    return {
        "kind": "class",
        "name": scrub_secrets(node.name),
        "docstring": scrub_secrets(docstring) if docstring else None,
        "line": node.lineno,
        "fields": fields,
        "methods": methods,
    }


def parse_python_source(path: Path) -> dict[str, object]:
    """Parse one UTF-8 Python file and return public API metadata."""
    source = validate_source(path)
    tree = _parse_tree(source, path)
    check_complexity(tree, path)

    module_docstring = ast.get_docstring(tree, clean=True)
    symbols: list[dict[str, object]] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and public_symbol(node):
            symbols.append(extract_class(node))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and public_symbol(node):
            symbols.append(extract_function(node))

    return {
        "path": scrub_secrets(path.as_posix()),
        "module_docstring": scrub_secrets(module_docstring) if module_docstring else None,
        "symbols": symbols,
    }


def iter_python_files(paths: Iterable[Path]) -> Iterable[Path]:
    """Yield unique ``.py`` files from files and directories, skipping hidden and cache dirs."""
    seen: set[Path] = set()
    for path in paths:
        try:
            is_file = path.is_file()
            is_dir = path.is_dir()
        except OSError as exc:
            raise InputValidationError(f"cannot inspect input path: {path}: {exc}") from exc

        if is_file:
            candidates = [path] if path.suffix == ".py" else []
        elif is_dir:
            try:
                candidates = [
                    candidate
                    for candidate in sorted(path.rglob("*.py"))
                    if not any(
                        part.startswith(".") or part == "__pycache__" for part in candidate.parts
                    )
                ]
            except OSError as exc:
                raise InputValidationError(
                    f"cannot search input directory: {path}: {exc}"
                ) from exc
        else:
            raise InputValidationError(f"input path does not exist: {path}")

        for candidate in candidates:
            try:
                resolved = candidate.resolve(strict=False)
            except OSError as exc:
                raise InputValidationError(
                    f"cannot resolve input path: {candidate}: {exc}"
                ) from exc
            if resolved not in seen:
                seen.add(resolved)
                yield candidate
