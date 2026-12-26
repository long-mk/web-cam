# Ứng dụng Webcam Quản lý Gửi xe - Nhóm 6 (Windows)

Ứng dụng Tkinter + OpenCV đọc sự kiện từ Arduino qua Serial 9600 baud:

```text
CAM,ENTRY,<UID>,<unix_timestamp>
CAM,EXIT,<UID>,<unix_timestamp>
```

Ngoài ra ứng dụng có **nhận diện loại phương tiện** bằng model YOLOX-s COCO chạy cục bộ qua OpenCV DNN, hiển thị khung nhận diện trên camera trực tiếp và trong ảnh sự kiện, đồng thời ghi loại xe + độ tin cậy vào CSV. Giao diện hiển thị tiếng Việt **Xe đạp / Ô tô / Xe máy / Xe buýt / Xe tải**; CSV vẫn lưu mã nội bộ tiếng Anh `bicycle` / `car` / `motorcycle` / `bus` / `truck` để tương thích dữ liệu cũ. Toàn bộ chữ hiển thị trên ứng dụng là tiếng Việt có dấu. Ứng dụng **không nhận diện biển số xe** (không OCR).

## 1. Cài đặt

1. Cài **Python 3** cho Windows (python.org), nhớ tick **Add python.exe to PATH**. Tkinter có sẵn trong bản cài Python chính thức.
2. Mở **Command Prompt** hoặc **PowerShell** tại thư mục `exports` (nơi chứa `webcam_gui_xe_nhom6.py`), rồi cài thư viện:

```bat
py -m pip install -r requirements.txt
```

Nếu dùng lệnh `python` thay cho `py` cũng được. Các thư viện gồm `opencv-python>=4.8.0` (kèm `numpy`), `pyserial`, `Pillow`.

Thư mục `models/` cần nằm cạnh file `.py`:

```text
models/
├── object_detection_yolox_2022nov.onnx   # YOLOX-s COCO (OpenCV Zoo), ~35.9 MB
├── README.md                             # mô tả model gốc từ OpenCV Zoo
└── LICENSE                               # Apache-2.0 của OpenCV Zoo
```

## 2. Chạy ứng dụng

```bat
py webcam_gui_xe_nhom6.py
```

Có thể chạy thử khi chưa cắm Arduino: chọn camera rồi bấm **Thử VÀO** / **Thử RA**.

### Lật ngang ảnh camera

- Tích chọn **Lật ngang ảnh camera** trên thanh điều khiển phía trên khung camera để lật ngang (mirror) hình ảnh; mặc định **tắt**.
- Khi bật, ảnh được lật ngang **đồng bộ** ở cả ba nơi: khung camera trực tiếp, khung nhận diện phương tiện (model nhận diện chính khung đã lật nên tọa độ khung khớp ảnh) và ảnh sự kiện lưu vào `anh_vao/` / `anh_ra/`. Ảnh lịch sử cũ không bị thay đổi.

### Nhận diện phương tiện

- Model `YOLOX-s` (COCO 80 lớp, OpenCV Zoo, `object_detection_yolox_2022nov.onnx`) chỉ giữ 5 lớp phương tiện nội bộ: `bicycle` (1) → hiển thị **Xe đạp**, `car` (2) → **Ô tô**, `motorcycle` (3) → **Xe máy**, `bus` (5) → **Xe buýt**, `truck` (7) → **Xe tải**. Các lớp khác (người, chó, mèo, ...) bị bỏ qua.
- Thanh điều khiển ngay trên khung camera trực tiếp:
  - **Nhận diện phương tiện**: bật/tắt nhận diện. Khi tắt, app chỉ chụp ảnh và ghi lịch sử như cũ.
  - **Ngưỡng tin cậy**: trượt trong khoảng `0.10 – 0.70`, mặc định `0.20`. Hạ ngưỡng (ví dụ `0.10 – 0.15`) giúp bắt được vật thể nhỏ/khó như xe đồ chơi nhưng dễ sinh nhận diện nhầm; nâng ngưỡng giúp chắc chắn hơn nhưng dễ bỏ sót.
  - Dòng trạng thái **Nhận diện:** hiển thị loại xe và số lượng đang thấy, ví dụ `Nhận diện: Ô tô ×1, Xe máy ×2 (tổng 3)`, `Nhận diện: không thấy xe`, `Nhận diện: tắt`.
