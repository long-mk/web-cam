@echo off
setlocal
cd /d "%~dp0"

rem Chon Python: uu tien lenh "py", neu khong co thi dung "python"
where py >nul 2>nul
if %errorlevel%==0 (
    set "PY=py"
) else (
    set "PY=python"
)

echo [1/2] Cai dat thu vien (opencv-python, pyserial, Pillow, PyInstaller)...
%PY% -m pip install -r "%~dp0requirements.txt" pyinstaller
if errorlevel 1 (
    echo Loi: khong cai duoc thu vien.
    exit /b 1
)

set "BUILD_DIR=%~dp0..\build_webcam_exe"
echo [2/2] Dang build QuanLyGuiXe_Webcam.exe ...
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name QuanLyGuiXe_Webcam ^
    --distpath "%~dp0." ^
    --workpath "%BUILD_DIR%\work" ^
    --specpath "%BUILD_DIR%" ^
    "%~dp0webcam_gui_xe_nhom6.py"
if errorlevel 1 (
    echo Loi: PyInstaller build that bai.
    exit /b 1
)

if not exist "%~dp0QuanLyGuiXe_Webcam.exe" (
    echo Loi: khong tim thay QuanLyGuiXe_Webcam.exe sau khi build.
    exit /b 1
)

echo Build thanh cong: %~dp0QuanLyGuiXe_Webcam.exe
endlocal
