"""Unit tests cho phone_cam_server (khong can dien thoai hay webcam that)."""

import tempfile
import unittest
import urllib.error
import urllib.request

import cv2
import numpy as np

import phone_cam_server as pcs


class PhoneCameraServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_generate_qr_pil_image(self):
        self.assertTrue(pcs.HAS_QRCODE)
        img = pcs.generate_qr_pil_image("https://192.168.1.10:8443/?t=abc", size=200)
        self.assertEqual(img.size, (200, 200))

    def test_ensure_self_signed_cert_creates_and_reuses(self):
        self.assertTrue(pcs.HAS_CRYPTOGRAPHY)
        c1, k1 = pcs.ensure_self_signed_cert(self.tmp.name, "127.0.0.1")
        c2, k2 = pcs.ensure_self_signed_cert(self.tmp.name, "127.0.0.1")
        self.assertEqual((c1, k1), (c2, k2))

    def test_server_token_auth_and_jpeg_ingest(self):
        srv = pcs.PhoneCameraServer(cert_dir=self.tmp.name, port=0, use_tls=False)
        try:
            url = srv.start()
            self.assertTrue(srv.is_running())
            self.assertEqual(srv.snapshot()["state"], pcs.CAMERA_STATE_OPENING)
            token = url.split("t=")[-1]
            port = srv._port

            # Health endpoint works
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3) as r:
                self.assertEqual(r.status, 200)

            # Wrong token rejected on GET and POST
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/?t=wrong", timeout=3)
            self.assertEqual(ctx.exception.code, 403)

            # Valid GET serves HTML
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/?t={token}", timeout=3) as r:
                html = r.read().decode("utf-8")
                self.assertIn("Camera Gửi Xe", html)

            # Valid POST JPEG updates snapshot to streaming
            img = np.zeros((40, 60, 3), dtype=np.uint8)
            img[:] = (0, 255, 0)
            ok, buf = cv2.imencode(".jpg", img)
            self.assertTrue(ok)
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/frame?t={token}",
                data=buf.tobytes(),
                headers={"Content-Type": "image/jpeg"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=3) as r:
                self.assertEqual(r.status, 200)

            snap = srv.snapshot()
            self.assertEqual(snap["state"], pcs.CAMERA_STATE_STREAMING)
            self.assertEqual(snap["frame_seq"], 1)
            self.assertEqual(snap["frame"].shape, (40, 60, 3))
        finally:
            srv.stop()
        self.assertEqual(srv.snapshot()["state"], pcs.CAMERA_STATE_STOPPED)


if __name__ == "__main__":
    unittest.main()