- Khung nhận diện (tên lớp tiếng Việt + độ tin cậy, ví dụ `Ô tô 0.87`) được vẽ trên camera trực tiếp và **được vẽ luôn vào ảnh sự kiện** lưu trong `anh_vao/` / `anh_ra/`.
- Model được tải trong thread nền; nếu thiếu file model hoặc model lỗi, ứng dụng **vẫn chạy bình thường** (chụp ảnh, ghi CSV) và hiện `Nhận diện: không tải được mô hình (vẫn chụp ảnh bình thường)`. Lỗi nhận diện khi chụp cũng không chặn việc lưu ảnh/CSV.
- Máy không có GPU vẫn chạy CPU (mỗi lần nhận diện khoảng 0.2–0.5 giây tùy CPU). Ảnh sự kiện được nhận diện đồng bộ lúc chụp nên có thể trễ nhẹ.

**Lưu ý về mô hình nhỏ / xe đồ chơi:** đây là detector COCO huấn luyện trên ảnh thực tế, **không đảm bảo** nhận ra xe đồ chơi kích thước nhỏ. Model có thể gắn nhãn nội bộ `bicycle`/`car`/`motorcycle`/`truck` (hiển thị Xe đạp/Ô tô/Xe máy/Xe tải) cho xe đồ chơi nếu thấy đủ rõ, nhưng **không phân biệt được xe thật và xe đồ chơi**. Riêng xe đạp: ứng dụng chỉ bổ sung lớp COCO `bicycle` (ID 1) vào bộ lọc lớp; chưa kiểm thử trên xe đạp đồ chơi thật, và xe đạp đồ chơi kích thước nhỏ có thể vẫn quá nhỏ so với model COCO tiền huấn luyện nên có thể không được nhận ra. Để tăng khả năng nhận diện: đặt camera gần vật thể, vật thể chiếm phần lớn khung hình, đủ sáng, ít vật che; thử hạ ngưỡng xuống `0.10 – 0.15` và theo dõi dòng trạng thái. Không dùng model này để nhận diện biển số.

### Xem lại ảnh lịch sử trong ứng dụng

- Hai khung **ẢNH XE ĐI VÀO** và **ẢNH XE ĐI RA** là nơi xem lại lịch sử ảnh ngay trong app: dùng nút `<` `>` để chuyển ảnh trước/sau, số thứ tự hiển thị dạng `2 / 5`; thông tin thẻ, loại thẻ, loại phương tiện và giờ chụp nằm ngay dưới ảnh. Nút **Mở thư mục** ở góc phải tiêu đề mỗi khung mở nhanh toàn bộ thư mục ảnh (`anh_vao/` hoặc `anh_ra/`) bằng File Explorer (trên Windows; hệ điều hành khác dùng `xdg-open`); thư mục được tạo trước nếu chưa có, và nếu không mở được thì ứng dụng hiển thị hộp thoại kèm đường dẫn ảnh.
- Nút **Xóa ảnh** (màu đỏ, cạnh `<` `>`) xóa **đúng ảnh đang chọn** và **đúng dòng CSV tương ứng**. Trước khi xóa luôn hỏi xác nhận (`Có`/`Không`) kèm tên file, sự kiện (`VÀO`/`RA`), mã thẻ, loại thẻ, thời gian và loại phương tiện; nếu chưa chọn ảnh nào thì nút không làm gì.
  - Chỉ xóa ảnh đã chọn và dòng CSV khớp đúng `event` (`ENTRY`/`EXIT`) + đường dẫn chuẩn hóa (đọc/ghi bằng `csv` module nên đường dẫn có dấu phẩy/ngoặc kép vẫn đúng; header UTF-8 có BOM, không chèn BOM giữa file). Không xóa ảnh khác và không tự xóa sự kiện VÀO/RA còn lại của cùng mã thẻ.
  - Trước khi ghi lại CSV, ứng dụng tạo bản sao lưu `lich_su_gui_xe.csv.bak_<thời gian>` và ghi bằng file tạm + `os.replace` (atomic). Nếu cập nhật CSV lỗi thì **file ảnh và lịch sử trong app giữ nguyên**; nếu xóa file ảnh lỗi thì CSV được khôi phục từ bản gốc và ứng dụng báo lỗi, không thay đổi gì khác.
  - Nếu file ảnh đã bị xóa/mất trước đó, hộp thoại xác nhận ghi rõ và ứng dụng vẫn cho xóa dòng CSV tương ứng.
  - Sau khi xóa thành công: bỏ đúng bản ghi khỏi khung tương ứng, chọn ảnh gần nhất còn hợp lệ (hoặc hiển thị `0 / 0` nếu hết ảnh), tính lại số xe trong bãi từ các dòng `ENTRY`/`EXIT` còn lại và cập nhật thanh trạng thái.
