#!/usr/bin/env python3
"""clip get|set [text] | clip get-image <out.png> | clip set-image <in.png>"""
import sys
from pathlib import Path
DIR = Path.home() / ".clipsync"; DIR.mkdir(exist_ok=True)
cmd = sys.argv[1] if len(sys.argv) > 1 else "get"
if cmd == "get":
    p = DIR / "current.txt"
    sys.stdout.write(p.read_text() if p.exists() else "")
elif cmd == "set":
    text = " ".join(sys.argv[2:]) if len(sys.argv) > 2 else sys.stdin.read()
    (DIR / "current.png").unlink(missing_ok=True)
    (DIR / "current.txt").write_text(text)
    print(f"set text {len(text)} chars -> syncing to Windows")
elif cmd == "get-image":
    p = DIR / "current.png"
    if not p.exists(): print("no image in clipboard"); sys.exit(1)
    Path(sys.argv[2]).write_bytes(p.read_bytes()); print(f"saved {sys.argv[2]}")
elif cmd == "set-image":
    data = Path(sys.argv[2]).read_bytes()
    (DIR / "current.txt").unlink(missing_ok=True)
    (DIR / "current.png").write_bytes(data)
    print(f"set image {len(data)}B -> syncing to Windows")
else:
    print(__doc__); sys.exit(2)
