"""Kiem thu app webcam Nhom 6 - mock thiet bi, khong can webcam/Arduino that."""

import ast
import codecs
import csv
import os
import queue
import re
import sys
import tempfile
import threading
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

APP_PATH = Path(__file__).resolve().parents[1] / "webcam_gui_xe_nhom6.py"
sys.path.insert(0, str(APP_PATH.parent))

# --- Mock cac thu vien phan cung/GUI khong co san trong moi truong test ---
fake_cv2 = types.ModuleType("cv2")
fake_cv2.imwrite = lambda path, frame: True
fake_cv2.imread = lambda path: None
fake_cv2.cvtColor = lambda frame, code: frame
fake_cv2.COLOR_BGR2RGB = 4
fake_cv2.FONT_HERSHEY_SIMPLEX = 0
fake_cv2.LINE_AA = 16
fake_cv2.putText = lambda *args, **kwargs: None
fake_cv2.VideoCapture = lambda source: None
sys.modules["cv2"] = fake_cv2

fake_pil = types.ModuleType("PIL")
fake_image = types.ModuleType("PIL.Image")
fake_image.fromarray = lambda arr: arr
fake_image.Resampling = types.SimpleNamespace(LANCZOS=1)
fake_image_tk = types.ModuleType("PIL.ImageTk")
fake_image_tk.PhotoImage = lambda img: img
fake_pil.Image = fake_image
fake_pil.ImageTk = fake_image_tk
sys.modules["PIL"] = fake_pil
sys.modules["PIL.Image"] = fake_image
sys.modules["PIL.ImageTk"] = fake_image_tk

fake_serial = types.ModuleType("serial")
fake_tools = types.ModuleType("serial.tools")
fake_ports = types.ModuleType("serial.tools.list_ports")
fake_ports.comports = lambda: []


class _FakeSerial:
    def __init__(self, *args, **kwargs):
        pass


fake_serial.Serial = _FakeSerial
fake_serial.tools = fake_tools
fake_tools.list_ports = fake_ports
sys.modules["serial"] = fake_serial
sys.modules["serial.tools"] = fake_tools
sys.modules["serial.tools.list_ports"] = fake_ports

import webcam_gui_xe_nhom6 as appmod  # noqa: E402

BOM = codecs.BOM_UTF8


class FakeStatusVar:
    def __init__(self):
        self.value = None

    def set(self, value):
        self.value = value

    def get(self):
        return self.value


class FakeFrame:
    def copy(self):
        return self


class FakeDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 1, 2, 3, 4, 5)


class FakeConnection:
    def __init__(self, lines=None, on_read=None):
        self.lines = list(lines or [])
        self.on_read = on_read
        self.closed = False

    def readline(self):
        if self.on_read is not None:
            return self.on_read()
        if self.lines:
            return self.lines.pop(0)
        raise OSError("port closed")

    def close(self):
        self.closed = True


def write_fake_image(path, frame):
    with open(path, "wb") as f:
        f.write(b"fake-jpeg")
    return True


class WebcamAppTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._orig_paths = (appmod.DIR_ENTRY, appmod.DIR_EXIT, appmod.HISTORY_CSV)
        self.addCleanup(self._restore_paths)
        appmod.DIR_ENTRY = os.path.join(self.tmp.name, "anh_vao")
        appmod.DIR_EXIT = os.path.join(self.tmp.name, "anh_ra")
        appmod.HISTORY_CSV = os.path.join(self.tmp.name, "lich_su_gui_xe.csv")
        self._orig_imwrite = appmod.cv2.imwrite
        self.addCleanup(setattr, appmod.cv2, "imwrite", self._orig_imwrite)

    def _restore_paths(self):
        appmod.DIR_ENTRY, appmod.DIR_EXIT, appmod.HISTORY_CSV = self._orig_paths

    def make_app(self):
        app = appmod.ParkingWebcamApp.__new__(appmod.ParkingWebcamApp)
        app.frame_lock = threading.Lock()
        app.current_frame = FakeFrame()
        app.status_var = FakeStatusVar()
        app.entry_records = []
        app.exit_records = []
        app.entry_idx = -1
        app.exit_idx = -1
        app.parked_uids = set()
        app.event_queue = queue.Queue()
        app.serial_running = False
        app.serial_conn = None
        app.closing = False
        app._show_entry_record = lambda: None
        app._show_exit_record = lambda: None
        app._update_slot_label = lambda: None
        return app

    # ---------- Compile / AST ----------
    def test_source_parses_and_compiles(self):
        source = APP_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(APP_PATH))
        self.assertIsInstance(tree, ast.Module)
        compile(tree, str(APP_PATH), "exec")
        self.assertIn("ParkingWebcamApp", source)

    def test_app_dir_is_next_to_exe_when_frozen(self):
        self.assertEqual(appmod._resolve_app_dir(), str(APP_PATH.parent))
        exe_path = os.path.join(self.tmp.name, "QuanLyGuiXe_Webcam.exe")
        with mock.patch.object(appmod.sys, "frozen", True, create=True), \
                mock.patch.object(appmod.sys, "executable", exe_path):
            self.assertEqual(appmod._resolve_app_dir(), self.tmp.name)

    # ---------- Giao thuc Arduino / parser ----------
    def test_protocol_constants(self):
        self.assertEqual(appmod.BAUD_RATE, 9600)
        self.assertEqual(appmod.get_card_type("a7ff5277"), "LUOT")
        self.assertEqual(appmod.get_card_type("6982010E"), "NGAY")
        self.assertEqual(appmod.get_card_type("F73F0012"), "THANG")
        self.assertEqual(appmod.get_card_type("UNKNOWN"), "CHUA GAN")

    def test_parse_serial_line_valid(self):
        parsed = appmod.parse_serial_line("CAM,ENTRY,a7ff5277,1700000000\r\n")
        self.assertIsNotNone(parsed)
        ev, uid, time_str = parsed
        self.assertEqual(ev, "ENTRY")
        self.assertEqual(uid, "A7FF5277")
        self.assertRegex(time_str, r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}$")

        parsed = appmod.parse_serial_line(" cam , exit , 6982010e , 1700000000 ")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed[:2], ("EXIT", "6982010E"))

    def test_parse_serial_line_invalid_or_old_rtc(self):
        for raw in [
            "",
            None,
            "CAM,ENTRY,UID",
            "CAM,ENTRY,,1700000000",
            "CAM,OTHER,A7FF5277,1700000000",
            "HELLO,A7FF5277,ENTRY,1700000000",
        ]:
            self.assertIsNone(appmod.parse_serial_line(raw), raw)

        # Timestamp RTC chua hop le (< 2020) -> dung gio hien tai
        parsed = appmod.parse_serial_line("CAM,ENTRY,A7FF5277,100")
        self.assertIsNotNone(parsed)
        self.assertRegex(parsed[2], r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}$")

    # ---------- CSV ----------
    def test_csv_header_utf8sig_and_append_no_inner_bom(self):
        appmod.ensure_storage()
        raw = Path(appmod.HISTORY_CSV).read_bytes()
        self.assertTrue(raw.startswith(BOM))
        self.assertEqual(raw.count(BOM), 1)
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            self.assertEqual(next(csv.reader(f)), appmod.CSV_HEADER)

        app = self.make_app()
        appmod.cv2.imwrite = write_fake_image
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05"))
            self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:06"))
            self.assertTrue(app._capture_and_save(False, "A7FF5277", "02/01/2026 03:04:07"))

        self.assertEqual(len(app.entry_records), 2)
        self.assertEqual(len(app.exit_records), 1)
        entry_paths = [r["path"] for r in app.entry_records]
        self.assertEqual(len(set(entry_paths)), 2)
        self.assertTrue(entry_paths[0].endswith("20260102_030405_VAO_A7FF5277.jpg"))
        self.assertTrue(entry_paths[1].endswith("20260102_030405_VAO_A7FF5277_1.jpg"))
        self.assertTrue(app.exit_records[0]["path"].endswith("20260102_030405_RA_A7FF5277.jpg"))
        for p in entry_paths + [app.exit_records[0]["path"]]:
            self.assertTrue(os.path.exists(p))

        raw = Path(appmod.HISTORY_CSV).read_bytes()
        self.assertTrue(raw.startswith(BOM))
        self.assertEqual(raw.count(BOM), 1)
        self.assertNotIn(BOM, raw[len(BOM):])
        text = raw.decode("utf-8")
        self.assertNotIn("\ufeff", text[1:])
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], appmod.CSV_HEADER)
        self.assertEqual([r[0] for r in rows[1:]], ["ENTRY", "ENTRY", "EXIT"])
        self.assertEqual(len(rows), 4)

    def test_csv_empty_gets_header_again(self):
        appmod.ensure_storage()
        Path(appmod.HISTORY_CSV).write_bytes(b"")
        self.assertEqual(appmod.ensure_csv_file(), "created")
        raw = Path(appmod.HISTORY_CSV).read_bytes()
        self.assertTrue(raw.startswith(BOM))
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            self.assertEqual(next(csv.reader(f)), appmod.CSV_HEADER)

    def test_csv_bad_or_missing_header_preserved_with_backup(self):
        old_row = "ENTRY,OLD123,CHUA GAN,01/01/2026 00:00:00,C:\\old\\a.jpg\r\n"
        for original in [
            old_row.encode("utf-8"),
            BOM + ("event,uid\r\n" + old_row).encode("utf-8"),
        ]:
            csv_dir = tempfile.mkdtemp(dir=self.tmp.name)
            path = os.path.join(csv_dir, "lich_su_gui_xe.csv")
            Path(path).write_bytes(original)
            self.assertEqual(appmod.ensure_csv_file(path), "repaired")

            raw = Path(path).read_bytes()
            self.assertTrue(raw.startswith(BOM))
            self.assertEqual(raw.count(BOM), 1)
            self.assertIn(old_row.encode("utf-8"), raw)
            backups = [n for n in os.listdir(csv_dir) if n.startswith("lich_su_gui_xe.csv.bak_")]
            self.assertEqual(len(backups), 1)
            self.assertEqual(Path(csv_dir, backups[0]).read_bytes(), original)

            # Goi lai voi header da hopp le -> khong sua file, khong tao backup moi
            self.assertEqual(appmod.ensure_csv_file(path), "ok")
            self.assertEqual(Path(path).read_bytes(), raw)
            self.assertEqual(len([n for n in os.listdir(csv_dir) if ".bak_" in n]), 1)

    def test_csv_valid_header_is_not_modified(self):
        appmod.ensure_storage()
        with open(appmod.HISTORY_CSV, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(["ENTRY", "UID1", "CHUA GAN", "01/01/2026 00:00:00", "x.jpg"])
        before = Path(appmod.HISTORY_CSV).read_bytes()
        self.assertEqual(appmod.ensure_csv_file(), "ok")
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), before)
        self.assertEqual(
            [n for n in os.listdir(self.tmp.name) if ".bak_" in n], []
        )

    def test_csv_legacy_inner_bom_is_repaired_and_backed_up(self):
        header = ",".join(appmod.CSV_HEADER).encode("utf-8")
        row1 = b"ENTRY,UID1,CHUA GAN,01/01/2026 00:00:00,C:\\old\\a.jpg\r\n"
        row2 = b"EXIT,UID1,CHUA GAN,01/01/2026 01:00:00,C:\\old\\b.jpg\r\n"
        original = BOM + header + b"\r\n" + row1 + BOM + row2
        Path(appmod.HISTORY_CSV).write_bytes(original)

        self.assertEqual(appmod.ensure_csv_file(), "repaired")
        raw = Path(appmod.HISTORY_CSV).read_bytes()
        self.assertTrue(raw.startswith(BOM))
        self.assertEqual(raw.count(BOM), 1)
        self.assertEqual(raw.replace(BOM, b""), original.replace(BOM, b""))
        backups = [n for n in os.listdir(self.tmp.name) if ".bak_" in n]
        self.assertEqual(len(backups), 1)
        self.assertEqual(Path(self.tmp.name, backups[0]).read_bytes(), original)

        self.assertEqual(appmod.ensure_csv_file(), "ok")
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), raw)

    # ---------- Luu anh that bai ----------
    def test_imwrite_false_does_not_append_or_update(self):
        appmod.ensure_storage()
        before = Path(appmod.HISTORY_CSV).read_bytes()
        app = self.make_app()

        def partial_imwrite(path, frame):
            Path(path).write_bytes(b"partial")
            return False

        with mock.patch.object(appmod.cv2, "imwrite", side_effect=partial_imwrite):
            result = app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05")

        self.assertFalse(result)
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), before)
        self.assertEqual(app.entry_records, [])
        self.assertEqual(app.exit_records, [])
        self.assertEqual(app.parked_uids, set())
        self.assertEqual(os.listdir(appmod.DIR_ENTRY), [])
        self.assertIn("Khong luu duoc anh", app.status_var.get())

    def test_imwrite_exception_does_not_append_or_update(self):
        appmod.ensure_storage()
        before = Path(appmod.HISTORY_CSV).read_bytes()
        app = self.make_app()
        with mock.patch.object(appmod.cv2, "imwrite", side_effect=OSError("disk full")):
            result = app._capture_and_save(False, "F73F0012", "02/01/2026 03:04:05")
        self.assertFalse(result)
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), before)
        self.assertEqual(app.exit_records, [])
        self.assertEqual(app.parked_uids, set())
        self.assertEqual(os.listdir(appmod.DIR_EXIT), [])
        self.assertIn("Khong luu duoc anh", app.status_var.get())

    def test_no_frame_returns_false_and_leaves_csv(self):
        appmod.ensure_storage()
        before = Path(appmod.HISTORY_CSV).read_bytes()
        app = self.make_app()
        app.current_frame = None
        self.assertFalse(app._capture_and_save(True, "A7FF5277", "x"))
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), before)
        self.assertEqual(app.entry_records, [])

    # ---------- Serial reader / dong app ----------
    def test_serial_reader_parses_event(self):
        app = self.make_app()
        app.serial_running = True
        lines = [b"CAM,EXIT,F73F0012,1700000000\r\n"]

        def on_read():
            if lines:
                return lines.pop(0)
            app.serial_running = False
            raise OSError("closed")

        conn = FakeConnection(on_read=on_read)
        app.serial_conn = conn
        app._serial_reader_loop()
        events = []
        while not app.event_queue.empty():
            events.append(app.event_queue.get_nowait())
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][:2], ("EXIT", "F73F0012"))

    def test_serial_reader_real_error_emits_disconnect(self):
        app = self.make_app()
        app.serial_running = True
        app.serial_conn = FakeConnection()  # readline -> OSError
        app._serial_reader_loop()
        self.assertEqual(app.event_queue.get_nowait(), ("DISCONNECT", "", ""))
        self.assertTrue(app.event_queue.empty())

    def test_serial_reader_intentional_close_no_disconnect_event(self):
        app = self.make_app()
        app.serial_running = True

        def on_read():
            app.serial_running = False  # mo phong _disconnect_serial dat co truoc khi close
            raise OSError("closed")

        app.serial_conn = FakeConnection(on_read=on_read)
        app._serial_reader_loop()
        self.assertTrue(app.event_queue.empty())

    def test_callbacks_stop_when_closing(self):
        app = self.make_app()
        app.closing = True
        root = mock.Mock()
        app.root = root
        app.cam_running = True
        app.cap = mock.Mock()
        app._update_live_frame()
        app._process_event_queue()
        root.after.assert_not_called()
        app.cap.read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
