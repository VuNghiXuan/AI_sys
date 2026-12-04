from __future__ import annotations
import inspect
from dataclasses import dataclass, field
from pathlib import Path
from .call_graph import CallerMatch, DependencySummary, build_dependency_summary, find_symbol_callers, read_line_slice
from .scanner import FileInfo, scan_file_list
from .sitter_index import FileIndexRecord, build_repo_map

IGNORE_DIRS = {".venv", "venv", "env", "__pycache__", ".git", ".pytest_cache", ".mypy_cache", "node_modules"}
IGNORE_FILES = {"db.sqlite3", "db.sqlite3-journal", "db.sqlite3-wal"}

@dataclass
class GroundTruthFileEntry:
    path: str
    line_count: int
    size_bytes: int
    symbol_count: int = 0

@dataclass
class GroundTruthSymbolHit:
    file_path: str
    name: str
    kind: str
    start_line: int
    end_line: int

@dataclass
class GroundTruthFileDiff:
    left_root: str
    right_root: str
    only_left: list[str] = field(default_factory=list)
    only_right: list[str] = field(default_factory=list)
    common_count: int = 0

def _norm_root(root_path: str | Path) -> Path:
    return Path(root_path).resolve()

def _ignore_set(ignore_dirs: set[str] | None = None) -> set[str]:
    out = set(IGNORE_DIRS)
    if ignore_dirs:
        out.update(ignore_dirs)
    return out

def _skip_path(rel_posix: str, ignored: set[str]) -> bool:
    parts = {x for x in Path(rel_posix).parts if x not in (".", "/")}
    return bool(parts & ignored) or (Path(rel_posix).name in IGNORE_FILES)

def _rel_path(info: FileInfo) -> str:
    for k in ("rel_path", "relative_path", "file_path", "path"):
        v = getattr(info, k, None)
        if v:
            return Path(str(v)).as_posix()
    return ""

def _size_bytes(info: FileInfo) -> int:
    for k in ("size_bytes", "size_bytess", "size"):
        v = getattr(info, k, None)
        if isinstance(v, int):
            return v
    return 0

def _scan_files(root: Path, ignored: set[str]) -> list[FileInfo]:
    params = inspect.signature(scan_file_list).parameters
    kw = {k: ignored for k in ("ignore_dirs", "ignored_dirs", "exclude_dirs") if k in params}
    return scan_file_list(root, **kw)

def _repo_map(root: Path, ignored: set[str]) -> dict[str, FileIndexRecord]:
    params = inspect.signature(build_repo_map).parameters
    kw = {k: ignored for k in ("ignore_dirs", "ignored_dirs", "exclude_dirs") if k in params}
    res = build_repo_map(root, **kw)
    return res if isinstance(res, dict) else {}
def list_ground_truth_files(root_path: str | Path, limit: int | None = 50, extension: str | None = None, keyword: str | None = None, ignore_dirs: set[str] | None = None) -> list[GroundTruthFileEntry]:
    root = _norm_root(root_path)
    if not root.exists() or not root.is_dir():
        return []
    ignored = _ignore_set(ignore_dirs)
    ext = (extension or "").strip().lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    kw = (keyword or "").strip().lower()
    rmap = _repo_map(root, ignored)
    out: list[GroundTruthFileEntry] = []
    for info in _scan_files(root, ignored):
        rel = _rel_path(info)
        if _skip_path(rel, ignored) or (ext and not rel.lower().endswith(ext)) or (kw and kw not in rel.lower()):
            continue
        rec = rmap.get(rel)
        syms = getattr(rec, "symbols", None) or getattr(rec, "ky_hieu", None) or []
        out.append(GroundTruthFileEntry(path=rel, line_count=int(getattr(info, "line_count", None) or getattr(info, "lines", None) or getattr(info, "so_dong", 0) or 0), size_bytes=_size_bytes(info), symbol_count=len(syms)))
    out.sort(key=lambda x: x.path)
    return out[:limit] if (limit is not None and limit >= 0) else out

