"""VM side daemon: ~/.clipsync virtual clipboard.
clip.py set writes current.txt/current.png; daemon sends changes.
Remote messages write current.* and fingerprint (anti-loop)."""
import os, threading, time
from pathlib import Path
from core import WSClient, Crypto, fingerprint, MAX_BYTES

DIR = Path.home() / ".clipsync"; DIR.mkdir(exist_ok=True)

def load_env():
    env = dict(os.environ)
    f = DIR / "env"
    if f.exists():
        for line in f.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1); env.setdefault(k.strip(), v.strip())
    return env

ENV = load_env()
crypto = Crypto(ENV["CLIP_KEY"])
state = {"fp": None}
fp_file = DIR / "fingerprint"
if fp_file.exists(): state["fp"] = fp_file.read_text().strip()

def save_fp(fp):
    state["fp"] = fp; fp_file.write_text(fp)

def on_message(msg):
    try:
        kind, data = crypto.decrypt(msg["blob"])
    except Exception as e:
        print(f"[linux] decrypt fail {e}", flush=True); return
    fp = fingerprint(kind, data)
    if fp == state["fp"]:
        print("[linux] duplicate, skip", flush=True); return
    ext = "txt" if kind == "text" else "png"
    other = "png" if ext == "txt" else "txt"
    (DIR / f"current.{ext}").write_bytes(data)
    (DIR / f"current.{other}").unlink(missing_ok=True)
    (DIR / "kind").write_text(kind)
    save_fp(fp)
    print(f"[linux] received {kind} {len(data)}B from {msg.get('from')}", flush=True)

client = WSClient(ENV.get("CLIP_URL", "wss://jaml1ang.cv/clipsync"),
                  ENV["CLIP_TOKEN"], "muse", on_message)

def watcher():
    mtimes = {}
    while True:
        time.sleep(0.5)
        for kind, ext in (("text", "txt"), ("image", "png")):
            p = DIR / f"current.{ext}"
            if not p.exists(): continue
            mt = p.stat().st_mtime_ns
            if mtimes.get(ext) == mt: continue
            mtimes[ext] = mt
            data = p.read_bytes()
            if not data or len(data) > MAX_BYTES: continue
            fp = fingerprint(kind, data)
            if fp == state["fp"]: continue
            save_fp(fp); (DIR / "kind").write_text(kind)
            ok = client.send_blob(crypto.encrypt(kind, data))
            print(f"[linux] sent {kind} {len(data)}B ok={ok}", flush=True)

if __name__ == "__main__":
    threading.Thread(target=watcher, daemon=True).start()
    client.run_forever()
