"""
UNG DUNG WEBCAM QUAN LY GUI XE - NHOM 6 (MO HINH NHO)
Tuong thich truc tiep voi code Arduino: QuanLyGuiXe_Nhom6_ToiUuRAM_SuaLoi_UID_moi.ino
Dinh dang Serial (9600 baud):
  - CAM,ENTRY,<UID>,<unix_timestamp>
  - CAM,EXIT,<UID>,<unix_timestamp>

Bo cuc 3 phan:
  - Thanh tren cung: Ket noi Arduino (COM) | Chon Camera (Laptop/USB hoac Link DT Wi-Fi) | So xe | Test VAO/RA
  - Tren giua: Camera truc tiep
  - Duoi trai: Anh xe di vao (+ nut < > xem lai)
  - Duoi phai: Anh xe di ra (+ nut < > xem lai)

Nhan dien phuong tien (tuy chon): OpenCV DNN + YOLOX-s COCO (OpenCV Zoo,
Apache-2.0) chi de ve khung / ghi loai xe (car, motorcycle, bus, truck, bicycle).
Khong nhan dien bien so xe. Neu thieu model, app van chup anh va luu lich su.
"""

import csv
import codecs
import io
import json
import os
import queue
import shutil
import sys
import threading
import time
from datetime import datetime
import tkinter as tk
from tkinter import messagebox, ttk

import cv2
from PIL import Image, ImageTk

try:
    import numpy as np
except ImportError:
    np = None

try:
    import serial
    import serial.tools.list_ports
    HAS_SERIAL = True
except ImportError:
    HAS_SERIAL = False

try:
    import phone_cam_server as phone_cam_mod
except ImportError:
    phone_cam_mod = None

# --- CAU HINH CO BAN ---
def _resolve_app_dir() -> str:
    """Thu muc lam viec: canh file .exe khi dong goi PyInstaller, canh file .py khi chay nguon."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _resolve_data_dir() -> str:
    """Thu muc du lieu nguoi dung (anh chup + CSV lich su).

    - Ban .exe (frozen): %LOCALAPPDATA%\\QuanLyGuiXeWebcam\\data, nam ngoai thu muc cai dat
      de du lieu khong bi xoa khi cap nhat / go cai dat va khong can quyen ghi vao Program Files.
    - Chay file .py: giu canh file nguon (APP_DIR) nhu truoc.
    """
    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(base, "QuanLyGuiXeWebcam", "data")
    return APP_DIR


APP_DIR = _resolve_app_dir()
DATA_DIR = _resolve_data_dir()
DIR_ENTRY = os.path.join(DATA_DIR, "anh_vao")
DIR_EXIT = os.path.join(DATA_DIR, "anh_ra")
HISTORY_CSV = os.path.join(DATA_DIR, "lich_su_gui_xe.csv")
CONFIG_JSON = os.path.join(DATA_DIR, "config.json")


def resolve_icon_path(ext: str = ".ico") -> str:
    """Icon app: icon/QuanLyGuiXeWebcam.(ico|png) canh file .py hoac trong sys._MEIPASS khi dong goi."""
    rel = os.path.join("icon", "QuanLyGuiXeWebcam" + ext)
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(sys.executable))
        return os.path.join(base, rel)
    return os.path.join(APP_DIR, rel)

BAUD_RATE = 9600
MAX_PARKING_SLOTS = 5
APP_VERSION = "1.0.0"
CSV_HEADER = ["event", "uid", "card_type", "timestamp_str", "image_path", "vehicle_type", "vehicle_confidence", "zone_status"]
# Header cua ban cu (5 cot, roi 7 cot truoc khi them chia vung chup) - duoc migrate an toan
LEGACY_CSV_HEADERS = [
    ["event", "uid", "card_type", "timestamp_str", "image_path"],
    ["event", "uid", "card_type", "timestamp_str", "image_path", "vehicle_type", "vehicle_confidence"],
]

# --- NHAN DIEN PHUONG TIEN (YOLOX-s COCO, OpenCV Zoo) ---
MODEL_REL_PATH = os.path.join("models", "object_detection_yolox_2022nov.onnx")
DETECTION_INPUT_SIZE = 640
# COCO class id -> ten lop phuong tien duoc ho tro
COCO_VEHICLE_CLASSES = {1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
# Nhan tieng Viet chi dung cho hien thi (CSV / lop noi bo van giu 'bicycle', 'car', 'motorcycle', 'bus', 'truck')
VEHICLE_CLASS_VI = {
    "bicycle": "Xe đạp",
    "car": "Ô tô",
    "motorcycle": "Xe máy",
    "bus": "Xe buýt",
    "truck": "Xe tải",
}
DETECTION_CONF_DEFAULT = 0.20
DETECTION_CONF_MIN = 0.10
DETECTION_CONF_MAX = 0.70
DETECTION_NMS_THRESHOLD = 0.45
DETECTION_COLORS = {
    "bicycle": (0, 220, 220),
    "car": (0, 200, 0),
    "motorcycle": (255, 160, 0),
    "bus": (0, 140, 255),
    "truck": (200, 0, 200),
}
ENTRY_INFO_DEFAULT = "Mã thẻ: -  |  Loại thẻ: -  |  Phương tiện: -  |  Giờ vào: -"
EXIT_INFO_DEFAULT = "Mã thẻ: -  |  Loại thẻ: -  |  Phương tiện: -  |  Giờ ra: -"

# --- CAMERA (mo + doc frame trong thread nen, khong goi Tk API) ---
CAMERA_STATE_STOPPED = "stopped"
CAMERA_STATE_OPENING = "opening"
CAMERA_STATE_STREAMING = "streaming"
CAMERA_STATE_ERROR = "error"
CAMERA_STATE_STOPPING = "stopping"
CAMERA_OPEN_TIMEOUT_MS = 5000
CAMERA_READ_TIMEOUT_MS = 2000
CAMERA_MAX_READ_FAILURES = 10
CAMERA_READ_BACKOFF_SEC = 0.05
CAMERA_MAX_WORKERS = 2

# Phan loai the co dinh khop voi code Arduino (ParkingLCDDemo.ino)
CARD_TYPES = {
    "A7FF5277": "THANG",
    "6982010E": "NGAY",
    "F73F0012": "NGAY",
}
# Nhan loai the chi dung cho hien thi (gia tri trong CSV / CARD_TYPES giu nguyen)
CARD_TYPE_VI = {
    "LUOT": "LƯỢT",
    "NGAY": "NGÀY",
    "THANG": "THÁNG",
    "CHUA GAN": "CHƯA GÁN",
}


def get_card_type(uid: str) -> str:
    return CARD_TYPES.get(uid.strip().upper(), "CHUA GAN")


def vehicle_label_vi(label: str) -> str:
    """Doi nhan lop phuong tien noi bo ('car', ...) sang nhan tieng Viet de hien thi."""
    key = str(label or "").strip()
    return VEHICLE_CLASS_VI.get(key, VEHICLE_CLASS_VI.get(key.lower(), key))


def card_type_label_vi(card_type: str) -> str:
    """Doi loai the noi bo ('LUOT', ...) sang nhan tieng Viet co dau de hien thi."""
    raw = str(card_type or "").strip()
    return CARD_TYPE_VI.get(raw.upper(), raw)


# ---------------- CHIA VUNG CHUP (ROI theo su kien ENTRY/EXIT) ----------------
# Mot camera quay ca 2 lan cua mo hinh nen anh ENTRY/EXIT bi "lan" xe o con lan
# kia. Vung chup cho phep khoanh vuong (normalized 0..1) cho tung loai su kien:
# luc VAO chi cat + nhan dien trong Vung VAO, luc RA tuong ty Vung RA.
ZONE_MIN_SIZE = 0.02  # vuong nho nhat duoc chap (ti le kich thuoc frame)
ZONE_COLORS = {"entry": (0, 200, 0), "exit": (0, 0, 220)}  # BGR: VAO xanh la, RA do
ZONE_LABELS = {"entry": "Vùng VÀO", "exit": "Vùng RA"}
# Gia tri cot zone_status trong CSV
ZONE_STATUS_NO_ZONE = "no_zone"
ZONE_STATUS_IN = "in_zone"
ZONE_STATUS_OUTSIDE = "outside"
ZONE_STATUS_CROPPED = "cropped"
ZONE_STATUS_NO_IMAGE = "no_image"  # su kien ghi nhan khi camera tat (khong co anh)


def load_config(path: str = None) -> dict:
    """Doc config.json; loi/missing -> dict rong (khong chan app)."""
    path = path or CONFIG_JSON
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
    except (OSError, ValueError, UnicodeDecodeError):
        pass
    return {}


def save_config(cfg: dict, path: str = None) -> bool:
    """Ghi config.json nguyen tu (atomic replace); loi -> tra ve False."""
    path = path or CONFIG_JSON
    tmp_path = ""
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp_path = _unique_path(path + ".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
        return True
    except (OSError, TypeError, ValueError):
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False


def parse_zone(value):
    """Chuyen 'x0,y0,x1,y1' (list/tuple/chuoi, 0..1) -> tuple chuan hoa hoac None.

    Dao ngneu toa do nguoc va clamps ve [0,1]; vuong qua nho -> None.
    """
    if not value:
        return None
    if isinstance(value, (list, tuple)):
        parts = list(value)
    else:
        parts = str(value).split(",")
    if len(parts) != 4:
        return None
    try:
        x0, y0, x1, y1 = (float(p) for p in parts)
    except (TypeError, ValueError):
        return None
    x0 = min(max(x0, 0.0), 1.0)
    x1 = min(max(x1, 0.0), 1.0)
    y0 = min(max(y0, 0.0), 1.0)
    y1 = min(max(y1, 0.0), 1.0)
    if x0 > x1:
        x0, x1 = x1, x0
    if y0 > y1:
        y0, y1 = y1, y0
    if (x1 - x0) < ZONE_MIN_SIZE or (y1 - y0) < ZONE_MIN_SIZE:
        return None
    return (round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4))


def zone_to_pixels(zone, frame_w: int, frame_h: int):
    """Vung normalized (0..1) -> hcn pixel (x0,y0,x1,y1) trong frame, da kep bien."""
    x0, y0, x1, y1 = zone
    px0 = max(0, min(max(frame_w - 1, 0), int(round(x0 * frame_w))))
    py0 = max(0, min(max(frame_h - 1, 0), int(round(y0 * frame_h))))
    px1 = max(px0 + 1, min(frame_w, int(round(x1 * frame_w))))
    py1 = max(py0 + 1, min(frame_h, int(round(y1 * frame_h))))
    return (px0, py0, px1, py1)


def detection_center_in_zone(det, pxrect) -> bool:
    """Tam box detection (toa do pixel frame goc) nam trong vung pxrect?"""
    try:
        x, y, w, h = det["box"]
    except (KeyError, TypeError, ValueError):
        return False
    try:
        cx = float(x) + float(w) / 2.0
        cy = float(y) + float(h) / 2.0
    except (TypeError, ValueError):
        return False
    px0, py0, px1, py1 = pxrect
    return px0 <= cx <= px1 and py0 <= cy <= py1


def crop_to_zone(frame, pxrect):
    """Cat frame theo hcn pixel, an toan bien; tra ve ban roi (copy)."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = pxrect
    x0 = max(0, min(w - 1, int(x0)))
    y0 = max(0, min(h - 1, int(y0)))
    x1 = max(x0 + 1, min(w, int(x1)))
    y1 = max(y0 + 1, min(h, int(y1)))
    return frame[y0:y1, x0:x1].copy()


def shift_boxes_to_crop(detections, pxrect):
    """Tinh tien + clip box tu toa do frame goc sang toa do anh crop (de ve len crop).

    pxrect = (x0, y0, x1, y1) cua vung trong frame goc. Box khong giao vung -> bi loai.
    """
    x_off, y_off = int(pxrect[0]), int(pxrect[1])
    px0, py0, px1, py1 = int(pxrect[0]), int(pxrect[1]), int(pxrect[2]), int(pxrect[3])
    out = []
    for det in detections or []:
        try:
            x, y, w, h = det["box"]
            x, y, w, h = int(x), int(y), int(w), int(h)
        except (KeyError, TypeError, ValueError):
            continue
        ix0, iy0 = max(x, px0), max(y, py0)
        ix1, iy1 = min(x + w, px1), min(y + h, py1)
        nw, nh = ix1 - ix0, iy1 - iy0
        if nw <= 1 or nh <= 1:
            continue
        d2 = dict(det)
        d2["box"] = (ix0 - x_off, iy0 - y_off, nw, nh)
        out.append(d2)
    return out


