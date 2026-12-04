@echo off
chcp 65001 >nul
title ☯️ 岐黄中医智库引擎 - 核心控制台

echo ===================================================
echo 🌿 欢迎使用 岐黄中医智库引擎 (v2.0 医典解析版) 🌿
echo ===================================================
echo.

:: 检查本地隔离环境是否存在
if exist "venv\Scripts\activate.bat" goto start_env

echo [状态] 检测到首次运行，正在为您创建隔离的本地环境 (venv)...
python -m venv venv
if errorlevel 1 (
    echo ❌ 致命错误：Python 环境创建失败！请确保您的电脑已正确安装 Python 并添加到了系统环境变量 (PATH)。
    pause
    exit
)
echo [状态] 虚拟环境创建完毕！
echo.

:start_env
echo [状态] 正在激活中医引擎虚拟环境...
call venv\Scripts\activate

echo [状态] 正在自动配置核心依赖清单...
echo fastapi > requirements.txt
echo uvicorn >> requirements.txt
echo python-multipart >> requirements.txt
echo openai >> requirements.txt
echo python-docx >> requirements.txt
:: 专门为中医典籍新增的 PDF 底层解析引擎
echo PyPDF2 >> requirements.txt

echo [状态] 正在通过国内加速节点核对并安装组件...
echo (注意：仅首次运行或缺少组件时需要下载，请耐心等待进度条走完)
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

echo.
echo ===================================================
echo ✅ 系统底层环境准备就绪！正在唤醒中医大模型智库...
echo 🌐 网页控制台即将自动在默认浏览器中打开。
echo ⚠️ 【警告】程序使用期间请【绝对不要】关闭本黑色命令行窗口！
echo ===================================================
echo.

:: 自动打开浏览器跳转到本地网页
start "" "http://127.0.0.1:8000"

:: 启动 Python 核心大脑
python main.py

echo.
echo [提示] 引擎主程序已安全退出或发生异常。
pause