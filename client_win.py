"""Windows clipboard sync client. Run in user session.
Pause: create file pause.flag next to this script (or press P in console) to pause sending.
Sensitive-marked clipboard (ExcludeClipboardContentFromMonitorProcessing) is skipped."""
import io, os, sys, threading, time
from pathlib import Path
import win32clipboard, win32con, win32gui
from PIL import Image, ImageGrab
from core import WSClient, Crypto, fingerprint, MAX_BYTES

BASE = Path(__file__).parent
ENV = {}
cfg = BASE / "clipsync-win.env"
if cfg.exists():
    for line in cfg.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1); ENV[k.strip()] = v.strip()
crypto = Crypto(ENV["CLIP_KEY"])
state = {"fp": None, "paused": False}

def paused():
    return state["paused"] or (BASE / "pause.flag").exists()

def set_clipboard(kind, data):
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        if kind == "text":
            win32clipboard.SetClipboardText(data.decode("utf-8", "replace"), win32con.CF_UNICODETEXT)
        else:
            im = Image.open(io.BytesIO(data)).convert("RGB")
            out = io.BytesIO(); im.save(out, "BMP")
            win32clipboard.SetClipboardData(win32con.CF_DIB, out.getvalue()[14:])
    finally:
        win32clipboard.CloseClipboard()

def read_clipboard():
    """Return (kind, data) or None. Skip sensitive-marked content."""
    win32clipboard.OpenClipboard()
    try:
        for name in ("ExcludeClipboardContentFromMonitorProcessing",
                     "Clipboard Viewer Ignore"):
            fmt = win32clipboard.RegisterClipboardFormat(name)
            if win32clipboard.IsClipboardFormatAvailable(fmt):
                return None
        if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
            text = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            if text: return "text", text.encode()
    finally:
        win32clipboard.CloseClipboard()
    im = ImageGrab.grabclipboard()
    if isinstance(im, Image.Image):
        out = io.BytesIO(); im.convert("RGBA").save(out, "PNG")
        return "image", out.getvalue()
    return None

def on_message(msg):
    try: kind, data = crypto.decrypt(msg["blob"])
    except Exception as e: print(f"[win] decrypt fail {e}"); return
    fp = fingerprint(kind, data)
    if fp == state["fp"]: return
    set_clipboard(kind, data)
    # read back: Windows may re-encode; fingerprint actual stored version
    back = read_clipboard()
    state["fp"] = fingerprint(back[0], back[1]) if back else fp
    print(f"[win] received {kind} {len(data)}B -> clipboard")

client = WSClient(ENV.get("CLIP_URL", "wss://jaml1ang.cv/clipsync"),
                  ENV["CLIP_TOKEN"], "win", on_message)

WM_CLIPBOARDUPDATE = 0x031D
def wnd_proc(hwnd, msg, wparam, lparam):
    if msg == WM_CLIPBOARDUPDATE and not paused():
        try:
            got = read_clipboard()
            if got:
                kind, data = got
                if len(data) <= MAX_BYTES:
                    fp = fingerprint(kind, data)
                    if fp != state["fp"]:
                        state["fp"] = fp
                        ok = client.send_blob(crypto.encrypt(kind, data))
                        print(f"[win] sent {kind} {len(data)}B ok={ok}")
        except Exception as e:
            print(f"[win] clipboard read error {e}")
    return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

def console_keys():
    print("按 P 暂停/恢复发送，Ctrl+C 退出。pause.flag 文件存在时也暂停。")
    try:
        import msvcrt
        while True:
            if msvcrt.kbhit() and msvcrt.getch().lower() == b"p":
                state["paused"] = not state["paused"]
                print("[win] paused =", state["paused"])
            time.sleep(0.2)
    except Exception:
        pass

if __name__ == "__main__":
    threading.Thread(target=client.run_forever, daemon=True).start()
    threading.Thread(target=console_keys, daemon=True).start()
    wc = win32gui.WNDCLASS(); wc.lpfnWndProc = wnd_proc; wc.lpszClassName = "clipsync"
    hwnd = win32gui.CreateWindow(win32gui.RegisterClass(wc), "clipsync", 0, 0, 0, 0, 0, 0, 0, 0, None)
    import ctypes
    ctypes.windll.user32.AddClipboardFormatListener(hwnd)
    win32gui.PumpMessages()
