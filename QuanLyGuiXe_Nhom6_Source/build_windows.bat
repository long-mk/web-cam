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

echo [1/3] Cai dat thu vien (opencv-python, pyserial, Pillow, PyInstaller)...
%PY% -m pip install -r "%~dp0requirements.txt" pyinstaller
if errorlevel 1 (
    echo Loi: khong cai duoc thu vien.
    exit /b 1
)

set "BUILD_DIR=%~dp0..\build_webcam_exe"
echo [2/3] Dang build QuanLyGuiXe_Webcam.exe (kem icon + model nhan dien)...
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name QuanLyGuiXe_Webcam ^
    --icon "%~dp0icon\QuanLyGuiXeWebcam.ico" ^
    --version-file "%~dp0installer\version_info.txt" ^
    --add-data "%~dp0models;models" ^
    --add-data "%~dp0icon;icon" ^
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

echo [3/3] Tim Inno Setup 6 (ISCC.exe) de tao bo cai dat...
set "ISCC="
where iscc >nul 2>nul
if %errorlevel%==0 set "ISCC=iscc"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"

if not defined ISCC (
    echo Khong tim thay Inno Setup 6 ^(ISCC.exe^). Bo qua buoc tao installer.
    echo Cai Inno Setup 6 tai https://jrsoftware.org/isdl.php roi chay lai script de tao QuanLyGuiXeWebcam_Setup.exe.
    echo Build thanh cong ^(chi exe^): %~dp0QuanLyGuiXe_Webcam.exe
    exit /b 0
)

"%ISCC%" "%~dp0installer\QuanLyGuiXeWebcam.iss"
if errorlevel 1 (
    echo Loi: Inno Setup build installer that bai.
    exit /b 1
)

if not exist "%~dp0QuanLyGuiXeWebcam_Setup.exe" (
    echo Loi: khong tim thay QuanLyGuiXeWebcam_Setup.exe sau khi build.
    exit /b 1
)

echo Build thanh cong:
echo   - %~dp0QuanLyGuiXe_Webcam.exe
echo   - %~dp0QuanLyGuiXeWebcam_Setup.exe
endlocal
