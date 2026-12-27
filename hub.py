"""clipsync hub: stdlib WebSocket relay. Sees only ciphertext.
Env: CLIP_TOKENS=win:token1,muse:token2  CLIP_PORT=8766
Retained last message in memory only, never written to disk."""
import base64, hashlib, json, os, socket, struct, threading

PORT = int(os.environ.get("CLIP_PORT", "8766"))
TOKENS = {}
for part in os.environ.get("CLIP_TOKENS", "").split(","):
    if ":" in part:
        d, t = part.split(":", 1); TOKENS[t.strip()] = d.strip()
MAX_BYTES = 8 * 1024 * 1024
clients = {}          # device -> conn
lock = threading.Lock()
retained = None       # (from_device, seq, blob)
seq = 0

def send_frame(conn, opcode, payload: bytes):
    ln = len(payload)
    if ln < 126: hdr = struct.pack("!BB", 0x80 | opcode, ln)
    elif ln < 65536: hdr = struct.pack("!BBH", 0x80 | opcode, 126, ln)
    else: hdr = struct.pack("!BBQ", 0x80 | opcode, 127, ln)
    conn.sendall(hdr + payload)

class Conn:
    def __init__(self, sock):
        self.sock, self.buf, self.wlock = sock, b"", threading.Lock()
    def read_exact(self, n):
        while len(self.buf) < n:
            d = self.sock.recv(65536)
            if not d: raise ConnectionError("closed")
            self.buf += d
        out, self.buf = self.buf[:n], self.buf[n:]
        return out
    def send_text(self, s):
        with self.wlock: send_frame(self.sock, 0x1, s.encode())

def handle(sock, addr):
    global retained, seq
    c = Conn(sock)
    device = None
    try:
        buf = b""
        while b"\r\n\r\n" not in buf:
            d = sock.recv(4096)
            if not d: return
            buf += d
            if len(buf) > 16384: return
        head, c.buf = buf.split(b"\r\n\r\n", 1)
        headers = {}
        for line in head.decode(errors="replace").split("\r\n")[1:]:
            if ":" in line:
                k, v = line.split(":", 1); headers[k.strip().lower()] = v.strip()
        token = headers.get("authorization", "").removeprefix("Bearer ").strip()
        device = TOKENS.get(token)
        if not device or headers.get("x-device") != device:
            sock.sendall(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n"); return
        accept = base64.b64encode(hashlib.sha1(
            (headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        sock.sendall((f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                      f"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        with lock:
            old = clients.get(device)
            clients[device] = c
            if old and old is not c:
                try: old.sock.close()
                except Exception: pass
            ret = retained
        print(f"[hub] {device} connected from {addr}", flush=True)
        if ret and ret[0] != device:
            c.send_text(json.dumps({"v": 1, "from": ret[0], "seq": ret[1], "retained": True, "blob": ret[2]}))
        frag = b""
        while True:
            b0, b1 = c.read_exact(2)
            fin, opcode, masked, ln = b0 >> 7, b0 & 0x0F, b1 >> 7, b1 & 0x7F
            if ln == 126: ln = struct.unpack("!H", c.read_exact(2))[0]
            elif ln == 127: ln = struct.unpack("!Q", c.read_exact(8))[0]
            if ln > MAX_BYTES * 2: return
            mask = c.read_exact(4) if masked else b"\0\0\0\0"
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(c.read_exact(ln))) if ln else b""
            if opcode == 0x9:
                with c.wlock: send_frame(sock, 0xA, payload)
                continue
            if opcode == 0x8: return
            if opcode in (0x1, 0x2, 0x0):
                frag += payload
                if not fin: continue
                msg = json.loads(frag.decode()); frag = b""
                blob = msg.get("blob", "")
                if not blob or len(blob) > MAX_BYTES * 4 // 3 + 1024: continue
                with lock:
                    seq += 1
                    retained = (device, seq, blob)
                    targets = [v for k, v in clients.items() if k != device]
                    myseq = seq
                out = json.dumps({"v": 1, "from": device, "seq": myseq, "retained": False, "blob": blob})
                for t in targets:
                    try: t.send_text(out)
                    except Exception: pass
    except Exception as e:
        print(f"[hub] {device} error {e}", flush=True)
    finally:
        with lock:
            if device and clients.get(device) is c: del clients[device]
        try: sock.close()
        except Exception: pass
        print(f"[hub] {device} disconnected", flush=True)

if __name__ == "__main__":
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", PORT)); srv.listen(16)
    print(f"[hub] listening 127.0.0.1:{PORT}, devices={sorted(TOKENS.values())}", flush=True)
    while True:
        s, a = srv.accept()
        threading.Thread(target=handle, args=(s, a), daemon=True).start()
