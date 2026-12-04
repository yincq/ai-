@echo off
chcp 65001 >nul
title GitHub 极简中文桌面管家
cd /d "%~dp0"

set "PY_CMD="
where python >nul 2>nul && set "PY_CMD=python"
if "%PY_CMD%"=="" (
    where py >nul 2>nul && set "PY_CMD=py -3"
)

if "%PY_CMD%"=="" (
    echo [错误] 未检测到 Python 3 环境，请先确认 Python 已加入系统 PATH。
    pause
    exit /b 1
)

echo 正在检查运行依赖（首次启动将通过国内清华源自动安装 PySide6 / requests / playwright）...
%PY_CMD% -c "import PySide6, requests, playwright" >nul 2>nul
if errorlevel 1 (
    echo 首次运行，正在安装必要组件，请稍候...
    %PY_CMD% -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple --upgrade PySide6 requests playwright
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请检查网络连接。
        pause
        exit /b 1
    )
)

echo 正在启动 GitHub 极简中文桌面管家...
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw main.py
    exit /b 0
)

where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw -3 main.py
    exit /b 0
)

%PY_CMD% main.py
pause