def find_ground_truth_symbols(root_path: str | Path, symbol_query: str, exact: bool = False, file_filter: str | None = None, limit: int = 30, ignore_dirs: set[str] | None = None) -> list[GroundTruthSymbolHit]:
    root = _norm_root(root_path)
    q = (symbol_query or "").strip().lower()
    if not root.exists() or not root.is_dir() or not q or limit <= 0:
        return []
    ignored = _ignore_set(ignore_dirs)
    fpath = (file_filter or "").strip().lower()
    rmap = _repo_map(root, ignored)
    hits: list[GroundTruthSymbolHit] = []
    for rel in sorted(rmap.keys()):
        if _skip_path(rel, ignored) or (fpath and fpath not in rel.lower()):
            continue
        rec = rmap[rel]
        syms = getattr(rec, "symbols", None) or getattr(rec, "ky_hieu", None) or []
        for s in syms:
            name = getattr(s, "name", "") or getattr(s, "ten", "")
            kind = getattr(s, "kind", "") or getattr(s, "loai", "symbol")
            ok = (name.lower() == q) if exact else (q in name.lower() or q in rel.lower())
            if ok:
                hits.append(GroundTruthSymbolHit(file_path=rel, name=name, kind=kind, start_line=int(getattr(s, "start_line", 0) or getattr(s, "dong_bat_dau", 0) or 0), end_line=int(getattr(s, "end_line", 0) or getattr(s, "dong_ket_thuc", 0) or 0)))
                if len(hits) >= limit:
                    return hits
    return hits

def find_ground_truth_callers(root_path: str | Path, target_name: str, limit: int = 30, include_refs: bool = True, ignore_dirs: set[str] | None = None) -> list[CallerMatch]:
    root = _norm_root(root_path)
    if not root.exists() or not root.is_dir():
        return []
    py_files = [(e.path, root / e.path) for e in list_ground_truth_files(root, limit=None, extension=".py", ignore_dirs=ignore_dirs)]
    return find_symbol_callers(py_files, target_name, limit=limit, include_refs=include_refs)

def get_file_dependencies(root_path: str | Path, rel_path: str, ignore_dirs: set[str] | None = None) -> DependencySummary:
    root = _norm_root(root_path)
    clean = Path(rel_path).as_posix()
    if not root.exists() or not root.is_dir():
        return DependencySummary(file_path=clean)
    return build_dependency_summary(clean, _repo_map(root, _ignore_set(ignore_dirs)))

def get_symbol_snippet(root_path: str | Path, rel_path: str, symbol_name: str, context_lines: int = 2, ignore_dirs: set[str] | None = None) -> list[tuple[int, str]]:
    root = _norm_root(root_path)
    syms = find_ground_truth_symbols(root, symbol_name, exact=True, file_filter=rel_path, limit=1, ignore_dirs=ignore_dirs) or find_ground_truth_symbols(root, symbol_name, exact=False, file_filter=rel_path, limit=1, ignore_dirs=ignore_dirs)
    return read_line_slice(root / syms[0].file_path, syms[0].start_line, syms[0].end_line, context_lines=context_lines) if syms else []

def compare_ground_truth_roots(left_root: str | Path, right_root: str | Path, ignore_dirs: set[str] | None = None) -> GroundTruthFileDiff:
    lset = {x.path for x in list_ground_truth_files(left_root, limit=None, ignore_dirs=ignore_dirs)}
    rset = {x.path for x in list_ground_truth_files(right_root, limit=None, ignore_dirs=ignore_dirs)}
    return GroundTruthFileDiff(left_root=str(_norm_root(left_root)), right_root=str(_norm_root(right_root)), only_left=sorted(lset - rset), only_right=sorted(rset - lset), common_count=len(lset & rset))
