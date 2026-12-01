from __future__ import annotations
import ast
from dataclasses import asdict, dataclass
from pathlib import Path
MAX_FILE_LINES = 300
@dataclass
class SandboxWriteResult:
    ok: bool
    status: str
    sandbox_root: str
    target_path: str
    line_count: int
    ast_valid: bool | None
    error: str = ""
    def to_dict(self) -> dict[str, object]:
        return asdict(self)
def resolve_sandbox_root(base_dir: Path | str | None = None) -> Path:
    if base_dir is not None:
        return Path(base_dir).resolve()
    return (Path(__file__).resolve().parents[2].parent / "AI_sys_sandbox").resolve()
def resolve_safe_sandbox_path(relative_path: str, sandbox_root: Path | str | None = None) -> tuple[bool, Path | str]:
    root = resolve_sandbox_root(sandbox_root)
    rel = (relative_path or "").strip().lstrip("/" + chr(92))
    if not rel:
        return False, "Duong dan file trong sandbox khong duoc de trong."
    candidate = (root / rel).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return False, f"Duong dan vuot ngoai pham vi sandbox: {relative_path}"
    if candidate == root:
        return False, "Duong dan dich phai la file, khong duoc la thu muc goc sandbox."
    return True, candidate
def validate_content(target_file: Path, content: str, max_lines: int = MAX_FILE_LINES) -> tuple[bool, int, bool | None, str]:
    line_count = len(content.splitlines())
    if line_count >= max_lines:
        return False, line_count, None, f"File vuot gioi han {max_lines} dong ({line_count})."
    ast_valid: bool | None = None
    if target_file.suffix.lower() == ".py":
        try:
            ast.parse(content, filename=str(target_file))
            ast_valid = True
        except SyntaxError as exc:
            ast_valid = False
            return False, line_count, ast_valid, f"Loi AST dong {exc.lineno}: {exc.msg}"
    return True, line_count, ast_valid, ""
def write_sandbox_file(relative_path: str, content: str, sandbox_root: Path | str | None = None, max_lines: int = MAX_FILE_LINES) -> SandboxWriteResult:
    root = resolve_sandbox_root(sandbox_root)
    ok_path, resolved = resolve_safe_sandbox_path(relative_path, sandbox_root=root)
    if not ok_path or not isinstance(resolved, Path):
        return SandboxWriteResult(False, "invalid_path", str(root), str(root / (relative_path or "")), len(content.splitlines()), None, str(resolved))
    if resolved.exists() and resolved.is_dir():
        return SandboxWriteResult(False, "is_directory", str(root), str(resolved), len(content.splitlines()), None, "Duong dan dich la thu muc.")
    ok_cnt, line_count, ast_valid, err = validate_content(resolved, content, max_lines=max_lines)
    if not ok_cnt:
        status = "ast_error" if ast_valid is False else "line_limit_exceeded"
        return SandboxWriteResult(False, status, str(root), str(resolved), line_count, ast_valid, err)
    try:
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(content, encoding="utf-8")
    except OSError as exc:
        return SandboxWriteResult(False, "io_error", str(root), str(resolved), line_count, ast_valid, str(exc))
    return SandboxWriteResult(True, "written", str(root), str(resolved), line_count, ast_valid, "")