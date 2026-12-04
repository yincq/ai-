@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ========================================
echo 🚀 LoveCopilot V10 商业局域网旗舰版
echo ========================================

echo [1/4] 正在检测 Python 环境...
python --version >nul 2>&1
if errorlevel 1 goto ERROR_PYTHON

echo [2/4] 正在配置虚拟环境...
if exist "venv\Scripts\activate.bat" goto VENV_EXISTS
python -m venv venv
:VENV_EXISTS
call venv\Scripts\activate.bat

echo [3/4] 正在校验依赖库...
if exist "requirements.txt" goto INSTALL_REQ
pip install fastapi uvicorn openai python-dotenv python-multipart -i https://pypi.tuna.tsinghua.edu.cn/simple
goto INSTALL_DONE

:INSTALL_REQ
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

:INSTALL_DONE

echo [4/4] 🚀 正在拉起 FastAPI 后端大脑...
cd backend
if not exist "main.py" goto ERROR_MAIN

:: 【终极修复】直接运行 main.py，完美激活底部的 IP 打印代码！
python main.py
goto END

:ERROR_PYTHON
echo ❌ 找不到 Python！
pause
exit /b

:ERROR_MAIN
echo ❌ 找不到 backend\main.py！
pause
exit /b

:END
pause