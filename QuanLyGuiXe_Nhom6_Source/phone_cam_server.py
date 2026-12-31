"""
MAY CHU CAMERA DIEN THOAI QUA MA QR (HTTPS NOI BO) - NHOM 6
Cho phep dien thoai quet ma QR, mo trinh duyet (Safari / Chrome) va truyen
video truc tiep ve ung dung desktop ma KHONG can cai app ngoai hay go IP.

Yeu cau:
  - Dien thoai va laptop chung mang Wi-Fi (hoac laptop bat Hotspot dien thoai).
  - Lan dau trinh duyet se bao chung chi HTTPS tu ky: bam Nang cao -> Tiep tuc.
"""

from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import os
import secrets
import socket
import ssl
import threading
import time
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np

try:
    import qrcode
    from qrcode.image.pil import PilImage
    HAS_QRCODE = True
except ImportError:
    qrcode = None
    PilImage = None
    HAS_QRCODE = False

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    HAS_CRYPTOGRAPHY = True
except ImportError:
    HAS_CRYPTOGRAPHY = False

CAMERA_STATE_STOPPED = "stopped"
CAMERA_STATE_OPENING = "opening"
CAMERA_STATE_STREAMING = "streaming"
CAMERA_STATE_ERROR = "error"
CAMERA_STATE_STOPPING = "stopping"

PHONE_CAM_DEFAULT_PORT = 8443
PHONE_CAM_MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MB / frame JPEG
PHONE_CAM_STALE_SEC = 5.0

MOBILE_HTML = r"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>Camera Gửi Xe - Nhóm 6</title>
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 14px; font-family: system-ui, -apple-system, sans-serif;
    background: #111827; color: #F9FAFB; text-align: center;
  }
  h1 { font-size: 18px; margin: 4px 0 8px; }
  #status {
    font-size: 14px; padding: 8px 12px; border-radius: 8px;
    background: #1F2937; color: #FBBF24; margin-bottom: 10px;
  }
  #status.ok { color: #34D399; }
  #status.err { color: #F87171; }
  video {
    width: 100%; max-width: 480px; border-radius: 10px;
    background: #000; border: 2px solid #374151;
  }
  .btns { display: flex; gap: 8px; justify-content: center; margin-top: 12px; flex-wrap: wrap; }
  button {
    border: 0; border-radius: 8px; padding: 10px 16px; font-size: 15px;
    font-weight: 600; color: #fff; cursor: pointer;
  }
  #btnStart { background: #059669; }
  #btnSwitch { background: #2563EB; }
  #btnStop { background: #DC2626; }
  #meta { margin-top: 10px; font-size: 12px; color: #9CA3AF; }
</style>
</head>
<body>
  <h1>Camera Gửi Xe (Nhóm 6)</h1>
  <div id="status">Bấm "Bật camera" để bắt đầu truyền hình ảnh.</div>
  <video id="video" playsinline autoplay muted></video>
  <canvas id="canvas" style="display:none"></canvas>
  <div class="btns">
    <button id="btnStart">Bật camera</button>
    <button id="btnSwitch">Đổi cam</button>
    <button id="btnStop">Dừng</button>
  </div>
  <div id="meta">Đang chờ kết nối...</div>
<script>
const params = new URLSearchParams(window.location.search);
const TOKEN = params.get("t") || "";
const video = document.getElementById("video");
const canvas = document.getElementById("canvas");
const ctx = canvas.getContext("2d");
const statusEl = document.getElementById("status");
const metaEl = document.getElementById("meta");

let stream = null;
let facing = "environment";
let sending = false;
let inFlight = false;
let timer = null;
let sentCount = 0;

function setStatus(msg, cls) {
  statusEl.textContent = msg;
  statusEl.className = cls || "";
}

async function startCam() {
  stopCam(false);
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    setStatus("Trình duyệt không hỗ trợ camera (hãy mở bằng Safari / Chrome).", "err");
    return;
  }
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: facing }, width: { ideal: 640 }, height: { ideal: 480 } },
      audio: false
    });
    video.srcObject = stream;
    await video.play();
    sending = true;
    sentCount = 0;
    setStatus("Đang truyền camera về máy tính...", "ok");
    timer = setInterval(sendFrame, 100);
  } catch (e) {
    setStatus("Không mở được camera: " + (e.message || e), "err");
  }
}

function stopCam(updateText = true) {
  sending = false;
  if (timer) { clearInterval(timer); timer = null; }
  if (stream) {
    stream.getTracks().forEach(t => t.stop());
    stream = null;
  }
  video.srcObject = null;
  if (updateText) setStatus("Đã dừng truyền camera.");
}