- File ảnh cũng có thể bị xóa tự động khi ghi ảnh thất bại (dọn file ghi dở) để lần chụp sau không bị trùng tên.
- Nút **Làm mới** trên thanh trên cùng đọc lại `lich_su_gui_xe.csv` từ đầu (không nhân đôi ảnh đã có), cập nhật danh sách cổng COM, số xe trong bãi, dòng trạng thái nhận diện và thanh trạng thái (ghi rõ trạng thái camera, Arduino, model). Làm mới **không mở lại camera** và **không ngắt kết nối Arduino** đang chạy.
- Khi khởi động, lịch sử trong CSV được tải sẵn vào 2 khung; nếu không đọc được CSV, thanh trạng thái báo lỗi và danh sách trong app được làm trống an toàn (file CSV không bị xóa).

## 3. Chọn camera

- `Camera 0 (tích hợp)`: webcam tích hợp.
- `Camera 1 (USB / điện thoại)` / `Camera 2 (USB / điện thoại)`: webcam USB hoặc điện thoại dùng Iriun/DroidCam (cắm USB hoặc chung Wi-Fi).
- `Điện thoại (Wi-Fi)`: chọn mục này, nhập link video dạng `http://192.168.x.x:8080/video` từ app IP Webcam trên điện thoại.

Sau khi chọn, bấm **Bật camera** để mở camera; khi camera đang mở, nút này đổi thành **Tắt camera** (bấm lần nữa để tắt). Ứng dụng mặc định mở `Camera 0 (tích hợp)` khi khởi động.

- **Mở/đọc camera chạy ở thread nền (không chặn giao diện):** việc mở `VideoCapture` và đọc từng khung hình do worker riêng đảm nhiệm; giao diện Tk chỉ lấy bản sao khung hình mới nhất theo nhịp ~30 ms nên vẫn phản hồi khi webcam/Wi-Fi chậm.
- **Lỗi hoặc mất luồng:** nếu không mở được camera, đọc khung hình bị lỗi, hoặc nguồn trả về rỗng liên tiếp (ví dụ điện thoại ngắt kết nối), worker tự nhả camera và chuyển sang trạng thái lỗi; khung camera + thanh trạng thái hiển thị thông báo lỗi (một lần, không lặp hộp thoại) và nút trở về **Bật camera**. Tắt camera (**Tắt camera**) chỉ gửi tín hiệu dừng và trả về ngay; ảnh cũ bị xóa để không dùng lại khung hình cũ khi chụp.
- **Timeout mạng (best-effort):** với link Wi-Fi/RTSP, ứng dụng thử đặt timeout mở ~5 giây và timeout đọc ~2 giây của FFmpeg (`CAP_PROP_OPEN_TIMEOUT_MSEC`, `CAP_PROP_READ_TIMEOUT_MSEC`), tự fallback mở bình thường nếu backend không hỗ trợ. Nếu driver/backend bỏ qua timeout và lệnh đọc bị kẹt, giao diện vẫn không treo; ứng dụng giới hạn tối đa 2 worker dự phòng và tạm từ chối mở camera mới cho tới khi worker cũ thoát (bấm lại sau vài giây). App đóng sẽ gửi tín hiệu dừng camera mà không chờ worker đang kẹt.

## 4. Nối Arduino

1. Cắm Arduino Uno qua USB. **Tắt Serial Monitor** trong Arduino IDE để không chiếm cổng COM.
2. Trên ứng dụng, bấm nút làm mới `↻`, chọn đúng cổng `COM` rồi bấm **Kết nối mạch** (tốc độ cố định 9600 baud).
3. Trên LCD 20x4 của mạch, vào mục `GUI XE VA LAY XE`.
4. Khi quẹt thẻ và xe qua cảm biến, Arduino gửi chuỗi `CAM,ENTRY,...` hoặc `CAM,EXIT,...`; ứng dụng tự chụp ảnh và ghi lịch sử.

