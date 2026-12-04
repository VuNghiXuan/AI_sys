import importlib.util
import json
import urllib.error
import urllib.request
from pathlib import Path

def find_ollama_client(root_path: Path) -> Path | None:
    for p in Path(root_path).rglob("ollama_client.py"):
        if ".venv" not in p.parts:
            return p
    return None

def _call_existing_client(client_path: Path, prompt: str, model: str, timeout: float) -> str | None:
    spec = importlib.util.spec_from_file_location("vibe_shared_ollama_client", str(client_path))
    if not spec or not spec.loader:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for fn_name in ("generate_text", "ask_ollama", "chat_ollama", "complete"):
        fn = getattr(mod, fn_name, None)
        if callable(fn):
            try:
                out = fn(prompt=prompt, model=model, timeout=timeout)
            except TypeError:
                out = fn(prompt)
            if isinstance(out, str) and out.strip():
                return out.strip()
    return None

def call_ollama_with_fallback(prompt: str, fallback: str, root_path: Path = Path("."), model: str = "qwen2.5-coder:7b", host: str = "http://127.0.0.1:11434", timeout: float = 3.0) -> tuple[str, str]:
    client_path = find_ollama_client(root_path)
    if client_path:
        res = _call_existing_client(client_path, prompt, model=model, timeout=timeout)
        if res:
            return res, f"client:{client_path}"
    base_url = host.rstrip("/")
    payload = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode("utf-8")
    req = urllib.request.Request(f"{base_url}/api/generate", data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            txt = (data.get("response") or "").strip()
            if txt:
                return txt, "ollama_http"
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        pass
    return fallback, "fallback"
