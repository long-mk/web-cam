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
"""

import csv
import codecs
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
    import serial
    import serial.tools.list_ports
    HAS_SERIAL = True
except ImportError:
    HAS_SERIAL = False

# --- CAU HINH CO BAN ---
def _resolve_app_dir() -> str:
    """Thu muc lam viec: canh file .exe khi dong goi PyInstaller, canh file .py khi chay nguon."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


APP_DIR = _resolve_app_dir()
DIR_ENTRY = os.path.join(APP_DIR, "anh_vao")
DIR_EXIT = os.path.join(APP_DIR, "anh_ra")
HISTORY_CSV = os.path.join(APP_DIR, "lich_su_gui_xe.csv")

BAUD_RATE = 9600
MAX_PARKING_SLOTS = 20
CSV_HEADER = ["event", "uid", "card_type", "timestamp_str", "image_path"]

# Phan loai the co dinh khop voi code Arduino
CARD_TYPES = {
    "A7FF5277": "LUOT",
    "6982010E": "NGAY",
    "F73F0012": "THANG",
}


def get_card_type(uid: str) -> str:
    return CARD_TYPES.get(uid.strip().upper(), "CHUA GAN")


def _unique_path(path: str) -> str:
    """Them hau to _1, _2... neu duong dan da ton tai."""
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    counter = 1
    while os.path.exists(f"{stem}_{counter}{ext}"):
        counter += 1
    return f"{stem}_{counter}{ext}"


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


class ParkingWebcamApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Ung dung Webcam Quan ly Gui xe - Nhom 6")
        self.root.geometry("1120x740")
        self.root.minsize(960, 640)
        self.root.configure(bg="#F3F4F6")

        ensure_storage()

        # Trang thai Camera & Serial
        self.cap = None
        self.cam_running = False
        self.current_frame = None
        self.frame_lock = threading.Lock()
        self.serial_conn = None
        self.serial_running = False
        self.event_queue = queue.Queue()
        self.closing = False

        # Du lieu lich su anh
        self.entry_records = []  # [{"uid", "card_type", "time", "path"}]
        self.exit_records = []
        self.entry_idx = -1
        self.exit_idx = -1
        self.parked_uids = set()
        self.test_counter = 1

        # Giu tham chieu anh Tkinter de khong bi garbage-collect
        self.tk_live_img = None
        self.tk_entry_img = None
        self.tk_exit_img = None

        self._build_ui()
        self._load_history()
        self._refresh_com_ports()

        # Khoi chay mac dinh Camera 0 (webcam laptop)
        self.root.after(200, self.start_camera)
        self.root.after(30, self._update_live_frame)
        self.root.after(100, self._process_event_queue)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------------- GIAO DIEN ----------------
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
            top, text="Ket noi mach", command=self.toggle_serial, bg="#2563EB", fg="white",
            font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=10, cursor="hand2"
        )
        self.btn_serial.pack(side=tk.LEFT, padx=(0, 14))

        # Cum Camera (Laptop/USB hoac Link dien thoai Wi-Fi)
        tk.Label(top, text="Camera:", bg="#1F2937", fg="#E5E7EB", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT)
        self.cam_mode_var = tk.StringVar(value="Cam 0 (Laptop)")
        self.cam_combo = ttk.Combobox(
            top,
            textvariable=self.cam_mode_var,
            values=["Cam 0 (Laptop)", "Cam 1 (USB / DT)", "Cam 2 (USB / DT)", "Link DT (Wi-Fi)"],
            width=16,
            state="readonly",
        )
        self.cam_combo.pack(side=tk.LEFT, padx=(4, 4))
        self.cam_combo.bind("<<ComboboxSelected>>", self._on_cam_mode_change)

        self.wifi_url_var = tk.StringVar(value="http://192.168.1.x:8080/video")
        self.wifi_entry = tk.Entry(top, textvariable=self.wifi_url_var, width=22, font=("Segoe UI", 9))
        self.wifi_entry.configure(state=tk.DISABLED)
        self.wifi_entry.pack(side=tk.LEFT, padx=(0, 4))

        tk.Button(
            top, text="Bat cam", command=self.start_camera, bg="#059669", fg="white",
            font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=10, cursor="hand2"
        ).pack(side=tk.LEFT, padx=(0, 12))

        # Ben phai thanh tren cung: Nut Test + So xe
        self.slot_label = tk.Label(
            top, text=f"Xe: 0/{MAX_PARKING_SLOTS}", bg="#374151", fg="#FBBF24",
            font=("Segoe UI", 9, "bold"), padx=10, pady=3
        )
        self.slot_label.pack(side=tk.RIGHT)

        tk.Button(
            top, text="Test RA", command=lambda: self.simulate_event(False), bg="#D97706", fg="white",
            font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=8, cursor="hand2"
        ).pack(side=tk.RIGHT, padx=(4, 8))

        tk.Button(
            top, text="Test VAO", command=lambda: self.simulate_event(True), bg="#0284C7", fg="white",
            font=("Segoe UI", 9, "bold"), relief=tk.FLAT, padx=8, cursor="hand2"
        ).pack(side=tk.RIGHT, padx=(4, 0))

        # Thanh trang thai nho
        self.status_var = tk.StringVar(value="San sang. Chua ket noi Arduino (co the bam Test VAO / Test RA).")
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
            cam_card, text="CAMERA TRUC TIEP", bg="white", fg="#111827",
            font=("Segoe UI", 10, "bold")
        ).pack(anchor=tk.CENTER, pady=(0, 6))

        self.live_canvas = tk.Label(cam_card, bg="#111827", text="Dang mo camera...", fg="#9CA3AF")
        self.live_canvas.pack(fill=tk.BOTH, expand=True)

        # PHAN 2: DUOI TRAI - XE DI VAO
        entry_card = tk.Frame(main, bg="white", bd=1, relief=tk.SOLID, padx=10, pady=8)
        entry_card.grid(row=1, column=0, sticky="nsew", padx=(0, 6))

        header_in = tk.Frame(entry_card, bg="white")
        header_in.pack(fill=tk.X, pady=(0, 4))
        tk.Label(
            header_in, text="ANH XE DI VAO", bg="white", fg="#059669",
            font=("Segoe UI", 10, "bold")
        ).pack(side=tk.LEFT)
        tk.Button(
            header_in, text="Mo thu muc", command=lambda: self._open_folder(DIR_ENTRY),
            bg="#F3F4F6", fg="#374151", relief=tk.FLAT, font=("Segoe UI", 8), cursor="hand2"
        ).pack(side=tk.RIGHT)

        self.entry_img_label = tk.Label(
            entry_card, bg="#111827", text="Chua co anh xe vao", fg="#9CA3AF", height=11
        )
        self.entry_img_label.pack(fill=tk.BOTH, expand=True)

        self.entry_info_var = tk.StringVar(value="Ma the: -  |  Loai: -  |  Gio vao: -")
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

        # PHAN 3: DUOI PHAI - XE DI RA
        exit_card = tk.Frame(main, bg="white", bd=1, relief=tk.SOLID, padx=10, pady=8)
        exit_card.grid(row=1, column=1, sticky="nsew", padx=(6, 0))

        header_out = tk.Frame(exit_card, bg="white")
        header_out.pack(fill=tk.X, pady=(0, 4))
        tk.Label(
            header_out, text="ANH XE DI RA", bg="white", fg="#D97706",
            font=("Segoe UI", 10, "bold")
        ).pack(side=tk.LEFT)
        tk.Button(
            header_out, text="Mo thu muc", command=lambda: self._open_folder(DIR_EXIT),
            bg="#F3F4F6", fg="#374151", relief=tk.FLAT, font=("Segoe UI", 8), cursor="hand2"
        ).pack(side=tk.RIGHT)

        self.exit_img_label = tk.Label(
            exit_card, bg="#111827", text="Chua co anh xe ra", fg="#9CA3AF", height=11
        )
        self.exit_img_label.pack(fill=tk.BOTH, expand=True)

        self.exit_info_var = tk.StringVar(value="Ma the: -  |  Loai: -  |  Gio ra: -")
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

    # ---------------- QUAN LY CAMERA ----------------
    def _on_cam_mode_change(self, _event=None):
        if self.cam_mode_var.get() == "Link DT (Wi-Fi)":
            self.wifi_entry.configure(state=tk.NORMAL)
        else:
            self.wifi_entry.configure(state=tk.DISABLED)

    def start_camera(self):
        self.stop_camera()
        mode = self.cam_mode_var.get()
        if mode == "Link DT (Wi-Fi)":
            source = self.wifi_url_var.get().strip()
            if not source or "192.168.1.x" in source:
                self.status_var.set("Hay nhap dung dia chi video tu app IP Webcam tren dien thoai.")
                self.live_canvas.configure(image="", text="Nhap link IP Webcam roi bam Bat cam")
                return
        elif mode == "Cam 1 (USB / DT)":
            source = 1
        elif mode == "Cam 2 (USB / DT)":
            source = 2
        else:
            source = 0

        self.status_var.set(f"Dang mo camera: {mode}...")
        self.cap = cv2.VideoCapture(source)
        if not self.cap.isOpened():
            self.cap.release()
            self.cap = None
            self.cam_running = False
            self.live_canvas.configure(
                image="", text=f"Khong mo duoc {mode}.\nKiem tra lai day cam / app Iriun / DroidCam / link Wi-Fi."
            )
            self.status_var.set(f"Loi: Khong mo duoc {mode}.")
            return

        self.cam_running = True
        self.status_var.set(f"Dang hoat dong voi {mode}.")

    def stop_camera(self):
        self.cam_running = False
        if self.cap is not None:
            self.cap.release()
            self.cap = None

    def _update_live_frame(self):
        if self.closing:
            return
        if self.cam_running and self.cap is not None:
            ret, frame = self.cap.read()
            if ret:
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

                self._render_cv_image(frame, self.live_canvas, target="live")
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
        elif target == "entry":
            self.tk_entry_img = photo
        else:
            self.tk_exit_img = photo

    # ---------------- KET NOI ARDUINO SERIAL ----------------
    def _refresh_com_ports(self):
        if not HAS_SERIAL:
            self.com_combo["values"] = []
            self.status_var.set("Chua cai pyserial (chay: pip install pyserial). Van test duoc camera.")
            return
        ports = [p.device for p in serial.tools.list_ports.comports()]
        self.com_combo["values"] = ports
        if ports and not self.com_var.get():
            self.com_var.set(ports[0])

    def toggle_serial(self):
        if self.serial_running:
            self._disconnect_serial()
        else:
            self._connect_serial()

    def _connect_serial(self):
        if not HAS_SERIAL:
            messagebox.showwarning("Thieu thu vien", "Chua cai pyserial. Hay chay: pip install pyserial")
            return
        port = self.com_var.get().strip()
        if not port:
            messagebox.showinfo("Chon cong COM", "Hay cam Arduino va chon cong COM truoc khi ket noi.")
            return
        try:
            self.serial_conn = serial.Serial(port, BAUD_RATE, timeout=1)
            time.sleep(1.5)  # Cho Arduino Uno khoi dong lai sau khi mo cong COM
        except Exception as exc:
            messagebox.showerror("Loi ket noi", f"Khong mo duoc {port}:\n{exc}")
            return

        self.serial_running = True
        self.btn_serial.configure(text="Ngat ket noi", bg="#DC2626")
        self.status_var.set(f"Da ket noi Arduino tai {port} ({BAUD_RATE} baud).")
        threading.Thread(target=self._serial_reader_loop, daemon=True).start()

    def _disconnect_serial(self):
        self.serial_running = False
        if self.serial_conn is not None:
            try:
                self.serial_conn.close()
            except Exception:
                pass
            self.serial_conn = None
        self.btn_serial.configure(text="Ket noi mach", bg="#2563EB")
        self.status_var.set("Da ngat ket noi Arduino.")

    def _serial_reader_loop(self):
        conn = self.serial_conn
        while self.serial_running and conn is not None and self.serial_conn is conn:
            try:
                raw = conn.readline().decode("utf-8", errors="ignore").strip()
            except Exception:
                # Chi bao mat ket noi khi day la ket noi hien tai va khong phai do minh chu dong dong
                if self.serial_running and not self.closing and self.serial_conn is conn:
                    self.event_queue.put(("DISCONNECT", "", ""))
                break
            parsed = parse_serial_line(raw)
            if parsed is not None:
                self.event_queue.put(parsed)

    def _process_event_queue(self):
        if self.closing:
            return
        try:
            while True:
                ev_type, uid, time_str = self.event_queue.get_nowait()
                if ev_type == "DISCONNECT":
                    self._disconnect_serial()
                    self.status_var.set("Mat ket noi voi Arduino.")
                elif ev_type == "ENTRY":
                    self._capture_and_save(is_entry=True, uid=uid, time_str=time_str)
                elif ev_type == "EXIT":
                    self._capture_and_save(is_entry=False, uid=uid, time_str=time_str)
        except queue.Empty:
            pass
        if not self.closing:
            self.root.after(100, self._process_event_queue)

    # ---------------- CHUP ANH & LUU LICH SU ----------------
    def simulate_event(self, is_entry: bool):
        demo_uids = ["A7FF5277", "6982010E", "F73F0012"]
        uid = demo_uids[self.test_counter % len(demo_uids)]
        if is_entry:
            self.test_counter += 1
        time_str = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        self._capture_and_save(is_entry=is_entry, uid=uid, time_str=time_str)

    def _capture_and_save(self, is_entry: bool, uid: str, time_str: str) -> bool:
        with self.frame_lock:
            frame = None if self.current_frame is None else self.current_frame.copy()

        if frame is None:
            self.status_var.set("Chua co hinh anh tu camera de chup! Hay bam Bat cam truoc.")
            return False

        card_type = get_card_type(uid)
        tag = "VAO" if is_entry else "RA"
        folder = DIR_ENTRY if is_entry else DIR_EXIT
        event_name = "ENTRY" if is_entry else "EXIT"

        os.makedirs(folder, exist_ok=True)
        image_path = build_unique_image_path(folder, tag, uid)
        filename = os.path.basename(image_path)
        try:
            saved = bool(cv2.imwrite(image_path, frame))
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
                f"Loi: Khong luu duoc anh cho the {uid}. Chua ghi nhan su kien {event_name}."
            )
            return False

        try:
            ensure_csv_file(HISTORY_CSV)
            with open(HISTORY_CSV, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow([event_name, uid, card_type, time_str, image_path])
        except OSError as exc:
            self.status_var.set(f"Da luu anh {filename} nhung khong ghi duoc lich su CSV: {exc}")
            return False

        record = {
            "uid": uid,
            "card_type": card_type,
            "time": time_str,
            "path": image_path,
        }

        if is_entry:
            self.entry_records.append(record)
            self.entry_idx = len(self.entry_records) - 1
            self.parked_uids.add(uid)
            self._show_entry_record()
            self.status_var.set(f"Da chup xe VAO - The {uid} ({card_type}) -> {filename}")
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
                self.status_var.set(f"Da chup xe RA - The {uid} ({card_type}) | Da doi chieu anh luc VAO.")
            else:
                self.status_var.set(f"Da chup xe RA - The {uid} ({card_type}) | Chua tim thay anh luc VAO.")

        self._update_slot_label()
        return True

    def _find_latest_entry_by_uid(self, uid: str) -> int:
        for i in range(len(self.entry_records) - 1, -1, -1):
            if self.entry_records[i]["uid"] == uid:
                return i
        return -1

    def _load_history(self):
        if not os.path.exists(HISTORY_CSV):
            return
        try:
            with open(HISTORY_CSV, "r", newline="", encoding="utf-8-sig", errors="replace") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    path = (row.get("image_path") or "").strip()
                    if not path or not os.path.exists(path):
                        continue
                    rec = {
                        "uid": (row.get("uid") or "").strip().upper(),
                        "card_type": row.get("card_type") or "CHUA GAN",
                        "time": row.get("timestamp_str") or "",
                        "path": path,
                    }
                    if row.get("event") == "ENTRY":
                        self.entry_records.append(rec)
                        self.parked_uids.add(rec["uid"])
                    elif row.get("event") == "EXIT":
                        self.exit_records.append(rec)
                        self.parked_uids.discard(rec["uid"])
        except (OSError, csv.Error) as exc:
            self.status_var.set(f"Khong doc duoc lich su CSV: {exc}")
            return

        if self.entry_records:
            self.entry_idx = len(self.entry_records) - 1
            self.root.after(250, self._show_entry_record)
        if self.exit_records:
            self.exit_idx = len(self.exit_records) - 1
            self.root.after(250, self._show_exit_record)
        self._update_slot_label()

    def _update_slot_label(self):
        count = min(len(self.parked_uids), MAX_PARKING_SLOTS)
        self.slot_label.configure(text=f"Xe: {count}/{MAX_PARKING_SLOTS}")

    # ---------------- HIEN THI & LAT ANH CU ----------------
    def _show_entry_record(self):
        if not self.entry_records or self.entry_idx < 0:
            self.entry_counter_var.set("0 / 0")
            return
        rec = self.entry_records[self.entry_idx]
        frame = cv2.imread(rec["path"])
        if frame is not None:
            self._render_cv_image(frame, self.entry_img_label, target="entry")
        self.entry_info_var.set(
            f"Ma the: {rec['uid']}  |  Loai: {rec['card_type']}  |  Gio vao: {rec['time']}"
        )
        self.entry_counter_var.set(f"{self.entry_idx + 1} / {len(self.entry_records)}")

    def _show_exit_record(self):
        if not self.exit_records or self.exit_idx < 0:
            self.exit_counter_var.set("0 / 0")
            return
        rec = self.exit_records[self.exit_idx]
        frame = cv2.imread(rec["path"])
        if frame is not None:
            self._render_cv_image(frame, self.exit_img_label, target="exit")
        self.exit_info_var.set(
            f"Ma the: {rec['uid']}  |  Loai: {rec['card_type']}  |  Gio ra: {rec['time']}"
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

    def _open_folder(self, folder_path: str):
        os.makedirs(folder_path, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(folder_path)
            else:
                import subprocess
                subprocess.Popen(["xdg-open", folder_path])
        except Exception:
            messagebox.showinfo("Thu muc anh", f"Anh duoc luu tai:\n{folder_path}")

    def on_close(self):
        if self.closing:
            return
        self.closing = True
        self.stop_camera()
        self._disconnect_serial()
        try:
            self.root.destroy()
        except tk.TclError:
            pass


if __name__ == "__main__":
    root = tk.Tk()
    app = ParkingWebcamApp(root)
    root.mainloop()
