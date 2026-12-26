"""Kiem thu app webcam Nhom 6 - mock thiet bi, khong can webcam/Arduino that."""

import ast
import codecs
import csv
import os
import queue
import re
import struct
import sys
import tempfile
import threading
import time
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
fake_cv2.rectangle = lambda *args, **kwargs: None
fake_cv2.resize = lambda frame, size, **kwargs: frame
fake_cv2.INTER_LINEAR = 1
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
        app.detection_service = None
        app.detect_summary_var = FakeStatusVar()
        app.detection_enabled_var = types.SimpleNamespace(get=lambda: True)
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

    # ---------- Nhan dien phuong tien (YOLOX-s COCO) ----------
    def test_coco_vehicle_mapping_and_threshold_clamp(self):
        self.assertEqual(
            appmod.COCO_VEHICLE_CLASSES,
            {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"},
        )
        for class_id in (0, 1, 4, 6, 8, 80):
            self.assertNotIn(class_id, appmod.COCO_VEHICLE_CLASSES)
        self.assertEqual(appmod.DETECTION_CONF_DEFAULT, 0.20)
        self.assertEqual(appmod.DETECTION_CONF_MIN, 0.10)
        self.assertEqual(appmod.DETECTION_CONF_MAX, 0.70)
        self.assertEqual(appmod.clamp_detection_threshold(0.01), 0.10)
        self.assertEqual(appmod.clamp_detection_threshold(0.99), 0.70)
        self.assertEqual(appmod.clamp_detection_threshold(0.35), 0.35)
        self.assertEqual(appmod.clamp_detection_threshold("bad"), 0.20)
        service = appmod.DetectionService(model_path="unused", threshold=5)
        self.assertEqual(service.threshold, 0.70)
        service.set_threshold(0.01)
        self.assertEqual(service.threshold, 0.10)
        service.set_enabled(False)
        self.assertFalse(service.enabled)

    def test_resolve_model_path_source_and_frozen(self):
        expected = os.path.join(
            str(APP_PATH.parent), "models", "object_detection_yolox_2022nov.onnx"
        )
        self.assertEqual(appmod.resolve_model_path(), expected)
        meipass = os.path.join(self.tmp.name, "_MEI123")
        with mock.patch.object(appmod.sys, "frozen", True, create=True), \
                mock.patch.object(appmod.sys, "_MEIPASS", meipass, create=True):
            self.assertEqual(
                appmod.resolve_model_path(),
                os.path.join(meipass, "models", "object_detection_yolox_2022nov.onnx"),
            )

    @unittest.skipUnless(appmod.np is not None, "can numpy de kiem tra giai ma output")
    def test_decode_yolox_output_filters_vehicle_classes_and_nms(self):
        np = appmod.np
        raw = np.zeros((1, 8400, 85), dtype=np.float32)

        # Anchor (grid x=40, y=40, stride 8) -> tam (320, 320), box 100x80, car 0.9*0.9
        idx_car = 40 * 80 + 40
        raw[0, idx_car, 0:2] = 320.0 / 8 - 40
        raw[0, idx_car, 2] = np.log(100.0 / 8)
        raw[0, idx_car, 3] = np.log(80.0 / 8)
        raw[0, idx_car, 4] = 0.9
        raw[0, idx_car, 5 + 2] = 0.9

        # Anchor ke ben lech 8px, cung lop car -> bi NMS loai
        idx_dup = 40 * 80 + 41
        raw[0, idx_dup, 0] = 320.0 / 8 - 41
        raw[0, idx_dup, 1] = 320.0 / 8 - 40
        raw[0, idx_dup, 2] = np.log(100.0 / 8)
        raw[0, idx_dup, 3] = np.log(80.0 / 8)
        raw[0, idx_dup, 4] = 0.8
        raw[0, idx_dup, 5 + 2] = 0.8

        # Vat the la nguoi (class 0) diem cao -> khong phai phuong tien, bi bo
        idx_person = 100
        raw[0, idx_person, 0:2] = 0.0
        raw[0, idx_person, 2] = np.log(50.0 / 8)
        raw[0, idx_person, 3] = np.log(50.0 / 8)
        raw[0, idx_person, 4] = 0.99
        raw[0, idx_person, 5 + 0] = 0.99

        # Truck diem thap (0.6*0.5=0.30)
        idx_truck = 500
        raw[0, idx_truck, 0:2] = [500.0 / 8 - 20, 400.0 / 8 - 6]
        raw[0, idx_truck, 2:4] = np.log(64.0 / 8)
        raw[0, idx_truck, 4] = 0.6
        raw[0, idx_truck, 5 + 7] = 0.5

        dets = appmod.decode_yolox_output(raw, 0.20, 0.45, 640, (1280, 960), ratio=0.5)
        self.assertEqual([d["label"] for d in dets], ["car", "truck"])
        car, truck = dets
        self.assertEqual(car["class_id"], 2)
        self.assertAlmostEqual(car["score"], 0.81, places=2)
        self.assertEqual(car["box"], (540, 560, 200, 160))
        self.assertEqual(truck["class_id"], 7)
        self.assertAlmostEqual(truck["score"], 0.30, places=2)
        self.assertEqual(truck["box"], (936, 736, 128, 128))

        # Nguong cao hon -> loai truck (0.30)
        only_car = appmod.decode_yolox_output(raw, 0.50, 0.45, 640, (1280, 960), ratio=0.5)
        self.assertEqual([d["label"] for d in only_car], ["car"])

        # Frame trong / output loi -> list rong, khong exception
        self.assertEqual(
            appmod.decode_yolox_output(np.zeros((1, 8400, 85), dtype=np.float32), 0.20), []
        )
        self.assertEqual(appmod.decode_yolox_output([1, 2, 3], 0.20), [])
        self.assertEqual(appmod.decode_yolox_output(None, 0.20), [])

    def test_capture_with_detection_writes_vehicle_columns(self):
        appmod.ensure_storage()
        app = self.make_app()
        detections = [
            {"class_id": 2, "label": "car", "score": 0.873, "box": (10, 20, 100, 80)},
            {"class_id": 3, "label": "motorcycle", "score": 0.41, "box": (200, 100, 60, 50)},
        ]

        class FakeService:
            enabled = True

            def detect_now(self, frame, threshold=None):
                return detections

        app.detection_service = FakeService()
        appmod.cv2.imwrite = write_fake_image
        with mock.patch.object(appmod, "draw_detections", wraps=appmod.draw_detections) as draw_mock, \
                mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05"))
        draw_mock.assert_called_once()
        rec = app.entry_records[0]
        self.assertEqual(rec["vehicle_type"], "car")
        self.assertEqual(rec["vehicle_confidence"], "0.87")
        self.assertEqual(appmod.format_vehicle_info(rec), "car (0.87)")
        self.assertIn("car (0.87)", app.status_var.get())

        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], appmod.CSV_HEADER)
        self.assertEqual(len(rows[0]), 7)
        self.assertEqual(rows[1][5:], ["car", "0.87"])

        # Tat nhan dien -> khong chay detect, cot phuong tien de trong
        app2 = self.make_app()
        fake_off = FakeService()
        fake_off.enabled = False
        app2.detection_service = fake_off
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app2._capture_and_save(False, "6982010E", "02/01/2026 03:04:06"))
        self.assertEqual(app2.exit_records[0]["vehicle_type"], "")
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[2][5:], ["", ""])
        raw = Path(appmod.HISTORY_CSV).read_bytes()
        self.assertEqual(raw.count(BOM), 1)

    def test_capture_survives_detection_failure(self):
        appmod.ensure_storage()
        app = self.make_app()

        class BoomService:
            enabled = True

            def detect_now(self, frame, threshold=None):
                raise RuntimeError("dnn failed")

        app.detection_service = BoomService()
        appmod.cv2.imwrite = write_fake_image
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05"))
        self.assertEqual(app.entry_records[0]["vehicle_type"], "")
        self.assertTrue(os.path.exists(app.entry_records[0]["path"]))
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[1][5:], ["", ""])

    def test_legacy_csv_migrates_header_and_loads_old_rows(self):
        csv_dir = os.path.join(self.tmp.name, "legacy")
        os.makedirs(csv_dir)
        path = os.path.join(csv_dir, "lich_su_gui_xe.csv")
        img = os.path.join(csv_dir, "old.jpg")
        Path(img).write_bytes(b"fake-jpeg")
        legacy = (
            BOM
            + b"event,uid,card_type,timestamp_str,image_path\r\n"
            + f"ENTRY,A7FF5277,LUOT,01/01/2026 00:00:00,{img}\r\n".encode("utf-8")
            + f"EXIT,A7FF5277,LUOT,01/01/2026 01:00:00,{img}\r\n".encode("utf-8")
        )
        Path(path).write_bytes(legacy)

        self.assertEqual(appmod.ensure_csv_file(path), "repaired")
        backups = [n for n in os.listdir(csv_dir) if n.startswith("lich_su_gui_xe.csv.bak_")]
        self.assertEqual(len(backups), 1)
        self.assertEqual(Path(csv_dir, backups[0]).read_bytes(), legacy)
        raw = Path(path).read_bytes()
        self.assertTrue(raw.startswith(BOM))
        self.assertEqual(raw.count(BOM), 1)
        with open(path, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], appmod.CSV_HEADER)
        self.assertEqual(rows[1][:5], ["ENTRY", "A7FF5277", "LUOT", "01/01/2026 00:00:00", img])
        self.assertEqual(len(rows), 3)

        appmod.HISTORY_CSV = path
        app = self.make_app()
        app.root = mock.Mock()
        app._load_history()
        self.assertEqual(len(app.entry_records), 1)
        self.assertEqual(len(app.exit_records), 1)
        self.assertEqual(app.entry_records[0]["vehicle_type"], "")
        self.assertEqual(app.entry_records[0]["vehicle_confidence"], "")
        self.assertEqual(appmod.format_vehicle_info(app.entry_records[0]), "-")

        # Ghi them sau khi migrate: 7 cot, khong chen BOM, du lieu cu con nguyen
        appmod.cv2.imwrite = write_fake_image
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app._capture_and_save(True, "6982010E", "02/01/2026 03:04:05"))
        raw2 = Path(path).read_bytes()
        self.assertTrue(raw2.startswith(BOM))
        self.assertEqual(raw2.count(BOM), 1)
        with open(path, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[1][:5], ["ENTRY", "A7FF5277", "LUOT", "01/01/2026 00:00:00", img])
        self.assertEqual(rows[3][5:], ["", ""])

    def test_detection_service_model_load_failure_is_graceful(self):
        service = appmod.DetectionService(model_path=os.path.join(self.tmp.name, "missing.onnx"))
        service.start()
        self.addCleanup(service.stop)
        deadline = time.time() + 5
        while time.time() < deadline and service.snapshot()["load_error"] is None:
            time.sleep(0.02)
        snap = service.snapshot()
        self.assertIsNotNone(snap["load_error"])
        self.assertFalse(snap["loaded"])
        self.assertEqual(service.detect_now(FakeFrame()), [])
        status = appmod.summarize_detection_status(snap)
        self.assertIn("khong tai duoc mo hinh", status)
        app = self.make_app()
        app._update_detection_ui(snap)
        self.assertEqual(app.detect_summary_var.get(), status)

    def test_detection_service_inference_failure_is_graceful(self):
        class BoomDetector:
            def detect(self, frame, conf_threshold=0.2):
                raise RuntimeError("inference boom")

        class FakeShapeFrame:
            shape = (480, 640, 3)

            def copy(self):
                return self

        service = appmod.DetectionService(model_path="unused")
        service._load_detector = lambda: BoomDetector()
        service.start()
        self.addCleanup(service.stop)
        deadline = time.time() + 5
        while time.time() < deadline and not service.snapshot()["loaded"]:
            time.sleep(0.02)
        self.assertTrue(service.snapshot()["loaded"])
        service.submit_frame(FakeShapeFrame())
        deadline = time.time() + 5
        while time.time() < deadline and service.snapshot()["infer_error"] is None:
            time.sleep(0.02)
        snap = service.snapshot()
        self.assertIn("inference boom", snap["infer_error"] or "")
        self.assertEqual(snap["detections"], [])
        self.assertEqual(appmod.summarize_detection_status(snap), "Nhan dien: khong thay xe")

        # detect_now cung khong nem exception
        bad = appmod.DetectionService(model_path="unused")
        bad.detector = BoomDetector()
        self.assertEqual(bad.detect_now(FakeFrame()), [])
        self.assertIn("inference boom", bad.infer_error)

    def test_summarize_draw_and_format_detections(self):
        dets = [
            {"class_id": 2, "label": "car", "score": 0.8, "box": (10, 10, 50, 40)},
            {"class_id": 2, "label": "car", "score": 0.6, "box": (100, 10, 50, 40)},
            {"class_id": 3, "label": "motorcycle", "score": 0.5, "box": (200, 10, 30, 30)},
        ]
        self.assertEqual(appmod.summarize_detections(dets), "car x2, motorcycle x1")
        self.assertEqual(appmod.summarize_detections([]), "khong thay xe")
        self.assertIn("car x1", appmod.summarize_detection_status(
            {"loaded": True, "enabled": True, "detections": dets[:1]}
        ))
        self.assertEqual(appmod.summarize_detection_status({"loaded": True, "enabled": False}), "Nhan dien: tat")
        self.assertEqual(appmod.summarize_detection_status({"loaded": False}), "Nhan dien: dang tai mo hinh...")
        self.assertEqual(appmod.summarize_detection_status(None), "Nhan dien: khong kha dung")
        self.assertEqual(
            appmod.format_vehicle_info({"vehicle_type": "bus", "vehicle_confidence": "0.9"}),
            "bus (0.90)",
        )
        self.assertEqual(appmod.format_vehicle_info({}), "-")
        frame = FakeFrame()
        self.assertIs(appmod.draw_detections(frame, []), frame)
        self.assertIs(appmod.draw_detections(frame, dets), frame)
        self.assertIs(appmod.draw_detections(frame, [{"label": "car", "score": "bad", "box": "x"}]), frame)

    # ---------- Lam moi / xem lai lich su anh trong app ----------
    def _write_history_csv(self, rows):
        appmod.ensure_storage()
        with open(appmod.HISTORY_CSV, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(appmod.CSV_HEADER)
            writer.writerows(rows)

    def _prepare_history_app(self, rows):
        """Tao app day du widget gia lap, nap lich su tu CSV (dung ham that)."""
        self._write_history_csv(rows)
        app = self.make_app()
        app.root = mock.Mock()
        app.entry_counter_var = FakeStatusVar()
        app.entry_info_var = FakeStatusVar()
        app.entry_img_label = mock.Mock()
        app.exit_counter_var = FakeStatusVar()
        app.exit_info_var = FakeStatusVar()
        app.exit_img_label = mock.Mock()
        app.tk_entry_img = None
        app.tk_exit_img = None
        del app._show_entry_record
        del app._show_exit_record
        app._load_history()
        return app

    def test_refresh_all_twice_does_not_duplicate_and_rebuilds_state(self):
        img_dir = os.path.join(self.tmp.name, "imgs")
        os.makedirs(img_dir)
        events = [
            ("ENTRY", "U1"), ("ENTRY", "U2"), ("EXIT", "U1"),
            ("ENTRY", "U1"), ("EXIT", "U2"), ("ENTRY", "U3"),
        ]
        rows = []
        for i, (ev, uid) in enumerate(events):
            path = os.path.join(img_dir, f"{i}.jpg")
            Path(path).write_bytes(b"fake-jpeg")
            rows.append([
                ev, uid, "CHUA GAN", f"02/01/2026 03:04:{i:02d}", path,
                "car" if ev == "ENTRY" else "", "0.80" if ev == "ENTRY" else "",
            ])
        self._write_history_csv(rows)

        app = self.make_app()
        app.root = mock.Mock()
        app.com_combo = mock.MagicMock()
        app.com_var = types.SimpleNamespace(get=lambda: "COM3", set=lambda v: None)
        app.cam_mode_var = types.SimpleNamespace(get=lambda: "Cam 0 (Laptop)")
        app.detection_service = types.SimpleNamespace(snapshot=lambda: {
            "loaded": True, "enabled": True, "load_error": None,
            "detections": [{"class_id": 2, "label": "car", "score": 0.8, "box": (1, 2, 3, 4)}],
            "shape": None,
        })
        app.serial_running = False
        app.start_camera = mock.Mock()
        app.stop_camera = mock.Mock()
        app._connect_serial = mock.Mock()
        app._disconnect_serial = mock.Mock()

        app.refresh_all()
        self.assertEqual((len(app.entry_records), len(app.exit_records)), (4, 2))
        self.assertEqual([r["uid"] for r in app.entry_records], ["U1", "U2", "U1", "U3"])
        self.assertEqual([r["uid"] for r in app.exit_records], ["U1", "U2"])
        self.assertEqual(app.entry_idx, 3)
        self.assertEqual(app.exit_idx, 1)
        self.assertEqual(app.parked_uids, {"U1", "U3"})
        self.assertEqual(app.detect_summary_var.get(), "Nhan dien: car x1 (tong 1)")
        status = app.status_var.get()
        self.assertTrue(status.startswith("Da lam moi"))
        self.assertIn("4 anh vao, 2 anh ra", status)
        self.assertIn("Camera: chua bat", status)
        self.assertIn("Arduino: chua ket noi", status)
        self.assertIn("Nhan dien: car x1", status)
        app.com_combo.__setitem__.assert_called()

        # Goi lan 2 (camera + serial dang hoat dong) -> khong nhan doi, khong ngat/mo lai
        app.serial_running = True
        app.cam_running = True
        app.cap = mock.Mock()
        app.refresh_all()
        self.assertEqual((len(app.entry_records), len(app.exit_records)), (4, 2))
        self.assertEqual(app.entry_idx, 3)
        self.assertEqual(app.exit_idx, 1)
        self.assertEqual(app.parked_uids, {"U1", "U3"})
        status = app.status_var.get()
        self.assertIn("Camera: dang bat", status)
        self.assertIn("Arduino: da ket noi (COM3)", status)
        for called in (app.start_camera, app.stop_camera, app._connect_serial, app._disconnect_serial):
            called.assert_not_called()

        # Xem lai anh trong panel bang < > (khong can mo thu muc)
        app.entry_counter_var = FakeStatusVar()
        app.entry_info_var = FakeStatusVar()
        app.entry_img_label = mock.Mock()
        app.entry_idx = 1
        del app._show_entry_record  # dung ham that thay vi lambda trong make_app
        app._show_entry_record()
        self.assertEqual(app.entry_counter_var.get(), "2 / 4")
        self.assertIn("U2", app.entry_info_var.get())
        self.assertIn("car (0.80)", app.entry_info_var.get())
        app._step_entry(1)
        self.assertEqual(app.entry_idx, 2)
        app.entry_counter_var = FakeStatusVar()
        app._show_entry_record()
        self.assertEqual(app.entry_counter_var.get(), "3 / 4")

    def test_refresh_all_handles_unreadable_history_csv(self):
        app = self.make_app()
        app.root = mock.Mock()
        app.com_combo = mock.MagicMock()
        app.com_var = types.SimpleNamespace(get=lambda: "", set=lambda v: None)
        app.detection_service = None
        app.serial_running = False
        app.entry_records = [{"uid": "OLD"}]
        app.exit_records = [{"uid": "OLD"}]
        app.parked_uids = {"OLD"}
        app.entry_idx = 0
        app.exit_idx = 0
        appmod.HISTORY_CSV = self.tmp.name  # la thu muc -> khong the mo nhu file CSV
        app.refresh_all()
        self.assertEqual(app.entry_records, [])
        self.assertEqual(app.exit_records, [])
        self.assertEqual(app.entry_idx, -1)
        self.assertEqual(app.exit_idx, -1)
        self.assertEqual(app.parked_uids, set())
        status = app.status_var.get()
        self.assertTrue(status.startswith("Da lam moi"))
        self.assertIn("khong doc duoc CSV lich su", status)
        self.assertIn("Nhan dien: khong kha dung", status)

    def test_folder_buttons_restored_and_refresh_button_wired(self):
        source = APP_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source)
        buttons = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "Button":
                text = None
                cmd = None
                for kw in node.keywords:
                    if kw.arg == "text" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        text = kw.value.value.strip()
                    elif kw.arg == "command":
                        cmd = kw.value
                if text is not None:
                    buttons.append((text, cmd))
        texts = [text for text, _ in buttons]
        folder_targets = []
        refresh_wired = False
        nav_calls = set()
        for text, cmd in buttons:
            if text == "Mo thu muc":
                # command phai la lambda goi self._open_folder(DIR_ENTRY | DIR_EXIT)
                self.assertIsInstance(cmd, ast.Lambda)
                call = cmd.body
                self.assertIsInstance(call, ast.Call)
                self.assertIsInstance(call.func, ast.Attribute)
                self.assertEqual(call.func.attr, "_open_folder")
                self.assertEqual(len(call.args), 1)
                self.assertIsInstance(call.args[0], ast.Name)
                folder_targets.append(call.args[0].id)
            elif text == "Lam moi":
                if isinstance(cmd, ast.Attribute) and cmd.attr == "refresh_all":
                    refresh_wired = True
            elif text in ("<", ">"):
                self.assertIsInstance(cmd, ast.Lambda)
                call = cmd.body
                self.assertIsInstance(call, ast.Call)
                if isinstance(call.func, ast.Attribute):
                    nav_calls.add((text, call.func.attr))
        self.assertEqual(texts.count("Mo thu muc"), 2)
        self.assertEqual(sorted(folder_targets), ["DIR_ENTRY", "DIR_EXIT"])
        self.assertIn("Lam moi", texts)
        self.assertTrue(refresh_wired)
        self.assertEqual(texts.count("<"), 2)
        self.assertEqual(texts.count(">"), 2)
        self.assertIn(("<", "_step_entry"), nav_calls)
        self.assertIn((">", "_step_entry"), nav_calls)
        self.assertIn(("<", "_step_exit"), nav_calls)
        self.assertIn((">", "_step_exit"), nav_calls)
        func_names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
        self.assertIn("_open_folder", func_names)
        self.assertIn("refresh_all", func_names)
        self.assertIn("_step_entry", func_names)
        self.assertIn("_step_exit", func_names)

    def test_open_folder_creates_dir_and_uses_platform_opener(self):
        app = self.make_app()
        folder = os.path.join(self.tmp.name, "folder_smoke", "anh_vao")
        with mock.patch.object(appmod.os, "startfile", create=True) as startfile, \
                mock.patch.object(appmod.messagebox, "showinfo") as showinfo:
            app._open_folder(folder)
        self.assertTrue(os.path.isdir(folder))  # tao thu muc neu chua co
        startfile.assert_called_once_with(folder)  # Windows: os.startfile
        showinfo.assert_not_called()

        # Loi mo Explorer -> hop thoai than thien voi duong dan, khong nem exception
        folder2 = os.path.join(self.tmp.name, "folder_fail")
        with mock.patch.object(appmod.os, "startfile", side_effect=OSError("no shell"), create=True), \
                mock.patch.object(appmod.messagebox, "showinfo") as showinfo:
            app._open_folder(folder2)
        self.assertTrue(os.path.isdir(folder2))
        showinfo.assert_called_once()
        self.assertEqual(showinfo.call_args[0][0], "Thu muc anh")
        self.assertIn(folder2, showinfo.call_args[0][1])

        # Khong tao duoc thu muc -> bao loi, khong goi opener
        folder3 = os.path.join(self.tmp.name, "denied")
        with mock.patch.object(appmod.os, "makedirs", side_effect=OSError("denied")), \
                mock.patch.object(appmod.os, "startfile", create=True) as startfile, \
                mock.patch.object(appmod.messagebox, "showinfo") as showinfo:
            app._open_folder(folder3)
        startfile.assert_not_called()
        showinfo.assert_called_once()
        self.assertIn(folder3, showinfo.call_args[0][1])

        # Non-Windows -> xdg-open qua subprocess.Popen
        folder4 = os.path.join(self.tmp.name, "folder_posix")
        with mock.patch.object(appmod.os, "name", "posix"), \
                mock.patch("subprocess.Popen") as popen:
            app._open_folder(folder4)
        self.assertTrue(os.path.isdir(folder4))
        popen.assert_called_once_with(["xdg-open", folder4])

    # ---------- Xoa anh dang chon ----------
    def test_delete_entry_cancel_keeps_file_csv_and_state(self):
        img = os.path.join(self.tmp.name, "a.jpg")
        Path(img).write_bytes(b"img-a")
        rows = [["ENTRY", "U1", "LUOT", "02/01/2026 03:04:00", img, "car", "0.80"]]
        app = self._prepare_history_app(rows)
        app.entry_idx = 0
        before_csv = Path(appmod.HISTORY_CSV).read_bytes()
        with mock.patch.object(appmod.messagebox, "askyesno", return_value=False) as ask:
            self.assertFalse(app._delete_entry_image())
        ask.assert_called_once()
        title, msg = ask.call_args[0][0], ask.call_args[0][1]
        self.assertEqual(title, "Xoa anh")
        for part in ("ENTRY", "U1", "LUOT", "02/01/2026 03:04:00", "car (0.80)", "a.jpg"):
            self.assertIn(part, msg)
        self.assertTrue(os.path.exists(img))
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), before_csv)
        self.assertEqual(len(app.entry_records), 1)
        self.assertEqual(app.entry_idx, 0)
        self.assertEqual(app.parked_uids, {"U1"})
        self.assertEqual(app.status_var.get(), "Da huy xoa anh.")
        self.assertEqual([n for n in os.listdir(self.tmp.name) if ".bak_" in n or n.endswith(".tmp")], [])

    def test_delete_selected_entry_removes_only_that_image_and_csv_row(self):
        quoted_dir = os.path.join(self.tmp.name, "imgs, quoted")
        os.makedirs(quoted_dir)
        img_a = os.path.join(self.tmp.name, "a.jpg")
        img_b = os.path.join(quoted_dir, "b (quoted).jpg")  # duong dan co dau phay -> CSV phai quote
        img_c = os.path.join(self.tmp.name, "c.jpg")
        for p in (img_a, img_b, img_c):
            Path(p).write_bytes(b"fake-jpeg")
        rows = [
            ["ENTRY", "U1", "LUOT", "02/01/2026 03:04:00", img_a, "car", "0.80"],
            ["ENTRY", "U2", "NGAY", "02/01/2026 03:04:01", img_b, "truck", "0.70"],
            ["EXIT", "U1", "LUOT", "02/01/2026 03:05:00", img_c, "", ""],
        ]
        app = self._prepare_history_app(rows)
        self.assertEqual(app.parked_uids, {"U2"})
        app._update_slot_label = mock.Mock()
        orig_raw = Path(appmod.HISTORY_CSV).read_bytes()
        app.entry_idx = 1  # chon U2 (duong dan co dau phay -> nam trong field CSV duoc quote)
        with mock.patch.object(appmod.messagebox, "askyesno", return_value=True) as ask:
            self.assertTrue(app._delete_entry_image())
        self.assertEqual(ask.call_args[0][0], "Xoa anh")
        self.assertFalse(os.path.exists(img_b))
        self.assertTrue(os.path.exists(img_a))
        self.assertTrue(os.path.exists(img_c))

        raw = Path(appmod.HISTORY_CSV).read_bytes()
        self.assertTrue(raw.startswith(BOM))
        self.assertEqual(raw.count(BOM), 1)
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            out_rows = list(csv.reader(f))
        self.assertEqual(out_rows[0], appmod.CSV_HEADER)
        self.assertEqual(len(out_rows), 3)
        self.assertEqual(out_rows[1][:2], ["ENTRY", "U1"])
        self.assertEqual(out_rows[1][4], img_a)
        self.assertEqual(out_rows[2][:2], ["EXIT", "U1"])
        self.assertEqual(out_rows[2][4], img_c)

        backups = [n for n in os.listdir(self.tmp.name) if n.startswith("lich_su_gui_xe.csv.bak_")]
        self.assertEqual(len(backups), 1)
        self.assertEqual(Path(self.tmp.name, backups[0]).read_bytes(), orig_raw)

        self.assertEqual([r["uid"] for r in app.entry_records], ["U1"])
        self.assertEqual(app.entry_idx, 0)
        self.assertEqual(len(app.exit_records), 1)
        self.assertEqual(app.exit_idx, 0)
        self.assertEqual(app.parked_uids, set())  # U1 vao roi U1 ra -> khong con trong bai
        app._update_slot_label.assert_called_once()
        self.assertEqual(app.entry_counter_var.get(), "1 / 1")
        self.assertIn("U1", app.entry_info_var.get())
        self.assertIn("Da xoa anh VAO", app.status_var.get())
        self.assertIn("U2", app.status_var.get())
        self.assertEqual([n for n in os.listdir(self.tmp.name) if n.endswith(".tmp")], [])

    def test_delete_exit_does_not_affect_entry_image(self):
        img_e = os.path.join(self.tmp.name, "e.jpg")
        img_x = os.path.join(self.tmp.name, "x.jpg")
        Path(img_e).write_bytes(b"entry")
        Path(img_x).write_bytes(b"exit")
        rows = [
            ["ENTRY", "U1", "LUOT", "02/01/2026 03:04:00", img_e, "car", "0.80"],
            ["EXIT", "U1", "LUOT", "02/01/2026 03:05:00", img_x, "", ""],
        ]
        app = self._prepare_history_app(rows)
        self.assertEqual(app.parked_uids, set())
        app._update_slot_label = mock.Mock()
        app.exit_idx = 0
        with mock.patch.object(appmod.messagebox, "askyesno", return_value=True):
            self.assertTrue(app._delete_exit_image())
        self.assertFalse(os.path.exists(img_x))
        self.assertTrue(os.path.exists(img_e))
        self.assertEqual(len(app.entry_records), 1)
        self.assertEqual(app.entry_idx, 0)
        self.assertEqual(app.exit_records, [])
        self.assertEqual(app.exit_idx, -1)
        self.assertEqual(app.parked_uids, {"U1"})
        app._update_slot_label.assert_called_once()
        self.assertEqual(app.exit_counter_var.get(), "0 / 0")
        self.assertEqual(app.exit_info_var.get(), appmod.EXIT_INFO_DEFAULT)
        self.assertEqual(app.entry_counter_var.get(), "0 / 0")  # panel VAO khong bi dung toi
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            out_rows = list(csv.reader(f))
        self.assertEqual(len(out_rows), 2)
        self.assertEqual(out_rows[1][0], "ENTRY")
        self.assertEqual(out_rows[1][4], img_e)
        self.assertIn("Da xoa anh RA", app.status_var.get())

    def test_delete_csv_failure_preserves_image_and_ui(self):
        img = os.path.join(self.tmp.name, "only.jpg")
        Path(img).write_bytes(b"img")
        rows = [["ENTRY", "U1", "LUOT", "02/01/2026 03:04:00", img, "car", "0.80"]]
        app = self._prepare_history_app(rows)
        app.entry_idx = 0
        orig_raw = Path(appmod.HISTORY_CSV).read_bytes()

        # Loi tao backup CSV
        with mock.patch.object(appmod.messagebox, "askyesno", return_value=True), \
                mock.patch.object(appmod.shutil, "copy2", side_effect=PermissionError("denied")):
            self.assertFalse(app._delete_entry_image())
        self.assertTrue(os.path.exists(img))
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), orig_raw)
        self.assertEqual(len(app.entry_records), 1)
        self.assertEqual(app.entry_idx, 0)
        self.assertIn("Khong cap nhat duoc lich su CSV", app.status_var.get())

        # Loi ghi file tam / os.replace (dia day...)
        with mock.patch.object(appmod.messagebox, "askyesno", return_value=True), \
                mock.patch.object(appmod.os, "replace", side_effect=OSError("disk full")):
            self.assertFalse(app._delete_entry_image())
        self.assertTrue(os.path.exists(img))
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), orig_raw)
        self.assertEqual(len(app.entry_records), 1)
        self.assertEqual(app.entry_idx, 0)
        self.assertEqual(app.parked_uids, {"U1"})
        self.assertIn("Khong cap nhat duoc lich su CSV", app.status_var.get())
        self.assertEqual([n for n in os.listdir(self.tmp.name) if n.endswith(".tmp")], [])

    def test_delete_image_failure_rolls_back_csv_keeps_state(self):
        img = os.path.join(self.tmp.name, "locked.jpg")
        Path(img).write_bytes(b"locked-img")
        rows = [["ENTRY", "U1", "LUOT", "02/01/2026 03:04:00", img, "car", "0.80"]]
        app = self._prepare_history_app(rows)
        app.entry_idx = 0
        orig_raw = Path(appmod.HISTORY_CSV).read_bytes()
        real_remove = os.remove

        def fake_remove(path):
            if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(img)):
                raise PermissionError("file dang mo")
            return real_remove(path)

        with mock.patch.object(appmod.messagebox, "askyesno", return_value=True), \
                mock.patch.object(appmod.os, "remove", side_effect=fake_remove):
            self.assertFalse(app._delete_entry_image())
        self.assertTrue(os.path.exists(img))
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), orig_raw)  # CSV rollback nguyen ban
        self.assertEqual(len(app.entry_records), 1)
        self.assertEqual(app.entry_idx, 0)
        self.assertEqual(app.parked_uids, {"U1"})
        status = app.status_var.get()
        self.assertIn("Khong xoa duoc file anh", status)
        self.assertIn("khoi phuc lich su CSV", status)
        self.assertEqual([n for n in os.listdir(self.tmp.name) if n.endswith(".tmp")], [])
        backups = [n for n in os.listdir(self.tmp.name) if n.startswith("lich_su_gui_xe.csv.bak_")]
        self.assertEqual(len(backups), 1)

    def test_delete_missing_image_removes_csv_row_with_notice(self):
        img = os.path.join(self.tmp.name, "missing_later.jpg")
        Path(img).write_bytes(b"img")
        rows = [["EXIT", "U1", "LUOT", "02/01/2026 03:05:00", img, "", ""]]
        app = self._prepare_history_app(rows)
        self.assertEqual(len(app.exit_records), 1)
        app.exit_idx = 0
        os.remove(img)  # anh bi mat sau khi app da nap lich su
        orig_raw = Path(appmod.HISTORY_CSV).read_bytes()

        with mock.patch.object(appmod.messagebox, "askyesno", return_value=False) as ask:
            self.assertFalse(app._delete_exit_image())
        self.assertIn("khong con ton tai", ask.call_args[0][1])
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), orig_raw)
        self.assertEqual(len(app.exit_records), 1)

        with mock.patch.object(appmod.messagebox, "askyesno", return_value=True) as ask:
            self.assertTrue(app._delete_exit_image())
        self.assertIn("khong con ton tai", ask.call_args[0][1])
        self.assertEqual(app.exit_records, [])
        self.assertEqual(app.exit_idx, -1)
        self.assertEqual(app.exit_counter_var.get(), "0 / 0")
        self.assertEqual(app.parked_uids, set())
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            out_rows = list(csv.reader(f))
        self.assertEqual(len(out_rows), 1)  # chi con header
        self.assertIn("Da xoa anh RA", app.status_var.get())

    def test_delete_without_selection_is_noop(self):
        appmod.ensure_storage()
        app = self.make_app()
        with mock.patch.object(appmod.messagebox, "askyesno") as ask:
            self.assertFalse(app._delete_entry_image())
            self.assertFalse(app._delete_exit_image())
        ask.assert_not_called()
        self.assertIn("Khong co anh nao", app.status_var.get())

    def test_delete_buttons_wired_to_correct_handlers(self):
        source = APP_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source)
        delete_cmds = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "Button":
                text = None
                cmd = None
                for kw in node.keywords:
                    if kw.arg == "text" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        text = kw.value.value.strip()
                    elif kw.arg == "command":
                        cmd = kw.value
                if text == "Xoa anh":
                    delete_cmds.append(cmd.attr if isinstance(cmd, ast.Attribute) else None)
        self.assertEqual(sorted(delete_cmds), ["_delete_entry_image", "_delete_exit_image"])
        func_names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
        for name in ("_delete_entry_image", "_delete_exit_image", "_delete_selected_image",
                     "_restore_csv_bytes", "_recompute_parked_uids_from_csv"):
            self.assertIn(name, func_names)
        self.assertIn('APP_VERSION = "1.0.0"', source)

    # ---------- Icon / duong dan du lieu / installer ----------
    def test_data_dir_source_and_frozen_uses_localappdata(self):
        app_root = str(APP_PATH.parent)
        self.assertEqual(appmod.DATA_DIR, app_root)
        self.assertEqual(appmod._resolve_data_dir(), app_root)  # chay .py -> canh file nguon
        fake_local = os.path.join(self.tmp.name, "LocalAppData")
        with mock.patch.object(appmod.sys, "frozen", True, create=True), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": fake_local}):
            self.assertEqual(
                appmod._resolve_data_dir(),
                os.path.join(fake_local, "QuanLyGuiXeWebcam", "data"),
            )

    def test_resolve_icon_path_source_and_frozen(self):
        ico = appmod.resolve_icon_path(".ico")
        png = appmod.resolve_icon_path(".png")
        self.assertEqual(ico, os.path.join(str(APP_PATH.parent), "icon", "QuanLyGuiXeWebcam.ico"))
        self.assertEqual(png, os.path.join(str(APP_PATH.parent), "icon", "QuanLyGuiXeWebcam.png"))
        self.assertTrue(os.path.exists(ico))
        self.assertTrue(os.path.exists(png))
        meipass = os.path.join(self.tmp.name, "_MEI_icon")
        with mock.patch.object(appmod.sys, "frozen", True, create=True), \
                mock.patch.object(appmod.sys, "_MEIPASS", meipass, create=True):
            self.assertEqual(
                appmod.resolve_icon_path(".ico"),
                os.path.join(meipass, "icon", "QuanLyGuiXeWebcam.ico"),
            )

    def test_app_icon_ico_has_all_required_sizes(self):
        raw = Path(APP_PATH.parent, "icon", "QuanLyGuiXeWebcam.ico").read_bytes()
        reserved, img_type, count = struct.unpack_from("<HHH", raw, 0)
        self.assertEqual((reserved, img_type), (0, 1))
        self.assertEqual(count, 7)
        sizes = set()
        for i in range(count):
            w, h, _colors, _res, _planes, bpp, size, offset = struct.unpack_from("<BBBBHHII", raw, 6 + 16 * i)
            sizes.add((w or 256, h or 256))
            self.assertEqual(bpp, 32)
            self.assertGreater(size, 0)
            self.assertGreaterEqual(offset, 6 + 16 * count)
            self.assertLessEqual(offset + size, len(raw))
        self.assertEqual(
            sizes,
            {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)},
        )

    def test_window_icon_applies_ico_and_falls_back_gracefully(self):
        app = self.make_app()
        app.root = mock.Mock()
        app._apply_window_icon()
        ico = appmod.resolve_icon_path(".ico")
        app.root.iconbitmap.assert_called_once_with(default=ico)

        app2 = self.make_app()
        app2.root = mock.Mock()
        with mock.patch.object(appmod, "resolve_icon_path", side_effect=lambda ext: os.path.join(self.tmp.name, "missing" + ext)):
            app2._apply_window_icon()  # khong co file icon -> khong exception, khong chan app
        app2.root.iconbitmap.assert_not_called()
        app2.root.iconphoto.assert_not_called()

    def test_installer_and_build_script_config(self):
        iss_path = APP_PATH.parent / "installer" / "QuanLyGuiXeWebcam.iss"
        self.assertTrue(iss_path.exists())
        text = iss_path.read_text(encoding="utf-8-sig")
        self.assertIn("PrivilegesRequired=lowest", text)
        self.assertIn(r"DefaultDirName={localappdata}\Programs\{#MyAppDirName}", text)
        self.assertNotIn("{pf}", text)
        self.assertNotIn("{commonpf}", text)
        self.assertIn('#define MyAppVersion "1.0.0"', text)
        self.assertIn("VersionInfoVersion=1.0.0.0", text)
        self.assertIn('SetupIconFile=..\\icon\\QuanLyGuiXeWebcam.ico', text)
        self.assertIn('Name: "desktopicon"', text)
        self.assertIn("Tasks: desktopicon", text)
        self.assertIn('[Run]', text)
        self.assertIn("postinstall skipifsilent", text)
        self.assertIn('Source: "..\\QuanLyGuiXe_Webcam.exe"', text)
        self.assertNotRegex(text, r"(?m)^\s*\[UninstallDelete\]")  # khong xoa du lieu nguoi dung khi go cai dat

        bat = (APP_PATH.parent / "build_windows.bat").read_text(encoding="utf-8")
        self.assertIn("--icon \"%~dp0icon\\QuanLyGuiXeWebcam.ico\"", bat)
        self.assertIn("--version-file \"%~dp0installer\\version_info.txt\"", bat)
        self.assertIn("--add-data \"%~dp0icon;icon\"", bat)
        self.assertIn("--add-data \"%~dp0models;models\"", bat)
        self.assertIn("ISCC", bat)
        self.assertIn("installer\\QuanLyGuiXeWebcam.iss", bat)
        vinfo = (APP_PATH.parent / "installer" / "version_info.txt").read_text(encoding="utf-8")
        self.assertIn("filevers=(1, 0, 0, 0)", vinfo)
        self.assertIn("prodvers=(1, 0, 0, 0)", vinfo)
        self.assertIn("'FileVersion', '1.0.0.0'", vinfo)
        self.assertIn("'ProductVersion', '1.0.0'", vinfo)


if __name__ == "__main__":
    unittest.main()
