@echo off
chcp 65001 >nul
title 本地算力 API 密钥打包与全异地穿透总控台
cd /d "%~dp0"

echo ====================================================================
echo   正在启动【本地算力 API 可视化总控台】(纯明文 Python 标准库版)...
echo   源码文件: ai_gateway_panel.py (零第三方依赖，无需 pip install)
echo ====================================================================

python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo.
    echo [错误] 未检测到 Python 环境！
    echo 请先前往 https://www.python.org/downloads/ 下载安装 Python 3，
    echo 安装时请务必勾选底部的 "Add Python to PATH"！
    echo.
    pause
    exit /b 1
)

python "%~dp0ai_gateway_panel.py"
if %errorlevel% neq 0 (
    echo.
    echo [提示] 程序异常退出，请查看上方报错信息。
    pause
)