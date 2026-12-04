@echo off
chcp 65001 >nul
title AI 长文总结排版神器 (联动 LM Studio)

echo ==========================================
echo 正在初始化自动化总结环境，请稍候...
echo ==========================================

if exist "venv\Scripts\activate.bat" goto start_env

echo [状态] 首次运行，正在创建独立的虚拟环境 (venv)...
python -m venv venv
echo [状态] 虚拟环境创建完毕！

:start_env
echo [状态] 正在激活虚拟环境...
call venv\Scripts\activate

echo [状态] 正在配置核心依赖...
echo gradio > requirements.txt
echo python-docx >> requirements.txt
:: 关键库：我们用 openai 库对接 LM Studio，因为它是完美兼容的
echo openai >> requirements.txt

echo [状态] 正在安装核心库 (国内镜像加速)...
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

echo =========================================================================
echo ⚠️ 【启动前必看】
echo 1. 请打开 LM Studio，加载好你的 9B 模型。
echo 2. 点击左侧双向箭头图标 (Local Server)。
echo 3. 点击顶部绿色的 "Start Server" 按钮。
echo =========================================================================

echo [状态] 依赖检查完毕，正在启动网页控制台...
python app_summary.py

echo.
echo [提示] 程序已运行结束或发生错误。
pause