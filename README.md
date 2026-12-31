# 🚗 Quản lý Gửi xe - Webcam & Arduino (Nhóm 6)

Ứng dụng desktop **Windows** viết bằng **Python + Tkinter + OpenCV**, kết nối **Arduino Uno** qua cổng Serial để chụp ảnh xe vào/ra theo sự kiện quẹt thẻ. Ứng dụng chạy độc lập trên laptop, lưu ảnh và lịch sử ngay cạnh file chương trình, không cần server hay cơ sở dữ liệu.

> **Phạm vi:** đây là ứng dụng ghi nhận sự kiện và đối chiếu ảnh theo mã thẻ UID. Ứng dụng **không nhận diện biển số xe**; ảnh chỉ được chụp từ camera tại thời điểm Arduino gửi sự kiện.

---

## ✨ Tính năng chính

- **Camera trực tiếp:** hiển thị luồng camera kèm dấu thời gian ở góc trên bên trái.
- **Nhiều nguồn camera:**
  - `Cam 0 (Laptop)` - webcam tích hợp.
  - `Cam 1` / `Cam 2 (USB / DT)` - webcam USB hoặc điện thoại dùng Iriun / DroidCam.
  - `Link DT (Wi-Fi)` - luồng video từ app IP Webcam, ví dụ `http://192.168.x.x:8080/video`.
- **Kết nối Arduino qua COM:** chọn cổng COM, kết nối/ngắt kết nối ở **9600 baud**, tự làm mới danh sách cổng.
- **Chụp ảnh tự động:**
  - Sự kiện `ENTRY` lưu ảnh vào `anh_vao/` và hiển thị ở khung **Ảnh xe đi vào**.
  - Sự kiện `EXIT` lưu ảnh vào `anh_ra/` và hiển thị ở khung **Ảnh xe đi ra**.
- **Đối chiếu UID:** khi có xe ra, khung ảnh vào tự động chuyển về ảnh `ENTRY` gần nhất của cùng mã thẻ.
- **Xem lại ảnh:** nút `<` `>` duyệt lịch sử ảnh vào/ra; nút **Mở thư mục** mở nhanh thư mục ảnh.
- **Quản lý sức chứa:** hiển thị số xe hiện trong bãi `Xe: X/5` theo danh sách UID đang gửi.
- **Lịch sử CSV:** lưu tự động vào `lich_su_gui_xe.csv`, mở trực tiếp bằng Excel (header UTF-8 có BOM, dòng ghi thêm không chèn BOM).
- **Lưu trữ an toàn:**
  - Tên ảnh không trùng kể cả nhiều sự kiện cùng UID trong cùng giây (`_1`, `_2`, ...).
  - Nếu lưu ảnh lỗi, ứng dụng báo trên thanh trạng thái và không ghi CSV / không cập nhật lịch sử cho lượt đó.
  - CSV trống hoặc thiếu/sai header được sao lưu bản cũ (`.bak_<thời gian>`) rồi sửa header an toàn, không tự xóa lịch sử.
- **Nút điều khiển thử:** **Test VÀO** / **Test RA** chụp thử ngay cả khi chưa kết nối Arduino.

### Loại thẻ mẫu (khớp với `ParkingLCDDemo.ino`)

| UID | Loại thẻ |
|---|---|
| `A7FF5277` | `THANG` |
| `6982010E` | `NGAY` |
| `F73F0012` | `NGAY` |
| Khác | `CHUA GAN` (trên Arduino tính vé ngày theo ca) |

---

## 🖥️ Giao diện

Bố cục 3 phần, giữ nguyên trong toàn bộ phiên bản:

```text
┌─────────────────────────────────────────────────────────────────────┐
│ Arduino: [COM] ↻ [Ket noi mach]  Camera: [nguồn] [Bat cam]  Xe: 0/5  │
│                                              [Test VÀO] [Test RA]    │
├─────────────────────────────────────────────────────────────────────┤
│                         CAMERA TRỰC TIẾP                            │
├───────────────────────────────┬─────────────────────────────────────┤
│       ẢNH XE ĐI VÀO           │          ẢNH XE ĐI RA               │
│       ảnh + UID + giờ vào     │          ảnh + UID + giờ ra         │
│       [<]  1 / N  [>]         │          [<]  1 / N  [>]            │
└───────────────────────────────┴─────────────────────────────────────┘
```

---

## 🔌 Giao thức Arduino

Firmware gửi chuỗi sự kiện qua Serial **9600 baud**, mỗi sự kiện một dòng:

```text
CAM,ENTRY,<UID>,<unix_timestamp>
CAM,EXIT,<UID>,<unix_timestamp>
```

Ví dụ:

```text
CAM,ENTRY,A7FF5277,1700000000
CAM,EXIT,A7FF5277,1700003600
```

- `ENTRY` / `EXIT`: xe vào / xe ra.
- `<UID>`: mã thẻ do đầu đọc RFID gửi lên.
- `<unix_timestamp>`: thời gian Unix; nếu timestamp không hợp lệ (trước năm 2020), ứng dụng dùng giờ hiện tại của máy.

Ứng dụng chỉ đọc dữ liệu từ Arduino; **không sửa firmware** trong quá trình chạy.

---

## 📁 Cấu trúc repository

