"""clipsync core: stdlib WebSocket client + AES-256-GCM + fingerprint."""
import base64, hashlib, json, os, socket, ssl, struct, threading, time
from urllib.parse import urlparse
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAX_BYTES = 8 * 1024 * 1024

def fingerprint(kind, data: bytes) -> str:
    if kind == "text":
        data = data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n").encode()
    elif kind == "image":
        try:
            from PIL import Image
            import io
            im = Image.open(io.BytesIO(data)).convert("RGBA")
            data = f"{im.size[0]}x{im.size[1]}:".encode() + im.tobytes()
        except Exception:
            pass
    return hashlib.sha256(kind.encode() + b"\0" + data).hexdigest()

class Crypto:
    def __init__(self, key_b64):
        self.aes = AESGCM(base64.b64decode(key_b64))
    def encrypt(self, kind, data: bytes) -> str:
        nonce = os.urandom(12)
        ct = self.aes.encrypt(nonce, kind.encode() + b"\0" + data, None)
        return base64.b64encode(nonce + ct).decode()
    def decrypt(self, blob):
        raw = base64.b64decode(blob)
        pt = self.aes.decrypt(raw[:12], raw[12:], None)
        kind, data = pt.split(b"\0", 1)
        return kind.decode(), data

class WSClient:
    """Minimal RFC6455 client: text frames, ping/pong, fragmentation, TLS."""
    def __init__(self, url, token, device, on_message, log=print):
        self.url, self.token, self.device = url, token, device
        self.on_message, self.log = on_message, log
        self.sock = None
        self.lock = threading.Lock()
        self.alive = False
        self.pending = None  # latest offline blob

    def _connect(self):
        u = urlparse(self.url)
        host, port = u.hostname, u.port or (443 if u.scheme == "wss" else 80)
        proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
        if proxy:
            p = urlparse(proxy)
            raw = socket.create_connection((p.hostname, p.port), timeout=15)
            auth = ""
            if p.username:
                auth = "Proxy-Authorization: Basic " + base64.b64encode(
                    f"{p.username}:{p.password}".encode()).decode() + "\r\n"
            raw.sendall(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n{auth}\r\n".encode())
            buf = b""
            while b"\r\n\r\n" not in buf:
                d = raw.recv(4096)
                if not d: raise ConnectionError("proxy closed")
                buf += d
            if b" 200" not in buf.split(b"\r\n")[0]:
                raise ConnectionError("proxy CONNECT failed")
        else:
            raw = socket.create_connection((host, port), timeout=15)
        if u.scheme == "wss":
            raw = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        key = base64.b64encode(os.urandom(16)).decode()
        path = u.path or "/"
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
               f"Sec-WebSocket-Version: 13\r\nAuthorization: Bearer {self.token}\r\n"
               f"X-Device: {self.device}\r\nUser-Agent: Mozilla/5.0 clipsync\r\n\r\n")
        raw.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            d = raw.recv(4096)
            if not d: raise ConnectionError("handshake closed")
            buf += d
        head, rest = buf.split(b"\r\n\r\n", 1)
        if b" 101" not in head.split(b"\r\n")[0]:
            raise ConnectionError("handshake failed: " + head.split(b"\r\n")[0].decode(errors="replace"))
        self.sock, self._buf = raw, rest
        self.alive = True

    def _read_exact(self, n):
        while len(self._buf) < n:
            d = self.sock.recv(65536)
            if not d: raise ConnectionError("closed")
            self._buf += d
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _send_frame(self, opcode, payload: bytes):
        mask = os.urandom(4)
        ln = len(payload)
        if ln < 126: hdr = struct.pack("!BB", 0x80 | opcode, 0x80 | ln)
        elif ln < 65536: hdr = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, ln)
        else: hdr = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, ln)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self.lock:
            self.sock.sendall(hdr + mask + masked)

    def send_blob(self, blob):
        msg = json.dumps({"v": 1, "blob": blob})
        if not self.alive:
            self.pending = msg
            return False
        try:
            self._send_frame(0x1, msg.encode())
            return True
        except Exception:
            self.pending = msg
            self.alive = False
            return False

    def run_forever(self):
        backoff = 1
        while True:
            try:
                self._connect()
                self.log(f"[clipsync] connected as {self.device}")
                backoff = 1
                if self.pending:
                    self._send_frame(0x1, self.pending.encode()); self.pending = None
                threading.Thread(target=self._pinger, daemon=True).start()
                frag = b""
                while True:
                    b0, b1 = self._read_exact(2)
                    fin, opcode = b0 >> 7, b0 & 0x0F
                    ln = b1 & 0x7F
                    if ln == 126: ln = struct.unpack("!H", self._read_exact(2))[0]
                    elif ln == 127: ln = struct.unpack("!Q", self._read_exact(8))[0]
                    if ln > MAX_BYTES * 2: raise ConnectionError("frame too large")
                    payload = self._read_exact(ln) if ln else b""
                    if opcode == 0x9:
                        self._send_frame(0xA, payload); continue
                    if opcode == 0x8: raise ConnectionError("server close")
                    if opcode in (0x1, 0x2, 0x0):
                        frag += payload
                        if fin:
                            try: self.on_message(json.loads(frag.decode()))
                            except Exception as e: self.log(f"[clipsync] bad msg {e}")
                            frag = b""
            except Exception as e:
                self.alive = False
                self.log(f"[clipsync] disconnected: {e}, retry in {backoff}s")
                time.sleep(backoff)
                backoff = min(backoff * 2, 30)

    def _pinger(self):
        while self.alive:
            time.sleep(20)
            try: self._send_frame(0x9, b"ping")
            except Exception: self.alive = False; break