function sendFrame() {
  if (!sending || inFlight || !video.videoWidth || !video.videoHeight) return;
  const maxW = 640;
  const scale = Math.min(1, maxW / video.videoWidth);
  canvas.width = Math.round(video.videoWidth * scale);
  canvas.height = Math.round(video.videoHeight * scale);
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
  inFlight = true;
  canvas.toBlob(async (blob) => {
    try {
      if (blob && sending) {
        const res = await fetch("/frame?t=" + encodeURIComponent(TOKEN), {
          method: "POST",
          headers: { "Content-Type": "image/jpeg" },
          body: blob
        });
        if (res.ok) {
          sentCount += 1;
          metaEl.textContent = "Đã gửi " + sentCount + " khung hình (" + canvas.width + "x" + canvas.height + ")";
        } else if (res.status === 403) {
          setStatus("Phiên QR đã hết hạn. Hãy quét lại mã QR trên máy tính.", "err");
          stopCam(false);
        }
      }
    } catch (err) {
      setStatus("Mất kết nối về máy tính: đang thử lại...", "err");
    } finally {
      inFlight = false;
    }
  }, "image/jpeg", 0.72);
}

document.getElementById("btnStart").addEventListener("click", startCam);
document.getElementById("btnSwitch").addEventListener("click", () => {
  facing = facing === "environment" ? "user" : "environment";
  startCam();
});
document.getElementById("btnStop").addEventListener("click", () => stopCam(true));
window.addEventListener("beforeunload", () => stopCam(false));
</script>
</body>
</html>
"""


def get_local_ip() -> str:
    """Lay dia chi IP LAN cua may tinh (fallback 127.0.0.1 neu khong co mang)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        ip = sock.getsockname()[0]
        if ip:
            return ip
    except OSError:
        pass
    finally:
        sock.close()
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip:
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def ensure_self_signed_cert(cert_dir: str, ip_address: str):
    """Tao (hoac tai su dung) chung chi HTTPS tu ky cho IP LAN hien tai."""
    if not HAS_CRYPTOGRAPHY:
        raise RuntimeError("Thiếu thư viện cryptography để tạo chứng chỉ HTTPS nội bộ.")
    os.makedirs(cert_dir, exist_ok=True)
    cert_path = os.path.join(cert_dir, "phone_cam_cert.pem")
    key_path = os.path.join(cert_dir, "phone_cam_key.pem")
    ip_file = os.path.join(cert_dir, "phone_cam_ip.txt")

    if os.path.exists(cert_path) and os.path.exists(key_path) and os.path.exists(ip_file):
        try:
            with open(ip_file, "r", encoding="utf-8") as f:
                cached_ip = f.read().strip()
            if cached_ip == ip_address:
                return cert_path, key_path
        except OSError:
            pass

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, f"QuanLyGuiXe-{ip_address}"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Nhom 6 Parking Webcam"),
    ])
    san_items = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    try:
        ip_obj = ipaddress.ip_address(ip_address)
        if ip_obj != ipaddress.ip_address("127.0.0.1"):
            san_items.append(x509.IPAddress(ip_obj))
    except ValueError:
        pass

    now_utc = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now_utc - timedelta(days=1))
        .not_valid_after(now_utc + timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName(san_items), critical=False)
        .sign(key, hashes.SHA256())
    )

    with open(key_path, "wb") as f:
        f.write(
            key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
    with open(cert_path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))
    with open(ip_file, "w", encoding="utf-8") as f:
        f.write(ip_address)
    return cert_path, key_path


def generate_qr_pil_image(url: str, size: int = 240):
    """Tao anh PIL QR code cho URL (can thu vien qrcode)."""
    if not HAS_QRCODE:
        raise RuntimeError("Thiếu thư viện qrcode để hiển thị mã QR.")
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(image_factory=PilImage, fill_color="black", back_color="white").convert("RGB")
    if size:
        img = img.resize((size, size))
    return img


