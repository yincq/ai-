@echo off
chcp 65001 >nul
title 直播间 GIF 表情包选帧与 16KB 以下 PNG 批量导出工具 (162x162px)

if not exist "venv\Scripts\python.exe" (
    echo 正在创建 Python 虚拟环境...
    python -m venv venv
)

echo 正在检查并安装依赖 (PyQt5, Pillow, numpy)...
call venv\Scripts\python.exe -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
call venv\Scripts\python.exe -m pip install PyQt5 Pillow "numpy<2.0" -i https://pypi.tuna.tsinghua.edu.cn/simple

if not exist "output" mkdir output

echo.
echo 正在启动 GIF 表情包选帧与 16KB 以下 PNG 导出工具...
call venv\Scripts\python.exe app.py

pause