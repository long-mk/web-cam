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
fake_cv2.flip = lambda frame, code: frame[:, ::-1] if code == 1 else frame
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


class FakeCapture:
    """VideoCapture gia lap cho CameraCaptureService (khong can webcam)."""

    def __init__(self, frames=None, opened=True, read_fn=None):
        self.frames = list(frames or [])
        self.opened = opened
        self.read_fn = read_fn
        self.released = False
        self.release_thread = None
        self.isopened_threads = []
        self.read_threads = []
        self.read_calls = 0

    def isOpened(self):
        self.isopened_threads.append(threading.current_thread().ident)
        return self.opened

    def read(self):
        self.read_calls += 1
        self.read_threads.append(threading.current_thread().ident)
        if self.read_fn is not None:
            return self.read_fn(self)
        if self.frames:
            return self.frames.pop(0)
        return False, None

    def release(self):
        self.released = True
        self.release_thread = threading.current_thread().ident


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
        app.mirror_enabled_var = types.SimpleNamespace(get=lambda: False)
        app.camera_service = None
        app._cam_ui_state = None
        app._cam_ui_error = ""
        return app

    def _wait_until(self, predicate, timeout=3.0, interval=0.01):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(interval)
        return bool(predicate())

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
        self.assertEqual(appmod.MAX_PARKING_SLOTS, 5)
        self.assertEqual(appmod.get_card_type("a7ff5277"), "THANG")
        self.assertEqual(appmod.get_card_type("6982010E"), "NGAY")
        self.assertEqual(appmod.get_card_type("F73F0012"), "NGAY")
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
        self.assertIn("Không lưu được ảnh", app.status_var.get())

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
        self.assertIn("Không lưu được ảnh", app.status_var.get())

    def test_no_frame_still_records_event_and_counts(self):
        """C+E: camera tat van ghi CSV + dem, khong tao file anh."""
        appmod.ensure_storage()
        before = Path(appmod.HISTORY_CSV).read_bytes()
        app = self.make_app()
        app.current_frame = None
        # VAO khong anh -> True, dem tang, CSV them dong image_path rong
        self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05"))
        self.assertEqual(app.entry_records[0]["path"], "")
        self.assertEqual(app.entry_records[0]["zone_status"], "no_image")
        self.assertEqual(app.parked_uids, {"A7FF5277"})
        self.assertNotEqual(Path(appmod.HISTORY_CSV).read_bytes(), before)
        # RA cung UID -> het trong bai
        self.assertTrue(app._capture_and_save(False, "A7FF5277", "02/01/2026 03:04:06"))
        self.assertEqual(app.parked_uids, set())
        # Khong tao file anh o nao
        self.assertEqual(os.listdir(appmod.DIR_ENTRY), [])
        self.assertEqual(os.listdir(appmod.DIR_EXIT), [])
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[1][:2], ["ENTRY", "A7FF5277"])
        self.assertEqual(rows[1][4], "")   # image_path rong
        self.assertEqual(rows[1][7], "no_image")
        self.assertEqual(rows[2][7], "no_image")

    def test_load_history_counts_rows_even_if_image_missing(self):
        """E: dong ENTRY/EXIT van duoc dem khi file anh khong con ton tai."""
        img = os.path.join(self.tmp.name, "gone.jpg")
        Path(img).write_bytes(b"img")
        rows = [
            ["ENTRY", "U1", "LUOT", "02/01/2026 03:04:00", img, "", ""],
            ["ENTRY", "U2", "NGAY", "02/01/2026 03:04:01", "", "", ""],  # su kien khong anh
        ]
        self._write_history_csv(rows)
        os.remove(img)  # anh U1 bi xoa ngoai app
        app = self.make_app()
        app.root = mock.Mock()
        app.entry_counter_var = FakeStatusVar()
        app.entry_info_var = FakeStatusVar()
        app.entry_img_label = mock.Mock()
        app.exit_counter_var = FakeStatusVar()
        app.exit_info_var = FakeStatusVar()
        app.exit_img_label = mock.Mock()
        del app._show_entry_record
        del app._show_exit_record
        app._load_history()
        self.assertEqual([r["uid"] for r in app.entry_records], ["U1", "U2"])
        self.assertEqual(app.parked_uids, {"U1", "U2"})  # dem du thieu anh

    def test_delete_no_image_event_removes_correct_row(self):
        """Xoa su kien khong anh khop dung dong theo uid + thoi gian (khong phai dong dau)."""
        rows = [
            ["ENTRY", "U1", "LUOT", "02/01/2026 03:04:00", "", "", ""],
            ["ENTRY", "U2", "NGAY", "02/01/2026 03:04:01", "", "", ""],
        ]
        app = self._prepare_history_app(rows)
        self.assertEqual(app.parked_uids, {"U1", "U2"})
        app._update_slot_label = mock.Mock()
        app.entry_idx = 1  # chon U2 (khong anh)
        with mock.patch.object(appmod.messagebox, "askyesno", return_value=True):
            self.assertTrue(app._delete_selected_image(True))
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            out_rows = list(csv.reader(f))
        self.assertEqual(len(out_rows), 2)  # header + con U1
        self.assertEqual(out_rows[1][1], "U1")
        self.assertEqual([r["uid"] for r in app.entry_records], ["U1"])
        self.assertEqual(app.parked_uids, {"U1"})


    def test_simulate_entry_then_exit_returns_slot_count_to_zero(self):
        appmod.ensure_storage()
        appmod.cv2.imwrite = write_fake_image
        app = self.make_app()
        app.test_counter = 1
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            app.simulate_event(True)
            self.assertEqual(len(app.parked_uids), 1)
            parked_uid = next(iter(app.parked_uids))
            app.simulate_event(False)
            self.assertEqual(len(app.parked_uids), 0)  # RA phai tru dung the VAO
            self.assertEqual(app.exit_records[0]["uid"], parked_uid)
            # 2 vao -> 2 trong bai, 2 ra -> het
            app.simulate_event(True)
            app.simulate_event(True)
            self.assertEqual(len(app.parked_uids), 2)
            app.simulate_event(False)
            app.simulate_event(False)
            self.assertEqual(len(app.parked_uids), 0)
            # VAO khong dung nap the da trong bai (dem tang deu dan)
            seen = set()
            for _ in range(3):
                app.simulate_event(True)
                seen.add(app.entry_records[-1]["uid"])
            self.assertEqual(len(seen), 3)
            self.assertEqual(len(app.parked_uids), 3)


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
        app.camera_service = mock.Mock()
        app._update_live_frame()
        app._process_event_queue()
        root.after.assert_not_called()
        app.camera_service.snapshot.assert_not_called()

    # ---------- Nhan dien phuong tien (YOLOX-s COCO) ----------
    def test_coco_vehicle_mapping_and_threshold_clamp(self):
        self.assertEqual(
            appmod.COCO_VEHICLE_CLASSES,
            {1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"},
        )
        self.assertEqual(appmod.COCO_VEHICLE_CLASSES[1], "bicycle")
        for class_id in (0, 4, 6, 8, 15, 80):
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

        # Xe dap (class 1) diem 0.7*0.8=0.56 -> duoc giu
        idx_bicycle = 60 * 80 + 60
        raw[0, idx_bicycle, 0:2] = [100.0 / 8 - 60, 80.0 / 8 - 60]
        raw[0, idx_bicycle, 2] = np.log(60.0 / 8)
        raw[0, idx_bicycle, 3] = np.log(50.0 / 8)
        raw[0, idx_bicycle, 4] = 0.7
        raw[0, idx_bicycle, 5 + 1] = 0.8

        dets = appmod.decode_yolox_output(raw, 0.20, 0.45, 640, (1280, 960), ratio=0.5)
        self.assertEqual([d["label"] for d in dets], ["car", "bicycle", "truck"])
        car, bicycle, truck = dets
        self.assertEqual(car["class_id"], 2)
        self.assertAlmostEqual(car["score"], 0.81, places=2)
        self.assertEqual(car["box"], (540, 560, 200, 160))
        self.assertEqual(bicycle["class_id"], 1)
        self.assertEqual(bicycle["label"], "bicycle")
        self.assertAlmostEqual(bicycle["score"], 0.56, places=2)
        self.assertEqual(bicycle["box"], (140, 110, 120, 100))
        self.assertEqual(truck["class_id"], 7)
        self.assertAlmostEqual(truck["score"], 0.30, places=2)
        self.assertEqual(truck["box"], (936, 736, 128, 128))

        # Nguong cao hon -> loai truck (0.30)
        only_car = appmod.decode_yolox_output(raw, 0.50, 0.45, 640, (1280, 960), ratio=0.5)
        self.assertEqual([d["label"] for d in only_car], ["car", "bicycle"])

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
        self.assertEqual(appmod.format_vehicle_info(rec), "Ô tô (0.87)")
        self.assertIn("Ô tô (0.87)", app.status_var.get())

        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], appmod.CSV_HEADER)
        self.assertEqual(len(rows[0]), 8)
        self.assertEqual(rows[1][5:], ["car", "0.87", "no_zone"])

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
        self.assertEqual(rows[2][5:], ["", "", "no_zone"])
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
        self.assertEqual(rows[1][5:], ["", "", "no_zone"])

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

        # Ghi them sau khi migrate: 8 cot, khong chen BOM, du lieu cu con nguyen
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
        self.assertEqual(rows[3][5:], ["", "", "no_zone"])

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
        self.assertIn("không tải được mô hình", status)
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
        self.assertEqual(appmod.summarize_detection_status(snap), "Nhận diện: không thấy xe")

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
        self.assertEqual(appmod.summarize_detections(dets), "Ô tô ×2, Xe máy ×1")
        self.assertEqual(appmod.summarize_detections([]), "không thấy xe")
        self.assertIn("Ô tô ×1", appmod.summarize_detection_status(
            {"loaded": True, "enabled": True, "detections": dets[:1]}
        ))
        self.assertEqual(appmod.summarize_detection_status({"loaded": True, "enabled": False}), "Nhận diện: tắt")
        self.assertEqual(appmod.summarize_detection_status({"loaded": False}), "Nhận diện: đang tải mô hình...")
        self.assertEqual(appmod.summarize_detection_status(None), "Nhận diện: không khả dụng")
        self.assertEqual(
            appmod.format_vehicle_info({"vehicle_type": "bus", "vehicle_confidence": "0.9"}),
            "Xe buýt (0.90)",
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
        app.cam_mode_var = types.SimpleNamespace(get=lambda: "Camera 0 (tích hợp)")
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
        self.assertEqual(app.detect_summary_var.get(), "Nhận diện: Ô tô ×1 (tổng 1)")
        status = app.status_var.get()
        self.assertTrue(status.startswith("Đã làm mới"))
        self.assertIn("4 ảnh vào, 2 ảnh ra", status)
        self.assertIn("Camera: chưa bật", status)
        self.assertIn("Arduino: chưa kết nối", status)
        self.assertIn("Nhận diện: Ô tô ×1", status)
        app.com_combo.__setitem__.assert_called()

        # Goi lan 2 (camera + serial dang hoat dong) -> khong nhan doi, khong ngat/mo lai
        app.serial_running = True
        app.camera_service = types.SimpleNamespace(snapshot=lambda: {
            "state": "streaming", "mode": "Camera 0 (tích hợp)", "error": "", "frame": None,
        })
        app.refresh_all()
        self.assertEqual((len(app.entry_records), len(app.exit_records)), (4, 2))
        self.assertEqual(app.entry_idx, 3)
        self.assertEqual(app.exit_idx, 1)
        self.assertEqual(app.parked_uids, {"U1", "U3"})
        status = app.status_var.get()
        self.assertIn("Camera: đang hoạt động (Camera 0 (tích hợp))", status)
        self.assertIn("Arduino: đã kết nối (COM3)", status)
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
        self.assertIn("Ô tô (0.80)", app.entry_info_var.get())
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
        self.assertTrue(status.startswith("Đã làm mới"))
        self.assertIn("không đọc được CSV lịch sử", status)
        self.assertIn("Nhận diện: không khả dụng", status)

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
            if text == "Mở thư mục":
                # command phai la lambda goi self._open_folder(DIR_ENTRY | DIR_EXIT)
                self.assertIsInstance(cmd, ast.Lambda)
                call = cmd.body
                self.assertIsInstance(call, ast.Call)
                self.assertIsInstance(call.func, ast.Attribute)
                self.assertEqual(call.func.attr, "_open_folder")
                self.assertEqual(len(call.args), 1)
                self.assertIsInstance(call.args[0], ast.Name)
                folder_targets.append(call.args[0].id)
            elif text == "Làm mới":
                if isinstance(cmd, ast.Attribute) and cmd.attr == "refresh_all":
                    refresh_wired = True
            elif text in ("<", ">"):
                self.assertIsInstance(cmd, ast.Lambda)
                call = cmd.body
                self.assertIsInstance(call, ast.Call)
                if isinstance(call.func, ast.Attribute):
                    nav_calls.add((text, call.func.attr))
        self.assertEqual(texts.count("Mở thư mục"), 2)
        self.assertEqual(sorted(folder_targets), ["DIR_ENTRY", "DIR_EXIT"])
        self.assertIn("Làm mới", texts)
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
        self.assertEqual(showinfo.call_args[0][0], "Thư mục ảnh")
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

    # ---------- Camera worker (khong chan Tk) ----------
    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame gia")
    def test_camera_service_opens_and_reads_in_worker_thread(self):
        np = appmod.np
        main_ident = threading.current_thread().ident

        def read_fn(cap):
            time.sleep(0.005)
            return True, np.full((8, 12, 3), (cap.read_calls % 200) + 1, dtype=np.uint8)

        cap = FakeCapture(read_fn=read_fn)
        factory = mock.Mock(return_value=cap)
        service = appmod.CameraCaptureService(capture_factory=factory)
        try:
            self.assertTrue(service.start(0, "Camera 0 (tích hợp)"))
            self.assertTrue(self._wait_until(lambda: service.snapshot()["frame_seq"] >= 3))
            snap = service.snapshot()
            self.assertEqual(snap["state"], "streaming")
            self.assertEqual(snap["mode"], "Camera 0 (tích hợp)")
            self.assertIsNotNone(snap["frame"])
            self.assertNotEqual(cap.isopened_threads[0], main_ident)  # mo capture trong worker
            self.assertNotEqual(cap.read_threads[0], main_ident)  # doc frame trong worker
            self.assertEqual(cap.isopened_threads[0], cap.read_threads[0])
            self.assertTrue(all(t == cap.read_threads[0] for t in cap.read_threads))
            factory.assert_called_once_with(0)
            # snapshot tra ban sao frame
            snap["frame"][:] = 0
            snap2 = service.snapshot()
            self.assertNotEqual(int(snap2["frame"][0, 0, 0]), 0)
            self.assertFalse(cap.released)
            service.stop()
            self.assertTrue(self._wait_until(lambda: service.snapshot()["state"] == "stopped"))
            self.assertTrue(cap.released)
            self.assertEqual(cap.release_thread, cap.read_threads[0])  # worker tu release
            self.assertNotEqual(cap.release_thread, main_ident)
        finally:
            service.stop()

    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame gia")
    def test_camera_service_stop_nonblocking_and_stale_frame_not_published(self):
        np = appmod.np
        main_ident = threading.current_thread().ident
        entered = threading.Event()
        release_gate = threading.Event()

        def read_fn(cap):
            entered.set()
            release_gate.wait(3.0)
            return True, np.full((6, 6, 3), 55, dtype=np.uint8)  # frame den muon sau khi stop

        cap = FakeCapture(read_fn=read_fn)
        service = appmod.CameraCaptureService(capture_factory=lambda source: cap)
        try:
            self.assertTrue(service.start(0, "Camera 0 (tích hợp)"))
            self.assertTrue(entered.wait(2.0))
            t0 = time.time()
            service.stop()
            self.assertLess(time.time() - t0, 0.2)  # stop khong join/release tren Tk thread
            snap = service.snapshot()
            self.assertIn(snap["state"], ("stopping", "stopped"))
            self.assertIsNone(snap["frame"])
            self.assertFalse(cap.released)
            self.assertIsNone(cap.release_thread)
            release_gate.set()
            self.assertTrue(self._wait_until(lambda: service.snapshot()["state"] == "stopped"))
            snap = service.snapshot()
            self.assertIsNone(snap["frame"])  # frame cu den muon khong duoc publish
            self.assertEqual(snap["frame_seq"], 0)
            self.assertTrue(cap.released)
            self.assertNotEqual(cap.release_thread, main_ident)
        finally:
            release_gate.set()
            service.stop()

    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame gia")
    def test_camera_service_read_failures_set_error_without_busy_spin(self):
        cap_empty = FakeCapture(read_fn=lambda cap: (False, None))
        service = appmod.CameraCaptureService(
            capture_factory=lambda source: cap_empty, open_timeout_ms=100, read_timeout_ms=100
        )
        try:
            self.assertTrue(service.start(0, "Camera 0 (tích hợp)"))
            self.assertTrue(self._wait_until(lambda: service.snapshot()["state"] == "error"))
            snap = service.snapshot()
            self.assertIn("không trả về hình ảnh", snap["error"])
            self.assertIsNone(snap["frame"])
            self.assertEqual(cap_empty.read_calls, appmod.CAMERA_MAX_READ_FAILURES)
            self.assertEqual(len(set(cap_empty.read_threads)), 1)
            self.assertTrue(cap_empty.released)
        finally:
            service.stop()

        calls = {"n": 0}

        def boom(cap):
            calls["n"] += 1
            raise OSError("mat ket noi")

        cap_err = FakeCapture(read_fn=boom)
        service2 = appmod.CameraCaptureService(capture_factory=lambda source: cap_err)
        try:
            self.assertTrue(service2.start("http://192.168.1.9:8080/video", "Điện thoại (Wi-Fi)"))
            self.assertTrue(self._wait_until(lambda: service2.snapshot()["state"] == "error"))
            snap = service2.snapshot()
            self.assertIn("Lỗi đọc camera", snap["error"])
            self.assertIn("mat ket noi", snap["error"])
            self.assertEqual(calls["n"], 1)  # loi doc -> dung ngay, khong spin
            self.assertTrue(cap_err.released)
        finally:
            service2.stop()

    def test_camera_service_open_failure_sets_error_message(self):
        cap_closed = FakeCapture(opened=False)
        service = appmod.CameraCaptureService(capture_factory=lambda source: cap_closed)
        try:
            self.assertTrue(service.start(1, "Camera 1 (USB / điện thoại)"))
            self.assertTrue(self._wait_until(lambda: service.snapshot()["state"] == "error"))
            snap = service.snapshot()
            self.assertIn("Không mở được Camera 1 (USB / điện thoại)", snap["error"])
            self.assertIsNone(snap["frame"])
            self.assertTrue(cap_closed.released)
        finally:
            service.stop()

        def bad_factory(source):
            raise RuntimeError("backend hong")

        service2 = appmod.CameraCaptureService(capture_factory=bad_factory)
        try:
            self.assertTrue(service2.start(0, "Camera 0 (tích hợp)"))
            self.assertTrue(self._wait_until(lambda: service2.snapshot()["state"] == "error"))
            snap = service2.snapshot()
            self.assertIn("Không mở được Camera 0 (tích hợp)", snap["error"])
            self.assertIn("backend hong", snap["error"])
        finally:
            service2.stop()

    def test_camera_service_url_timeout_params_and_fallback(self):
        sentinel = object()
        factory = mock.Mock(return_value=sentinel)
        with mock.patch.object(appmod.cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC", 13, create=True), \
                mock.patch.object(appmod.cv2, "CAP_PROP_READ_TIMEOUT_MSEC", 14, create=True), \
                mock.patch.object(appmod.cv2, "CAP_FFMPEG", 1900, create=True):
            service = appmod.CameraCaptureService(
                capture_factory=factory, open_timeout_ms=5000, read_timeout_ms=2000
            )
            cap = service._open_capture("http://192.168.1.50:8080/video")
            self.assertIs(cap, sentinel)
            factory.assert_called_once_with("http://192.168.1.50:8080/video", 1900, [13, 5000, 14, 2000])
            factory.reset_mock()
            service._open_capture(0)  # nguon local -> mo thuong
            factory.assert_called_once_with(0)
            # backend khong nhan params -> thu (url, params) roi fallback (url)
            f2 = mock.Mock(side_effect=[TypeError("no params"), sentinel])
            s2 = appmod.CameraCaptureService(capture_factory=f2, open_timeout_ms=5000, read_timeout_ms=2000)
            self.assertIs(s2._open_capture("rtsp://cam/stream"), sentinel)
            self.assertEqual(f2.call_args_list[0], mock.call("rtsp://cam/stream", 1900, [13, 5000, 14, 2000]))
            self.assertEqual(f2.call_args_list[1], mock.call("rtsp://cam/stream", [13, 5000, 14, 2000]))
            f3 = mock.Mock(side_effect=[TypeError("a"), TypeError("b"), sentinel])
            s3 = appmod.CameraCaptureService(capture_factory=f3, open_timeout_ms=5000, read_timeout_ms=2000)
            self.assertIs(s3._open_capture("http://cam/video"), sentinel)
            self.assertEqual(f3.call_args_list[-1], mock.call("http://cam/video"))

    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame gia")
    def test_camera_service_supersede_ignores_stale_frames(self):
        np = appmod.np
        gate_a = threading.Event()
        entered_a = threading.Event()

        def read_a(cap):
            entered_a.set()
            gate_a.wait(3.0)
            return True, np.full((4, 4, 3), 9, dtype=np.uint8)  # frame cu, den muon

        cap_a = FakeCapture(read_fn=read_a)
        cap_b = FakeCapture(read_fn=lambda cap: (time.sleep(0.005), (True, np.full((4, 4, 3), 200, dtype=np.uint8)))[1])
        caps = [cap_a, cap_b]
        lock = threading.Lock()

        def factory(source):
            with lock:
                return caps.pop(0)

        service = appmod.CameraCaptureService(capture_factory=factory)
        try:
            self.assertTrue(service.start(0, "Camera 0 (tích hợp)"))
            self.assertTrue(entered_a.wait(2.0))
            self.assertTrue(service.start(1, "Camera 1 (USB / điện thoại)"))  # supersede khi worker cu dang block
            self.assertTrue(self._wait_until(
                lambda: service.snapshot()["generation"] == 2 and service.snapshot()["frame_seq"] >= 2
            ))
            gate_a.set()  # frame cu den muon
            self.assertTrue(self._wait_until(lambda: cap_a.released))
            snap = service.snapshot()
            self.assertEqual(snap["state"], "streaming")
            self.assertEqual(snap["mode"], "Camera 1 (USB / điện thoại)")
            self.assertEqual(int(snap["frame"][0, 0, 0]), 200)  # khong bi frame cu ghi de
            self.assertEqual(snap["generation"], 2)
        finally:
            gate_a.set()
            service.stop()

    def test_camera_service_bounded_start_refuses_third_blocked_worker(self):
        gates = [threading.Event(), threading.Event()]
        entered = [threading.Event(), threading.Event()]
        made = []
        make_lock = threading.Lock()

        def factory(source):
            with make_lock:
                idx = len(made)
                if idx >= 2:
                    raise AssertionError("khong duoc tao worker thu 3")

                def read_fn(cap, i=idx):
                    entered[i].set()
                    gates[i].wait(3.0)
                    return False, None

                cap = FakeCapture(read_fn=read_fn)
                made.append(cap)
                return cap

        service = appmod.CameraCaptureService(capture_factory=factory)
        try:
            self.assertTrue(service.start(0, "Camera 0 (tích hợp)"))
            self.assertTrue(entered[0].wait(2.0))
            self.assertTrue(service.start(1, "Camera 1 (USB / điện thoại)"))  # 1 worker cu dang block -> van cho phep
            self.assertTrue(entered[1].wait(2.0))
            self.assertFalse(service.start(2, "Camera 2 (USB / điện thoại)"))  # da 2 worker -> tu choi
            snap = service.snapshot()
            self.assertEqual(snap["state"], "stopping")
            self.assertIn("chưa đóng xong", snap["error"])
            self.assertEqual(len(made), 2)
        finally:
            for g in gates:
                g.set()
            service.stop()

    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame gia")
    def test_update_live_frame_never_reads_capture_and_reschedules_when_worker_blocked(self):
        np = appmod.np
        entered = threading.Event()
        gate = threading.Event()

        def read_fn(cap):
            entered.set()
            gate.wait(3.0)
            return True, np.zeros((4, 4, 3), dtype=np.uint8)

        cap = FakeCapture(read_fn=read_fn)
        service = appmod.CameraCaptureService(capture_factory=lambda source: cap)
        app = self.make_app()
        app.camera_service = service
        app.root = mock.Mock()
        app.live_canvas = mock.Mock()
        app.btn_camera = mock.Mock()
        app.detection_service = None
        app.tk_live_img = None
        main_ident = threading.current_thread().ident
        try:
            self.assertTrue(service.start(0, "Camera 0 (tích hợp)"))
            self.assertTrue(entered.wait(2.0))  # worker dang block trong capture.read
            t0 = time.time()
            app._update_live_frame()
            self.assertLess(time.time() - t0, 0.2)  # UI khong bi block theo capture.read
            self.assertEqual(cap.read_calls, 1)  # khong doc them tu Tk thread
            self.assertNotIn(main_ident, cap.read_threads)
            app.root.after.assert_called_with(30, app._update_live_frame)
            # stop_camera tra ve ngay, xoa current_frame, van schedule tick
            app.current_frame = FakeFrame()
            t0 = time.time()
            app.stop_camera()
            self.assertLess(time.time() - t0, 0.2)
            self.assertIsNone(app.current_frame)
            self.assertEqual(app.status_var.get(), "Đã tắt camera.")
            app.root.after.reset_mock()
            app._update_live_frame()
            self.assertLess(cap.read_calls, 2)
            app.root.after.assert_called_with(30, app._update_live_frame)
        finally:
            gate.set()
            service.stop()
        self.assertTrue(self._wait_until(lambda: service.snapshot()["state"] == "stopped"))
        self.assertIsNone(service.snapshot()["frame"])  # frame cu khong duoc dung lai

    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame gia")
    def test_update_live_frame_streaming_and_error_ui(self):
        np = appmod.np
        frame = np.full((16, 20, 3), 123, dtype=np.uint8)
        snap = {
            "state": "streaming", "frame": frame.copy(), "mode": "Camera 0 (tích hợp)", "error": "",
            "frame_seq": 1, "generation": 1, "active": True,
        }
        app = self.make_app()
        app.camera_service = types.SimpleNamespace(snapshot=lambda: snap)
        app.root = mock.Mock()
        app.live_canvas = mock.Mock()
        app.btn_camera = mock.Mock()
        app.detection_service = None
        app.tk_live_img = None
        with mock.patch.object(app, "_render_cv_image") as render:
            app._update_live_frame()
        render.assert_called_once()
        self.assertIsNotNone(app.current_frame)
        self.assertEqual(int(app.current_frame[0, 0, 0]), 123)
        self.assertIn("Đang hoạt động với Camera 0 (tích hợp)", app.status_var.get())
        self.assertTrue(any(c.kwargs.get("text") == "Tắt camera" for c in app.btn_camera.configure.call_args_list))
        app.root.after.assert_called_with(30, app._update_live_frame)

        # Loi camera chi bao 1 lan (khong lap configure/status moi tick)
        snap2 = {
            "state": "error", "frame": None, "mode": "Điện thoại (Wi-Fi)",
            "error": "Không mở được Điện thoại (Wi-Fi). Kiểm tra lại dây cáp.", "frame_seq": 1,
            "generation": 1, "active": False,
        }
        app.camera_service = types.SimpleNamespace(snapshot=lambda: snap2)
        app.current_frame = FakeFrame()
        app.live_canvas.configure.reset_mock()
        app.btn_camera.reset_mock()
        app._update_live_frame()
        first_status = app.status_var.get()
        calls_after_first = app.live_canvas.configure.call_count
        self.assertIn("Không mở được Điện thoại (Wi-Fi)", first_status)
        self.assertIsNone(app.current_frame)
        self.assertTrue(any(c.kwargs.get("text") == "Bật camera" for c in app.btn_camera.configure.call_args_list))
        app._update_live_frame()
        self.assertEqual(app.live_canvas.configure.call_count, calls_after_first)
        self.assertEqual(app.status_var.get(), first_status)

    def test_mirror_toggle_default_off_flips_live_detection_and_saved_frame(self):
        np = appmod.np
        if np is None:
            self.skipTest("numpy khong co san")
        source = APP_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source)
        self.assertIn(
            "self.mirror_enabled_var = tk.BooleanVar(value=bool(self.config.get(\"mirror_enabled\", False)))",
            source,
        )
        mirror_wired = False
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "Checkbutton"):
                for kw in node.keywords:
                    if (kw.arg == "text" and isinstance(kw.value, ast.Constant)
                            and kw.value.value == "Lật ngang ảnh camera"):
                        mirror_wired = True
        self.assertTrue(mirror_wired)

        raw = np.array([
            [[1, 10, 100], [2, 20, 200], [3, 30, 250]],
            [[4, 40, 110], [5, 50, 210], [6, 60, 240]],
        ], dtype=np.uint8)
        expected_flipped = raw[:, ::-1, :].copy()
        submitted, rendered, detected, saved = [], [], [], []

        def write_image(path, frame):
            saved.append(frame.copy())
            write_fake_image(path, frame)
            return True

        det_snap = {
            "loaded": True, "enabled": True,
            "detections": [{"class_id": 2, "label": "car", "score": 0.9, "box": (1, 0, 1, 2)}],
            "shape": raw.shape,
        }

        def detect_now(frame):
            detected.append(frame.copy())
            return det_snap["detections"]

        service = types.SimpleNamespace(
            enabled=True,
            submit_frame=lambda frame: submitted.append(frame.copy()),
            snapshot=lambda: det_snap,
            detect_now=detect_now,
        )
        snap = {
            "state": "streaming", "frame": raw.copy(), "mode": "Camera 0 (tích hợp)",
            "error": "", "frame_seq": 1, "generation": 1, "active": True,
        }
        app = self.make_app()
        app.root = mock.Mock()
        app.live_canvas = mock.Mock()
        app.btn_camera = mock.Mock()
        app.tk_live_img = None
        app.camera_service = types.SimpleNamespace(snapshot=lambda: snap)
        app.detection_service = service
        app.detect_summary_var = FakeStatusVar()
        app._update_detection_ui = lambda _snapshot: None
        app._render_cv_image = lambda frame, label, target: rendered.append(frame.copy())

        # Mac dinh tat: live, detection va current_frame giu nguyen huong goc.
        app.mirror_enabled_var = types.SimpleNamespace(get=lambda: False)
        app._update_live_frame()
        np.testing.assert_array_equal(submitted[-1], raw)
        np.testing.assert_array_equal(rendered[-1], raw)
        np.testing.assert_array_equal(app.current_frame, raw)

        # Bat lat ngang: cung mot khung da lat di vao live view, detection va anh su kien.
        app.mirror_enabled_var = types.SimpleNamespace(get=lambda: True)
        app._update_live_frame()
        np.testing.assert_array_equal(submitted[-1], expected_flipped)
        np.testing.assert_array_equal(rendered[-1], expected_flipped)
        np.testing.assert_array_equal(app.current_frame, expected_flipped)

        appmod.cv2.imwrite = write_image
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05"))
        np.testing.assert_array_equal(detected[-1], expected_flipped)
        np.testing.assert_array_equal(saved[-1], expected_flipped)
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[1][0], "ENTRY")
        self.assertEqual(rows[1][5], "car")

    def test_start_camera_validates_wifi_url_and_uses_service(self):
        app = self.make_app()
        app.live_canvas = mock.Mock()
        app.btn_camera = mock.Mock()
        app.current_frame = FakeFrame()
        app.tk_live_img = "old"
        app.cam_mode_var = types.SimpleNamespace(get=lambda: "Điện thoại (Wi-Fi)")
        app.wifi_url_var = types.SimpleNamespace(get=lambda: "http://192.168.1.x:8080/video")
        app.camera_service = mock.Mock()
        app.camera_service.start.return_value = True
        self.assertFalse(app.start_camera())
        app.camera_service.start.assert_not_called()
        self.assertIn("Hãy nhập đúng địa chỉ", app.status_var.get())
        self.assertIsNone(app.current_frame)
        app.wifi_url_var = types.SimpleNamespace(get=lambda: "http://192.168.1.50:8080/video")
        self.assertTrue(app.start_camera())
        app.camera_service.start.assert_called_once_with("http://192.168.1.50:8080/video", "Điện thoại (Wi-Fi)")
        self.assertTrue(any(c.kwargs.get("text") == "Tắt camera" for c in app.btn_camera.configure.call_args_list))
        self.assertIn("Đang mở camera: Điện thoại (Wi-Fi)...", app.status_var.get())
        # start bi tu choi (da 2 worker cu chưa đóng xong) -> button ve Bat cam, status thong bao
        app.btn_camera.reset_mock()
        app.camera_service.start.return_value = False
        self.assertFalse(app.start_camera())
        self.assertTrue(any(c.kwargs.get("text") == "Bật camera" for c in app.btn_camera.configure.call_args_list))
        self.assertIn("chưa đóng xong", app.status_var.get())
        # _toggle_camera: streaming -> stop, stopped -> start
        app.start_camera = mock.Mock()
        app.stop_camera = mock.Mock()
        app.camera_service.snapshot.return_value = {"state": "streaming"}
        app._toggle_camera()
        app.stop_camera.assert_called_once()
        app.camera_service.snapshot.return_value = {"state": "stopped"}
        app._toggle_camera()
        app.start_camera.assert_called_once()

    def test_on_close_requests_camera_stop_without_blocking(self):
        app = self.make_app()
        app.root = mock.Mock()
        app.camera_service = mock.Mock()
        app.detection_service = None
        app._disconnect_serial = mock.Mock()
        app.current_frame = FakeFrame()
        app.on_close()
        app.camera_service.stop.assert_called_once()
        app.root.destroy.assert_called_once()
        self.assertIsNone(app.current_frame)
        self.assertTrue(app.closing)

    def test_camera_service_used_and_no_direct_capture_calls_on_tk_thread(self):
        source = APP_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source)
        classes = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
        self.assertIn("CameraCaptureService", classes)
        svc_methods = {
            n.name: n for n in classes["CameraCaptureService"].body if isinstance(n, ast.FunctionDef)
        }
        for name in ("start", "stop", "snapshot", "_open_capture", "_worker"):
            self.assertIn(name, svc_methods)
        app_methods = {
            n.name: n for n in classes["ParkingWebcamApp"].body if isinstance(n, ast.FunctionDef)
        }

        def code_segment(node):
            body = node.body
            if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                body = body[1:]
            return "\n".join(ast.get_source_segment(source, st) or "" for st in body)

        for fn in ("_update_live_frame", "start_camera", "stop_camera", "_toggle_camera"):
            self.assertIn(fn, app_methods)
            seg = code_segment(app_methods[fn])
            self.assertNotIn(".read(", seg, fn)
            self.assertNotIn(".release(", seg, fn)
            self.assertNotIn("VideoCapture", seg, fn)
        self.assertNotIn("self.cap", source)
        self.assertNotIn("cam_running", source)
        # Worker camera khong goi Tk API
        worker_seg = code_segment(svc_methods["_worker"])
        for tk_name in ("self.root", "messagebox", "status_var", "tk."):
            self.assertNotIn(tk_name, worker_seg)
        # Nut camera dung _toggle_camera va co ca Bat cam / Tat cam
        toggle_wired = False
        texts = []
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "Button":
                for kw in n.keywords:
                    if kw.arg == "text" and isinstance(kw.value, ast.Constant):
                        texts.append(kw.value.value)
                    if (kw.arg == "command" and isinstance(kw.value, ast.Attribute)
                            and kw.value.attr == "_toggle_camera"):
                        toggle_wired = True
        self.assertIn("Bật camera", texts)
        self.assertTrue(toggle_wired)
        self.assertIn('"Bật camera"', source)
        self.assertIn('"Tắt camera"', source)

    # ---------- Nhan tieng Viet cho lop phuong tien / loai the ----------
    def test_vehicle_presentation_mapping_and_overlay_text_vi(self):
        self.assertEqual(
            appmod.VEHICLE_CLASS_VI,
            {"bicycle": "Xe đạp", "car": "Ô tô", "motorcycle": "Xe máy", "bus": "Xe buýt", "truck": "Xe tải"},
        )
        # Lop noi bo / CSV van giu nhan tieng Anh
        self.assertEqual(
            appmod.COCO_VEHICLE_CLASSES,
            {1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"},
        )
        for en, vi in appmod.VEHICLE_CLASS_VI.items():
            self.assertEqual(appmod.vehicle_label_vi(en), vi)
            self.assertEqual(appmod.vehicle_label_vi(vi), vi)  # da la tieng Viet -> giu nguyen
        self.assertEqual(appmod.vehicle_label_vi("unknown"), "unknown")
        self.assertEqual(appmod.vehicle_label_vi("bicycle"), "Xe đạp")
        self.assertEqual(
            appmod.format_vehicle_info({"vehicle_type": "car", "vehicle_confidence": "0.873"}),
            "Ô tô (0.87)",
        )
        self.assertEqual(appmod.format_vehicle_info({"vehicle_type": "truck"}), "Xe tải")
        self.assertEqual(
            appmod.format_vehicle_info({"vehicle_type": "bicycle", "vehicle_confidence": "0.62"}),
            "Xe đạp (0.62)",
        )
        self.assertEqual(appmod.format_vehicle_info({"vehicle_type": ""}), "-")

        written = []
        with mock.patch.object(
            appmod.cv2, "putText", side_effect=lambda frame, text, org, *a, **k: written.append(text)
        ), mock.patch.object(appmod.cv2, "rectangle"):
            frame = FakeFrame()
            appmod.draw_detections(frame, [
                {"class_id": 1, "label": "bicycle", "score": 0.62, "box": (80, 2, 25, 20)},
                {"class_id": 2, "label": "car", "score": 0.873, "box": (1, 2, 30, 20)},
                {"class_id": 3, "label": "motorcycle", "score": 0.41, "box": (40, 2, 20, 20)},
            ])
        self.assertIn("Xe đạp 0.62", written)
        self.assertIn("Ô tô 0.87", written)
        self.assertIn("Xe máy 0.41", written)
        self.assertFalse(any("car" in t or "motorcycle" in t or "bicycle" in t for t in written))

        self.assertEqual(
            appmod.summarize_detections([{"label": "car"}, {"label": "car"}, {"label": "motorcycle"}]),
            "Ô tô ×2, Xe máy ×1",
        )
        self.assertEqual(
            appmod.summarize_detections(
                [{"label": "bicycle"}, {"label": "car"}, {"label": "bicycle"}, {"label": "truck"}]
            ),
            "Ô tô ×1, Xe tải ×1, Xe đạp ×2",
        )
        self.assertEqual(appmod.summarize_detections([]), "không thấy xe")
        self.assertEqual(
            appmod.summarize_detection_status({
                "loaded": True, "enabled": True,
                "detections": [{"label": "bus"}, {"label": "truck"}, {"label": "car"}],
            }),
            "Nhận diện: Ô tô ×1, Xe buýt ×1, Xe tải ×1 (tổng 3)",
        )
        self.assertEqual(
            appmod.summarize_detection_status({
                "loaded": True, "enabled": True,
                "detections": [{"label": "bicycle"}, {"label": "car"}],
            }),
            "Nhận diện: Ô tô ×1, Xe đạp ×1 (tổng 2)",
        )

    def test_bicycle_class_id1_color_csv_and_history_vi(self):
        # ID 1 -> 'bicycle', hien thi 'Xe dap', mau rieng biet, CSV van luu 'bicycle'
        self.assertEqual(appmod.COCO_VEHICLE_CLASSES[1], "bicycle")
        self.assertEqual(appmod.VEHICLE_CLASS_VI["bicycle"], "Xe đạp")
        self.assertEqual(appmod.DETECTION_COLORS["bicycle"], (0, 220, 220))
        self.assertEqual(len(appmod.DETECTION_COLORS), 5)
        self.assertEqual(
            set(appmod.DETECTION_COLORS), set(appmod.COCO_VEHICLE_CLASSES.values())
        )
        self.assertEqual(len(set(appmod.DETECTION_COLORS.values())), 5)  # 5 mau khac nhau

        appmod.ensure_storage()
        app = self.make_app()
        app._update_slot_label = mock.Mock()
        app.entry_counter_var = FakeStatusVar()
        app.entry_info_var = FakeStatusVar()
        app.exit_counter_var = FakeStatusVar()
        app.exit_info_var = FakeStatusVar()
        app.entry_img_label = mock.Mock()
        app.exit_img_label = mock.Mock()
        app.tk_entry_img = None
        app.tk_exit_img = None
        del app._show_entry_record
        del app._show_exit_record
        app.detection_service = types.SimpleNamespace(enabled=True, detect_now=lambda frame: [
            {"class_id": 1, "label": "bicycle", "score": 0.624, "box": (5, 5, 40, 30)}
        ])
        appmod.cv2.imwrite = write_fake_image
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05"))

        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], appmod.CSV_HEADER)
        self.assertEqual(rows[1][5], "bicycle")
        self.assertEqual(rows[1][6], "0.62")
        self.assertEqual(app.entry_records[0]["vehicle_type"], "bicycle")
        self.assertIn("Phương tiện: Xe đạp (0.62)", app.entry_info_var.get())
        self.assertNotIn("bicycle (", app.entry_info_var.get())
        self.assertIn("Xe: Xe đạp (0.62)", app.status_var.get())

        # Doc lai lich su tu CSV (gia tri noi bo 'bicycle') van hien thi tieng Viet
        app2 = self.make_app()
        app2.root = mock.Mock()
        app2.entry_counter_var = FakeStatusVar()
        app2.entry_info_var = FakeStatusVar()
        app2.exit_counter_var = FakeStatusVar()
        app2.exit_info_var = FakeStatusVar()
        app2.entry_img_label = mock.Mock()
        app2.exit_img_label = mock.Mock()
        app2.tk_entry_img = None
        app2.tk_exit_img = None
        del app2._show_entry_record
        del app2._show_exit_record
        app2._load_history()
        app2._show_entry_record()
        self.assertEqual(app2.entry_records[0]["vehicle_type"], "bicycle")
        self.assertIn("Phương tiện: Xe đạp (0.62)", app2.entry_info_var.get())

    def test_card_type_presentation_vi_and_csv_kept_english(self):
        self.assertEqual(appmod.card_type_label_vi("LUOT"), "LƯỢT")
        self.assertEqual(appmod.card_type_label_vi("NGAY"), "NGÀY")
        self.assertEqual(appmod.card_type_label_vi("THANG"), "THÁNG")
        self.assertEqual(appmod.card_type_label_vi("CHUA GAN"), "CHƯA GÁN")
        self.assertEqual(appmod.card_type_label_vi("LƯỢT"), "LƯỢT")  # da co dau -> giu nguyen
        self.assertEqual(appmod.card_type_label_vi("KHAC"), "KHAC")
        # Gia tri noi bo / CSV / giao thuc khong doi
        self.assertEqual(appmod.get_card_type("a7ff5277"), "THANG")
        self.assertEqual(appmod.get_card_type("UNKNOWN"), "CHUA GAN")
        self.assertEqual(
            appmod.CSV_HEADER,
            ["event", "uid", "card_type", "timestamp_str", "image_path", "vehicle_type", "vehicle_confidence", "zone_status"],
        )

        appmod.ensure_storage()
        app = self.make_app()
        app._update_slot_label = mock.Mock()
        app.entry_counter_var = FakeStatusVar()
        app.entry_info_var = FakeStatusVar()
        app.exit_counter_var = FakeStatusVar()
        app.exit_info_var = FakeStatusVar()
        app.entry_img_label = mock.Mock()
        app.exit_img_label = mock.Mock()
        app.tk_entry_img = None
        app.tk_exit_img = None
        del app._show_entry_record
        del app._show_exit_record
        app.detection_service = types.SimpleNamespace(enabled=True, detect_now=lambda frame: [
            {"class_id": 2, "label": "car", "score": 0.873, "box": (1, 2, 30, 20)}
        ])
        appmod.cv2.imwrite = write_fake_image
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05"))

        # CSV van luu gia tri tieng Anh noi bo
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[1][0], "ENTRY")
        self.assertEqual(rows[1][1], "A7FF5277")
        self.assertEqual(rows[1][2], "THANG")
        self.assertEqual(rows[1][5], "car")
        self.assertEqual(rows[1][6], "0.87")
        # UI / status hien thi tieng Viet co dau
        self.assertEqual(app.entry_records[0]["card_type"], "THANG")
        self.assertEqual(app.entry_records[0]["vehicle_type"], "car")
        self.assertIn("Loại thẻ: THÁNG", app.entry_info_var.get())
        self.assertIn("Phương tiện: Ô tô (0.87)", app.entry_info_var.get())
        self.assertNotIn("THANG", app.entry_info_var.get())
        self.assertNotIn("car (", app.entry_info_var.get())
        self.assertIn("Thẻ A7FF5277 (THÁNG)", app.status_var.get())
        self.assertIn("Xe: Ô tô (0.87)", app.status_var.get())

        # _load_history tu CSV cu (THANG / car) van resolve va hien thi tieng Viet
        app2 = self.make_app()
        app2.root = mock.Mock()
        app2.entry_counter_var = FakeStatusVar()
        app2.entry_info_var = FakeStatusVar()
        app2.exit_counter_var = FakeStatusVar()
        app2.exit_info_var = FakeStatusVar()
        app2.entry_img_label = mock.Mock()
        app2.exit_img_label = mock.Mock()
        app2.tk_entry_img = None
        app2.tk_exit_img = None
        del app2._show_entry_record
        del app2._show_exit_record
        app2._load_history()
        app2._show_entry_record()
        self.assertEqual(app2.entry_records[0]["card_type"], "THANG")
        self.assertIn("Loại thẻ: THÁNG", app2.entry_info_var.get())
        self.assertIn("Phương tiện: Ô tô (0.87)", app2.entry_info_var.get())

    def test_ui_labels_are_accented_vietnamese(self):
        source = APP_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source)
        doc_nodes = set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)):
                if (n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)
                        and isinstance(n.body[0].value.value, str)):
                    doc_nodes.add(id(n.body[0].value))
        literals = {
            n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc_nodes
        }
        expected = {
            "Kết nối mạch", "Ngắt kết nối", "Bật camera", "Tắt camera", "Thử RA", "Thử VÀO", "Làm mới",
            "CAMERA TRỰC TIẾP", "Nhận diện phương tiện", "Lật ngang ảnh camera",
            "Ngưỡng tin cậy:", "Đang mở camera...",
            "ẢNH XE ĐI VÀO", "ẢNH XE ĐI RA", "Bấm < > để xem lại", "Mở thư mục", "Xóa ảnh",
            "Chưa có ảnh xe vào", "Chưa có ảnh xe ra", "Camera 0 (tích hợp)",
            "Camera 1 (USB / điện thoại)", "Camera 2 (USB / điện thoại)", "Điện thoại (Wi-Fi)",
            "Sẵn sàng. Chưa kết nối Arduino (có thể bấm Thử VÀO / Thử RA).",
        }
        for text in expected:
            self.assertIn(text, literals, text)
        stale = {
            "Ket noi mach", "Ngat ket noi", "Bat cam", "Tat cam", "Test RA", "Test VAO", "Lam moi",
            "CAMERA TRUC TIEP", "Nhan dien phuong tien", "Lat ngang anh camera",
            "Nguong tin cay:", "Dang mo camera...",
            "ANH XE DI VAO", "ANH XE DI RA", "Bam < > de xem lai", "Mo thu muc", "Xoa anh",
            "Chua co anh xe vao", "Chua co anh xe ra", "Cam 0 (Laptop)", "Cam 1 (USB / DT)",
            "Cam 2 (USB / DT)", "Link DT (Wi-Fi)", "Lam moi",
        }
        for text in stale:
            self.assertNotIn(text, literals, text)
        self.assertIn("Ứng dụng Webcam Quản lý Gửi xe - Nhóm 6 (v", source)
        self.assertNotIn("Ung dung Webcam Quan ly Gui xe", source)
        # Nhan vat ly/thong bao khong con cac cum khong dau
        for old_phrase in ("Khong mo duoc", "Da tat camera.", "Hay nhap dung", "Khong luu duoc anh",
                           "Khong doc duoc lich su", "Thu muc anh", "Da lam moi"):
            self.assertNotIn(old_phrase, source)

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
        self.assertEqual(title, "Xóa ảnh")
        for part in ("ENTRY", "U1", "LƯỢT", "02/01/2026 03:04:00", "Ô tô (0.80)", "a.jpg"):
            self.assertIn(part, msg)
        self.assertTrue(os.path.exists(img))
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), before_csv)
        self.assertEqual(len(app.entry_records), 1)
        self.assertEqual(app.entry_idx, 0)
        self.assertEqual(app.parked_uids, {"U1"})
        self.assertEqual(app.status_var.get(), "Đã hủy xóa ảnh.")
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
        self.assertEqual(ask.call_args[0][0], "Xóa ảnh")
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
        self.assertIn("Đã xóa ảnh VÀO", app.status_var.get())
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
        self.assertIn("Đã xóa ảnh RA", app.status_var.get())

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
        self.assertIn("Không cập nhật được lịch sử CSV", app.status_var.get())

        # Loi ghi file tam / os.replace (dia day...)
        with mock.patch.object(appmod.messagebox, "askyesno", return_value=True), \
                mock.patch.object(appmod.os, "replace", side_effect=OSError("disk full")):
            self.assertFalse(app._delete_entry_image())
        self.assertTrue(os.path.exists(img))
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), orig_raw)
        self.assertEqual(len(app.entry_records), 1)
        self.assertEqual(app.entry_idx, 0)
        self.assertEqual(app.parked_uids, {"U1"})
        self.assertIn("Không cập nhật được lịch sử CSV", app.status_var.get())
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
        self.assertIn("Không xóa được tệp ảnh", status)
        self.assertIn("khôi phục lịch sử CSV", status)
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
        self.assertIn("không còn tồn tại", ask.call_args[0][1])
        self.assertEqual(Path(appmod.HISTORY_CSV).read_bytes(), orig_raw)
        self.assertEqual(len(app.exit_records), 1)

        with mock.patch.object(appmod.messagebox, "askyesno", return_value=True) as ask:
            self.assertTrue(app._delete_exit_image())
        self.assertIn("không còn tồn tại", ask.call_args[0][1])
        self.assertEqual(app.exit_records, [])
        self.assertEqual(app.exit_idx, -1)
        self.assertEqual(app.exit_counter_var.get(), "0 / 0")
        self.assertEqual(app.parked_uids, set())
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            out_rows = list(csv.reader(f))
        self.assertEqual(len(out_rows), 1)  # chi con header
        self.assertIn("Đã xóa ảnh RA", app.status_var.get())

    def test_delete_without_selection_is_noop(self):
        appmod.ensure_storage()
        app = self.make_app()
        with mock.patch.object(appmod.messagebox, "askyesno") as ask:
            self.assertFalse(app._delete_entry_image())
            self.assertFalse(app._delete_exit_image())
        ask.assert_not_called()
        self.assertIn("Không có ảnh nào", app.status_var.get())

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
                if text == "Xóa ảnh":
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

    # ---------- CHIA VUNG CHUP (ROI) ----------
    def test_csv_header_has_zone_status(self):
        self.assertEqual(appmod.CSV_HEADER[-1], "zone_status")
        # Header cu 7 cot nam trong danh sach migrate de duoc nang cap an toan
        self.assertIn(
            ["event", "uid", "card_type", "timestamp_str", "image_path", "vehicle_type", "vehicle_confidence"],
            appmod.LEGACY_CSV_HEADERS,
        )

    def test_parse_zone_normalize_clamp_swap_and_reject(self):
        self.assertEqual(appmod.parse_zone((0.8, 0.2, 0.2, 0.6)), (0.2, 0.2, 0.8, 0.6))  # dao ng -> swap
        self.assertEqual(appmod.parse_zone((1.5, -0.5, 0.5, 0.5)), (0.5, 0.0, 1.0, 0.5))  # clamp + swap
        self.assertEqual(appmod.parse_zone("0.0,0.0,0.5,0.5"), (0.0, 0.0, 0.5, 0.5))  # chuoi
        self.assertIsNone(appmod.parse_zone("0.1,0.1,0.105,0.9"))  # ngang < 0.02 -> reject
        self.assertIsNone(appmod.parse_zone((0.1, 0.1, 0.9, 0.11)))  # doc < 0.02 -> reject
        self.assertIsNone(appmod.parse_zone(""))
        self.assertIsNone(appmod.parse_zone(None))
        self.assertIsNone(appmod.parse_zone("a,b,c,d"))
        self.assertIsNone(appmod.parse_zone((0.1, 0.1, 0.5)))  # khong du 4 gia tri

    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame that")
    def test_zone_geometry_helpers(self):
        np = appmod.np
        self.assertEqual(appmod.zone_to_pixels((0.0, 0.0, 0.5, 1.0), 200, 100), (0, 0, 100, 100))
        self.assertEqual(appmod.zone_to_pixels((0.0, 0.0, 1.0, 1.0), 200, 100), (0, 0, 200, 100))
        px = (0, 0, 100, 100)
        self.assertTrue(appmod.detection_center_in_zone({"box": (10, 10, 20, 20)}, px))  # tam (20,20)
        self.assertFalse(appmod.detection_center_in_zone({"box": (150, 20, 20, 20)}, px))  # tam ngoai vung
        self.assertFalse(appmod.detection_center_in_zone({"box": "bad"}, px))
        self.assertFalse(appmod.detection_center_in_zone({}, px))
        frame = np.arange(100 * 200 * 3, dtype=np.uint8).reshape(100, 200, 3)
        self.assertEqual(appmod.crop_to_zone(frame, (0, 0, 100, 100)).shape, (100, 100, 3))
        shifted = appmod.shift_boxes_to_crop([{"box": (10, 20, 30, 40), "label": "car"}], (10, 20, 110, 120))
        self.assertEqual(shifted[0]["box"], (0, 0, 30, 40))
        # box hoan toan ngoai crop -> bi loai
        self.assertEqual(appmod.shift_boxes_to_crop([{"box": (500, 500, 10, 10)}], (10, 20, 110, 120)), [])

    def test_config_roundtrip_missing_and_corrupt(self):
        cfg_path = os.path.join(self.tmp.name, "config.json")
        self.assertEqual(appmod.load_config(cfg_path), {})  # chua ton tai
        self.assertTrue(appmod.save_config({"zones": {"entry": [0, 0, 1, 1]}, "save_panorama": True}, cfg_path))
        loaded = appmod.load_config(cfg_path)
        self.assertTrue(loaded["save_panorama"])
        self.assertEqual(loaded["zones"]["entry"], [0, 0, 1, 1])
        Path(cfg_path).write_text("{ khong phai json", encoding="utf-8")
        self.assertEqual(appmod.load_config(cfg_path), {})  # loi -> {}, khong nem exception

    def test_persist_config_writes_zones_and_flags(self):
        app = self.make_app()
        cfg_path = os.path.join(self.tmp.name, "config.json")
        self.addCleanup(setattr, appmod, "CONFIG_JSON", appmod.CONFIG_JSON)
        appmod.CONFIG_JSON = cfg_path
        app.config = {}
        app._zones = {"entry": (0.1, 0.2, 0.6, 0.9), "exit": None}
        app.save_panorama_var = types.SimpleNamespace(get=lambda: True)
        app.mirror_enabled_var = types.SimpleNamespace(get=lambda: True)
        app._persist_config()
        saved = appmod.load_config(cfg_path)
        self.assertEqual(tuple(saved["zones"]["entry"]), (0.1, 0.2, 0.6, 0.9))
        self.assertEqual(saved["zones"]["exit"], "")
        self.assertTrue(saved["save_panorama"])
        self.assertTrue(saved["mirror_enabled"])

    def test_canvas_to_norm_maps_live_image_rect(self):
        app = self.make_app()
        app._live_disp = (10, 20, 200, 100)  # (x, y, w, h) cua anh live tren canvas
        self.assertEqual(app._canvas_to_norm(10, 20), (0.0, 0.0))
        self.assertEqual(app._canvas_to_norm(210, 120), (1.0, 1.0))
        self.assertEqual(app._canvas_to_norm(110, 70), (0.5, 0.5))
        self.assertEqual(app._canvas_to_norm(0, 0), (0.0, 0.0))  # kep bien duoi
        self.assertEqual(app._canvas_to_norm(999, 999), (1.0, 1.0))  # kep bien tren
        app._live_disp = None
        self.assertIsNone(app._canvas_to_norm(5, 5))

    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame that")
    def test_capture_crops_zone_and_picks_vehicle_inside_zone(self):
        np = appmod.np
        appmod.ensure_storage()
        app = self.make_app()
        app.current_frame = np.arange(100 * 200 * 3, dtype=np.uint8).reshape(100, 200, 3)
        app._zones = {"entry": (0.0, 0.0, 0.5, 1.0), "exit": None}
        app.save_panorama_var = types.SimpleNamespace(get=lambda: False)
        # car tam (30,30) TRONG vung trai; motorcycle tam (160,30) NGOAI vung nhung diem cao hon
        dets = [
            {"class_id": 2, "label": "car", "score": 0.5, "box": (20, 20, 20, 20)},
            {"class_id": 3, "label": "motorcycle", "score": 0.9, "box": (150, 20, 20, 20)},
        ]
        app.detection_service = types.SimpleNamespace(enabled=True, detect_now=lambda frame: dets)
        written = []

        def write_image(path, frame):
            written.append((path, frame.copy()))
            write_fake_image(path, frame)
            return True

        appmod.cv2.imwrite = write_image
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05"))
        self.assertEqual(len(written), 1)  # khong luu toan canh
        self.assertEqual(written[0][1].shape, (100, 100, 3))  # anh chinh = crop nua trai
        rec = app.entry_records[0]
        self.assertEqual(rec["vehicle_type"], "car")  # lay xe TRONG vung, bo xe diem cao ngoai vung
        self.assertEqual(rec["vehicle_confidence"], "0.50")
        self.assertEqual(rec["zone_status"], "in_zone")
        with open(appmod.HISTORY_CSV, "r", newline="", encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[1][5:], ["car", "0.50", "in_zone"])

    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame that")
    def test_capture_zone_outside_marks_outside_and_no_vehicle(self):
        np = appmod.np
        appmod.ensure_storage()
        app = self.make_app()
        app.current_frame = np.zeros((100, 200, 3), dtype=np.uint8)
        app._zones = {"entry": (0.0, 0.0, 0.2, 1.0), "exit": None}
        app.save_panorama_var = types.SimpleNamespace(get=lambda: False)
        dets = [{"class_id": 2, "label": "car", "score": 0.9, "box": (90, 40, 20, 20)}]  # tam x=100 ngoai vung 0..40
        app.detection_service = types.SimpleNamespace(enabled=True, detect_now=lambda frame: dets)
        appmod.cv2.imwrite = write_fake_image
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05"))
        rec = app.entry_records[0]
        self.assertEqual(rec["vehicle_type"], "")
        self.assertEqual(rec["zone_status"], "outside")

    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame that")
    def test_capture_saves_panorama_when_enabled(self):
        np = appmod.np
        appmod.ensure_storage()
        app = self.make_app()
        app.current_frame = np.zeros((100, 200, 3), dtype=np.uint8)
        app._zones = {"entry": (0.0, 0.0, 0.5, 1.0), "exit": None}
        app.save_panorama_var = types.SimpleNamespace(get=lambda: True)
        app.detection_service = None  # tat nhan dien -> van cat duoc vung
        written = []

        def write_image(path, frame):
            written.append((path, frame.copy()))
            write_fake_image(path, frame)
            return True

        appmod.cv2.imwrite = write_image
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05"))
        self.assertEqual(len(written), 2)  # crop + toan canh
        self.assertEqual(written[0][1].shape, (100, 100, 3))
        self.assertEqual(written[1][1].shape, (100, 200, 3))
        self.assertIn("_VAO_FULL_", os.path.basename(written[1][0]))
        rec = app.entry_records[0]
        self.assertEqual(rec["zone_status"], "cropped")
        self.assertTrue(rec["panorama_path"])

    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame that")
    def test_draw_zones_on_frame_returns_copy_not_mutate(self):
        np = appmod.np
        app = self.make_app()
        app._zones = {"entry": (0.0, 0.0, 0.5, 1.0), "exit": (0.5, 0.0, 1.0, 1.0)}
        app.zone_edit_mode = False
        app.zone_target_var = types.SimpleNamespace(get=lambda: "entry")
        frame = np.zeros((100, 200, 3), dtype=np.uint8)
        out = app._draw_zones_on_frame(frame)
        self.assertIsNot(out, frame)  # tra ve ban copy, khong ghi de current_frame
        np.testing.assert_array_equal(out, frame)  # fake cv2 ve no-op -> gia tri khong doi

    def test_mirror_toggle_flips_zone_x(self):
        app = self.make_app()
        cfg_path = os.path.join(self.tmp.name, "config.json")
        self.addCleanup(setattr, appmod, "CONFIG_JSON", appmod.CONFIG_JSON)
        appmod.CONFIG_JSON = cfg_path
        app.config = {}
        app._zones = {"entry": (0.0, 0.1, 0.4, 0.9), "exit": None}
        app.zone_target_var = types.SimpleNamespace(get=lambda: "entry")
        app.save_panorama_var = types.SimpleNamespace(get=lambda: False)
        app.mirror_enabled_var = types.SimpleNamespace(get=lambda: True)
        app._on_mirror_toggle()
        # (0.0,0.1,0.4,0.9) -> dao x -> (0.6,0.1,1.0,0.9)
        self.assertEqual(app._zones["entry"], (0.6, 0.1, 1.0, 0.9))
        # tat lat -> dao lai ve gan dung goc
        app.mirror_enabled_var = types.SimpleNamespace(get=lambda: False)
        app._on_mirror_toggle()
        self.assertEqual(app._zones["entry"], (0.0, 0.1, 0.4, 0.9))

    @unittest.skipUnless(appmod.np is not None, "can numpy cho frame that")
    def test_delete_removes_panorama_image(self):
        np = appmod.np
        appmod.ensure_storage()
        app = self.make_app()
        app.current_frame = np.zeros((100, 200, 3), dtype=np.uint8)
        app._zones = {"entry": (0.0, 0.0, 0.5, 1.0), "exit": None}
        app.save_panorama_var = types.SimpleNamespace(get=lambda: True)
        app.detection_service = None
        appmod.cv2.imwrite = write_fake_image
        with mock.patch.object(appmod, "datetime", FakeDatetime):
            self.assertTrue(app._capture_and_save(True, "A7FF5277", "02/01/2026 03:04:05"))
        rec = app.entry_records[0]
        self.assertTrue(rec["panorama_path"] and os.path.exists(rec["panorama_path"]))
        self.assertTrue(os.path.exists(rec["path"]))
        app.entry_idx = 0
        app.root = mock.Mock()
        app.entry_counter_var = FakeStatusVar()
        app.entry_info_var = FakeStatusVar()
        app.entry_img_label = mock.Mock()
        app.exit_counter_var = FakeStatusVar()
        app.exit_info_var = FakeStatusVar()
        app.exit_img_label = mock.Mock()
        del app._show_entry_record
        del app._show_exit_record
        with mock.patch.object(appmod.messagebox, "askyesno", return_value=True):
            self.assertTrue(app._delete_selected_image(True))
        self.assertFalse(os.path.exists(rec["path"]))
        self.assertFalse(os.path.exists(rec["panorama_path"]))  # panorama cung bi xoa theo

    def test_zone_edit_button_and_radios_wired(self):
        source = APP_PATH.read_text(encoding="utf-8")
        tree = ast.parse(source)
        func_names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
        for name in ("_toggle_zone_edit", "_on_save_panorama_toggle", "_on_zone_press", "_on_zone_drag",
                     "_on_zone_release", "_on_zone_clear", "_get_zone", "_save_panorama_enabled",
                     "_draw_zones_on_frame", "_persist_config"):
            self.assertIn(name, func_names)
        # Nut "Vung chup" goi _toggle_zone_edit
        wired = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "Button":
                text = cmd = None
                for kw in node.keywords:
                    if kw.arg == "text" and isinstance(kw.value, ast.Constant):
                        text = kw.value.value
                    elif kw.arg == "command" and isinstance(kw.value, ast.Attribute):
                        cmd = kw.value.attr
                if text == "Vùng chụp" and cmd == "_toggle_zone_edit":
                    wired = True
        self.assertTrue(wired)
        # live_canvas bind du 4 su kien chuot cho ve vung
        self.assertIn('self.live_canvas.bind("<ButtonPress-1>", self._on_zone_press)', source)
        self.assertIn('self.live_canvas.bind("<B1-Motion>", self._on_zone_drag)', source)
        self.assertIn('self.live_canvas.bind("<ButtonRelease-1>", self._on_zone_release)', source)
        self.assertIn('self.live_canvas.bind("<ButtonPress-3>", self._on_zone_clear)', source)


if __name__ == "__main__":
    unittest.main()