class PhoneCameraServer:
    """May chu HTTPS noi bo nhan frame JPEG tu dien thoai (cung API snapshot voi CameraCaptureService)."""

    def __init__(self, cert_dir: str, port: int = PHONE_CAM_DEFAULT_PORT,
                 mode_label: str = "Điện thoại (QR)", use_tls: bool = True):
        self._cert_dir = cert_dir
        self._preferred_port = int(port)
        self._mode_label = mode_label
        self._use_tls = bool(use_tls)
        self._lock = threading.Lock()
        self._httpd = None
        self._thread = None
        self._token = ""
        self._url = ""
        self._ip = ""
        self._port = 0
        self._state = CAMERA_STATE_STOPPED
        self._error = ""
        self._frame = None
        self._frame_seq = 0
        self._last_frame_ts = 0.0
        self._generation = 0

    @property
    def url(self) -> str:
        with self._lock:
            return self._url

    def is_running(self) -> bool:
        with self._lock:
            return self._httpd is not None and self._thread is not None and self._thread.is_alive()

    def _bind_server(self, handler_cls):
        """Thu port uu tien truoc; neu ban thi chon port ngau nhien (0)."""
        last_exc = None
        for candidate in (self._preferred_port, 0):
            try:
                return ThreadingHTTPServer(("0.0.0.0", candidate), handler_cls)
            except OSError as exc:
                last_exc = exc
        raise last_exc

    def start(self) -> str:
        """Khoi dong may chu HTTPS va tra ve URL de tao ma QR."""
        self.stop()
        ip = get_local_ip()
        token = secrets.token_urlsafe(12)
        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):  # noqa: A002
                return

            def _send_bytes(self, code: int, body: bytes, content_type: str):
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path == "/health":
                    self._send_bytes(200, b'{"ok":true}', "application/json")
                    return
                if parsed.path in ("/", "/index.html"):
                    qs = parse_qs(parsed.query)
                    got = (qs.get("t") or [""])[0]
                    if not server_ref._check_token(got):
                        self._send_bytes(403, "Mã QR không hợp lệ hoặc đã hết hạn.".encode("utf-8"),
                                         "text/plain; charset=utf-8")
                        return
                    self._send_bytes(200, MOBILE_HTML.encode("utf-8"), "text/html; charset=utf-8")
                    return
                self._send_bytes(404, b"Not found", "text/plain")

            def do_POST(self):
                parsed = urlparse(self.path)
                if parsed.path != "/frame":
                    self._send_bytes(404, b"Not found", "text/plain")
                    return
                qs = parse_qs(parsed.query)
                got = (qs.get("t") or [""])[0]
                if not server_ref._check_token(got):
                    self._send_bytes(403, b"Invalid token", "text/plain")
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = 0
                if length <= 0 or length > PHONE_CAM_MAX_BODY_BYTES:
                    self._send_bytes(400, b"Invalid frame size", "text/plain")
                    return
                raw = self.rfile.read(length)
                ok = server_ref._ingest_jpeg(raw)
                if ok:
                    self._send_bytes(200, b"OK", "text/plain")
                else:
                    self._send_bytes(400, b"Invalid JPEG", "text/plain")

        httpd = self._bind_server(Handler)
        scheme = "http"
        if self._use_tls:
            try:
                cert_path, key_path = ensure_self_signed_cert(self._cert_dir, ip)
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
                httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
                scheme = "https"
            except Exception as exc:
                httpd.server_close()
                with self._lock:
                    self._state = CAMERA_STATE_ERROR
                    self._error = f"Không khởi tạo được HTTPS: {exc}"
                raise

        actual_port = int(httpd.server_address[1])
        url = f"{scheme}://{ip}:{actual_port}/?t={token}"
        thread = threading.Thread(target=httpd.serve_forever, name="phone-cam-server", daemon=True)
        with self._lock:
            self._generation += 1
            self._httpd = httpd
            self._thread = thread
            self._token = token
            self._ip = ip
            self._port = actual_port
            self._url = url
            self._frame = None
            self._last_frame_ts = 0.0
            self._error = ""
            self._state = CAMERA_STATE_OPENING
        thread.start()
        return url

    def _check_token(self, token: str) -> bool:
        with self._lock:
            return bool(self._token) and secrets.compare_digest(token, self._token)

    def _ingest_jpeg(self, raw: bytes) -> bool:
        arr = np.frombuffer(raw, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is None or getattr(frame, "size", 0) == 0:
            return False
        with self._lock:
            if self._httpd is None:
                return False
            self._frame = frame
            self._frame_seq += 1
            self._last_frame_ts = time.monotonic()
            self._state = CAMERA_STATE_STREAMING
            self._error = ""
        return True

    def stop(self) -> bool:
        """Tat may chu va vo hieu hoa ma QR cu (khong block lau tren Tk thread)."""
        with self._lock:
            httpd = self._httpd
            thread = self._thread
            self._httpd = None
            self._thread = None
            self._token = ""
            self._url = ""
            self._frame = None
            self._last_frame_ts = 0.0
            self._error = ""
            self._generation += 1
            self._state = CAMERA_STATE_STOPPED
        if httpd is not None:
            def _shutdown():
                try:
                    httpd.shutdown()
                except Exception:
                    pass
                try:
                    httpd.server_close()
                except Exception:
                    pass
            if thread is not None and thread.is_alive():
                threading.Thread(target=_shutdown, name="phone-cam-stop", daemon=True).start()
            else:
                try:
                    httpd.server_close()
                except Exception:
                    pass
        return True

    def snapshot(self):
        """Tra ve dict cung dinh dang voi CameraCaptureService.snapshot()."""
        with self._lock:
            active = self._httpd is not None and self._thread is not None and self._thread.is_alive()
            frame = None
            state = self._state
            if active and state == CAMERA_STATE_STREAMING and self._last_frame_ts > 0:
                if time.monotonic() - self._last_frame_ts > PHONE_CAM_STALE_SEC:
                    state = CAMERA_STATE_OPENING
            if state == CAMERA_STATE_STREAMING and self._frame is not None:
                frame = self._frame.copy() if hasattr(self._frame, "copy") else self._frame
            return {
                "state": state,
                "error": self._error,
                "mode": self._mode_label,
                "frame": frame,
                "frame_seq": self._frame_seq,
                "generation": self._generation,
                "active": active,
                "url": self._url,
            }