```text
web-cam/
├── README.md
└── QuanLyGuiXe_Nhom6_Source/
    ├── webcam_gui_xe_nhom6.py
    ├── requirements.txt
    ├── build_windows.bat
    ├── README.md
    ├── tests/
    │   └── test_webcam_gui_xe_nhom6.py
    └── QuanLyGuiXe_Nhom6_ToiUuRAM_SuaLoi_UID_moi.ino
```

| Thành phần | Mô tả |
|---|---|
| `webcam_gui_xe_nhom6.py` | Mã nguồn chính (Tkinter + OpenCV + pyserial) |
| `tests/test_webcam_gui_xe_nhom6.py` | Kiểm thử tự động, mock thiết bị, không cần phần cứng |
| `requirements.txt` | Các thư viện Python cần cài |
| `build_windows.bat` | Script build bản `.exe` độc lập bằng PyInstaller |
| `QuanLyGuiXe_Nhom6_ToiUuRAM_SuaLoi_UID_moi.ino` | Firmware Arduino đi kèm |
| `README.md` (trong thư mục source) | Hướng dẫn cài đặt và sử dụng chi tiết |

---

## 🚀 Bắt đầu nhanh (Windows)

### 1. Cài Python

Cài **Python 3** từ [python.org](https://www.python.org/downloads/windows/). Khi cài, tick **Add python.exe to PATH**. Bản cài Python chính thức cho Windows đã có sẵn Tkinter.

### 2. Cài thư viện

Mở **Command Prompt** hoặc **PowerShell** tại thư mục gốc repository:

```bat
cd QuanLyGuiXe_Nhom6_Source
py -m pip install -r requirements.txt
```

Nếu máy dùng lệnh `python` thay cho `py`, chạy `python -m pip install -r requirements.txt`.

### 3. Chạy ứng dụng

```bat
py webcam_gui_xe_nhom6.py
```

Ứng dụng mở sẵn camera mặc định (`Cam 0`). Có thể bấm **Test VÀO** / **Test RA** để thử chụp ảnh và ghi CSV khi chưa cắm Arduino.

### 4. Nối Arduino

1. Nạp firmware `QuanLyGuiXe_Nhom6_ToiUuRAM_SuaLoi_UID_moi.ino` bằng Arduino IDE (nếu mạch chưa có firmware).
2. Cắm Arduino Uno qua USB và **tắt Serial Monitor** trong Arduino IDE để không chiếm cổng COM.
3. Trên ứng dụng, bấm `↻`, chọn đúng cổng `COM`, rồi bấm **Ket noi mach** (9600 baud).
4. Trên LCD 20x4 của mạch, vào mục `GUI XE VA LAY XE`, quẹt thẻ và cho xe qua cảm biến.

Chi tiết chọn camera laptop / USB / điện thoại Wi-Fi xem tại [`QuanLyGuiXe_Nhom6_Source/README.md`](QuanLyGuiXe_Nhom6_Source/README.md).

---

## 📦 Dữ liệu đầu ra

Các thư mục và file sau được tạo tự động **cạnh file `.py`** (hoặc cạnh `.exe` khi chạy bản đóng gói):

```text
anh_vao/                 Ảnh xe đi vào: YYYYMMDD_HHMMSS_VAO_<UID>.jpg
anh_ra/                  Ảnh xe đi ra:  YYYYMMDD_HHMMSS_RA_<UID>.jpg
lich_su_gui_xe.csv       Lịch sử sự kiện
```

- Ảnh trùng tên được thêm hậu tố `_1`, `_2`, ...
- Cột CSV: `event,uid,card_type,timestamp_str,image_path`.
- Không nên mở `lich_su_gui_xe.csv` bằng Excel trong lúc ứng dụng đang chạy vì Excel có thể khóa file.

---

## 🛠️ Build bản `.exe` độc lập

Tại thư mục `QuanLyGuiXe_Nhom6_Source`:

```bat
build_windows.bat
```

Script sẽ cài `requirements.txt` + PyInstaller, sau đó build `QuanLyGuiXe_Webcam.exe` (`--onefile --windowed`) ngay trong thư mục source. Người dùng cuối chạy file `.exe` mà không cần cài Python hay thư viện.

---

## ✅ Kiểm thử

Tại thư mục `QuanLyGuiXe_Nhom6_Source`:

```bat
py -m unittest discover -s tests -v
```

Bộ test dùng thiết bị giả lập (mock) cho OpenCV, Pillow và pyserial; kiểm tra parser giao thức Arduino, CSV không có BOM ở giữa file, chống trùng tên ảnh, lỗi lưu ảnh không ghi CSV, và xử lý đóng serial. **Không cần webcam hay Arduino thật để chạy test.**

---

## ⚠️ Giới hạn & lưu ý

- **Không nhận diện biển số xe** và không có AI/OCR; UID do Arduino cung cấp.
- Cần **webcam và Arduino vật lý** để kiểm thử phần cứng thực tế; bộ test tự động chỉ mock thiết bị, chưa thay thế kiểm thử với mạch và camera thật.
- Camera điện thoại qua Wi-Fi cần cùng mạng LAN với laptop và đúng URL video từ app IP Webcam.
- Lịch sử lưu cục bộ bằng CSV và ảnh trong thư mục chương trình; không có đồng bộ cloud hay cơ sở dữ liệu.
- Bản `.exe` tự build chưa được ký số, Windows có thể hiển thị cảnh báo SmartScreen ở lần chạy đầu.

---

## 👥 Nhóm thực hiện

**Nhóm 6** - Đồ án Quản lý Gửi xe (Arduino + Webcam).