def draw_zone_rect(frame, pxrect, color, thickness: int = 2, label: str = None):
    """Ve khung vung (va nhan) len frame; tra ve chinh frame."""
    if frame is None:
        return frame
    x0, y0, x1, y1 = [int(v) for v in pxrect]
    try:
        cv2.rectangle(frame, (x0, y0), (x1, y1), color, thickness)
    except Exception:
        return frame
    if label:
        ty = y0 - 6 if y0 - 6 > 16 else y0 + 18
        try:
            cv2.putText(frame, label, (x0 + 2, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(frame, label, (x0 + 2, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 1, cv2.LINE_AA)
        except Exception:
            pass
    return frame


def draw_caption(frame, line1: str, line2: str = ""):
    """Ve chu thich (UID / gio / huong) gan day du o day tren moi cua anh crop."""
    if frame is None:
        return frame
    h, w = frame.shape[:2]
    y1 = h - 10
    y2 = h - 30
    if line2:
        for (txt, yy) in ((line2, y2), (line1, y1)):
            cv2.putText(frame, txt, (8, yy), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(frame, txt, (8, yy), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    else:
        cv2.putText(frame, line1, (8, y1), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(frame, line1, (8, y1), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    return frame


def _unique_path(path: str) -> str:
    """Them hau to _1, _2... neu duong dan da ton tai."""
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    counter = 1
    while os.path.exists(f"{stem}_{counter}{ext}"):
        counter += 1
    return f"{stem}_{counter}{ext}"


def normalize_path_key(path: str) -> str:
    """Chuan hoa duong dan de so khop giua CSV va ban ghi (khong phan biet hoa/thuong tren Windows)."""
    try:
        return os.path.normcase(os.path.abspath(os.path.normpath(str(path).strip())))
    except (OSError, ValueError):
        return str(path).strip()


def ensure_csv_file(path: str = None) -> str:
    """Dam bao file CSV co header hop le, khong xoa lich su cu.

    - File chua co / rong: tao header UTF-8 co BOM (utf-8-sig).
    - Header hop le: giu nguyen.
    - Header thieu / loi: sao luu file cu thanh .bak_..., roi ghi lai
      header + toan bo du lieu cu (header UTF-8 BOM chi o dau file).
    """
    if path is None:
        path = HISTORY_CSV
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerow(CSV_HEADER)
        return "created"

    with open(path, "rb") as f:
        raw = f.read()
    header_ok = False
    try:
        with open(path, "r", newline="", encoding="utf-8-sig") as f:
            header_ok = next(csv.reader(f), []) == CSV_HEADER
    except (OSError, UnicodeDecodeError, csv.Error):
        header_ok = False
    # Ban cu tung append bang utf-8-sig co the sinh BOM o giua file
    inner = raw[len(codecs.BOM_UTF8):] if raw.startswith(codecs.BOM_UTF8) else raw
    has_inner_bom = codecs.BOM_UTF8 in inner
    if header_ok and not has_inner_bom:
        return "ok"

    backup_path = _unique_path(f"{path}.bak_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    shutil.copy2(path, backup_path)
    if header_ok:
        # Giu nguyen header + du lieu cu, chi bo cac BOM thua o giua file
        cleaned = raw.replace(codecs.BOM_UTF8, b"")
        tmp_path = _unique_path(path + ".tmp")
        try:
            with open(tmp_path, "wb") as f:
                f.write(codecs.BOM_UTF8 + cleaned)
            os.replace(tmp_path, path)
        except OSError:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            raise
        return "repaired"

    old_bytes = raw
    if old_bytes.startswith(codecs.BOM_UTF8):
        old_bytes = old_bytes[len(codecs.BOM_UTF8):]
    old_bytes = old_bytes.replace(codecs.BOM_UTF8, b"")
    # Header 5 cot ban cu: sau khi backup, thay header cu bang header 7 cot va giu nguyen du lieu
    first_line, sep, rest = old_bytes.partition(b"\n")
    try:
        first_fields = [field.strip() for field in first_line.decode("utf-8").rstrip("\r").split(",")]
    except UnicodeDecodeError:
        first_fields = None
    if sep and first_fields in LEGACY_CSV_HEADERS:
        old_bytes = rest
    if old_bytes and not old_bytes.endswith((b"\n", b"\r")):
        old_bytes += b"\r\n"
    header_bytes = (",".join(CSV_HEADER) + "\r\n").encode("utf-8")
    tmp_path = _unique_path(path + ".tmp")
    try:
        with open(tmp_path, "wb") as f:
            f.write(codecs.BOM_UTF8 + header_bytes + old_bytes)
        os.replace(tmp_path, path)
    except OSError:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
    return "repaired"


def ensure_storage():
    os.makedirs(DIR_ENTRY, exist_ok=True)
    os.makedirs(DIR_EXIT, exist_ok=True)
    ensure_csv_file(HISTORY_CSV)


def build_unique_image_path(folder: str, tag: str, uid: str, now: datetime = None) -> str:
    """Tao duong dan anh chua ton tai, ke ca cung UID trong cung giay."""
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    return _unique_path(os.path.join(folder, f"{stamp}_{tag}_{uid}.jpg"))


def format_timestamp(raw_ts: str) -> str:
    """Chuyen Unix timestamp tu Arduino sang chuoi ngay gio de doc."""
    try:
        ts_val = int(raw_ts)
        # Chi dung timestamp RTC neu hop le (tu nam 2020 tro di)
        if ts_val >= 1577836800:
            return datetime.fromtimestamp(ts_val).strftime("%d/%m/%Y %H:%M:%S")
    except (ValueError, OSError, OverflowError):
        pass
    return datetime.now().strftime("%d/%m/%Y %H:%M:%S")


def parse_serial_line(raw: str):
    """Parse 'CAM,ENTRY|EXIT,<UID>,<unix_timestamp>' -> (event, uid, time_str) | None."""
    if not raw:
        return None
    parts = raw.strip().split(",")
    if len(parts) < 4 or parts[0].strip().upper() != "CAM":
        return None
    ev_type = parts[1].strip().upper()
    uid = parts[2].strip().upper()
    ts_raw = parts[3].strip()
    if ev_type not in ("ENTRY", "EXIT") or not uid:
        return None
    return ev_type, uid, format_timestamp(ts_raw)


# ---------------- NHAN DIEN PHUONG TIEN (YOLOX-s COCO) ----------------
def resolve_model_path() -> str:
    """Model YOLOX: models/... canh file .py, hoac trong sys._MEIPASS khi dong goi PyInstaller."""
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(sys.executable))
        return os.path.join(base, MODEL_REL_PATH)
    return os.path.join(APP_DIR, MODEL_REL_PATH)


def clamp_detection_threshold(value) -> float:
    """Giu nguong tin cay trong khoang [0.10, 0.70]."""
    try:
        val = float(value)
    except (TypeError, ValueError):
        return DETECTION_CONF_DEFAULT
    return max(DETECTION_CONF_MIN, min(DETECTION_CONF_MAX, round(val, 2)))


def _yolox_anchors(input_size: int = DETECTION_INPUT_SIZE):
    """Tai tao grid + stride giong opencv_zoo/models/object_detection_yolox/yolox.py."""
    grids, expanded_strides = [], []
    for stride in (8, 16, 32):
        size = input_size // stride
        xv, yv = np.meshgrid(np.arange(size), np.arange(size))
        grid = np.stack((xv, yv), 2).reshape(1, -1, 2)
        grids.append(grid)
        expanded_strides.append(np.full((1, grid.shape[1], 1), stride, dtype=np.float32))
    return (
        np.concatenate(grids, 1).astype(np.float32),
        np.concatenate(expanded_strides, 1).astype(np.float32),
    )


def _nms_xywh(boxes, scores, iou_threshold: float):
    """Greedy NMS thuan Python (box dang x, y, w, h)."""
    order = sorted(range(len(boxes)), key=lambda i: scores[i], reverse=True)
    keep = []
    while order:
        i = order.pop(0)
        keep.append(i)
        bx, by, bw, bh = boxes[i]
        rest = []
        for j in order:
            x, y, w, h = boxes[j]
            ix1, iy1 = max(bx, x), max(by, y)
            ix2, iy2 = min(bx + bw, x + w), min(by + bh, y + h)
            inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
            union = bw * bh + w * h - inter
            iou = inter / union if union > 0 else 0.0
            if iou <= iou_threshold:
                rest.append(j)
        order = rest
    return keep


def decode_yolox_output(output, conf_threshold: float = DETECTION_CONF_DEFAULT,
                        nms_threshold: float = DETECTION_NMS_THRESHOLD,
                        input_size: int = DETECTION_INPUT_SIZE, original_size=None, ratio=None):
    """Giai ma output tho (1, 8400, 85) cua YOLOX-s COCO thanh list box phuong tien.

    Chi giu bicycle (1), car (2), motorcycle (3), bus (5), truck (7); cac lop khac
    (nguoi, cho, meo...) bi loai. Toa do box tra ve theo kich thuoc anh goc (x, y, w, h).
    """
    if np is None or output is None:
        return []
    dets = np.asarray(output, dtype=np.float32)
    if dets.ndim == 3:
        dets = dets[0]
    if dets.ndim != 2 or dets.shape[1] < 85:
        return []
    try:
        conf_threshold = float(conf_threshold)
    except (TypeError, ValueError):
        conf_threshold = DETECTION_CONF_DEFAULT
    grids, expanded_strides = _yolox_anchors(input_size)
    if dets.shape[0] != grids.shape[1]:
        return []

    xy = (dets[:, :2] + grids[0]) * expanded_strides[0]
    wh = np.exp(np.clip(dets[:, 2:4], -20.0, 20.0)) * expanded_strides[0]
    scores_all = dets[:, 4:5] * dets[:, 5:85]
    cls_ids = np.argmax(scores_all, axis=1)
    scores = scores_all[np.arange(scores_all.shape[0]), cls_ids]

    if ratio is None:
        if original_size and original_size[0] > 0 and original_size[1] > 0:
            orig_w, orig_h = original_size
            ratio = min(input_size / float(orig_h), input_size / float(orig_w))
        else:
            ratio = 1.0
    ratio = float(ratio) or 1.0

    boxes, box_scores, box_labels = [], [], []
    for idx in np.nonzero(scores >= conf_threshold)[0]:
        cls_id = int(cls_ids[idx])
        label = COCO_VEHICLE_CLASSES.get(cls_id)
        if label is None:
            continue
        cx, cy = float(xy[idx, 0]), float(xy[idx, 1])
        bw, bh = float(wh[idx, 0]), float(wh[idx, 1])
        x = (cx - bw / 2.0) / ratio
        y = (cy - bh / 2.0) / ratio
        w = bw / ratio
        h = bh / ratio
        if original_size and original_size[0] > 0 and original_size[1] > 0:
            orig_w, orig_h = original_size
            x1 = max(0.0, min(float(orig_w), x))
            y1 = max(0.0, min(float(orig_h), y))
            x2 = max(0.0, min(float(orig_w), x + w))
            y2 = max(0.0, min(float(orig_h), y + h))
            x, y, w, h = x1, y1, x2 - x1, y2 - y1
        if w <= 1.0 or h <= 1.0:
            continue
        boxes.append((x, y, w, h))
        box_scores.append(float(scores[idx]))
        box_labels.append((cls_id, label))
    if not boxes:
        return []

    keep = _nms_xywh(boxes, box_scores, float(nms_threshold))
    results = []
    for i in keep:
        x, y, w, h = boxes[i]
        cls_id, label = box_labels[i]
        results.append({
            "class_id": cls_id,
            "label": label,
            "score": round(float(box_scores[i]), 4),
            "box": (int(round(x)), int(round(y)), int(round(w)), int(round(h))),
        })
    return results


def _letterbox_yolox(frame_bgr, input_size: int = DETECTION_INPUT_SIZE):
    """BGR -> RGB, letterbox vuong (padding 114) giong demo OpenCV Zoo."""
    h, w = frame_bgr.shape[:2]
    ratio = min(input_size / float(h), input_size / float(w))
    new_w, new_h = max(1, int(w * ratio)), max(1, int(h * ratio))
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    resized = cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    padded = np.full((input_size, input_size, 3), 114.0, dtype=np.float32)
    padded[:new_h, :new_w] = resized
    return padded, ratio


def _frame_shape(frame):
    shape = getattr(frame, "shape", None)
    try:
        return (int(shape[0]), int(shape[1]))
    except (TypeError, IndexError, ValueError):
        return None


def draw_detections(frame, detections):
    """Ve khung + ten lop + do tin cay len frame (tra ve chinh frame)."""
    if frame is None or not detections:
        return frame
    for det in detections:
        try:
            x, y, w, h = [int(round(float(v))) for v in det.get("box", (0, 0, 0, 0))]
        except (TypeError, ValueError, AttributeError):
            continue
        if w <= 0 or h <= 0:
            continue
        label = str(det.get("label") or "?")
        try:
            score = float(det.get("score", 0.0))
        except (TypeError, ValueError):
            score = 0.0
        color = DETECTION_COLORS.get(label, (0, 255, 0))
        text = f"{vehicle_label_vi(label)} {score:.2f}"
        x2, y2 = x + w, y + h
        cv2.rectangle(frame, (x, y), (x2, y2), color, 2)
        ty = y - 6 if y - 6 > 16 else y + 18
        cv2.putText(frame, text, (x, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(frame, text, (x, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 1, cv2.LINE_AA)
    return frame


def summarize_detections(detections):
    """Vi du: 'Ô tô ×1, Xe máy ×2' hoac 'không thấy xe'."""
    counts = {}
    for det in detections or []:
        try:
            label = str(det.get("label") or "?")
        except AttributeError:
            continue
        counts[label] = counts.get(label, 0) + 1
    if not counts:
        return "không thấy xe"
    order = [c for c in ("car", "motorcycle", "bus", "truck", "bicycle") if c in counts]
    order += sorted(k for k in counts if k not in order)
    return ", ".join(f"{vehicle_label_vi(label)} ×{counts[label]}" for label in order)


def summarize_detection_status(snapshot):
    """Chuoi trang thai ngan gon cho UI tu snapshot cua DetectionService."""
    if not isinstance(snapshot, dict):
        return "Nhận diện: không khả dụng"
    if snapshot.get("load_error"):
        return "Nhận diện: không tải được mô hình (vẫn chụp ảnh bình thường)"
    if not snapshot.get("loaded"):
        return "Nhận diện: đang tải mô hình..."
    if not snapshot.get("enabled"):
        return "Nhận diện: tắt"
    dets = snapshot.get("detections") or []
    if not dets:
        return "Nhận diện: không thấy xe"
    return f"Nhận diện: {summarize_detections(dets)} (tổng {len(dets)})"


def format_vehicle_info(record):
    """Thong tin phuong tien de hien thi: 'Ô tô (0.87)' hoac '-' (CSV van luu 'car')."""
    if not isinstance(record, dict):
        return "-"
    vtype = str(record.get("vehicle_type") or "").strip()
    if not vtype:
        return "-"
    vtype_vi = vehicle_label_vi(vtype)
    conf = record.get("vehicle_confidence")
    try:
        if conf is not None and str(conf).strip() != "":
            return f"{vtype_vi} ({float(conf):.2f})"
    except (TypeError, ValueError):
        pass
    return vtype_vi


class VehicleDetector:
    """Wrapper cv2.dnn cho model YOLOX-s COCO ONNX (CPU)."""

    def __init__(self, model_path=None):
        if np is None:
            raise RuntimeError("Thiếu numpy")
        self.model_path = model_path or resolve_model_path()
        if not os.path.exists(self.model_path):
            raise FileNotFoundError(self.model_path)
        if hasattr(cv2, "dnn") and hasattr(cv2.dnn, "readNetFromONNX"):
            self.net = cv2.dnn.readNetFromONNX(self.model_path)
        else:
            self.net = cv2.dnn.readNet(self.model_path)
        self._lock = threading.Lock()

    def detect(self, frame, conf_threshold: float = DETECTION_CONF_DEFAULT):
        if frame is None:
            raise ValueError("Khung hình trống")
        padded, ratio = _letterbox_yolox(frame)
        blob = np.transpose(padded, (2, 0, 1))[np.newaxis, ...].astype(np.float32)
        with self._lock:
            self.net.setInput(blob)
            outs = self.net.forward(self.net.getUnconnectedOutLayersNames())
        if not outs:
            return []
        shape = _frame_shape(frame) or (0, 0)
        return decode_yolox_output(
            outs[0], conf_threshold, DETECTION_NMS_THRESHOLD, DETECTION_INPUT_SIZE,
            original_size=(shape[1], shape[0]), ratio=ratio,
        )


class DetectionService:
    """Tai model + chay nhan dien o thread nen de vong lap Tkinter khong bi treo."""

    def __init__(self, model_path=None, enabled: bool = True, threshold: float = DETECTION_CONF_DEFAULT):
        self.model_path = model_path if model_path is not None else resolve_model_path()
        self.enabled = bool(enabled)
        self.threshold = clamp_detection_threshold(threshold)
        self.detector = None
        self.loaded = False
        self.load_error = None
        self.infer_error = None
        self._lock = threading.Lock()
        self._frame = None
        self._frame_shape = None
        self._frame_seq = 0
        self._last_seq = 0
        self._detections = []
        self._result_shape = None
        self._stop_evt = threading.Event()
        self._wake = threading.Event()
        self._thread = None

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._worker_loop, name="nhan-dien-xe", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0):
        self._stop_evt.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout)
        self._thread = None

    def set_enabled(self, enabled):
        with self._lock:
            self.enabled = bool(enabled)
            if not self.enabled:
                self._detections = []
        self._wake.set()

    def set_threshold(self, value):
        with self._lock:
            self.threshold = clamp_detection_threshold(value)

    def submit_frame(self, frame):
        if frame is None:
            return
        with self._lock:
            self._frame = frame.copy() if hasattr(frame, "copy") else frame
            self._frame_shape = _frame_shape(frame)
            self._frame_seq += 1
        self._wake.set()

    def _load_detector(self):
        return VehicleDetector(self.model_path)

    def _worker_loop(self):
        try:
            detector = self._load_detector()
        except Exception as exc:
            with self._lock:
                self.load_error = f"{type(exc).__name__}: {exc}"
                self.loaded = False
            return
        with self._lock:
            self.detector = detector
            self.loaded = True
            self.load_error = None
        while not self._stop_evt.is_set():
            self._wake.wait(0.05)
            self._wake.clear()
            if self._stop_evt.is_set():
                break
            with self._lock:
                if not self.enabled:
                    self._detections = []
                    self._result_shape = self._frame_shape
                    self._last_seq = self._frame_seq
                    continue
                if self._frame is None or self._frame_seq == self._last_seq:
                    continue
                frame = self._frame
                shape = self._frame_shape
                threshold = self.threshold
                self._last_seq = self._frame_seq
            try:
                dets = detector.detect(frame, threshold)
                err = None
            except Exception as exc:
                dets = []
                err = f"{type(exc).__name__}: {exc}"
            with self._lock:
                self._detections = dets if isinstance(dets, list) else []
                self._result_shape = shape
                self.infer_error = err

    def snapshot(self):
        with self._lock:
            return {
                "loaded": self.loaded,
                "enabled": self.enabled,
                "load_error": self.load_error,
                "infer_error": self.infer_error,
                "detections": [dict(d) for d in self._detections],
                "shape": self._result_shape,
            }

    def detect_now(self, frame, threshold=None):
        """Nhan dien dong bo cho anh su kien; moi loi -> tra ve [] (khong lam hong viec luu anh)."""
        if frame is None:
            return []
        with self._lock:
            detector = self.detector
            thr = self.threshold if threshold is None else clamp_detection_threshold(threshold)
        if detector is None:
            return []
        try:
            dets = detector.detect(frame, thr)
            return dets if isinstance(dets, list) else []
        except Exception as exc:
            with self._lock:
                self.infer_error = f"{type(exc).__name__}: {exc}"
            return []


class CameraCaptureService:
    """Mo camera + doc frame trong thread nen; khong bao gio goi Tk API.

    - start(source, mode): tao phien moi (generation tang) va bao hieu phien cu dung.
    - snapshot(): ban sao frame moi nhat + trang thai (thread-safe).
    - stop(): chi bao hieu dung, tra ve ngay (khong join/release tren Tk thread).
    """

    def __init__(self, capture_factory=None, open_timeout_ms: int = CAMERA_OPEN_TIMEOUT_MS,
                 read_timeout_ms: int = CAMERA_READ_TIMEOUT_MS):
        self._capture_factory = capture_factory
        self._open_timeout_ms = int(open_timeout_ms)
        self._read_timeout_ms = int(read_timeout_ms)
        self._lock = threading.Lock()
        self._state = CAMERA_STATE_STOPPED
        self._error = ""
        self._mode = ""
        self._frame = None
        self._frame_seq = 0
        self._generation = 0
        self._workers = []  # [(generation, thread, stop_event)]

    def _prune_workers_locked(self):
        self._workers = [w for w in self._workers if w[1].is_alive()]

    def _any_alive_locked(self) -> bool:
        return any(w[1].is_alive() for w in self._workers)

    def _others_alive_locked(self) -> bool:
        current = threading.current_thread()
        return any(w[1].is_alive() and w[1] is not current for w in self._workers)

    def start(self, source, mode: str = "") -> bool:
        """Mo phien camera moi. Tra ve False neu da co 2 worker cu chua dong xong."""
        with self._lock:
            self._prune_workers_locked()
            alive = list(self._workers)
            for _gen, _th, ev in alive:
                ev.set()  # bao hieu moi phien cu dung
            if len(alive) >= CAMERA_MAX_WORKERS:
                self._state = CAMERA_STATE_STOPPING
                self._error = "Camera trước chưa đóng xong - vui lòng thử lại sau vài giây."
                self._frame = None
                return False
            self._generation += 1
            gen = self._generation
            ev = threading.Event()
            self._state = CAMERA_STATE_OPENING
            self._error = ""
            self._mode = mode or str(source)
            self._frame = None
            thread = threading.Thread(
                target=self._worker, args=(gen, source, mode, ev),
                name=f"camera-worker-{gen}", daemon=True,
            )
            self._workers.append((gen, thread, ev))
            thread.start()
            return True

    def stop(self) -> bool:
        """Bao hieu dung camera; khong cho thread/doc/release tren Tk thread."""
        with self._lock:
            self._prune_workers_locked()
            alive = list(self._workers)
            for _gen, _th, ev in alive:
                ev.set()
            self._generation += 1  # vo hieu hoa moi frame den muon tu phien cu
            self._frame = None
            self._error = ""
            self._state = CAMERA_STATE_STOPPING if alive else CAMERA_STATE_STOPPED
            return True

    def snapshot(self):
        """Tra ve ban sao du lieu an toan cho Tk thread: state/error/mode/frame/frame_seq/generation/active."""
        with self._lock:
            self._prune_workers_locked()
            if self._state == CAMERA_STATE_STOPPING and not self._any_alive_locked():
                self._state = CAMERA_STATE_STOPPED
            frame = None
            if self._frame is not None:
                frame = self._frame.copy() if hasattr(self._frame, "copy") else self._frame
            return {
                "state": self._state,
                "error": self._error,
                "mode": self._mode,
                "frame": frame,
                "frame_seq": self._frame_seq,
                "generation": self._generation,
                "active": self._any_alive_locked(),
            }

    def _open_capture(self, source):
        """Mo VideoCapture; voi URL thu dat timeout FFmpeg (open/read) neu backend ho tro, fallback mo thuong."""
        factory = self._capture_factory or cv2.VideoCapture
        is_url = isinstance(source, str) and ("://" in source)
        if not is_url:
            return factory(source)
        cap_open = getattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC", None)
        cap_read = getattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC", None)
        if cap_open is not None and cap_read is not None:
            params = [cap_open, self._open_timeout_ms, cap_read, self._read_timeout_ms]
            candidates = []
            cap_ffmpeg = getattr(cv2, "CAP_FFMPEG", None)
            if cap_ffmpeg is not None:
                candidates.append((source, cap_ffmpeg, params))
            candidates.append((source, params))
            for args in candidates:
                try:
                    return factory(*args)
                except TypeError:
                    continue
                except Exception:
                    break
        return factory(source)

    @staticmethod
    def _is_opened(capture) -> bool:
        try:
            return bool(capture.isOpened())
        except Exception:
            return False

    def _finish_worker(self, gen: int, failure: str, stop_evt: threading.Event):
        with self._lock:
            if gen == self._generation:
                if failure and not stop_evt.is_set():
                    self._state = CAMERA_STATE_ERROR
                    self._error = failure
                    self._frame = None
                elif self._state != CAMERA_STATE_ERROR:
                    self._state = CAMERA_STATE_STOPPED
            elif self._state == CAMERA_STATE_STOPPING and not self._others_alive_locked():
                self._state = CAMERA_STATE_STOPPED

    def _worker(self, gen: int, source, mode: str, stop_evt: threading.Event):
        capture = None
        failure = ""
        label = mode or str(source)
        try:
            try:
                capture = self._open_capture(source)
            except Exception as exc:
                failure = f"Không mở được {label}: {exc}"
            if capture is None or not self._is_opened(capture):
                if not failure:
                    failure = (
                        f"Không mở được {label}. Kiểm tra lại dây cáp / ứng dụng Iriun / ứng dụng DroidCam / link Wi-Fi."
                    )
                return
            with self._lock:
                if gen != self._generation or stop_evt.is_set():
                    return
                self._state = CAMERA_STATE_STREAMING
                self._error = ""
            failures = 0
            while not stop_evt.is_set():
                with self._lock:
                    if gen != self._generation:
                        break
                try:
                    ret, frame = capture.read()
                except Exception as exc:
                    if not stop_evt.is_set():
                        failure = f"Lỗi đọc camera ({label}): {exc}"
                    break
                if stop_evt.is_set():
                    break
                with self._lock:
                    if gen != self._generation:
                        break
                if not ret or frame is None:
                    failures += 1
                    if failures >= CAMERA_MAX_READ_FAILURES:
                        failure = (
                            f"Camera không trả về hình ảnh ({label}) - mất kết nối hoặc nguồn đã dừng."
                        )
                        break
                    stop_evt.wait(CAMERA_READ_BACKOFF_SEC)  # tranh busy-spin khi nguon tra ve rong
                    continue
                failures = 0
                with self._lock:
                    if gen == self._generation and not stop_evt.is_set():
                        self._frame = frame.copy() if hasattr(frame, "copy") else frame
                        self._frame_seq += 1
                        self._state = CAMERA_STATE_STREAMING
                    else:
                        break
        except Exception as exc:
            if not stop_evt.is_set():
                failure = f"Lỗi camera ({label}): {type(exc).__name__}: {exc}"
        finally:
            if capture is not None:
                try:
                    capture.release()
                except Exception:
                    pass
            self._finish_worker(gen, failure, stop_evt)


class ParkingWebcamApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"Ứng dụng Webcam Quản lý Gửi xe - Nhóm 6 (v{APP_VERSION})")
        self.root.geometry("1120x740")
        self.root.minsize(960, 640)
        self.root.configure(bg="#F3F4F6")
        self._apply_window_icon()

        ensure_storage()

        # Trang thai Camera & Serial
        self.camera_service = CameraCaptureService()
        self.phone_cam_server = None
        self._active_cam_kind = "capture"  # "capture" | "phone_qr"
        self._qr_window = None
        self._tk_qr_img = None
        self._cam_ui_state = None
        self._cam_ui_error = ""
        self.current_frame = None
        self.frame_lock = threading.Lock()
        self.serial_conn = None
        self.serial_running = False
        self.serial_stop = threading.Event()
        self.event_queue = queue.Queue()
        self.closing = False

        # Cau hinh vung chup + tuy chon (doc tu config.json, luu lai khi doi)
        self.config = load_config()
        cfg_zones = self.config.get("zones")
        if not isinstance(cfg_zones, dict):
            cfg_zones = {}
        self._zones = {
            "entry": parse_zone(cfg_zones.get("entry")),
            "exit": parse_zone(cfg_zones.get("exit")),
        }
        self.zone_edit_mode = False
        self._zone_drag_start = None
        self._zone_drag_current = None
        self._live_disp = None  # (x, y, w, h) anh live gan nhat tren canvas

        # Nhan dien phuong tien (YOLOX-s COCO) - model duoc tai o thread nen
        self.mirror_enabled_var = tk.BooleanVar(value=bool(self.config.get("mirror_enabled", False)))
        self.save_panorama_var = tk.BooleanVar(value=bool(self.config.get("save_panorama", False)))
        self.detection_enabled_var = tk.BooleanVar(value=True)
        self.detection_threshold_var = tk.DoubleVar(value=DETECTION_CONF_DEFAULT)
        self.detection_service = DetectionService()

        # Du lieu lich su anh
        self.entry_records = []  # [{"uid", "card_type", "time", "path"}]
        self.exit_records = []
        self.entry_idx = -1
        self.exit_idx = -1
        self.parked_uids = set()
        self.test_counter = 1
        self.history_load_error = None

        # Giu tham chieu anh Tkinter de khong bi garbage-collect
        self.tk_live_img = None
        self.tk_entry_img = None
        self.tk_exit_img = None

        self._build_ui()
        self.detection_service.start()
        self._load_history()
        self._refresh_com_ports()

        # Khoi chay mac dinh Camera 0 (webcam laptop)
        self.root.after(200, self.start_camera)
        self.root.after(30, self._update_live_frame)
        self.root.after(100, self._process_event_queue)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------------- GIAO DIEN ----------------
    def _apply_window_icon(self):
        """Gan icon ung dung cho cua so (ico, fallback png); loi icon khong duoc chan app."""
        self._icon_photo_ref = None
        ico_path = resolve_icon_path(".ico")
        try:
            if os.path.exists(ico_path):
                self.root.iconbitmap(default=ico_path)
                return
        except Exception:
            pass
        png_path = resolve_icon_path(".png")
        try:
            if os.path.exists(png_path):
                photo = ImageTk.PhotoImage(Image.open(png_path))
                self.root.iconphoto(True, photo)
                self._icon_photo_ref = photo
        except Exception:
            pass

    def _build_ui(self):
        # 1. Thanh dieu khien tren cung
        top = tk.Frame(self.root, bg="#1F2937", padx=10, pady=8)
        top.pack(fill=tk.X)

        # Cum Arduino COM
        tk.Label(top, text="Arduino:", bg="#1F2937", fg="#E5E7EB", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        self.com_var = tk.StringVar()
        self.com_combo = ttk.Combobox(top, textvariable=self.com_var, width=10, state="readonly")
        self.com_combo.pack(side=tk.LEFT, padx=(4, 4))

        tk.Button(
            top, text="↻", command=self._refresh_com_ports, bg="#374151", fg="white",
            relief=tk.FLAT, width=3, cursor="hand2"
        ).pack(side=tk.LEFT, padx=(0, 4))

        self.btn_serial = tk.Button(
            top, text="Kết nối mạch", command=self.toggle_serial, bg="#2563EB", fg="white",
            font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=10, cursor="hand2"
        )
        self.btn_serial.pack(side=tk.LEFT, padx=(0, 14))

        # Cum Camera (Laptop/USB hoac Link dien thoai Wi-Fi)
        tk.Label(top, text="Camera:", bg="#1F2937", fg="#E5E7EB", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        self.cam_mode_var = tk.StringVar(value="Camera 0 (tích hợp)")
        self.cam_combo = ttk.Combobox(
            top,
            textvariable=self.cam_mode_var,
            values=[
                "Camera 0 (tích hợp)",
                "Camera 1 (USB / điện thoại)",
                "Camera 2 (USB / điện thoại)",
                "Điện thoại (QR)",
                "Điện thoại (Wi-Fi)",
            ],
            width=22,
            state="readonly",
        )
        self.cam_combo.pack(side=tk.LEFT, padx=(4, 4))
        self.cam_combo.bind("<<ComboboxSelected>>", self._on_cam_mode_change)

        self.wifi_url_var = tk.StringVar(value="http://192.168.1.x:8080/video")
        self.wifi_entry = tk.Entry(top, textvariable=self.wifi_url_var, width=22, font=("Segoe UI", 9))
        self.wifi_entry.configure(state=tk.DISABLED)
        self.wifi_entry.pack(side=tk.LEFT, padx=(0, 4))

        self.btn_camera = tk.Button(
            top, text="Bật camera", command=self._toggle_camera, bg="#059669", fg="white",
            font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=10, cursor="hand2"
        )
        self.btn_camera.pack(side=tk.LEFT, padx=(0, 4))

        self.btn_qr = tk.Button(
            top, text="Mã QR", command=self._open_phone_qr, bg="#7C3AED", fg="white",
            font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=8, cursor="hand2"
        )
        self.btn_qr.pack(side=tk.LEFT, padx=(0, 12))

        # Ben phai thanh tren cung: Nut Test + So xe
        self.slot_label = tk.Label(
            top, text=f"Xe: 0/{MAX_PARKING_SLOTS}", bg="#374151", fg="#FBBF24",
            font=("Segoe UI", 9, "bold"), padx=10, pady=3
        )
        self.slot_label.pack(side=tk.RIGHT)

        tk.Button(
            top, text="Thử RA", command=lambda: self.simulate_event(False), bg="#D97706", fg="white",
            font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=8, cursor="hand2"
        ).pack(side=tk.RIGHT, padx=(4, 8))

        tk.Button(
            top, text="Thử VÀO", command=lambda: self.simulate_event(True), bg="#0284C7", fg="white",
            font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=8, cursor="hand2"
        ).pack(side=tk.RIGHT, padx=(4, 0))

        self.btn_refresh = tk.Button(
            top, text="Làm mới", command=self.refresh_all, bg="#4B5563", fg="white",
            font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=10, cursor="hand2"
        )
        self.btn_refresh.pack(side=tk.RIGHT, padx=(4, 0))

        # Thanh trang thai nho
        self.status_var = tk.StringVar(value="Sẵn sàng. Chưa kết nối Arduino (có thể bấm Thử VÀO / Thử RA).")
        status_bar = tk.Label(
            self.root, textvariable=self.status_var, bg="#E5E7EB", fg="#111827",
            anchor=tk.W, padx=12, pady=4, font=("Segoe UI", 9)
        )
        status_bar.pack(fill=tk.X)

        # 2. Vung noi dung chinh: 3 phan (Tren giua + Duoi trai + Duoi phai)
        main = tk.Frame(self.root, bg="#F3F4F6", padx=12, pady=10)
        main.pack(fill=tk.BOTH, expand=True)
        main.rowconfigure(0, weight=5)
        main.rowconfigure(1, weight=4)
        main.columnconfigure(0, weight=1)
        main.columnconfigure(1, weight=1)

        # PHAN 1: TREN GIUA - CAMERA TRUC TIEP
        cam_card = tk.Frame(main, bg="white", bd=1, relief=tk.SOLID, padx=10, pady=8)
        cam_card.grid(row=0, column=0, columnspan=2, sticky="nsew", pady=(0, 10))
        tk.Label(
            cam_card, text="CAMERA TRỰC TIẾP", bg="white", fg="#111827",
            font=("Segoe UI", 10, "bold")
        ).pack(anchor=tk.CENTER, pady=(0, 6))

        # Thanh dieu khien nhan dien phuong tien (YOLOX-s COCO)
        det_bar = tk.Frame(cam_card, bg="white")
        det_bar.pack(fill=tk.X, pady=(0, 4))
        tk.Checkbutton(
            det_bar, text="Nhận diện phương tiện", variable=self.detection_enabled_var,
            command=self._on_detection_toggle, bg="white", activebackground="white",
            font=("Segoe UI", 9), cursor="hand2"
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            det_bar, text="Lật ngang ảnh camera", variable=self.mirror_enabled_var,
            command=self._on_mirror_toggle, bg="white", activebackground="white",
            font=("Segoe UI", 9), cursor="hand2"
        ).pack(side=tk.LEFT, padx=(12, 0))
        tk.Label(
            det_bar, text="Ngưỡng tin cậy:", bg="white", fg="#374151", font=("Segoe UI", 9)
        ).pack(side=tk.LEFT, padx=(12, 2))
        self.detect_threshold_scale = tk.Scale(
            det_bar, from_=DETECTION_CONF_MIN, to=DETECTION_CONF_MAX, resolution=0.05,
            orient=tk.HORIZONTAL, length=130, showvalue=True,
            variable=self.detection_threshold_var, command=self._on_threshold_change,
            bg="white", highlightthickness=0, font=("Segoe UI", 8), cursor="hand2"
        )
        self.detect_threshold_scale.pack(side=tk.LEFT)
        self.detect_summary_var = tk.StringVar(value="Nhận diện: đang tải mô hình...")
        tk.Label(
            det_bar, textvariable=self.detect_summary_var, bg="white", fg="#111827",
            font=("Segoe UI", 9, "bold")
        ).pack(side=tk.LEFT, padx=(12, 0))

        # Thanh dieu khien chia vung chup (ROI)
        zone_bar = tk.Frame(cam_card, bg="white")
        zone_bar.pack(fill=tk.X, pady=(0, 4))
        self.btn_zone = tk.Button(
            zone_bar, text="Vùng chụp", command=self._toggle_zone_edit,
            bg="#7C3AED", fg="white", font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=10, cursor="hand2"
        )
        self.btn_zone.pack(side=tk.LEFT)
        self.zone_target_var = tk.StringVar(value="entry")
        self._zone_radio_entry = tk.Radiobutton(
            zone_bar, text="Vùng VÀO", variable=self.zone_target_var, value="entry",
            bg="white", activebackground="white", font=("Segoe UI", 9), cursor="hand2"
        )
        self._zone_radio_entry.pack(side=tk.LEFT, padx=(10, 0))
        self._zone_radio_exit = tk.Radiobutton(
            zone_bar, text="Vùng RA", variable=self.zone_target_var, value="exit",
            bg="white", activebackground="white", font=("Segoe UI", 9), cursor="hand2"
        )
        self._zone_radio_exit.pack(side=tk.LEFT, padx=(4, 0))
        tk.Checkbutton(
            zone_bar, text="Lưu kèm ảnh toàn cảnh", variable=self.save_panorama_var,
            command=self._on_save_panorama_toggle, bg="white", activebackground="white",
            font=("Segoe UI", 9), cursor="hand2"
        ).pack(side=tk.LEFT, padx=(14, 0))
        self.zone_hint_var = tk.StringVar(value="Bấm 'Vùng chụp' để khoanh vùng vào/ra trên camera.")
        tk.Label(
            zone_bar, textvariable=self.zone_hint_var, bg="white", fg="#6B7280", font=("Segoe UI", 9)
        ).pack(side=tk.LEFT, padx=(12, 0))

        self.live_canvas = tk.Label(cam_card, bg="#111827", text="Đang mở camera...", fg="#9CA3AF")
        self.live_canvas.pack(fill=tk.BOTH, expand=True)
        self.live_canvas.bind("<ButtonPress-1>", self._on_zone_press)
        self.live_canvas.bind("<B1-Motion>", self._on_zone_drag)
        self.live_canvas.bind("<ButtonRelease-1>", self._on_zone_release)
        self.live_canvas.bind("<ButtonPress-3>", self._on_zone_clear)

        # PHAN 2: DUOI TRAI - XE DI VAO
        entry_card = tk.Frame(main, bg="white", bd=1, relief=tk.SOLID, padx=10, pady=8)
        entry_card.grid(row=1, column=0, sticky="nsew", padx=(0, 6))

        header_in = tk.Frame(entry_card, bg="white")
        header_in.pack(fill=tk.X, pady=(0, 4))
        tk.Label(
            header_in, text="ẢNH XE ĐI VÀO", bg="white", fg="#059669",
            font=("Segoe UI", 10, "bold")
        ).pack(side=tk.LEFT)
        tk.Label(
            header_in, text="Bấm < > để xem lại", bg="white", fg="#6B7280", font=("Segoe UI", 8)
        ).pack(side=tk.LEFT, padx=(8, 0))
        tk.Button(
            header_in, text="Mở thư mục", command=lambda: self._open_folder(DIR_ENTRY),
            bg="#F3F4F6", fg="#374151", relief=tk.FLAT, font=("Segoe UI", 8), cursor="hand2"
        ).pack(side=tk.RIGHT)

        self.entry_img_label = tk.Label(
            entry_card, bg="#111827", text="Chưa có ảnh xe vào", fg="#9CA3AF", height=11
        )
        self.entry_img_label.pack(fill=tk.BOTH, expand=True)

        self.entry_info_var = tk.StringVar(value=ENTRY_INFO_DEFAULT)
        tk.Label(
            entry_card, textvariable=self.entry_info_var, bg="white", fg="#111827",
            font=("Segoe UI", 9), pady=4
        ).pack(fill=tk.X)

        nav_in = tk.Frame(entry_card, bg="white")
        nav_in.pack(fill=tk.X)
        tk.Button(nav_in, text="<", width=4, command=lambda: self._step_entry(-1)).pack(side=tk.LEFT)
        self.entry_counter_var = tk.StringVar(value="0 / 0")
        tk.Label(nav_in, textvariable=self.entry_counter_var, bg="white", font=("Segoe UI", 9)).pack(
            side=tk.LEFT, expand=True
        )
        tk.Button(nav_in, text=">", width=4, command=lambda: self._step_entry(1)).pack(side=tk.RIGHT)
        tk.Button(
            nav_in, text="Xóa ảnh", command=self._delete_entry_image, bg="#DC2626", fg="white",
            font=("Segoe UI", 8, "bold"), relief=tk.FLAT, padx=8, cursor="hand2"
        ).pack(side=tk.RIGHT, padx=(0, 6))

        # PHAN 3: DUOI PHAI - XE DI RA
        exit_card = tk.Frame(main, bg="white", bd=1, relief=tk.SOLID, padx=10, pady=8)
        exit_card.grid(row=1, column=1, sticky="nsew", padx=(6, 0))

        header_out = tk.Frame(exit_card, bg="white")
        header_out.pack(fill=tk.X, pady=(0, 4))
        tk.Label(
            header_out, text="ẢNH XE ĐI RA", bg="white", fg="#D97706",
            font=("Segoe UI", 10, "bold")
        ).pack(side=tk.LEFT)
        tk.Label(
            header_out, text="Bấm < > để xem lại", bg="white", fg="#6B7280", font=("Segoe UI", 8)
        ).pack(side=tk.LEFT, padx=(8, 0))
        tk.Button(
            header_out, text="Mở thư mục", command=lambda: self._open_folder(DIR_EXIT),
            bg="#F3F4F6", fg="#374151", relief=tk.FLAT, font=("Segoe UI", 8), cursor="hand2"
        ).pack(side=tk.RIGHT)

        self.exit_img_label = tk.Label(
            exit_card, bg="#111827", text="Chưa có ảnh xe ra", fg="#9CA3AF", height=11
        )
        self.exit_img_label.pack(fill=tk.BOTH, expand=True)

        self.exit_info_var = tk.StringVar(value=EXIT_INFO_DEFAULT)
        tk.Label(
            exit_card, textvariable=self.exit_info_var, bg="white", fg="#111827",
            font=("Segoe UI", 9), pady=4
        ).pack(fill=tk.X)

        nav_out = tk.Frame(exit_card, bg="white")
        nav_out.pack(fill=tk.X)
        tk.Button(nav_out, text="<", width=4, command=lambda: self._step_exit(-1)).pack(side=tk.LEFT)
        self.exit_counter_var = tk.StringVar(value="0 / 0")
        tk.Label(nav_out, textvariable=self.exit_counter_var, bg="white", font=("Segoe UI", 9)).pack(
            side=tk.LEFT, expand=True
        )
        tk.Button(nav_out, text=">", width=4, command=lambda: self._step_exit(1)).pack(side=tk.RIGHT)
        tk.Button(
            nav_out, text="Xóa ảnh", command=self._delete_exit_image, bg="#DC2626", fg="white",
            font=("Segoe UI", 8, "bold"), relief=tk.FLAT, padx=8, cursor="hand2"
        ).pack(side=tk.RIGHT, padx=(0, 6))

    # ---------------- DIEU KHIEN NHAN DIEN ----------------
    def _update_detection_ui(self, snapshot):
        var = getattr(self, "detect_summary_var", None)
        if var is not None:
            var.set(summarize_detection_status(snapshot))

    def _on_detection_toggle(self):
        service = getattr(self, "detection_service", None)
        enabled = bool(self.detection_enabled_var.get())
        if service is not None:
            service.set_enabled(enabled)
            self._update_detection_ui(service.snapshot())
        else:
            self._update_detection_ui({"loaded": True, "enabled": enabled, "detections": []})

    def _on_mirror_toggle(self):
        enabled = bool(self.mirror_enabled_var.get())
        # Vung luu theo khong gian hien thi; lat khung hinh thi dao truc x cua vung
        # de van bam dung lan vat ly (tat->bat->tat thi dao 2 lan = nguyen vi tri).
        self._flip_zones_x()
        self._persist_config()
        self.status_var.set(
            "Đã bật lật ngang ảnh camera." if enabled else "Đã tắt lật ngang ảnh camera."
        )

    def _flip_zones_x(self):
        """Dao truc x cua ca 2 vung (normalized) theo chieu lat ngang khung hinh."""
        zones = getattr(self, "_zones", None)
        if not zones:
            return
        for key in ("entry", "exit"):
            z = zones.get(key)
            if z:
                x0, y0, x1, y1 = z
                zones[key] = parse_zone((1.0 - x1, y0, 1.0 - x0, y1)) or z

    def _on_threshold_change(self, value):
        service = getattr(self, "detection_service", None)
        if service is not None:
            service.set_threshold(value)

    # ---------------- CHIA VUNG CHUP ----------------
    def _persist_config(self):
        """Ghi zones + save_panorama + mirror_enabled ra config.json (best-effort)."""
        cfg = self.config if isinstance(self.config, dict) else {}
        cfg["zones"] = {k: (list(v) if v else "") for k, v in self._zones.items()}
        try:
            cfg["save_panorama"] = bool(self.save_panorama_var.get())
            cfg["mirror_enabled"] = bool(self.mirror_enabled_var.get())
        except Exception:
            pass
        self.config = cfg
        save_config(cfg)

    def _toggle_zone_edit(self):
        self.zone_edit_mode = not self.zone_edit_mode
        if self.zone_edit_mode:
            self.btn_zone.configure(text="Xong", bg="#059669")
            self.zone_hint_var.set("Kéo chuột để vẽ vùng đang chọn · Chuột phải để xoá vùng.")
            self.status_var.set("Chế độ vẽ vùng: kéo chuột trên camera để khoanh Vùng VÀO / Vùng RA.")
        else:
            self._zone_drag_start = None
            self._zone_drag_current = None
            self.btn_zone.configure(text="Vùng chụp", bg="#7C3AED")
            self.zone_hint_var.set("Bấm 'Vùng chụp' để khoanh vùng vào/ra trên camera.")
            self.status_var.set("Đã tắt chế độ vẽ vùng.")
        self._persist_config()

    def _on_save_panorama_toggle(self):
        self._persist_config()
        self.status_var.set(
            "Sẽ lưu kèm ảnh toàn cảnh cả frame." if self.save_panorama_var.get()
            else "Chỉ lưu ảnh cắt theo vùng."
        )

    def _canvas_to_norm(self, cx: int, cy: int):
        """Toa do chuot tren live_canvas -> normalized (0..1) theo anh live dang ve."""
        rect = getattr(self, "_live_disp", None)
        if not rect:
            return None
        dx, dy, dw, dh = rect
        if dw <= 0 or dh <= 0:
            return None
        nx = (cx - dx) / float(dw)
        ny = (cy - dy) / float(dh)
        return (min(max(nx, 0.0), 1.0), min(max(ny, 0.0), 1.0))

    def _on_zone_press(self, event):
        if not getattr(self, "zone_edit_mode", False):
            return
        norm = self._canvas_to_norm(event.x, event.y)
        if norm is None:
            return
        self._zone_drag_start = norm
        self._zone_drag_current = norm

    def _on_zone_drag(self, event):
        if not getattr(self, "zone_edit_mode", False) or self._zone_drag_start is None:
            return
        norm = self._canvas_to_norm(event.x, event.y)
        if norm is not None:
            self._zone_drag_current = norm

    def _on_zone_release(self, event):
        if not getattr(self, "zone_edit_mode", False) or self._zone_drag_start is None:
            return
        norm = self._canvas_to_norm(event.x, event.y)
        start = self._zone_drag_start
        self._zone_drag_start = None
        self._zone_drag_current = None
        if norm is None:
            return
        zone = parse_zone((start[0], start[1], norm[0], norm[1]))
        target = self.zone_target_var.get() if hasattr(self, "zone_target_var") else "entry"
        if zone:
            self._zones[target] = zone
            self._persist_config()
            name_vi = "VÀO" if target == "entry" else "RA"
            self.status_var.set(f"Đã lưu Vùng {name_vi}. Bấm 'Xong' để thoát chế độ vẽ.")

    def _on_zone_clear(self, event):
        if not getattr(self, "zone_edit_mode", False):
            return
        target = self.zone_target_var.get() if hasattr(self, "zone_target_var") else "entry"
        if self._zones.get(target):
            self._zones[target] = None
            self._persist_config()
            name_vi = "VÀO" if target == "entry" else "RA"
            self.status_var.set(f"Đã xoá Vùng {name_vi}.")

    def _get_zone(self, is_entry: bool):
        """Lay vung normalized cho su kien; None neu chua ve."""
        return self._zones.get("entry" if is_entry else "exit") if getattr(self, "_zones", None) else None

    def _save_panorama_enabled(self) -> bool:
        var = getattr(self, "save_panorama_var", None)
        try:
            return bool(var.get()) if var is not None else False
        except Exception:
            return False

    def _draw_zones_on_frame(self, frame):
        """Ve khung 2 vung len ban copy frame de hien live view (khong ghi len current_frame)."""
        if frame is None:
            return frame
        zones = getattr(self, "_zones", None)
        if not zones:
            return frame
        shape = _frame_shape(frame)
        if not shape:
            return frame
        fh, fw = shape
        out = frame.copy() if hasattr(frame, "copy") else frame
        for key in ("entry", "exit"):
            zone = zones.get(key)
            if not zone:
                continue
            px = zone_to_pixels(zone, fw, fh)
            is_target = (
                getattr(self, "zone_edit_mode", False)
                and getattr(self, "zone_target_var", None) is not None
                and self.zone_target_var.get() == key
            )
            draw_zone_rect(out, px, ZONE_COLORS[key], 3 if is_target else 2, ZONE_LABELS[key])
        if getattr(self, "zone_edit_mode", False) and self._zone_drag_start and self._zone_drag_current:
            a = self._zone_drag_start
            b = self._zone_drag_current
            px = zone_to_pixels(parse_zone((a[0], a[1], b[0], b[1])) or (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])), fw, fh)
            key = self.zone_target_var.get() if hasattr(self, "zone_target_var") else "entry"
            draw_zone_rect(out, px, ZONE_COLORS.get(key, (255, 255, 255)), 2, "đang vẽ…")
        return out

    # ---------------- QUAN LY CAMERA ----------------
    def _on_cam_mode_change(self, _event=None):
        if self.cam_mode_var.get() == "Điện thoại (Wi-Fi)":
            self.wifi_entry.configure(state=tk.NORMAL)
        else:
            self.wifi_entry.configure(state=tk.DISABLED)

    def _set_camera_button(self, running: bool):
        btn = getattr(self, "btn_camera", None)
        if btn is None:
            return
        try:
            if running:
                btn.configure(text="Tắt camera", bg="#DC2626")
            else:
                btn.configure(text="Bật camera", bg="#059669")
        except Exception:
            pass

    def _active_camera_source(self):
        if getattr(self, "_active_cam_kind", "capture") == "phone_qr":
            return getattr(self, "phone_cam_server", None)
        return getattr(self, "camera_service", None)

    def _close_qr_window(self):
        win = getattr(self, "_qr_window", None)
        self._qr_window = None
        self._tk_qr_img = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    def _show_qr_dialog(self, url: str):
        self._close_qr_window()
        win = tk.Toplevel(self.root)
        win.title("Quét mã QR để mở camera điện thoại")
        win.configure(bg="white")
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", self._close_qr_window)
        self._qr_window = win

        tk.Label(
            win,
            text="Quét mã QR bằng camera điện thoại",
            bg="white", fg="#111827", font=("Segoe UI", 11, "bold"),
        ).pack(padx=16, pady=(14, 4))
        tk.Label(
            win,
            text="Điện thoại và laptop cần chung mạng Wi-Fi\n(hoặc bật điểm phát sóng từ điện thoại).\nLần đầu bấm Nâng cao → Tiếp tục truy cập.",
            bg="white", fg="#374151", font=("Segoe UI", 9), justify=tk.CENTER,
        ).pack(padx=16, pady=(0, 8))

        if phone_cam_mod is not None and phone_cam_mod.HAS_QRCODE:
            try:
                qr_pil = phone_cam_mod.generate_qr_pil_image(url, size=240)
                photo = ImageTk.PhotoImage(qr_pil)
                self._tk_qr_img = photo
                tk.Label(win, image=photo, bg="white").pack(padx=16, pady=4)
            except Exception as exc:
                tk.Label(win, text=f"Không tạo được mã QR: {exc}", bg="white", fg="#DC2626").pack(padx=16, pady=8)
        else:
            tk.Label(
                win,
                text="Thiếu thư viện qrcode — hãy mở đường dẫn bên dưới trên điện thoại.",
                bg="white", fg="#D97706", font=("Segoe UI", 9), wraplength=280,
            ).pack(padx=16, pady=8)

        url_entry = tk.Entry(win, width=42, font=("Segoe UI", 8), justify=tk.CENTER)
        url_entry.insert(0, url)
        url_entry.configure(state="readonly")
        url_entry.pack(padx=16, pady=(6, 10))

        tk.Button(
            win, text="Đóng", command=self._close_qr_window,
            bg="#2563EB", fg="white", font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT, padx=16, pady=4, cursor="hand2",
        ).pack(pady=(0, 14))

    def _open_phone_qr(self):
        self.cam_mode_var.set("Điện thoại (QR)")
        self._on_cam_mode_change()
        srv = getattr(self, "phone_cam_server", None)
        if getattr(self, "_active_cam_kind", "capture") == "phone_qr" and srv is not None and srv.is_running():
            self._show_qr_dialog(srv.url)
            return
        self.start_camera()

    def _toggle_camera(self):
        service = self._active_camera_source()
        state = CAMERA_STATE_STOPPED
        if service is not None:
            try:
                state = service.snapshot().get("state", CAMERA_STATE_STOPPED)
            except Exception:
                state = CAMERA_STATE_STOPPED
        if state in (CAMERA_STATE_OPENING, CAMERA_STATE_STREAMING):
            self.stop_camera()
        else:
            self.start_camera()

    def start_camera(self) -> bool:
        """Yeu cau mo camera o thread nen (khong goi VideoCapture/read tren Tk thread)."""
        with self.frame_lock:
            self.current_frame = None
        self.tk_live_img = None
        mode = self.cam_mode_var.get()
        if mode == "Điện thoại (QR)":
            if phone_cam_mod is None or not phone_cam_mod.HAS_CRYPTOGRAPHY:
                self.status_var.set("Thiếu thư viện cryptography / phone_cam_server để mở camera QR.")
                self.live_canvas.configure(image="", text="Thiếu thư viện cho camera QR.\nCài đặt: pip install qrcode cryptography")
                self._set_camera_button(running=False)
                return False
            cap_service = getattr(self, "camera_service", None)
            if cap_service is not None:
                try:
                    cap_service.stop()
                except Exception:
                    pass
            srv = getattr(self, "phone_cam_server", None)
            if srv is None:
                srv = phone_cam_mod.PhoneCameraServer(cert_dir=DATA_DIR, mode_label=mode)
                self.phone_cam_server = srv
            try:
                url = srv.start()
            except Exception as exc:
                self.status_var.set(f"Lỗi: Không mở được máy chủ camera QR: {exc}")
                self.live_canvas.configure(image="", text=f"Không mở được camera QR:\n{exc}")
                self._set_camera_button(running=False)
                return False
            self._active_cam_kind = "phone_qr"
            self._set_camera_button(running=True)
            self._cam_ui_state = CAMERA_STATE_OPENING
            self.live_canvas.configure(
                image="",
                text="Quét mã QR bằng điện thoại để mở camera.\n(Bấm nút Mã QR nếu muốn hiện lại mã.)",
            )
            self.status_var.set("Đã tạo mã QR. Hãy quét bằng điện thoại và bấm Bật camera.")
            self._show_qr_dialog(url)
            return True

        # Chuyen ve camera thong thuong -> tat may chu QR neu dang chay
        self._close_qr_window()
        qr_srv = getattr(self, "phone_cam_server", None)
        if qr_srv is not None:
            try:
                qr_srv.stop()
            except Exception:
                pass
        self._active_cam_kind = "capture"

        if mode == "Điện thoại (Wi-Fi)":
            source = self.wifi_url_var.get().strip()
            if not source or "192.168.1.x" in source:
                self.status_var.set("Hãy nhập đúng địa chỉ video từ ứng dụng IP Webcam trên điện thoại.")
                self.live_canvas.configure(image="", text="Nhập địa chỉ video IP Webcam rồi bấm Bật camera")
                self._set_camera_button(running=False)
                return False
        elif mode == "Camera 1 (USB / điện thoại)":
            source = 1
        elif mode == "Camera 2 (USB / điện thoại)":
            source = 2
        else:
            source = 0

        self.live_canvas.configure(image="", text=f"Đang mở camera: {mode}...")
        self.status_var.set(f"Đang mở camera: {mode}...")
        accepted = False
        service = getattr(self, "camera_service", None)
        if service is not None:
            try:
                accepted = bool(service.start(source, mode))
            except Exception as exc:
                self.status_var.set(f"Lỗi: Không mở được camera: {exc}")
                accepted = False
        if not accepted:
            self._set_camera_button(running=False)
            self.live_canvas.configure(
                image="",
                text="Camera trước chưa đóng xong.\nVui lòng đợi vài giây rồi bấm Bật camera lại.",
            )
            self.status_var.set("Camera trước chưa đóng xong - vui lòng thử lại sau vài giây.")
            return False
        self._set_camera_button(running=True)
        self._cam_ui_state = CAMERA_STATE_OPENING
        return True

    def stop_camera(self):
        """Yeu cau dung camera (tra ve ngay; worker tu release capture cua no)."""
        self._close_qr_window()
        service = getattr(self, "camera_service", None)
        if service is not None:
            try:
                service.stop()
            except Exception:
                pass
        qr_srv = getattr(self, "phone_cam_server", None)
        if qr_srv is not None:
            try:
                qr_srv.stop()
            except Exception:
                pass
        self._active_cam_kind = "capture"
        with self.frame_lock:
            self.current_frame = None
        self.tk_live_img = None
        try:
            self.live_canvas.configure(image="", text="Camera đã tắt.\nBấm Bật camera để mở lại.")
        except Exception:
            pass
        self._set_camera_button(running=False)
        self.status_var.set("Đã tắt camera.")

    def _update_camera_state_ui(self, snap):
        """Cap nhat UI theo trang thai camera (moi chuyen trang thai chi bao 1 lan)."""
        state = snap.get("state") or CAMERA_STATE_STOPPED
        error = snap.get("error") or ""
        mode = snap.get("mode") or ""
        last = getattr(self, "_cam_ui_state", None)
        if state == CAMERA_STATE_STREAMING:
            self._set_camera_button(running=True)
            return
        if state == CAMERA_STATE_OPENING:
            if last != CAMERA_STATE_OPENING:
                self._set_camera_button(running=True)
                text = f"Đang mở camera: {mode}..." if mode else "Đang mở camera..."
                self.live_canvas.configure(image="", text=text)
                self.status_var.set(text)
                with self.frame_lock:
                    self.current_frame = None
                self.tk_live_img = None
                self._cam_ui_state = CAMERA_STATE_OPENING
            return
        if state == CAMERA_STATE_ERROR:
            if last != CAMERA_STATE_ERROR or getattr(self, "_cam_ui_error", "") != error:
                msg = error or "Không mở được camera."
                self.live_canvas.configure(
                    image="", text=f"{msg}\nKiểm tra lại dây cáp / ứng dụng Iriun / ứng dụng DroidCam / link Wi-Fi."
                )
                self.status_var.set(
                    msg if (msg.startswith("Lỗi") or msg.startswith("Không")) else f"Lỗi camera: {msg}"
                )
                self._set_camera_button(running=False)
                with self.frame_lock:
                    self.current_frame = None
                self.tk_live_img = None
                self._cam_ui_error = error
                self._cam_ui_state = CAMERA_STATE_ERROR
            return
        if state == CAMERA_STATE_STOPPING:
            if last != CAMERA_STATE_STOPPING or (error and getattr(self, "_cam_ui_error", "") != error):
                self._set_camera_button(running=False)
                self.status_var.set(error or "Đang tắt camera...")
                self._cam_ui_error = error
                self._cam_ui_state = CAMERA_STATE_STOPPING
            return
        if last != CAMERA_STATE_STOPPED:
            self._set_camera_button(running=False)
            self.live_canvas.configure(image="", text="Camera đã tắt.\nBấm Bật camera để mở lại.")
            self.status_var.set("Đã tắt camera.")
            with self.frame_lock:
                self.current_frame = None
            self.tk_live_img = None
            self._cam_ui_state = CAMERA_STATE_STOPPED

    def _apply_mirror_if_enabled(self, frame):
        """Lat ngang khung hinh mot lan truoc khi hien thi / nhan dien / luu anh su kien."""
        var = getattr(self, "mirror_enabled_var", None)
        try:
            enabled = bool(var.get()) if var is not None else False
        except Exception:
            enabled = False
        if enabled and frame is not None:
            return cv2.flip(frame, 1)
        return frame

    def _update_live_frame(self):
        if self.closing:
            return
        service = self._active_camera_source()
        if service is not None:
            try:
                snap = service.snapshot()
            except Exception:
                snap = {"state": CAMERA_STATE_STOPPED, "frame": None, "error": "", "mode": ""}
            state = snap.get("state")
            frame = snap.get("frame")
            if state == CAMERA_STATE_STREAMING and frame is not None:
                # Lat ngang ngay tu khung goc: current_frame, nhan dien, live view va anh su kien
                # deu dung cung mot huong anh.
                frame = self._apply_mirror_if_enabled(frame)
                now_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
                # Ve dong thoi gian nho o goc tren trai khung anh
                cv2.putText(
                    frame, now_str, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 3, cv2.LINE_AA
                )
                cv2.putText(
                    frame, now_str, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 1, cv2.LINE_AA
                )
                with self.frame_lock:
                    self.current_frame = frame.copy()

                view_frame = frame
                detector = getattr(self, "detection_service", None)
                if detector is not None:
                    detector.submit_frame(frame)
                    det_snap = detector.snapshot()
                    dets = det_snap.get("detections") or []
                    cur_shape = _frame_shape(frame)
                    res_shape = det_snap.get("shape")
                    if dets and (res_shape is None or cur_shape is None or tuple(res_shape) == cur_shape):
                        view_frame = draw_detections(frame.copy(), dets)
                    self._update_detection_ui(det_snap)
                # Ve khung vung chup len ban copy (khong ghi len current_frame dung cho capture)
                zones = getattr(self, "_zones", None)
                has_zone = bool(zones and (zones.get("entry") or zones.get("exit")))
                drawing = bool(
                    getattr(self, "zone_edit_mode", False)
                    and getattr(self, "_zone_drag_start", None)
                    and getattr(self, "_zone_drag_current", None)
                )
                if has_zone or drawing:
                    view_frame = self._draw_zones_on_frame(view_frame)
                self._render_cv_image(view_frame, self.live_canvas, target="live")
                if getattr(self, "_cam_ui_state", None) != CAMERA_STATE_STREAMING:
                    self._set_camera_button(running=True)
                    mode = snap.get("mode") or ""
                    self.status_var.set(f"Đang hoạt động với {mode}." if mode else "Camera đang hoạt động.")
                    self._cam_ui_error = ""
                    self._cam_ui_state = CAMERA_STATE_STREAMING
            else:
                self._update_camera_state_ui(snap)
        if not self.closing:
            self.root.after(30, self._update_live_frame)

    def _render_cv_image(self, frame_bgr, label: tk.Label, target: str):
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        img = Image.fromarray(rgb)

        # Lay kich thuoc thuc te cua o hien thi (fallback khi moi mo app)
        w = max(label.winfo_width() - 4, 240)
        h = max(label.winfo_height() - 4, 160)
        img.thumbnail((w, h), Image.Resampling.LANCZOS)

        photo = ImageTk.PhotoImage(img)
        label.configure(image=photo, text="")
        if target == "live":
            self.tk_live_img = photo
            try:
                disp_w, disp_h = img.size
                lw = max(label.winfo_width(), disp_w)
                lh = max(label.winfo_height(), disp_h)
                self._live_disp = (
                    max(0, (lw - disp_w) // 2), max(0, (lh - disp_h) // 2), disp_w, disp_h
                )
            except (AttributeError, ValueError):
                self._live_disp = None
        elif target == "entry":
            self.tk_entry_img = photo
        else:
            self.tk_exit_img = photo

    # ---------------- KET NOI ARDUINO SERIAL ----------------
    def _refresh_com_ports(self, announce_missing: bool = True):
        if not HAS_SERIAL:
            self.com_combo["values"] = []
            if announce_missing:
                self.status_var.set("Chưa cài pyserial (chạy: pip install pyserial). Vẫn thử được camera.")
            return
        ports = [p.device for p in serial.tools.list_ports.comports()]
        self.com_combo["values"] = ports
        if ports and not self.com_var.get():
            self.com_var.set(ports[0])

    def refresh_all(self):
        """Lam moi lich su anh, cong COM, trang thai nhan dien va so xe.

        Khong mo lai camera, khong ngat ket noi Arduino dang hoat dong.
        """
        try:
            history_ok = bool(self._load_history())
        except Exception as exc:
            self.history_load_error = f"{type(exc).__name__}: {exc}"
            history_ok = False

        com_note = ""
        try:
            self._refresh_com_ports(announce_missing=False)
        except Exception as exc:
            com_note = f" | Lỗi quét cổng COM: {exc}"

        service = getattr(self, "detection_service", None)
        snapshot = None
        if service is not None:
            try:
                snapshot = service.snapshot()
            except Exception:
                snapshot = None
            self._update_detection_ui(snapshot)
        model_state = summarize_detection_status(snapshot)

        self._close_qr_window()
        qr_srv = getattr(self, "phone_cam_server", None)
        if qr_srv is not None:
            try:
                qr_srv.stop()
            except Exception:
                pass
        cam_service = getattr(self, "camera_service", None)
        cam_snap = None
        if cam_service is not None:
            try:
                cam_snap = cam_service.snapshot()
            except Exception:
                cam_snap = None
        cam_name = (cam_snap or {}).get("state", CAMERA_STATE_STOPPED) if isinstance(cam_snap, dict) else CAMERA_STATE_STOPPED
        cam_mode = ((cam_snap or {}).get("mode") if isinstance(cam_snap, dict) else "") or ""
        if not cam_mode:
            cam_mode_var = getattr(self, "cam_mode_var", None)
            cam_mode = cam_mode_var.get() if cam_mode_var is not None else ""
        if cam_name == CAMERA_STATE_STREAMING:
            cam_state = f"Camera: đang hoạt động ({cam_mode})" if cam_mode else "Camera: đang hoạt động"
        elif cam_name == CAMERA_STATE_OPENING:
            cam_state = "Camera: đang mở..."
        elif cam_name == CAMERA_STATE_STOPPING:
            cam_state = "Camera: đang tắt..."
        elif cam_name == CAMERA_STATE_ERROR:
            cam_state = f"Camera: lỗi ({cam_snap.get('error') or 'không rõ'})"
        else:
            cam_state = "Camera: chưa bật"

        if not HAS_SERIAL:
            serial_state = "Arduino: chưa cài pyserial"
        elif getattr(self, "serial_running", False):
            com_var = getattr(self, "com_var", None)
            port = com_var.get() if com_var is not None else ""
            serial_state = f"Arduino: đã kết nối ({port})" if port else "Arduino: đã kết nối"
        else:
            serial_state = "Arduino: chưa kết nối"

        if history_ok:
            hist_state = f"{len(self.entry_records)} ảnh vào, {len(self.exit_records)} ảnh ra"
        else:
            hist_state = f"không đọc được CSV lịch sử ({getattr(self, 'history_load_error', '') or 'lỗi không rõ'})"
        try:
            self._update_slot_label()
        except Exception:
            pass
        self.status_var.set(
            f"Đã làm mới - Lịch sử ảnh: {hist_state} | {cam_state} | {serial_state} | {model_state}{com_note}"
        )

    def toggle_serial(self):
        if self.serial_running:
            self._disconnect_serial()
        else:
            self._connect_serial()

    def _connect_serial(self):
        if not HAS_SERIAL:
            messagebox.showwarning("Thiếu thư viện", "Chưa cài pyserial. Hãy chạy: pip install pyserial")
            return
        port = self.com_var.get().strip()
        if not port:
            messagebox.showinfo("Chọn cổng COM", "Hãy cắm Arduino và chọn cổng COM trước khi kết nối.")
            return
        try:
            self.serial_conn = serial.Serial(port, BAUD_RATE, timeout=1)
            time.sleep(1.5)  # Cho Arduino Uno khoi dong lai sau khi mo cong COM
        except Exception as exc:
            messagebox.showerror("Lỗi kết nối", f"Không mở được {port}:\n{exc}")
            return

        self.serial_stop = threading.Event()
        self.serial_running = True
        self.btn_serial.configure(text="Ngắt kết nối", bg="#DC2626")
        self.status_var.set(f"Đã kết nối Arduino tại {port} ({BAUD_RATE} baud).")
        threading.Thread(target=self._serial_reader_loop, daemon=True).start()

    def _disconnect_serial(self):
        self.serial_stop.set()
        self.serial_running = False
        if self.serial_conn is not None:
            try:
                self.serial_conn.close()
            except Exception:
                pass
            self.serial_conn = None
        self.btn_serial.configure(text="Kết nối mạch", bg="#2563EB")
        self.status_var.set("Đã ngắt kết nối Arduino.")

    def _serial_reader_loop(self):
        """Read complete lines across timeouts and reconnect after a port failure."""
        stop = getattr(self, "serial_stop", None) or threading.Event()
        conn = self.serial_conn
        port = getattr(conn, "port", None)
        pending = bytearray()
        while not stop.is_set() and self.serial_running:
            try:
                chunk = conn.readline()
                if not chunk:
                    continue
                pending.extend(chunk)
                if len(pending) > 4096:
                    pending.clear()
                    continue
                if not pending.endswith(b"\n"):
                    continue
                raw = pending.decode("utf-8", errors="replace").strip()
                pending.clear()
                parsed = parse_serial_line(raw)
                if parsed is not None:
                    self.event_queue.put(parsed)
            except Exception as exc:
                if stop.is_set() or not self.serial_running:
                    break
                try:
                    conn.close()
                except Exception:
                    pass
                pending.clear()
                if not port:
                    self.event_queue.put(("DISCONNECT", "", ""))
                    break
                self.event_queue.put(("SERIAL_STATUS", "", "Mất kết nối Arduino, đang thử lại."))
                while not stop.wait(2):
                    try:
                        replacement = serial.Serial(port, BAUD_RATE, timeout=1)
                    except Exception:
                        continue
                    if stop.is_set():
                        replacement.close()
                        return
                    conn = replacement
                    self.serial_conn = conn
                    self.event_queue.put(("SERIAL_STATUS", "", f"Đã kết nối lại {port}."))
                    break
                else:
                    break

    def _process_event_queue(self):
        if self.closing:
            return
        try:
            while True:
                ev_type, uid, time_str = self.event_queue.get_nowait()
                if ev_type == "SERIAL_STATUS":
                    self.status_var.set(time_str)
                elif ev_type == "DISCONNECT":
                    self._disconnect_serial()
                    self.status_var.set("Mất kết nối với Arduino.")
                elif ev_type in ("ENTRY", "EXIT"):
                    try:
                        self._capture_and_save(is_entry=ev_type == "ENTRY", uid=uid, time_str=time_str)
                    except Exception as exc:
                        self.status_var.set(f"Lỗi xử lý lượt {ev_type} ({uid}): {exc}")
        except queue.Empty:
            pass
        if not self.closing:
            self.root.after(100, self._process_event_queue)

    # ---------------- CHUP ANH & LUU LICH SU ----------------
    def simulate_event(self, is_entry: bool):
        """Nut demo: VAO them the dang ngoai bai (dem tang), RA lay the vua vao
        gan nhat con trong bai (dem giam + doi chieu anh dung). The that tu Arduino
        thi UID vao/ra cung mot ma nen khong anh huong logic dem."""
        demo_uids = ["A7FF5277", "6982010E", "F73F0012", "ABCDEF01", "12345678"]
        if is_entry:
            free = [u for u in demo_uids if u not in self.parked_uids]
            pool = free or demo_uids
            uid = pool[self.test_counter % len(pool)]
            self.test_counter += 1
        else:
            uid = None
            for rec in reversed(self.entry_records):
                rec_uid = rec.get("uid")
                if rec_uid in self.parked_uids:
                    uid = rec_uid
                    break
            if uid is None:
                uid = demo_uids[self.test_counter % len(demo_uids)]
        time_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        self._capture_and_save(is_entry=is_entry, uid=uid, time_str=time_str)

    def _capture_and_save(self, is_entry: bool, uid: str, time_str: str) -> bool:
        with self.frame_lock:
            frame = None if self.current_frame is None else self.current_frame.copy()

        card_type = get_card_type(uid)
        tag = "VAO" if is_entry else "RA"
        folder = DIR_ENTRY if is_entry else DIR_EXIT
        event_name = "ENTRY" if is_entry else "EXIT"

        # Camera tat / chua co frame: VAN ghi nhan su kien + dem (tach "so cai" khoi
        # "bang chung anh"), chi khong luu anh. Loi ghi CSV van khong dem sai.
        if frame is None:
            return self._record_event_without_image(is_entry, uid, time_str, card_type, event_name)

        # Vung chup cho loai su kien nay (ENTRY -> vung vao, EXIT -> vung ra)
        zone = self._get_zone(is_entry)
        pxrect = None
        frame_shape = _frame_shape(frame)
        if zone and frame_shape:
            fh, fw = frame_shape
            pxrect = zone_to_pixels(zone, fw, fh)

        # Nhan dien phuong tien truoc khi luu anh (neu dang bat va model san sang).
        # Loi nhan dien khong chan viec luu anh / CSV. Co vung -> chi tinh xe trong vung.
        vehicle_type, vehicle_confidence = "", ""
        detections = []
        service = getattr(self, "detection_service", None)
        detect_active = service is not None and getattr(service, "enabled", False)
        if detect_active:
            try:
                detections = service.detect_now(frame)
            except Exception:
                detections = []
            if not isinstance(detections, list):
                detections = []
        detections_in = (
            [d for d in detections if detection_center_in_zone(d, pxrect)]
            if pxrect is not None else detections
        )
        if detections_in:
            try:
                best = max(detections_in, key=lambda d: float(d.get("score", 0.0)))
                vtype = str(best.get("label") or "")
                if vtype:
                    vehicle_type = vtype
                    vehicle_confidence = f"{float(best.get('score', 0.0)):.2f}"
            except (TypeError, ValueError, AttributeError):
                vehicle_type, vehicle_confidence = "", ""

        if pxrect is None:
            zone_status = ZONE_STATUS_NO_ZONE
        elif detect_active:
            zone_status = ZONE_STATUS_IN if detections_in else ZONE_STATUS_OUTSIDE
        else:
            zone_status = ZONE_STATUS_CROPPED

        # Ve box nhan dien len ban day du (dung cho anh toan canh hoac anh chinh khi khong cat vung)
        frame_full = draw_detections(frame.copy(), detections) if (detect_active and detections) else frame

        # Anh chinh: crop theo vung (neu co) + box trong vung + chu thich; khong co vung -> ca frame
        if pxrect is not None:
            crop_boxes = shift_boxes_to_crop(detections_in, pxrect)
            crop_frame = crop_to_zone(frame_full, pxrect)
            if crop_boxes:
                crop_frame = draw_detections(crop_frame, crop_boxes)
            zcolor = ZONE_COLORS["entry" if is_entry else "exit"]
            draw_zone_rect(crop_frame, (0, 0, max(1, pxrect[2] - pxrect[0] - 1), max(1, pxrect[3] - pxrect[1] - 1)), zcolor, 2)
            direction_vi = "VÀO" if is_entry else "RA"
            crop_frame = draw_caption(
                crop_frame,
                f"UID {uid} | {card_type_label_vi(card_type)} | {direction_vi}",
                time_str,
            )
            primary_image = crop_frame
        else:
            primary_image = frame_full

        vehicle_suffix = (
            f" | Xe: {vehicle_label_vi(vehicle_type)} ({vehicle_confidence})" if vehicle_type else ""
        )

        os.makedirs(folder, exist_ok=True)
        image_path = build_unique_image_path(folder, tag, uid)
        filename = os.path.basename(image_path)
        try:
            saved = bool(cv2.imwrite(image_path, primary_image))
        except Exception:
            saved = False
        if not saved:
            # Go file hong (neu co) de lan chup sau khong bi trung ten
            try:
                if os.path.exists(image_path):
                    os.remove(image_path)
            except OSError:
                pass
            self.status_var.set(
                f"Lỗi: Không lưu được ảnh cho thẻ {uid}. Chưa ghi nhận sự kiện {event_name}."
            )
            return False

        # Anh toan canh tuy chon: ca frame + khung vung + box (giup doi chieu boi canh)
        panorama_path = ""
        if pxrect is not None and self._save_panorama_enabled():
            zkey = "entry" if is_entry else "exit"
            pano = draw_zone_rect(
                frame_full.copy(), pxrect, ZONE_COLORS[zkey], 2, ZONE_LABELS[zkey]
            )
            pano_path = build_unique_image_path(folder, f"{tag}_FULL", uid)
            try:
                if cv2.imwrite(pano_path, pano):
                    panorama_path = pano_path
            except Exception:
                panorama_path = ""

        try:
            ensure_csv_file(HISTORY_CSV)
            with open(HISTORY_CSV, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow([
                    event_name, uid, card_type, time_str, image_path,
                    vehicle_type, vehicle_confidence, zone_status
                ])
        except OSError as exc:
            self.status_var.set(f"Đã lưu ảnh {filename} nhưng không ghi được lịch sử CSV: {exc}")
            return False

        record = {
            "uid": uid,
            "card_type": card_type,
            "time": time_str,
            "path": image_path,
            "vehicle_type": vehicle_type,
            "vehicle_confidence": vehicle_confidence,
            "zone_status": zone_status,
            "panorama_path": panorama_path,
        }

        if is_entry:
            self.entry_records.append(record)
            self.entry_idx = len(self.entry_records) - 1
            self.parked_uids.add(uid)
            self._show_entry_record()
            self.status_var.set(
                f"Đã chụp xe VÀO - Thẻ {uid} ({card_type_label_vi(card_type)}) -> {filename}{vehicle_suffix}"
            )
        else:
            self.exit_records.append(record)
            self.exit_idx = len(self.exit_records) - 1
            self.parked_uids.discard(uid)
            self._show_exit_record()

            # Tu dong chuyen o ben trai ve dung anh luc VAO gan nhat cua cung the UID
            matched_idx = self._find_latest_entry_by_uid(uid)
            if matched_idx >= 0:
                self.entry_idx = matched_idx
                self._show_entry_record()
                self.status_var.set(
                    f"Đã chụp xe RA - Thẻ {uid} ({card_type_label_vi(card_type)}){vehicle_suffix} | Đã đối chiếu ảnh lúc VÀO."
                )
            else:
                self.status_var.set(
                    f"Đã chụp xe RA - Thẻ {uid} ({card_type_label_vi(card_type)}){vehicle_suffix} | Chưa tìm thấy ảnh lúc VÀO."
                )

        self._update_slot_label()
        return True

    def _record_event_without_image(self, is_entry: bool, uid: str, time_str: str,
                                    card_type: str, event_name: str) -> bool:
        """Ghi nhan su kien khi khong co frame (camera tat): van CSV + van dem, khong anh."""
        try:
            ensure_csv_file(HISTORY_CSV)
            with open(HISTORY_CSV, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow([
                    event_name, uid, card_type, time_str, "", "", "", ZONE_STATUS_NO_IMAGE
                ])
        except OSError as exc:
            self.status_var.set(f"Lỗi: Không ghi được lịch sử CSV cho thẻ {uid}: {exc}")
            return False

        record = {
            "uid": uid, "card_type": card_type, "time": time_str, "path": "",
            "vehicle_type": "", "vehicle_confidence": "",
            "zone_status": ZONE_STATUS_NO_IMAGE, "panorama_path": "",
        }
        note = " (không có ảnh - camera tắt)"
        if is_entry:
            self.entry_records.append(record)
            self.entry_idx = len(self.entry_records) - 1
            self.parked_uids.add(uid)
            self._show_entry_record()
            self.status_var.set(
                f"Đã ghi nhận xe VÀO - Thẻ {uid} ({card_type_label_vi(card_type)}){note}"
            )
        else:
            self.exit_records.append(record)
            self.exit_idx = len(self.exit_records) - 1
            self.parked_uids.discard(uid)
            self._show_exit_record()
            matched_idx = self._find_latest_entry_by_uid(uid)
            if matched_idx >= 0:
                self.entry_idx = matched_idx
                self._show_entry_record()
            self.status_var.set(
                f"Đã ghi nhận xe RA - Thẻ {uid} ({card_type_label_vi(card_type)}){note}"
            )
        self._update_slot_label()
        return True

    def _find_latest_entry_by_uid(self, uid: str) -> int:
        for i in range(len(self.entry_records) - 1, -1, -1):
            if self.entry_records[i]["uid"] == uid:
                return i
        return -1

    def _reset_history_state(self):
        """Xoa trang thai lich su trong bo nho truoc khi doc lai CSV (tranh append trung)."""
        self.entry_records = []
        self.exit_records = []
        self.entry_idx = -1
        self.exit_idx = -1
        self.parked_uids = set()

    def _reset_panel(self, prefix: str):
        """Dua 1 khung anh lich su ('entry' | 'exit') ve trang thai trong (neu UI da duoc tao)."""
        if prefix == "entry":
            info_default, empty_text = ENTRY_INFO_DEFAULT, "Chưa có ảnh xe vào"
            self.tk_entry_img = None
        else:
            info_default, empty_text = EXIT_INFO_DEFAULT, "Chưa có ảnh xe ra"
            self.tk_exit_img = None
        counter = getattr(self, f"{prefix}_counter_var", None)
        if counter is not None:
            counter.set("0 / 0")
        info = getattr(self, f"{prefix}_info_var", None)
        if info is not None:
            info.set(info_default)
        label = getattr(self, f"{prefix}_img_label", None)
        if label is not None:
            try:
                label.configure(image="", text=empty_text)
            except Exception:
                pass

    def _clear_history_panels(self):
        """Dua 2 khung anh lich su ve trang thai trong."""
        self._reset_panel("entry")
        self._reset_panel("exit")

    def _load_history(self) -> bool:
        """Doc lai toan bo CSV lich su tu dau (khong append trung).

        Tra ve True neu doc thanh cong (ke ca khi chua co file CSV).
        """
        self._reset_history_state()
        self._clear_history_panels()
        self.history_load_error = None
        if not os.path.exists(HISTORY_CSV):
            self._update_slot_label()
            return True
        try:
            with open(HISTORY_CSV, "r", newline="", encoding="utf-8-sig", errors="replace") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    path = (row.get("image_path") or "").strip()
                    rec = {
                        "uid": (row.get("uid") or "").strip().upper(),
                        "card_type": row.get("card_type") or "CHUA GAN",
                        "time": row.get("timestamp_str") or "",
                        "path": path,
                        "vehicle_type": (row.get("vehicle_type") or "").strip(),
                        "vehicle_confidence": (row.get("vehicle_confidence") or "").strip(),
                        "zone_status": (row.get("zone_status") or "").strip(),
                    }
                    if row.get("event") == "ENTRY":
                        self.entry_records.append(rec)
                        self.parked_uids.add(rec["uid"])
                    elif row.get("event") == "EXIT":
                        self.exit_records.append(rec)
                        self.parked_uids.discard(rec["uid"])
        except (OSError, csv.Error) as exc:
            self.history_load_error = str(exc)
            self.status_var.set(f"Không đọc được lịch sử CSV: {exc}")
            self._update_slot_label()
            return False

        if self.entry_records:
            self.entry_idx = len(self.entry_records) - 1
            self.root.after(250, self._show_entry_record)
        if self.exit_records:
            self.exit_idx = len(self.exit_records) - 1
            self.root.after(250, self._show_exit_record)
        self._update_slot_label()
        return True
    def _update_slot_label(self):
        count = min(len(self.parked_uids), MAX_PARKING_SLOTS)
        self.slot_label.configure(text=f"Xe: {count}/{MAX_PARKING_SLOTS}")

    # ---------------- HIEN THI & LAT ANH CU ----------------
    def _render_history_image(self, prefix: str, rec: dict):
        """Hien anh cua mot record lich su; thieu/rong path -> bao 'khong co anh'."""
        label = getattr(self, f"{prefix}_img_label", None)
        path = str(rec.get("path") or "")
        frame = cv2.imread(path) if path else None
        if frame is not None:
            self._render_cv_image(frame, label, target=prefix)
        elif label is not None:
            if prefix == "entry":
                self.tk_entry_img = None
            else:
                self.tk_exit_img = None
            try:
                label.configure(image="", text="Không có ảnh (camera tắt hoặc ảnh đã bị xoá)")
            except Exception:
                pass

    def _show_entry_record(self):
        if not self.entry_records or self.entry_idx < 0:
            self._reset_panel("entry")
            return
        rec = self.entry_records[self.entry_idx]
        self._render_history_image("entry", rec)
        self.entry_info_var.set(
            f"Mã thẻ: {rec['uid']}  |  Loại thẻ: {card_type_label_vi(rec['card_type'])}  |  "
            f"Phương tiện: {format_vehicle_info(rec)}  |  Giờ vào: {rec['time']}"
        )
        self.entry_counter_var.set(f"{self.entry_idx + 1} / {len(self.entry_records)}")

    def _show_exit_record(self):
        if not self.exit_records or self.exit_idx < 0:
            self._reset_panel("exit")
            return
        rec = self.exit_records[self.exit_idx]
        self._render_history_image("exit", rec)
        self.exit_info_var.set(
            f"Mã thẻ: {rec['uid']}  |  Loại thẻ: {card_type_label_vi(rec['card_type'])}  |  "
            f"Phương tiện: {format_vehicle_info(rec)}  |  Giờ ra: {rec['time']}"
        )
        self.exit_counter_var.set(f"{self.exit_idx + 1} / {len(self.exit_records)}")

    def _step_entry(self, delta: int):
        if not self.entry_records:
            return
        self.entry_idx = (self.entry_idx + delta) % len(self.entry_records)
        self._show_entry_record()

    def _step_exit(self, delta: int):
        if not self.exit_records:
            return
        self.exit_idx = (self.exit_idx + delta) % len(self.exit_records)
        self._show_exit_record()

    # ---------------- XOA ANH DANG CHON ----------------
    def _delete_entry_image(self) -> bool:
        return self._delete_selected_image(True)

    def _delete_exit_image(self) -> bool:
        return self._delete_selected_image(False)

    def _restore_csv_bytes(self, raw_bytes: bytes, backup_path: str = "") -> bool:
        """Ghi lai nguyen ban bytes CSV cu (atomic) de rollback khi xoa file anh that bai."""
        tmp_path = ""
        try:
            os.makedirs(os.path.dirname(os.path.abspath(HISTORY_CSV)), exist_ok=True)
            tmp_path = _unique_path(HISTORY_CSV + ".rollback.tmp")
            with open(tmp_path, "wb") as f:
                f.write(raw_bytes)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, HISTORY_CSV)
            return True
        except Exception:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            if backup_path:
                try:
                    shutil.copy2(backup_path, HISTORY_CSV)
                    return True
                except Exception:
                    pass
            return False

    def _recompute_parked_uids_from_csv(self):
        """Tinh lai parked_uids tu cac dong ENTRY/EXIT con lai trong CSV (theo thu tu thoi gian)."""
        parked = set()
        try:
            with open(HISTORY_CSV, "r", newline="", encoding="utf-8-sig", errors="replace") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    uid = (row.get("uid") or "").strip().upper()
                    ev = (row.get("event") or "").strip()
                    if ev == "ENTRY":
                        parked.add(uid)
                    elif ev == "EXIT":
                        parked.discard(uid)
        except (OSError, csv.Error):
            return set(self.parked_uids)
        return parked

    def _delete_selected_image(self, is_entry: bool) -> bool:
        """Xoa anh dang chon (theo < >) va dung dong CSV tuong ung, sau khi nguoi dung xac nhan."""
        records = self.entry_records if is_entry else self.exit_records
        idx = self.entry_idx if is_entry else self.exit_idx
        event_name = "ENTRY" if is_entry else "EXIT"
        tag = "VAO" if is_entry else "RA"
        tag_vi = "VÀO" if is_entry else "RA"
        if not records or idx < 0 or idx >= len(records):
            self.status_var.set("Không có ảnh nào đang chọn để xóa.")
            return False
        rec = records[idx]
        image_path = str(rec.get("path") or "")
        filename = os.path.basename(image_path) or image_path
        image_exists = bool(image_path) and os.path.exists(image_path)
        detail = (
            f"Xóa ảnh đã chọn?\n\n"
            f"Sự kiện: {tag_vi} ({event_name})\n"
            f"Mã thẻ: {rec.get('uid', '')}\n"
            f"Loại thẻ: {card_type_label_vi(rec.get('card_type', ''))}\n"
            f"Thời gian: {rec.get('time', '')}\n"
            f"Phương tiện: {format_vehicle_info(rec)}\n"
            f"Tệp ảnh: {image_path}\n\n"
        )
        if image_exists:
            detail += (
                "Chỉ ảnh này và dòng lịch sử CSV tương ứng bị xóa vĩnh viễn (không thể hoàn tác).\n"
                "Các ảnh khác và sự kiện VÀO/RA liên quan được giữ nguyên."
            )
        else:
            detail += (
                "Tệp ảnh không còn tồn tại trên đĩa; chỉ dòng lịch sử CSV tương ứng sẽ bị xóa.\n"
                "Các dòng lịch sử khác được giữ nguyên."
            )
        try:
            confirmed = messagebox.askyesno("Xóa ảnh", detail)
        except Exception:
            confirmed = False
        if not confirmed:
            self.status_var.set("Đã hủy xóa ảnh.")
            return False

        # 1) Doc CSV, tim dung dong (event + duong dan chuan hoa), backup va ghi lai atomic.
        #    Neu buoc CSV loi -> chua dong vao file anh, UI giu nguyen.
        backup_path = ""
        try:
            with open(HISTORY_CSV, "rb") as f:
                raw_bytes = f.read()
            text = raw_bytes.decode("utf-8-sig", errors="replace")
            rows = list(csv.reader(io.StringIO(text, newline="")))
            if not rows:
                raise ValueError("Tệp CSV lịch sử trống")
            header = [str(cell).strip().lower() for cell in rows[0]]
            try:
                ev_col = header.index("event")
                path_col = header.index("image_path")
            except ValueError:
                ev_col, path_col = 0, 4
            try:
                uid_col = header.index("uid")
                ts_col = header.index("timestamp_str")
            except ValueError:
                uid_col, ts_col = 1, 3
            target_key = normalize_path_key(image_path)
            target_uid = str(rec.get("uid") or "").strip().upper()
            target_time = str(rec.get("time") or "").strip()
            match_i = -1
            for i in range(1, len(rows)):
                row = rows[i]
                if len(row) <= max(ev_col, path_col):
                    continue
                if row[ev_col].strip() != event_name:
                    continue
                if image_path:
                    # Su kien co anh: khop dung duong dan (duoc chuan hoa).
                    if normalize_path_key(row[path_col]) != target_key:
                        continue
                else:
                    # Su kien khong anh (image_path rong): khop theo uid + thoi gian
                    # vi duong dan rong khong phan biet duoc cac dong voi nhau.
                    if len(row) <= max(uid_col, ts_col):
                        continue
                    if row[uid_col].strip().upper() != target_uid:
                        continue
                    if row[ts_col].strip() != target_time:
                        continue
                match_i = i
                break
            if match_i < 0:
                raise ValueError("Không tìm thấy dòng CSV khớp với ảnh đã chọn")
            new_rows = rows[:match_i] + rows[match_i + 1:]
            os.makedirs(os.path.dirname(os.path.abspath(HISTORY_CSV)), exist_ok=True)
            backup_path = _unique_path(f"{HISTORY_CSV}.bak_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
            shutil.copy2(HISTORY_CSV, backup_path)
            tmp_path = _unique_path(HISTORY_CSV + ".tmp")
            try:
                with open(tmp_path, "w", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f).writerows(new_rows)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, HISTORY_CSV)
            except Exception:
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                raise
        except Exception as exc:
            self.status_var.set(
                f"Lỗi: Không cập nhật được lịch sử CSV, chưa xóa ảnh {filename}: {exc}"
            )
            return False

        # 2) Xoa dung file anh da chon. Neu xoa file loi -> rollback CSV, giu nguyen UI.
        if image_exists:
            try:
                os.remove(image_path)
            except FileNotFoundError:
                pass  # file da bi xoa truoc do -> van coi nhu thanh cong
            except OSError as exc:
                if self._restore_csv_bytes(raw_bytes, backup_path):
                    self.status_var.set(
                        f"Lỗi: Không xóa được tệp ảnh {filename} ({exc}); đã khôi phục lịch sử CSV, không thay đổi gì."
                    )
                else:
                    self.status_var.set(
                        f"Lỗi: Không xóa được tệp ảnh {filename} ({exc}) và không khôi phục được CSV. "
                        f"Bản sao CSV: {backup_path}"
                    )
                return False

        # 2b) Xoa ca anh toan canh lien quan (neu co) de khong de lai file roi.
        #     Trong phien: dung panorama_path trong record. Sau khi nap lai (CSV
        #     khong luu panorama_path): suy ra tu ten anh chinh (_VAO_ -> _VAO_FULL_).
        pano = str(rec.get("panorama_path") or "")
        if not pano and image_path:
            d = os.path.dirname(image_path)
            stem, ext = os.path.splitext(os.path.basename(image_path))
            derived = os.path.join(d, stem.replace(f"_{tag}_", f"_{tag}_FULL_", 1) + ext)
            if derived != image_path and os.path.exists(derived):
                pano = derived
        if pano:
            try:
                if os.path.exists(pano):
                    os.remove(pano)
            except OSError:
                pass

        # 3) Cap nhat bo nho + giao dien (chi panel tuong ung; khong dung toi cap VAO/RA con lai).
        records.pop(idx)
        new_idx = min(idx, len(records) - 1) if records else -1
        if is_entry:
            self.entry_idx = new_idx
            self._show_entry_record()
        else:
            self.exit_idx = new_idx
            self._show_exit_record()
        self.parked_uids = self._recompute_parked_uids_from_csv()
        self._update_slot_label()
        self.status_var.set(
            f"Đã xóa ảnh {tag_vi} của thẻ {rec.get('uid', '')}: {filename} (đã xóa dòng lịch sử CSV tương ứng)."
        )
        return True

    def _open_folder(self, folder_path: str):
        """Mở thư mục ảnh trong File Explorer (Windows) / trình quản lý tệp; tạo thư mục nếu chưa có."""
        try:
            os.makedirs(folder_path, exist_ok=True)
        except OSError as exc:
            messagebox.showinfo("Thư mục ảnh", f"Không tạo được thư mục:\n{folder_path}\n\n{exc}")
            return
        try:
            if os.name == "nt":
                os.startfile(folder_path)
            else:
                import subprocess
                subprocess.Popen(["xdg-open", folder_path])
        except Exception:
            messagebox.showinfo("Thư mục ảnh", f"Ảnh được lưu tại:\n{folder_path}")

    def on_close(self):
        if self.closing:
            return
        self.closing = True
        self._close_qr_window()
        qr_srv = getattr(self, "phone_cam_server", None)
        if qr_srv is not None:
            try:
                qr_srv.stop()
            except Exception:
                pass
        cam_service = getattr(self, "camera_service", None)
        if cam_service is not None:
            try:
                cam_service.stop()  # chi bao hieu dung; khong join/release tren Tk thread
            except Exception:
                pass
        with self.frame_lock:
            self.current_frame = None
        self._disconnect_serial()
        service = getattr(self, "detection_service", None)
        if service is not None:
            try:
                service.stop()
            except Exception:
                pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass


if __name__ == "__main__":
    root = tk.Tk()
    app = ParkingWebcamApp(root)
    root.mainloop()

