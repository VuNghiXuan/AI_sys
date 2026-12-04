import ast
from dataclasses import dataclass
from pathlib import Path

@dataclass
class CheckResult:
    ok: bool
    kind: str
    message: str
    line: int | None = None
    symbol: str = ""

def check_syntax_and_indent(file_path: Path) -> CheckResult:
    src = Path(file_path).read_text(encoding="utf-8")
    try:
        ast.parse(src)
        return CheckResult(ok=True, kind="syntax", message="OK")
    except SyntaxError as exc:
        return CheckResult(ok=False, kind="syntax", message=exc.msg, line=exc.lineno)

def check_symbols_and_imports(file_path: Path, known_symbols: dict[str, str] | None = None) -> CheckResult:
    src = Path(file_path).read_text(encoding="utf-8")
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        return CheckResult(ok=False, kind="syntax", message=exc.msg, line=exc.lineno)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.add(alias.asname or alias.name)
    builtins_ok = set(dir(__builtins__))
    known = known_symbols or {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            name = node.id
            if name not in imported and name not in builtins_ok and name in known:
                return CheckResult(ok=False, kind="missing_import", message=f"Missing import for {name}", line=node.lineno, symbol=name)
    return CheckResult(ok=True, kind="symbols", message="OK")

def check_file_policy(file_path: Path, zone: str, max_lines: int = 300) -> CheckResult:
    p = Path(file_path)
    lines = len(p.read_text(encoding="utf-8", errors="replace").splitlines())
    if lines >= max_lines:
        return CheckResult(ok=False, kind="policy", message=f"Exceeds {max_lines} lines ({lines})", line=lines)
    if zone not in ("vibe_sys", "vibe_customer"):
        return CheckResult(ok=False, kind="policy", message=f"Invalid zone: {zone}")
    return CheckResult(ok=True, kind="policy", message="OK")
