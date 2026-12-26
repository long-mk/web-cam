# Ứng dụng Webcam Quản lý Gửi xe - Nhóm 6 (Windows)

Ứng dụng Tkinter + OpenCV đọc sự kiện từ Arduino qua Serial 9600 baud:

```text
CAM,ENTRY,<UID>,<unix_timestamp>
CAM,EXIT,<UID>,<unix_timestamp>
```

## 1. Cài đặt

1. Cài **Python 3** cho Windows (python.org), nhớ tick **Add python.exe to PATH**. Tkinter có sẵn trong bản cài Python chính thức.
2. Mở **Command Prompt** hoặc **PowerShell** tại thư mục `exports` (nơi chứa `webcam_gui_xe_nhom6.py`), rồi cài thư viện:

```bat
py -m pip install -r requirements.txt
```

Nếu dùng lệnh `python` thay cho `py` cũng được. Các thư viện gồm `opencv-python`, `pyserial`, `Pillow`.

## 2. Chạy ứng dụng

```bat
py webcam_gui_xe_nhom6.py
```

Có thể chạy thử khi chưa cắm Arduino: chọn camera rồi bấm **Test VÀO** / **Test RA**.

## 3. Chọn camera

- `Cam 0 (Laptop)`: webcam tích hợp.
- `Cam 1 (USB / DT)` / `Cam 2 (USB / DT)`: webcam USB hoặc điện thoại dùng Iriun/DroidCam (cắm USB hoặc chung Wi-Fi).
- `Link DT (Wi-Fi)`: chọn mục này, nhập link video dạng `http://192.168.x.x:8080/video` từ app IP Webcam trên điện thoại.

Sau khi chọn, bấm **Bat cam**. Ứng dụng mặc định mở `Cam 0` khi khởi động.

## 4. Nối Arduino

1. Cắm Arduino Uno qua USB. **Tắt Serial Monitor** trong Arduino IDE để không chiếm cổng COM.
2. Trên ứng dụng, bấm nút làm mới `↻`, chọn đúng cổng `COM` rồi bấm **Ket noi mach** (tốc độ cố định 9600 baud).
3. Trên LCD 20x4 của mạch, vào mục `GUI XE VA LAY XE`.
4. Khi quẹt thẻ và xe qua cảm biến, Arduino gửi chuỗi `CAM,ENTRY,...` hoặc `CAM,EXIT,...`; ứng dụng tự chụp ảnh và ghi lịch sử.

## 5. Thư mục lưu trữ (tạo cạnh file `.py` hoặc `.exe`)

- `anh_vao/`: ảnh xe đi vào, tên dạng `YYYYMMDD_HHMMSS_VAO_<UID>.jpg`. Nếu trùng tên (cùng UID, cùng giây) sẽ thêm `_1`, `_2`, ...
- `anh_ra/`: ảnh xe đi ra, tên dạng `YYYYMMDD_HHMMSS_RA_<UID>.jpg` (quy tắc chống trùng tương tự).
- `lich_su_gui_xe.csv`: lịch sử các lượt chụp (`event,uid,card_type,timestamp_str,image_path`), header UTF-8 có BOM để mở trực tiếp bằng Excel; các dòng ghi thêm không chèn BOM.

Lưu ý:
- Nếu `cv2.imwrite` lỗi, ứng dụng báo trên thanh trạng thái và **không** ghi CSV / không cập nhật lịch sử cho lượt đó.
- Nếu file CSV trống hoặc thiếu/sai header, ứng dụng tự sao lưu bản cũ thành `lich_su_gui_xe.csv.bak_<thời gian>` rồi dựng lại header và giữ nguyên dữ liệu cũ; không tự xóa lịch sử.
- Không nên mở `lich_su_gui_xe.csv` bằng Excel trong lúc đang chạy ứng dụng (Excel khóa file có thể làm lỗi ghi CSV).

## 6. Dùng bản `.exe` độc lập (không cần cài Python)

File `QuanLyGuiXe_Webcam.exe` (cùng thư mục `exports`) đã đóng gói sẵn OpenCV, Pillow, pyserial và Tkinter. Chỉ cần nhấp đúp để chạy; ảnh và `lich_su_gui_xe.csv` vẫn được tạo cạnh file `.exe`.

Muốn build lại từ mã nguồn trên Windows: nhấp đúp hoặc chạy `build_windows.bat` trong thư mục `exports` (script tự cài `requirements.txt` + PyInstaller, thư mục tạm đặt ở `..\build_webcam_exe`).

## 7. Chạy kiểm thử (không cần webcam/Arduino thật)

Tại thư mục `exports`:

```bat
py -m unittest discover -s tests -v
```

Bộ test dùng thiết bị giả lập (mock) cho OpenCV/Pillow/pyserial, kiểm tra parser giao thức, CSV không có BOM ở giữa file, chống trùng tên ảnh và trường hợp lưu ảnh thất bại không ghi CSV.
