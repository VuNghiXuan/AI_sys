import ast, hashlib, json, os, shutil, tempfile 
from pathlib import Path 
MAX_LINE_LIMIT = 299 
MAX_SNAPSHOT_VERSIONS = 3 
 
def verify_line_budget(content, max_lines=MAX_LINE_LIMIT):
    lim = min(int(max_lines), MAX_LINE_LIMIT)
    cnt = len((content or "").splitlines())
    return [f"Vuot nguong dong: {cnt} > {lim}"] if cnt > lim else []


def verify_python_ast(content): 
    try: 
        ast.parse(content or "") 
        return [] 
    except SyntaxError as exc: 
        return [f"Loi AST dong {exc.lineno}: {exc.msg}"] 
def verify_jinja_html(content): 
    text, errs = content or "", [] 
    for op, cl in (("{%", "%%}"), ("{{", "}}"), ("{#", "#}")): 
        if text.count(op) != text.count(cl): 
            errs.append(f"Lech the {op}/{cl}") 
    return errs 
 
def _scan(text, brackets=True, parens=True): 
    errs, st, pairs = [], [], {"{": "}"} 
    if brackets: pairs["["] = "]" 
    if parens: pairs["("] = ")" 
    rev = {v: k for k, v in pairs.items()} 
    q = lc = bc = False 
    i, n = 0, len(text) 
    while i < n: 
        c, nxt = text[i], text[i + 1] if i + 1 < n else "" 
        if lc: 
            if c == "\n": lc = False 
            i += 1; continue 
        if bc: 
            if c == "*" and nxt == "/": bc = False; i += 2 
            else: i += 1 
            continue 
        if q: 
            if c == "\\": i += 2; continue 
            if c == q: q = False 
            i += 1; continue 
        if c == "/" and nxt == "/": lc = True; i += 2; continue 
        if c == "/" and nxt == "*": bc = True; i += 2; continue 
        if c in pairs: st.append(c) 
        elif c in rev: 
            if not st or st[-1] != rev[c]: errs.append(f"Thua ngoac {c}") 
            else: st.pop() 
        i += 1 
    if q: errs.append("Chuoi chua dong") 
    if bc: errs.append("Comment khoi chua dong") 
    for o in st: errs.append(f"Thieu ngoac dong cho {o}") 
    return errs 
def verify_js_syntax(content): return _scan(content or "", True, True) 
def verify_css_syntax(content): return _scan(content or "", False, True) 
 
def verify_content_by_ext(rel_path, content, max_lines=MAX_LINE_LIMIT): 
    errs = verify_line_budget(content, max_lines=max_lines) 
    if errs: return errs 
    ext = Path(rel_path or "").suffix.lower() 
    if ext == ".py": return verify_python_ast(content) 
    if ext == ".html": return verify_jinja_html(content) 
    if ext == ".js": return verify_js_syntax(content) 
    if ext == ".css": return verify_css_syntax(content) 
    return [] 
 
def _atomic_write(target, content): 
    target.parent.mkdir(parents=True, exist_ok=True) 
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", suffix=".part", dir=str(target.parent)) 
    try: 
        with os.fdopen(fd, "w", encoding="utf-8") as fh: fh.write(content) 
        os.replace(tmp, str(target)) 
    except Exception: 
        if os.path.exists(tmp): os.unlink(tmp) 
        raise 
 
def rotate_file_snapshot(target_file, snapshot_root, rel_key, keep=MAX_SNAPSHOT_VERSIONS): 
    if not target_file.exists(): return None 
    lim = max(1, min(int(keep), MAX_SNAPSHOT_VERSIONS)) 
    sdir = Path(snapshot_root) / Path(str(rel_key).replace("\\", "/").lstrip("/")) 
    sdir.mkdir(parents=True, exist_ok=True) 
    for idx in range(lim, 1, -1): 
        s1, s2 = sdir / f"snap_{idx-1}.bak", sdir / f"snap_{idx}.bak" 
        if s1.exists(): shutil.copy2(s1, s2) 
    latest = sdir / "snap_1.bak" 
    shutil.copy2(target_file, latest) 
    for ex in sdir.glob("snap_*.bak"): 
        try: 
            if int(ex.stem.split("_")[1]) > lim: ex.unlink(missing_ok=True) 
        except Exception: pass 
    return str(latest) 
 
def _smart_checkpoint(rel_path, content, zone, root, prev_hash):
    h = hashlib.sha256((content or "").encode("utf-8")).hexdigest()
    st = Path(root) / ".sandbox_snapshots" / "smart_checkpoints.json"
    st.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(st.read_text(encoding="utf-8")) if st.exists() else {}
    k = f"{zone}:{rel_path}"
    arr = list(data.get(k) or [])
    last_h = arr[-1]["hash"] if arr else None
    if h in (prev_hash, last_h):
        return {"created": False, "reason": "unchanged_hash", "hash": h}
    arr.append({"hash": h, "file": rel_path})
    data[k] = arr[-5:]
    _atomic_write(st, json.dumps(data, indent=2, ensure_ascii=False))
    return {"created": True, "reason": "updated_content", "hash": h}


def apply_sandbox_write(rel_path, content, zone="vibe_sys", sandbox_root=None, create_checkpoint=True): 
    root = Path(sandbox_root) if sandbox_root else Path(".") 
    errs = verify_content_by_ext(rel_path, content, max_lines=MAX_LINE_LIMIT) 
    if errs: return {"ok": False, "stage": "verify", "errors": errs} 
    target = root / Path(str(rel_path).replace("\\", "/").lstrip("/")) 
    prev_h = hashlib.sha256(target.read_bytes()).hexdigest() if target.exists() else None 
    snap = rotate_file_snapshot(target, root / ".sandbox_snapshots", rel_path, keep=MAX_SNAPSHOT_VERSIONS) 
    _atomic_write(target, content) 
    cp = _smart_checkpoint(rel_path, content, zone, root, prev_h) if create_checkpoint else {"created": False, "reason": "disabled"} 
    return {"ok": True, "path": str(target), "snapshot": snap, "checkpoint": cp} 

def restore_file_snapshot(rel_path, version=1, zone="vibe_sys", sandbox_root=None, create_checkpoint=True):
    root = Path(sandbox_root) if sandbox_root else Path(".")
    ver = max(1, min(int(version), MAX_SNAPSHOT_VERSIONS))
    norm_rel = Path(str(rel_path or "").replace("\\", "/").lstrip("/"))
    snap_file = root / ".sandbox_snapshots" / norm_rel / f"snap_{ver}.bak"
    if not snap_file.exists():
        return {"ok": False, "stage": "snapshot_lookup", "error": f"Khong tim thay {snap_file.name}"}
    restored_content = snap_file.read_text(encoding="utf-8")
    errs = verify_content_by_ext(str(norm_rel), restored_content, max_lines=MAX_LINE_LIMIT)
    if errs:
        return {"ok": False, "stage": "verify", "errors": errs}
    target = root / norm_rel
    prev_h = hashlib.sha256(target.read_bytes()).hexdigest() if target.exists() else None
    backup_snap = rotate_file_snapshot(target, root / ".sandbox_snapshots", str(norm_rel), keep=MAX_SNAPSHOT_VERSIONS)
    _atomic_write(target, restored_content)
    cp = _smart_checkpoint(str(norm_rel), restored_content, zone, root, prev_h) if create_checkpoint else {"created": False, "reason": "disabled"}
    return {"ok": True, "path": str(target), "restored_from": str(snap_file), "snapshot": backup_snap, "checkpoint": cp}