## 5. Thư mục lưu trữ (ảnh chụp + CSV lịch sử)

**Vị trí dữ liệu tùy cách chạy:**

- Chạy bằng mã nguồn (`py webcam_gui_xe_nhom6.py`): dữ liệu nằm **cạnh file `.py`** (thư mục `exports`).
- Chạy bằng bản `.exe` (kể cả bản cài đặt): dữ liệu nằm tại **`%LOCALAPPDATA%\QuanLyGuiXeWebcam\data`** (ví dụ `C:\Users\<tên>\AppData\Local\QuanLyGuiXeWebcam\data`), gồm `anh_vao\`, `anh_ra\`, `lich_su_gui_xe.csv`. Thư mục này **nằm ngoài thư mục cài đặt**, nên được giữ nguyên khi cập nhật hoặc gỡ cài đặt và không cần quyền ghi vào thư mục cài đặt. (Bản `.exe` cũ lưu dữ liệu cạnh file `.exe`; nếu cần dùng lại dữ liệu cũ, hãy chép `anh_vao/`, `anh_ra/`, `lich_su_gui_xe.csv` vào đường dẫn mới — ứng dụng không tự di chuyển.)

Các file/thư mục được tạo:

- `anh_vao/`: ảnh xe đi vào, tên dạng `YYYYMMDD_HHMMSS_VAO_<UID>.jpg`. Nếu trùng tên (cùng UID, cùng giây) sẽ thêm `_1`, `_2`, ... (kèm khung nhận diện nếu có).
- `anh_ra/`: ảnh xe đi ra, tên dạng `YYYYMMDD_HHMMSS_RA_<UID>.jpg` (quy tắc chống trùng tương tự).
- `lich_su_gui_xe.csv`: lịch sử các lượt chụp, header UTF-8 có BOM để mở trực tiếp bằng Excel; các dòng ghi thêm không chèn BOM.

Cột CSV (7 cột):

```text
event,uid,card_type,timestamp_str,image_path,vehicle_type,vehicle_confidence
```

- `vehicle_type`: mã nội bộ tiếng Anh `bicycle` / `car` / `motorcycle` / `bus` / `truck` (lớp có điểm cao nhất trong ảnh sự kiện) để tương thích dữ liệu cũ; giao diện, ảnh và thông tin lịch sử hiển thị tiếng Việt tương ứng **Xe đạp** / **Ô tô** / **Xe máy** / **Xe buýt** / **Xe tải**. Để trống nếu tắt nhận diện, không thấy xe, hoặc model không khả dụng.
- `vehicle_confidence`: độ tin cậy dạng `0.87` (2 chữ số thập phân), để trống nếu không có loại xe.
- `card_type`: CSV vẫn lưu mã nội bộ `LUOT` / `NGAY` / `THANG` / `CHUA GAN` như các bản trước; giao diện hiển thị **LƯỢT** / **NGÀY** / **THÁNG** / **CHƯA GÁN**. Dữ liệu CSV cũ được đọc lại bình thường và tự chuyển sang nhãn tiếng Việt khi hiển thị.

Lưu ý:
- Nếu `cv2.imwrite` lỗi, ứng dụng báo trên thanh trạng thái và **không** ghi CSV / không cập nhật lịch sử cho lượt đó.
- **Tương thích lịch sử cũ:** file CSV 5 cột của bản trước (`event,uid,card_type,timestamp_str,image_path`) được tự sao lưu thành `lich_su_gui_xe.csv.bak_<thời gian>` rồi thay header bằng bản 7 cột, giữ nguyên toàn bộ dòng cũ (không xóa lịch sử); các dòng cũ thiếu 2 cột mới được đọc với loại xe để trống và hiển thị `Phương tiện: -`. File CSV trống hoặc header lỗi cũng được sao lưu tương tự trước khi sửa.
- Không nên mở `lich_su_gui_xe.csv` bằng Excel trong lúc đang chạy ứng dụng (Excel khóa file có thể làm lỗi ghi CSV).
- Việc Việt hóa chỉ áp dụng cho giao diện ứng dụng. Firmware Arduino và chuỗi giao thức (`CAM,ENTRY`/`CAM,EXIT`, `ENTRY`/`EXIT`, tên cột CSV, giá trị `LUOT`/`NGAY`/`THANG`/`CHUA GAN`, `bicycle`/`car`/`motorcycle`/`bus`/`truck`) **không đổi**; chữ trên LCD 20x4 của mạch vẫn giữ dạng không dấu như firmware hiện tại.

## 6. Dùng bản `.exe` độc lập (không cần cài Python)

File `QuanLyGuiXe_Webcam.exe` (cùng thư mục `exports`) đã đóng gói sẵn OpenCV, Pillow, pyserial, Tkinter, **model nhận diện** và **icon ứng dụng** (nằm trong gói, không cần thư mục `models/` / `icon/` cạnh file `.exe`). Chỉ cần nhấp đúp để chạy; ảnh và `lich_su_gui_xe.csv` được tạo tại `%LOCALAPPDATA%\QuanLyGuiXeWebcam\data` (xem mục 5).

Muốn build lại từ mã nguồn trên Windows: nhấp đúp hoặc chạy `build_windows.bat` trong thư mục `exports`. Script tự cài `requirements.txt` + PyInstaller, đóng gói `models/` và `icon/` bằng `--add-data`, gắn icon bằng `--icon icon\QuanLyGuiXeWebcam.ico`, thư mục tạm đặt ở `..\build_webcam_exe`; sau đó nếu tìm thấy **Inno Setup 6** (`ISCC.exe` trong PATH hoặc thư mục cài mặc định) script tự biên dịch `installer\QuanLyGuiXeWebcam.iss` thành `QuanLyGuiXeWebcam_Setup.exe`. Nếu chưa có Inno Setup 6, script vẫn tạo `.exe` và in hướng dẫn cài Inno Setup 6 (https://jrsoftware.org/isdl.php) rồi chạy lại.

## 7. Bộ cài đặt Windows (Setup) và gỡ cài đặt

File `QuanLyGuiXeWebcam_Setup.exe` (Inno Setup, phiên bản `1.0.0`) cài đặt theo **từng người dùng**, không cần quyền admin:

- Cài vào `%LOCALAPPDATA%\Programs\QuanLyGuiXeWebcam` (mặc định; có thể đổi trong bộ cài), **không dùng Program Files**.
- Tạo shortcut trong **Start Menu**; shortcut **Desktop** là tùy chọn (task `desktopicon`, mặc định không tick).
- Đăng ký trong **Settings → Apps → Installed apps** (và Control Panel) với tên `Quản lý gửi xe Webcam - Nhóm 6`; có thể chọn chạy ứng dụng ngay sau khi cài.
- Icon của bộ cài, shortcut, cửa sổ ứng dụng và file `.exe` dùng chung icon `icon\QuanLyGuiXeWebcam.ico` (16–256 px).
- Cài im lặng (không hiện hộp thoại):

```bat
QuanLyGuiXeWebcam_Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
```

Thêm `/MERGETASKS="desktopicon"` nếu muốn tạo shortcut Desktop; thêm `/DIR="D:\ThuMuc"` nếu muốn đổi thư mục cài. Muốn không tạo nhóm Start Menu, thêm `/NOICONS`.

**Gỡ cài đặt:** vào Settings → Apps (hoặc chạy `unins000.exe` trong thư mục cài đặt). Bộ gỡ chỉ xóa các file đã cài (`QuanLyGuiXe_Webcam.exe`, README, icon, tài liệu giấy phép), shortcut và mục đăng ký; **không xóa dữ liệu người dùng** trong `%LOCALAPPDATA%\QuanLyGuiXeWebcam\data`. Nếu muốn xóa cả dữ liệu, hãy tự xóa thư mục đó sau khi gỡ.

Lưu ý: cả `QuanLyGuiXe_Webcam.exe`, `QuanLyGuiXeWebcam_Setup.exe` lẫn file đã cài đều **chưa được ký số**, nên Windows SmartScreen có thể cảnh báo ở lần chạy đầu — chọn "More info → Run anyway" nếu bạn tin tưởng nguồn.

## 8. Chạy kiểm thử (không cần webcam/Arduino thật)

Tại thư mục `exports`:

```bat
py -m unittest discover -s tests -v
```

Bộ test (60 test) dùng thiết bị giả lập (mock) cho OpenCV/Pillow/pyserial, kiểm tra: parser giao thức; CSV không có BOM ở giữa file; chống trùng tên ảnh; lưu ảnh thất bại không ghi CSV; đóng serial an toàn; ánh xạ lớp COCO (bicycle/car/motorcycle/bus/truck) và nhãn hiển thị tiếng Việt (Xe đạp/Ô tô/Xe máy/Xe buýt/Xe tải) trên overlay, dòng trạng thái, lịch sử, gồm ID 1 `bicycle`, màu khung riêng biệt và ghi `bicycle` vào CSV; giải mã output YOLOX + NMS (giữ `bicycle`, lọc lớp không phải phương tiện); ghi `vehicle_type`/`vehicle_confidence`/`card_type` tiếng Anh vào CSV nhưng hiển thị tiếng Việt có dấu (LƯỢT/NGÀY/THÁNG/CHƯA GÁN) trong UI; migrate CSV 5 cột cũ và đọc lại lịch sử cũ; service nhận diện chịu lỗi khi thiếu model hoặc inference lỗi; nút **Làm mới** gọi 2 lần không nhân đôi lịch sử, dựng lại chỉ số/parked UID và không mở lại camera/ngắt serial; CSV lỗi khi làm mới được xử lý an toàn; 2 nút **Mở thư mục** trỏ đúng `_open_folder(DIR_ENTRY)` / `_open_folder(DIR_EXIT)`, nút **Làm mới** nối đúng vào `refresh_all`, nút `<` `>` của 2 khung gọi `_step_entry` / `_step_exit`; `_open_folder` tạo thư mục, dùng `os.startfile` trên Windows hoặc `xdg-open` trên hệ điều hành khác và hiện hộp thoại khi lỗi; 2 nút **Xóa ảnh** nối đúng `_delete_entry_image` / `_delete_exit_image`; hủy xác nhận không thay đổi gì; xóa ảnh vào/ra chỉ xóa đúng ảnh + đúng dòng CSV (kể cả đường dẫn có dấu phẩy), giữ ảnh và sự kiện còn lại, cập nhật chỉ số/counter/parked UID; lỗi backup/ghi CSV giữ nguyên ảnh và UI; lỗi xóa file ảnh thì rollback CSV; ảnh đã mất vẫn xóa được dòng CSV sau xác nhận; không có ảnh đang chọn thì không hỏi; tùy chọn **Lật ngang ảnh camera** mặc định tắt, khi bật lật đồng bộ live view + detection + ảnh sự kiện; camera worker mở/đọc trong thread nền (không phải main/Tk), `stop()` trả về ngay và frame đến muộn không bị publish, lỗi mở/đọc/nguồn rỗng chuyển sang trạng thái lỗi có backoff (không busy-spin), timeout URL có fallback, restart thế hệ mới bỏ qua frame cũ và giới hạn tối đa 2 worker; UI poll snapshot không gọi `.read()`/`.release()`/`VideoCapture`, vẫn schedule tick khi worker bị kẹt, nút **Bật camera**/**Tắt camera** dùng `_toggle_camera`, lỗi camera chỉ báo một lần, `on_close` chỉ gửi tín hiệu dừng; nhãn UI chính đều có dấu tiếng Việt và không còn nhãn cũ không dấu; đường dẫn dữ liệu khi chạy `.py`/`.exe` (LocalAppData); icon `.ico` đủ 7 kích thước 16–256 px, gắn icon cửa sổ và fallback an toàn khi thiếu icon; cấu hình installer per-user (`PrivilegesRequired=lowest`), không có `[UninstallDelete]` và build script có `--icon`/`--add-data icon`/`ISCC`. Không cần webcam, Arduino hay model ONNX thật để chạy test (một số test camera/giải mã cần `numpy`, tự bỏ qua nếu thiếu).

## 9. Giấy phép model

Model và mã tham chiếu lấy từ [OpenCV Zoo - object_detection_yolox](https://github.com/opencv/opencv_zoo/tree/main/models/object_detection_yolox) (YOLOX-s COCO, `object_detection_yolox_2022nov.onnx`), giấy phép **Apache-2.0** — xem `models/LICENSE` và `models/README.md`. Phần mã ứng dụng và firmware trong thư mục này thuộc đồ án Nhóm 6.
