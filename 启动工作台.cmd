@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

set "ONLINE_URL=https://motor-design-workbench-huu3qfspwuhegfr2dtedft.streamlit.app/"

if exist ".venv\Scripts\python.exe" (
    echo 检测到本地虚拟环境 .venv，正在启动电气设计工作台...
    ".venv\Scripts\python.exe" -m streamlit run app.py --server.address localhost --browser.gatherUsageStats false
    pause
    exit /b %errorlevel%
)

python -m streamlit --version >nul 2>&1
if not errorlevel 1 (
    echo 检测到系统 Python 已安装 Streamlit，正在启动电气设计工作台...
    python -m streamlit run app.py --server.address localhost --browser.gatherUsageStats false
    pause
    exit /b %errorlevel%
)

echo ============================================================
echo   电气设计工作台启动器
echo ============================================================
echo 未检测到本地 .venv 或已安装的 Streamlit 运行环境。
echo.
echo   [1] 直接在浏览器打开公网在线演示版（推荐，在线生成需自填 DeepSeek API Key）
echo   [2] 自动创建本地环境并安装依赖后启动（需联网与 Python 3.12+/uv）
echo.
set "CHOICE=1"
set /p "CHOICE=请选择启动方式（直接回车默认选 1）: "

if "%CHOICE%"=="2" goto :install_local

echo.
echo 正在为您打开公网在线演示版：
echo   %ONLINE_URL%
start "" "%ONLINE_URL%"
ping -n 2 127.0.0.1 >nul
exit /b 0

:install_local
where uv >nul 2>&1
if not errorlevel 1 (
    echo 检测到 uv，正在通过 uv 启动本地工作台（首次运行会自动拉取依赖）...
    uv run --with-requirements requirements.txt streamlit run app.py --server.address localhost --browser.gatherUsageStats false
    pause
    exit /b %errorlevel%
)

where py >nul 2>&1
if not errorlevel 1 (
    echo 正在使用 py 创建 .venv 并安装依赖...
    py -3.13 -m venv .venv 2>nul || py -3.12 -m venv .venv 2>nul || py -m venv .venv
) else (
    where python >nul 2>&1
    if errorlevel 1 (
        echo 未找到 Python 或 uv，自动改为打开公网在线演示版：%ONLINE_URL%
        start "" "%ONLINE_URL%"
        pause
        exit /b 0
    )
    echo 正在使用 python 创建 .venv 并安装依赖...
    python -m venv .venv
)

if not exist ".venv\Scripts\python.exe" (
    echo 创建 .venv 失败，自动为您打开公网在线演示版：%ONLINE_URL%
    start "" "%ONLINE_URL%"
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 (
    echo 依赖安装失败，自动为您打开公网在线演示版：%ONLINE_URL%
    start "" "%ONLINE_URL%"
    pause
    exit /b 1
)

echo 依赖安装完成，正在启动本地工作台...
".venv\Scripts\python.exe" -m streamlit run app.py --server.address localhost --browser.gatherUsageStats false
pause
