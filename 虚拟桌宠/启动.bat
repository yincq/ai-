@echo off
chcp 65001 >nul
title Pinky AI Desktop Pet Pro V20 - 一键启动器
color 0d

echo ==============================================================
echo    🐾 Pinky AI Desktop Pet Pro (V20 桌面虚拟伴侣终极版)
echo ==============================================================
echo.

python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未检测到 Python 环境！请确保已安装 Python 3.8+ 并勾选 Add Python to PATH。
    pause
    exit /b 1
)

echo [1/3] 已检测到 Python 环境！正在检查透明桌面窗口组件 (PyQt5 + PyQtWebEngine)...
python -c "import PyQt5.QtWidgets, PyQt5.QtWebEngineWidgets" >nul 2>&1
if %errorlevel% neq 0 (
    echo [提示] 首次运行：正在为您自动安装桌面透明置顶组件 PyQt5 与 PyQtWebEngine...
    pip install PyQt5 PyQtWebEngine -i https://pypi.tuna.tsinghua.edu.cn/simple
)

echo [2/3] 正在扫描 models/ 目录下的 Live2D 皮套与挂载 data/pet_memory.db 永久记忆库...
echo [3/3] 正在启动桌面透明伴侣窗口 (快捷键 Alt+Z 可随时一键隐藏/唤出，右下角托盘可控制)...
echo.

python app.py

if %errorlevel% neq 0 (
    echo.
    echo [提示] 正在切换至独立应用窗口模式启动...
    python app.py --browser
    pause
)