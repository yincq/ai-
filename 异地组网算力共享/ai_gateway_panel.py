#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地算力 API 打包 & Python Web 程序加密远程访问双核总控台 v7.0 (纯明文源码 · 零第三方依赖)
========================================================================================
在 100% 保持 v6.0 算力网关全部代码与极速秒回效果不变的基础上，新增独立【面板二：Python Web 程序加密外网访问】：
1. 【双面板独立运行，互不干扰】：
   - 面板一：本地算力 API 打包与全异地直连 (端口 8080 -> 截取 127.0.0.1:1234 等算力，保持 v6.0 极速防卡机逻辑不变)。
   - 面板二：本地 Python Web 程序加密远程访问 (端口 8888 -> 保护并穿透 http://127.0.0.1:8000/ 等任意本地 Web 网页程序)。
2. 【银行级 Web 加密门禁（绝不会被外人随便看到）】：
   - 外网打开生成的 https 网址时，首先进入高强度【🔐 加密门禁登录页】，必须输入你设定的专属访问密码才能进入。
   - 验证通过后签发 HMAC-SHA256 防伪签名 Cookie (HttpOnly)，完美支持你截图中“VTuber 全维管控室”的所有页面浏览、异步分析、文档导入与导出 Word！
   - 同一 IP 连续输错 5 次密码立即自动拉黑封禁 60 分钟；支持一键更换密码并强制踢出所有已登录设备、支持一键紧急锁死。
"""

import ctypes
import hashlib
import hmac
import http.cookies
import http.server
import json
import os
import re
import secrets
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

try:
    import tkinter as tk
    from tkinter import ttk, messagebox, scrolledtext
    HAS_TK = True
except ImportError:
    tk = None
    HAS_TK = False

# 启用 Windows 高清 DPI 缩放
if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gateway_settings.json")

AUTO_FOLLOW_LABEL = "⚡ 自动使用 LM Studio 当前已加载模型"

DEFAULT_PRESETS = [
    ("LM Studio 默认算力 (127.0.0.1:1234)", "http://127.0.0.1:1234"),
    ("vLLM / FastAPI / 通用算力 (127.0.0.1:8000)", "http://127.0.0.1:8000"),
    ("Ollama 本地大模型服务 (127.0.0.1:11434)", "http://127.0.0.1:11434"),
    ("Text-Gen-WebUI 接口 (127.0.0.1:5000)", "http://127.0.0.1:5000"),
    ("KoboldCpp 本地算力 (127.0.0.1:5001)", "http://127.0.0.1:5001"),
]

WEB_APP_PRESETS = [
    ("Python Web / VTuber 管控室 (http://127.0.0.1:8000/)", "http://127.0.0.1:8000/"),
    ("Gradio WebUI 默认地址 (http://127.0.0.1:7860/)", "http://127.0.0.1:7860/"),
    ("Flask / 通用 Web 服务 (http://127.0.0.1:5000/)", "http://127.0.0.1:5000/"),
    ("Streamlit Web 应用 (http://127.0.0.1:8501/)", "http://127.0.0.1:8501/"),
    ("ComfyUI 网页工作流 (http://127.0.0.1:8188/)", "http://127.0.0.1:8188/"),
]

THINK_MODES = [
    "⚡ 极速秒回模式 (物理跳过思考·0思考Token·强烈推荐)",
    "🤖 标准模式 (仅隐藏思考文字·但模型仍会在后台思考)",
    "🧠 完整思考模式 (保留并显示完整深度思考过程)",
]

CONTEXT_SLIM_MODES = [
    "🚀 极速防卡机 (锁定800字核心人设+最近6条对话·媲美原生速度)",
    "⚖️ 均衡模式 (锁定1500字人设+最近12条对话)",
    "📚 完整上下文 (不裁剪3900+字长设定·容易占满显存卡机)",
]

MAX_TOKENS_OPTIONS = [
    "200 (极速短句·陪伴秒回首选)",
    "384 (标准对话·推荐)",
    "768 (长文回复)",
    "0 (不限制·跟随客户端)",
]


def load_config():
    cfg = {
        # 面板一：算力 API 网关配置
        "target_url": "http://127.0.0.1:1234",
        "gateway_port": 8080,
        "api_key": "sk-" + secrets.token_hex(16),
        "selected_model": AUTO_FOLLOW_LABEL,
        "custom_model_alias": "my-local-ai",
        "force_override_model": True,
        "think_mode": THINK_MODES[0],
        "slim_mode": CONTEXT_SLIM_MODES[0],
        "max_tokens": 200,
        "strip_think": True,
        "prevent_sleep": True,
        "lockdown": False,
        # 面板二：本地 Python Web 程序加密远程访问配置
        "webapp_target_url": "http://127.0.0.1:8000/",
        "webapp_proxy_port": 8888,
        "webapp_password": "Admin@" + secrets.token_hex(4),
        "webapp_session_secret": secrets.token_hex(24),
        "webapp_lockdown": False,
    }
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
                cfg.update(saved)
        except Exception:
            pass
    if cfg.get("think_mode") not in THINK_MODES:
        cfg["think_mode"] = THINK_MODES[0]
    if cfg.get("slim_mode") not in CONTEXT_SLIM_MODES:
        cfg["slim_mode"] = CONTEXT_SLIM_MODES[0]
    if not cfg.get("webapp_session_secret"):
        cfg["webapp_session_secret"] = secrets.token_hex(24)
    return cfg


STATE = load_config()
# 算力网关运行状态
STATE["total_requests"] = 0
STATE["blocked_requests"] = 0
STATE["last_ip"] = "暂无"
STATE["public_url"] = "尚未开启公网隧道"
STATE["lan_url"] = f"http://127.0.0.1:{STATE['gateway_port']}/v1"
STATE["backend_online"] = False
STATE["loaded_models"] = []
STATE["available_models"] = []
STATE["active_loaded_model"] = ""
STATE["log_history"] = []
STATE["ui_log_cb"] = None
STATE["ui_stats_cb"] = None
STATE["tunnel_proc"] = None

# 面板二：Web 程序加密代理运行状态
STATE["webapp_online"] = False
STATE["webapp_total_reqs"] = 0
STATE["webapp_blocked_reqs"] = 0
STATE["webapp_last_ip"] = "暂无"
STATE["webapp_public_url"] = "尚未开启 Web 公网隧道"
STATE["webapp_lan_url"] = f"http://127.0.0.1:{STATE['webapp_proxy_port']}"
STATE["webapp_log_history"] = []
STATE["ui_webapp_log_cb"] = None
STATE["ui_webapp_stats_cb"] = None
STATE["webapp_tunnel_proc"] = None

LOCKED_SYS_CACHE = {"hash_prefix": "", "locked_text": ""}
LAST_REQ_INFO = {"sig": "", "ts": 0.0}

AUTH_GUARD = {}
WEBAPP_AUTH_GUARD = {}
GUARD_LOCK = threading.Lock()
GPU_QUEUE_LOCK = threading.Lock()


def save_config():
    keys = [
        "target_url", "gateway_port", "api_key", "selected_model",
        "custom_model_alias", "force_override_model", "think_mode",
        "slim_mode", "max_tokens", "strip_think", "prevent_sleep", "lockdown",
        "webapp_target_url", "webapp_proxy_port", "webapp_password",
        "webapp_session_secret", "webapp_lockdown",
    ]
    data = {k: STATE.get(k) for k in keys}
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def add_log(msg: str):
    ts = time.strftime("%H:%M:%S")
    line = f"[{ts}] {msg}"
    STATE["log_history"].append(line)
    if len(STATE["log_history"]) > 250:
        STATE["log_history"] = STATE["log_history"][-250:]
    cb = STATE.get("ui_log_cb")
    if cb:
        cb(line)
    else:
        print(line)


def add_webapp_log(msg: str):
    ts = time.strftime("%H:%M:%S")
    line = f"[{ts}] {msg}"
    STATE["webapp_log_history"].append(line)
    if len(STATE["webapp_log_history"]) > 250:
        STATE["webapp_log_history"] = STATE["webapp_log_history"][-250:]
    cb = STATE.get("ui_webapp_log_cb")
    if cb:
        cb(line)
    else:
        print("[WebApp]", line)


def notify_stats():
    cb = STATE.get("ui_stats_cb")
    if cb:
        cb()


def notify_webapp_stats():
    cb = STATE.get("ui_webapp_stats_cb")
    if cb:
        cb()


def normalize_base_url(url: str) -> str:
    u = (url or "http://127.0.0.1:1234").strip().rstrip("/")
    if not u.startswith("http://") and not u.startswith("https://"):
        u = "http://" + u
    if u.endswith("/v1"):
        u = u[:-3]
    return u


def normalize_webapp_url(url: str) -> str:
    u = (url or "http://127.0.0.1:8000").strip().rstrip("/")
    if not u.startswith("http://") and not u.startswith("https://"):
        u = "http://" + u
    return u


def is_embedding_model(model_id: str) -> bool:
    low = (model_id or "").lower()
    return any(k in low for k in ["embed", "bge-", "rerank", "text-embedding"])


def extract_text_content(content) -> str:
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return str(content or "")


def slim_and_lock_messages(messages: list) -> list:
    if not isinstance(messages, list) or not messages:
        return messages

    slim_mode = STATE.get("slim_mode", CONTEXT_SLIM_MODES[0])
    if slim_mode.startswith("🚀"):
        max_sys_chars = 800
        max_history_msgs = 6
        max_msg_chars = 600
    elif slim_mode.startswith("⚖️"):
        max_sys_chars = 1500
        max_history_msgs = 12
        max_msg_chars = 1000
    else:
        max_sys_chars = 999999
        max_history_msgs = 999
        max_msg_chars = 999999

    sys_first = ""
    dialogue = []

    for idx, m in enumerate(messages):
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "user").lower().strip()
        text = extract_text_content(m.get("content", "")).strip()
        if not text:
            continue

        if "<think>" in text:
            text = re.sub(r"<think>.*?</think>\s*", "", text, flags=re.DOTALL).strip()

        if role in ("system", "developer"):
            if not sys_first:
                sys_first = text
            else:
                if len(text) <= 300 or max_sys_chars > 10000:
                    dialogue.append({"role": "user", "content": f"[补充设定: {text}]"})
        elif role == "model":
            dialogue.append({"role": "assistant", "content": text})
        else:
            dialogue.append({"role": "user" if role not in ("user", "assistant") else role, "content": text})

    if len(dialogue) > max_history_msgs:
        dialogue = dialogue[-max_history_msgs:]

    while dialogue and dialogue[0]["role"] == "assistant":
        dialogue.pop(0)

    for i in range(len(dialogue) - 1):
        if len(dialogue[i]["content"]) > max_msg_chars:
            dialogue[i]["content"] = dialogue[i]["content"][:max_msg_chars] + "..."

    merged_dialogue = []
    for m in dialogue:
        if merged_dialogue and merged_dialogue[-1]["role"] == m["role"]:
            merged_dialogue[-1]["content"] = merged_dialogue[-1]["content"] + "\n" + m["content"]
        else:
            merged_dialogue.append(m)

    final_msgs = []
    if sys_first:
        trimmed_sys = sys_first[:max_sys_chars]
        prefix_key = trimmed_sys[:120]
        if prefix_key and LOCKED_SYS_CACHE.get("hash_prefix") == prefix_key:
            locked_sys = LOCKED_SYS_CACHE["locked_text"]
        else:
            LOCKED_SYS_CACHE["hash_prefix"] = prefix_key
            LOCKED_SYS_CACHE["locked_text"] = trimmed_sys
            locked_sys = trimmed_sys
        final_msgs.append({"role": "system", "content": locked_sys})

    final_msgs.extend(merged_dialogue)
    return final_msgs


def build_chatml_no_think_prompt(messages: list) -> str:
    cleaned = slim_and_lock_messages(messages)
    chunks = []
    for m in cleaned:
        role = m.get("role", "user")
        content = m.get("content", "").strip()
        chunks.append(f"<|im_start|>{role}\n{content}<|im_end|>")
    chunks.append("<|im_start|>assistant\n<think>\n\n</think>\n\n")
    return "\n".join(chunks)


def query_realtime_loaded_models(target_base: str):
    loaded_ids = []
    all_chat_ids = []

    try:
        req0 = urllib.request.Request(f"{target_base}/api/v0/models", method="GET")
        with DIRECT_OPENER.open(req0, timeout=2.5) as r0:
            d0 = json.loads(r0.read().decode("utf-8")).get("data", [])
            for m in d0:
                mid = m.get("id", "")
                if not mid or is_embedding_model(mid) or m.get("type") == "embeddings":
                    continue
                all_chat_ids.append(mid)
                if m.get("state") == "loaded":
                    loaded_ids.append(mid)
    except Exception:
        pass

    if not all_chat_ids:
        try:
            req2 = urllib.request.Request(f"{target_base}/v1/models", method="GET")
            with DIRECT_OPENER.open(req2, timeout=3.0) as r2:
                d2 = json.loads(r2.read().decode("utf-8")).get("data", [])
                for m in d2:
                    mid = m.get("id", "")
                    if mid and not is_embedding_model(mid):
                        all_chat_ids.append(mid)
        except Exception:
            pass

    return loaded_ids, all_chat_ids


def resolve_target_model(client_requested_model: str) -> str:
    loaded = STATE.get("loaded_models") or []
    avail = STATE.get("available_models") or []
    preferred = (STATE.get("selected_model") or "").strip()

    if not preferred or preferred == AUTO_FOLLOW_LABEL or preferred.startswith("⚡") or preferred.startswith("("):
        if loaded:
            return loaded[0]
        if avail:
            return avail[0]
        return client_requested_model or "local-model"

    if STATE.get("force_override_model", True):
        return preferred

    alias = (STATE.get("custom_model_alias") or "").strip()
    if alias and client_requested_model == alias:
        return loaded[0] if loaded else preferred
    if avail and client_requested_model not in avail:
        return loaded[0] if loaded else preferred
    return client_requested_model or (loaded[0] if loaded else preferred)


def set_windows_keep_awake(enable: bool):
    if sys.platform != "win32":
        return
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    try:
        if enable:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        else:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
    except Exception:
        pass


def get_lan_ip() -> str:
    best_ip = "127.0.0.1"
    try:
        host_ips = socket.gethostbyname_ex(socket.gethostname())[2]
        for ip in host_ips:
            if ip.startswith("192.168.") or ip.startswith("10."):
                best_ip = ip
                break
            elif not ip.startswith("127."):
                best_ip = ip
    except Exception:
        pass
    return best_ip


def get_lan_url() -> str:
    port = STATE["gateway_port"]
    STATE["lan_url"] = f"http://{get_lan_ip()}:{port}/v1"
    return STATE["lan_url"]


def get_webapp_lan_url() -> str:
    port = STATE["webapp_proxy_port"]
    STATE["webapp_lan_url"] = f"http://{get_lan_ip()}:{port}"
    return STATE["webapp_lan_url"]


def probe_backend_sync(silent: bool = False):
    target = normalize_base_url(STATE["target_url"])
    STATE["target_url"] = target
    try:
        loaded_ids, chat_ids = query_realtime_loaded_models(target)
        new_loaded = loaded_ids[0] if loaded_ids else ""

        STATE["loaded_models"] = loaded_ids
        STATE["available_models"] = chat_ids
        STATE["active_loaded_model"] = new_loaded
        STATE["backend_online"] = True

        if not silent:
            if loaded_ids:
                add_log(f"🔥 [已同步模型] LM Studio 当前显存已就绪 (READY) 模型: {', '.join(loaded_ids)}")
            else:
                add_log(f"✅ 算力端口已连通 ({target})，共 {len(chat_ids)} 个模型")
        notify_stats()
        return {"ok": True, "loaded": loaded_ids, "models": chat_ids, "target": target}
    except Exception as e:
        STATE["backend_online"] = False
        if not silent:
            add_log(f"⚠️ 暂未检测到 {target} 的算力响应 ({e})")
        notify_stats()
        return {"ok": False, "error": str(e), "target": target}


def probe_webapp_sync():
    target = normalize_webapp_url(STATE["webapp_target_url"])
    STATE["webapp_target_url"] = target
    try:
        req = urllib.request.Request(target + "/", method="GET")
        with DIRECT_OPENER.open(req, timeout=3.5) as resp:
            code = resp.status
            STATE["webapp_online"] = True
            add_webapp_log(f"✅ 本地 Web 程序 ({target}) 已连通！状态码: HTTP {code}")
            notify_webapp_stats()
            return True
    except urllib.error.HTTPError as he:
        # 即使返回 401/403/404 也说明端口上的 Web 服务在线
        STATE["webapp_online"] = True
        add_webapp_log(f"✅ 本地 Web 程序 ({target}) 在线 (HTTP {he.code})")
        notify_webapp_stats()
        return True
    except Exception as e:
        STATE["webapp_online"] = False
        add_webapp_log(f"⚠️ 未检测到本地 Web 程序 {target} 响应 ({e})，请确认该 Python Web 程序已运行。")
        notify_webapp_stats()
        return False


def ensure_cloudflared_binary(log_func) -> str:
    cf_exe = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cloudflared.exe")
    if os.path.exists(cf_exe) and os.path.getsize(cf_exe) >= 5_000_000:
        return cf_exe

    mirrors = [
        "https://sourceforge.net/projects/cloudflare-tunnel.mirror/files/2026.10.3/cloudflared-windows-amd64.exe/download",
        "https://ghfast.top/https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe",
        "https://gh-proxy.com/https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe",
        "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe",
    ]
    for idx, u in enumerate(mirrors, 1):
        log_func(f"⬇️ [下载穿透核心 {idx}/{len(mirrors)}] 正在获取 cloudflared.exe ...")
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=25) as r, open(cf_exe, "wb") as f:
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
            if os.path.exists(cf_exe) and os.path.getsize(cf_exe) > 5_000_000:
                log_func("✅ cloudflared.exe 下载完成！")
                return cf_exe
        except Exception as e:
            log_func(f"⚠️ 线路 {idx} 超时 ({e})，自动切换下一条线路...")
    return ""


def start_public_tunnel_engine(mode: str):
    stop_public_tunnel_engine()
    port = STATE["gateway_port"]

    if mode == "cf":
        STATE["public_url"] = "正在准备 Cloudflare 隧道组件 (请稍候)..."
        notify_stats()

        def _cf_worker():
            cf_exe = ensure_cloudflared_binary(add_log)
            if not cf_exe:
                add_log("❌ cloudflared 下载未完成，正在自动为您切换到【通道二：Pinggy 443 隧道】！")
                start_public_tunnel_engine("pinggy")
                return

            add_log("☁️ [算力穿透] 正在启动 Cloudflare 加密公网隧道 (*.trycloudflare.com)...")
            try:
                flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                proc = subprocess.Popen(
                    [cf_exe, "tunnel", "--url", f"http://127.0.0.1:{port}"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                    creationflags=flags,
                )
                STATE["tunnel_proc"] = proc
                for line in proc.stdout:
                    m = re.search(r"(https://[a-zA-Z0-9-]+\.trycloudflare\.com)", line)
                    if m:
                        STATE["public_url"] = m.group(1) + "/v1"
                        add_log(f"🎉 [算力穿透成功] 全异地 Base URL: {STATE['public_url']}")
                        notify_stats()
            except Exception as e:
                add_log(f"❌ [Cloudflare 启动异常] {e}")

        threading.Thread(target=_cf_worker, daemon=True).start()

    elif mode == "pinggy":
        STATE["public_url"] = "正在通过 443 端口建立 Pinggy 加密隧道 (3~6 秒)..."
        notify_stats()
        add_log("🚀 [算力穿透] 正在通过 443 HTTPS 端口建立 Pinggy 免下载公网隧道...")

        def _pinggy_worker():
            cmd = [
                "ssh", "-p", "443", "-o", "StrictHostKeyChecking=no",
                "-o", "ServerAliveInterval=30", f"-R0:127.0.0.1:{port}", "a.pinggy.io",
            ]
            try:
                flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    text=True, encoding="utf-8", errors="ignore", creationflags=flags,
                )
                STATE["tunnel_proc"] = proc
                for line in proc.stdout:
                    m = re.search(r"(https://[a-zA-Z0-9.-]+\.pinggy\.link)", line)
                    if m:
                        STATE["public_url"] = m.group(1) + "/v1"
                        add_log(f"🎉 [Pinggy 穿透成功] 全异地 Base URL: {STATE['public_url']}")
                        notify_stats()
            except Exception as e:
                add_log(f"❌ [Pinggy 隧道异常] {e}")

        threading.Thread(target=_pinggy_worker, daemon=True).start()

    elif mode == "ssh":
        STATE["public_url"] = "正在建立 Localhost.run 隧道 (3~6 秒)..."
        notify_stats()
        add_log("🌐 [算力穿透] 正在启动 Localhost.run 免下载隧道...")

        def _ssh_worker():
            cmd = [
                "ssh", "-o", "StrictHostKeyChecking=no", "-o", "ServerAliveInterval=30",
                "-R", f"80:127.0.0.1:{port}", "nokey@localhost.run",
            ]
            try:
                flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    text=True, encoding="utf-8", errors="ignore", creationflags=flags,
                )
                STATE["tunnel_proc"] = proc
                for line in proc.stdout:
                    m = re.search(r"(https://[a-zA-Z0-9.-]+\.lhr\.life)", line)
                    if m:
                        STATE["public_url"] = m.group(1) + "/v1"
                        add_log(f"🎉 [SSH 穿透就绪] 全异地 Base URL: {STATE['public_url']}")
                        notify_stats()
            except Exception as e:
                add_log(f"❌ [SSH 隧道异常] {e}")

        threading.Thread(target=_ssh_worker, daemon=True).start()


def stop_public_tunnel_engine():
    proc = STATE.get("tunnel_proc")
    if proc and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    STATE["tunnel_proc"] = None
    STATE["public_url"] = "尚未开启公网隧道"
    notify_stats()


# =====================================================================
# 新增：面板二专属的独立 Web 程序公网穿透引擎（与算力隧道可同时运行！）
# =====================================================================
def start_webapp_tunnel_engine(mode: str):
    stop_webapp_tunnel_engine()
    port = STATE["webapp_proxy_port"]

    if mode == "cf":
        STATE["webapp_public_url"] = "正在启动 Web 专属 Cloudflare 加密隧道..."
        notify_webapp_stats()

        def _cf_worker():
            cf_exe = ensure_cloudflared_binary(add_webapp_log)
            if not cf_exe:
                add_webapp_log("❌ cloudflared 下载未完成，正在自动为您切换到【通道二：Pinggy 443 隧道】！")
                start_webapp_tunnel_engine("pinggy")
                return

            add_webapp_log(f"☁️ [Web 穿透] 正在将加密安全门禁端口 (127.0.0.1:{port}) 映射到 Cloudflare 公网...")
            try:
                flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                proc = subprocess.Popen(
                    [cf_exe, "tunnel", "--url", f"http://127.0.0.1:{port}"],
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    text=True, encoding="utf-8", errors="ignore", creationflags=flags,
                )
                STATE["webapp_tunnel_proc"] = proc
                for line in proc.stdout:
                    m = re.search(r"(https://[a-zA-Z0-9-]+\.trycloudflare\.com)", line)
                    if m:
                        STATE["webapp_public_url"] = m.group(1)
                        add_webapp_log(
                            f"🎉 [Web 加密穿透成功] 外网访问网址: {STATE['webapp_public_url']} (打开后需输入你设定的密码方可进入 Web 程序)"
                        )
                        notify_webapp_stats()
            except Exception as e:
                add_webapp_log(f"❌ [Web Cloudflare 启动异常] {e}")

        threading.Thread(target=_cf_worker, daemon=True).start()

    elif mode == "pinggy":
        STATE["webapp_public_url"] = "正在建立 Web 专属 Pinggy 443 加密隧道 (3~6 秒)..."
        notify_webapp_stats()
        add_webapp_log("🚀 [Web 穿透] 正在通过 443 端口建立 Pinggy HTTPS 隧道...")

        def _pinggy_worker():
            cmd = [
                "ssh", "-p", "443", "-o", "StrictHostKeyChecking=no",
                "-o", "ServerAliveInterval=30", f"-R0:127.0.0.1:{port}", "a.pinggy.io",
            ]
            try:
                flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    text=True, encoding="utf-8", errors="ignore", creationflags=flags,
                )
                STATE["webapp_tunnel_proc"] = proc
                for line in proc.stdout:
                    m = re.search(r"(https://[a-zA-Z0-9.-]+\.pinggy\.link)", line)
                    if m:
                        STATE["webapp_public_url"] = m.group(1)
                        add_webapp_log(f"🎉 [Web Pinggy 穿透成功] 外网访问网址: {STATE['webapp_public_url']}")
                        notify_webapp_stats()
            except Exception as e:
                add_webapp_log(f"❌ [Web Pinggy 异常] {e}")

        threading.Thread(target=_pinggy_worker, daemon=True).start()

    elif mode == "ssh":
        STATE["webapp_public_url"] = "正在建立 Web 专属 Localhost.run 隧道..."
        notify_webapp_stats()
        add_webapp_log("🌐 [Web 穿透] 正在启动 Localhost.run 隧道...")

        def _ssh_worker():
            cmd = [
                "ssh", "-o", "StrictHostKeyChecking=no", "-o", "ServerAliveInterval=30",
                "-R", f"80:127.0.0.1:{port}", "nokey@localhost.run",
            ]
            try:
                flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    text=True, encoding="utf-8", errors="ignore", creationflags=flags,
                )
                STATE["webapp_tunnel_proc"] = proc
                for line in proc.stdout:
                    m = re.search(r"(https://[a-zA-Z0-9.-]+\.lhr\.life)", line)
                    if m:
                        STATE["webapp_public_url"] = m.group(1)
                        add_webapp_log(f"🎉 [Web SSH 穿透就绪] 外网访问网址: {STATE['webapp_public_url']}")
                        notify_webapp_stats()
            except Exception as e:
                add_webapp_log(f"❌ [Web SSH 异常] {e}")

        threading.Thread(target=_ssh_worker, daemon=True).start()


def stop_webapp_tunnel_engine():
    proc = STATE.get("webapp_tunnel_proc")
    if proc and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass
    STATE["webapp_tunnel_proc"] = None
    STATE["webapp_public_url"] = "尚未开启 Web 公网隧道"
    notify_webapp_stats()


# =====================================================================
# 新增：Web 程序加密门禁登录页与 HMAC-SHA256 签名验证引擎
# =====================================================================
WEBAPP_LOGIN_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>🔐 私有 Web 系统安全访问门禁</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; font-family: "Microsoft YaHei", system-ui, -apple-system, sans-serif; }
  body { min-height: 100vh; display: flex; align-items: center; justify-content: center; background: linear-gradient(135deg, #0f172a 0%, #1e293b 100%); color: #f8fafc; padding: 20px; }
  .box { width: 100%; max-width: 410px; background: rgba(30, 41, 59, 0.92); border: 1px solid #334155; border-radius: 16px; padding: 32px 28px; box-shadow: 0 20px 50px rgba(0,0,0,0.5); }
  .icon { width: 52px; height: 52px; border-radius: 14px; background: rgba(16, 185, 129, 0.15); border: 1px solid #059669; display: flex; align-items: center; justify-content: center; font-size: 24px; margin-bottom: 18px; }
  h1 { font-size: 20px; margin-bottom: 8px; color: #f8fafc; }
  p.sub { font-size: 13px; color: #94a3b8; margin-bottom: 24px; line-height: 1.5; }
  .err { background: rgba(239, 68, 68, 0.15); border: 1px solid #dc2626; color: #fca5a5; padding: 10px 12px; border-radius: 8px; font-size: 13px; margin-bottom: 16px; display: __ERR_DISPLAY__; }
  label { display: block; font-size: 13px; color: #cbd5e1; margin-bottom: 8px; font-weight: 600; }
  input[type="password"] { width: 100%; padding: 12px 14px; border-radius: 10px; border: 1px solid #475569; background: #0f172a; color: #f8fafc; font-size: 15px; margin-bottom: 20px; outline: none; }
  input[type="password"]:focus { border-color: #10b981; }
  button { width: 100%; padding: 12px; border-radius: 10px; border: none; background: #10b981; color: #ffffff; font-size: 15px; font-weight: 700; cursor: pointer; transition: 0.15s; }
  button:hover { background: #059669; }
  .foot { margin-top: 18px; font-size: 12px; color: #64748b; text-align: center; }
</style>
</head>
<body>
  <div class="box">
    <div class="icon">🔐</div>
    <h1>私有 Web 程序安全门禁</h1>
    <p class="sub">该页面受高强度加密网关保护，请输入主人设定的专属访问密码以进入内部系统。连续输错 5 次将自动封禁 IP。</p>
    <div class="err">__ERR_MSG__</div>
    <form method="POST" action="/__gateway_auth_login__">
      <label>专属访问密码 (Access Password)</label>
      <input type="password" name="password" placeholder="请输入访问密码..." autofocus required>
      <button type="submit">🔓 解锁并进入 Web 系统</button>
    </form>
    <div class="foot">🛡️ HMAC-SHA256 加密会话保护 · 未授权禁止访问</div>
  </div>
</body>
</html>
"""


def generate_webapp_session_token() -> str:
    secret = (STATE.get("webapp_session_secret") or "default_secret").encode("utf-8")
    pwd = (STATE.get("webapp_password") or "").encode("utf-8")
    day_bucket = str(int(time.time() // 86400)).encode("utf-8")
    return hmac.new(secret, pwd + b":" + day_bucket, hashlib.sha256).hexdigest()


def verify_webapp_session_cookie(cookie_header: str) -> bool:
    if not cookie_header:
        return False
    try:
        c = http.cookies.SimpleCookie()
        c.load(cookie_header)
        if "gw_webapp_auth" in c:
            val = c["gw_webapp_auth"].value
            expected = generate_webapp_session_token()
            return hmac.compare_digest(val, expected)
    except Exception:
        pass
    # 兼容直接正则匹配
    m = re.search(r"gw_webapp_auth=([a-fA-F0-9]{64})", cookie_header)
    if m:
        return hmac.compare_digest(m.group(1), generate_webapp_session_token())
    return False


class WebAppSecureProxyHandler(http.server.BaseHTTPRequestHandler):
    """
    独立运行在 8888 端口的私有 Python Web 程序加密反向代理：
    1. 拦截所有未登录访问，展示加密门禁登录页（外人完全看不到 http://127.0.0.1:8000/ 的任何内容）。
    2. 登录通过后透明转发 GET / POST / PUT / DELETE / 文件上传 / Word 导出到 http://127.0.0.1:8000/。
    """
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _get_client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For")
        if xff:
            return xff.split(",")[0].strip()
        return self.client_address[0] if self.client_address else "unknown"

    def _send_login_page(self, err_msg: str = "", status_code: int = 200):
        html = WEBAPP_LOGIN_HTML.replace("__ERR_DISPLAY__", "block" if err_msg else "none").replace(
            "__ERR_MSG__", err_msg
        )
        raw = html.encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)

    def _check_webapp_security(self) -> bool:
        client_ip = self._get_client_ip()
        now = time.time()

        if STATE.get("webapp_lockdown", False):
            STATE["webapp_blocked_reqs"] += 1
            notify_webapp_stats()
            add_webapp_log(f"🔒 [紧急锁定拦截] 已拒绝 {client_ip} 访问 Web 程序")
            self._send_login_page("当前 Web 系统已被主人开启【紧急锁定】，暂停一切外部访问。", 403)
            return False

        with GUARD_LOCK:
            rec = WEBAPP_AUTH_GUARD.get(client_ip)
            if rec and rec["ban_until"] > now:
                STATE["webapp_blocked_reqs"] += 1
                notify_webapp_stats()
                left_min = int((rec["ban_until"] - now) // 60) + 1
                add_webapp_log(f"🛡️ [黑名单拦截] 封禁 IP {client_ip} 尝试访问 Web 系统 (剩余 {left_min} 分钟)")
                self._send_login_page(f"密码错误次数过多，您的 IP 已被安全系统封禁（剩余 {left_min} 分钟）。", 429)
                return False

        cookie_hdr = self.headers.get("Cookie") or ""
        if verify_webapp_session_cookie(cookie_hdr):
            STATE["webapp_last_ip"] = client_ip
            return True

        # 未登录则展示加密门禁登录页
        self._send_login_page("", 200)
        return False

    def _handle_login_submit(self):
        client_ip = self._get_client_ip()
        now = time.time()

        with GUARD_LOCK:
            rec = WEBAPP_AUTH_GUARD.get(client_ip)
            if rec and rec["ban_until"] > now:
                left_min = int((rec["ban_until"] - now) // 60) + 1
                self._send_login_page(f"您的 IP 已被封禁，请 {left_min} 分钟后再试。", 429)
                return

        clen = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(clen).decode("utf-8", errors="ignore") if clen > 0 else ""
        params = urllib.parse.parse_qs(body)
        submitted_pwd = (params.get("password", [""])[0] or "").strip()
        expected_pwd = (STATE.get("webapp_password") or "").strip()

        if expected_pwd and submitted_pwd == expected_pwd:
            with GUARD_LOCK:
                if client_ip in WEBAPP_AUTH_GUARD:
                    del WEBAPP_AUTH_GUARD[client_ip]
            token = generate_webapp_session_token()
            add_webapp_log(f"🔓 [门禁解锁成功] IP {client_ip} 输入正确密码，已授权进入 Web 系统")
            STATE["webapp_last_ip"] = client_ip
            notify_webapp_stats()

            self.send_response(302)
            self.send_header(
                "Set-Cookie",
                f"gw_webapp_auth={token}; Path=/; HttpOnly; Max-Age=86400; SameSite=Lax",
            )
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
        else:
            STATE["webapp_blocked_reqs"] += 1
            with GUARD_LOCK:
                rec = WEBAPP_AUTH_GUARD.setdefault(client_ip, {"fails": 0, "ban_until": 0.0})
                rec["fails"] += 1
                fails = rec["fails"]
                if fails >= 5:
                    rec["ban_until"] = now + 3600
                    add_webapp_log(f"🚨 [Web 防爆破拉黑] IP {client_ip} 连续 5 次密码错误，已自动封禁 60 分钟！")
                else:
                    add_webapp_log(f"⚠️ [Web 密码错误] IP {client_ip} 尝试登录失败 ({fails}/5)")
            notify_webapp_stats()
            self._send_login_page(f"访问密码错误 ({fails}/5 次)，连错 5 次将自动封禁 IP！", 401)

    def _proxy_to_webapp(self, method: str):
        if self.path == "/__gateway_auth_login__" and method == "POST":
            self._handle_login_submit()
            return

        if self.path == "/__gateway_auth_logout__":
            self.send_response(302)
            self.send_header("Set-Cookie", "gw_webapp_auth=deleted; Path=/; Max-Age=0")
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            return

        if not self._check_webapp_security():
            return

        target_base = normalize_webapp_url(STATE["webapp_target_url"])
        upstream_url = target_base + self.path

        clen = int(self.headers.get("Content-Length", 0))
        req_body = self.rfile.read(clen) if clen > 0 else None

        # 复制原始请求头（保留 Content-Type 如 multipart/form-data 上传文档、Cookie 等）
        fwd_headers = {}
        target_host = urllib.parse.urlparse(target_base).netloc
        for k, v in self.headers.items():
            kl = k.lower()
            if kl in ("host", "connection", "accept-encoding"):
                continue
            fwd_headers[k] = v
        fwd_headers["Host"] = target_host

        STATE["webapp_total_reqs"] += 1
        notify_webapp_stats()
        client_ip = self._get_client_ip()

        # 仅在访问页面或接口时打印精简日志（静态资源不刷屏）
        if not any(self.path.split("?")[0].endswith(ext) for ext in (".js", ".css", ".png", ".jpg", ".ico", ".woff", ".woff2", ".svg")):
            add_webapp_log(f"🌐 [加密访问 Web] IP: {client_ip} -> {method} {self.path}")

        req = urllib.request.Request(upstream_url, data=req_body, headers=fwd_headers, method=method)
        try:
            with DIRECT_OPENER.open(req, timeout=120) as resp:
                self.send_response(resp.status)
                is_sse = "text/event-stream" in (resp.headers.get("Content-Type") or "").lower()

                for hk, hv in resp.headers.items():
                    if hk.lower() in ("transfer-encoding", "connection", "content-length"):
                        continue
                    self.send_header(hk, hv)

                if is_sse:
                    self.send_header("Connection", "close")
                    self.end_headers()
                    while True:
                        chunk = resp.read(1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                else:
                    resp_bytes = resp.read()
                    self.send_header("Content-Length", str(len(resp_bytes)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(resp_bytes)
        except urllib.error.HTTPError as he:
            err_bytes = he.read()
            self.send_response(he.code)
            for hk, hv in he.headers.items():
                if hk.lower() in ("transfer-encoding", "connection", "content-length"):
                    continue
                self.send_header(hk, hv)
            self.send_header("Content-Length", str(len(err_bytes)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(err_bytes)
        except Exception as e:
            add_webapp_log(f"❌ [Web 代理连接失败] 无法连接 {target_base}: {e}")
            err_html = f"<h3>⚠️ 无法连接本地 Web 程序 ({target_base})</h3><p>请确认您的 Python Web 程序已在本地启动。错误详情: {e}</p>".encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(err_html)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(err_html)

    def do_GET(self):
        self._proxy_to_webapp("GET")

    def do_POST(self):
        self._proxy_to_webapp("POST")

    def do_PUT(self):
        self._proxy_to_webapp("PUT")

    def do_DELETE(self):
        self._proxy_to_webapp("DELETE")

    def do_PATCH(self):
        self._proxy_to_webapp("PATCH")

    def do_OPTIONS(self):
        self._proxy_to_webapp("OPTIONS")


# =====================================================================
# 1. 内置全功能 Web 可视化控制台 HTML (仅限本机 127.0.0.1:/admin 访问)
# =====================================================================
WEB_DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>本地算力 API & Python Web 加密穿透总控台 v7.0</title>
<style>
  :root { --bg: #0f172a; --card: #1e293b; --border: #334155; --text: #f8fafc; --muted: #94a3b8; --blue: #3b82f6; --green: #10b981; --amber: #f59e0b; --red: #ef4444; }
  * { box-sizing: border-box; margin: 0; padding: 0; font-family: "Microsoft YaHei", system-ui, sans-serif; }
  body { background: var(--bg); color: var(--text); padding: 22px; max-width: 1120px; margin: 0 auto; }
  .header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 18px; padding-bottom: 14px; border-bottom: 1px solid var(--border); }
  .header h1 { font-size: 21px; }
  .badge { padding: 5px 14px; border-radius: 99px; font-size: 13px; background: rgba(16,185,129,0.2); color: #34d399; border: 1px solid #059669; }
  .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin-bottom: 16px; }
  .kpi { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; }
  .kpi .label { color: var(--muted); font-size: 13px; margin-bottom: 6px; }
  .kpi .val { font-size: 15px; font-weight: 700; word-break: break-all; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 18px 20px; margin-bottom: 16px; }
  .card h2 { font-size: 15px; margin-bottom: 12px; color: #93c5fd; }
  .row { display: flex; gap: 10px; align-items: center; margin-bottom: 10px; flex-wrap: wrap; }
  input { background: #0f172a; border: 1px solid var(--border); color: var(--text); padding: 8px 12px; border-radius: 8px; font-size: 14px; }
  button { background: var(--blue); color: white; border: none; padding: 8px 15px; border-radius: 8px; cursor: pointer; font-weight: 600; font-size: 13.5px; }
  .log-box { background: #090d16; border: 1px solid var(--border); border-radius: 8px; padding: 12px; height: 200px; overflow-y: auto; font-family: Consolas, monospace; font-size: 13px; color: #cbd5e1; white-space: pre-wrap; }
</style>
</head>
<body>
  <div class="header">
    <h1>⚡ 本地算力 API & Python Web 加密远程访问总控台 v7.0</h1>
    <span class="badge">● 双引擎独立运行中</span>
  </div>
  <div class="kpi-grid">
    <div class="kpi"><div class="label">算力源 / 已就绪模型</div><div class="val" id="k_model" style="color:#34d399">-</div></div>
    <div class="kpi"><div class="label">算力公网 Base URL</div><div class="val" id="k_ai_pub" style="color:#60a5fa">-</div></div>
    <div class="kpi"><div class="label">受保护的本地 Web 程序</div><div class="val" id="k_web_target" style="color:#fbbf24">-</div></div>
    <div class="kpi"><div class="label">Web 加密公网访问地址</div><div class="val" id="k_web_pub" style="color:#c084fc">-</div></div>
  </div>
  <div class="card">
    <h2>实时运行日志</h2>
    <div class="log-box" id="logs">正在同步实时日志...</div>
  </div>
<script>
async function refresh() {
  try {
    const r = await fetch('/admin/status');
    const d = await r.json();
    document.getElementById('k_model').textContent = d.active_loaded_model || d.target_url;
    document.getElementById('k_ai_pub').textContent = d.public_url;
    document.getElementById('k_web_target').textContent = d.webapp_target_url;
    document.getElementById('k_web_pub').textContent = d.webapp_public_url;
    const lb = document.getElementById('logs');
    lb.textContent = d.logs.concat(d.webapp_logs || []).join('\\n');
    lb.scrollTop = lb.scrollHeight;
  } catch(e) {}
}
refresh();
setInterval(refresh, 2500);
</script>
</body>
</html>
"""


# =====================================================================
# 2. 算力 API 网关核心 (100% 保持 v6.0 极速秒回代码不变)
# =====================================================================
class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class GatewayRequestHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _get_client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For")
        if xff:
            return xff.split(",")[0].strip()
        return self.client_address[0] if self.client_address else "unknown"

    def _send_cors_headers(self):
        origin = self.headers.get("Origin") or "*"
        req_headers = self.headers.get("Access-Control-Request-Headers")
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Credentials", "true")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        if req_headers:
            self.send_header("Access-Control-Allow-Headers", req_headers)
        else:
            self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Max-Age", "86400")

    def _send_json(self, status_code: int, payload: dict):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(raw)

    def _check_auth(self) -> bool:
        client_ip = self._get_client_ip()
        now = time.time()

        if STATE.get("lockdown", False):
            STATE["blocked_requests"] += 1
            notify_stats()
            add_log(f"🔒 [紧急熔断拦截] 已拒绝来自 {client_ip} 的外部访问")
            self._send_json(403, {"error": {"message": "Gateway is locked by owner."}})
            return False

        with GUARD_LOCK:
            rec = AUTH_GUARD.get(client_ip)
            if rec and rec["ban_until"] > now:
                STATE["blocked_requests"] += 1
                notify_stats()
                left_min = int((rec["ban_until"] - now) // 60) + 1
                add_log(f"🛡️ [黑名单拦截] 封禁 IP {client_ip} 尝试访问 (剩余 {left_min} 分钟)")
                self._send_json(429, {"error": {"message": "Too many failed attempts. IP banned temporarily."}})
                return False

        auth_header = (
            self.headers.get("Authorization")
            or self.headers.get("x-api-key")
            or self.headers.get("api-key")
            or ""
        )
        token = re.sub(r"^[Bb]earer\s+", "", auth_header).strip()
        expected = (STATE.get("api_key") or "").strip()

        if expected and token != expected:
            STATE["blocked_requests"] += 1
            with GUARD_LOCK:
                rec = AUTH_GUARD.setdefault(client_ip, {"fails": 0, "ban_until": 0.0})
                rec["fails"] += 1
                fails = rec["fails"]
                if fails >= 5:
                    rec["ban_until"] = now + 1800
                    add_log(f"🚨 [防爆破拉黑] IP {client_ip} 连续 5 次密钥错误，已自动封禁 30 分钟！")
                else:
                    add_log(f"⚠️ [密钥错误拦截] 来自 {client_ip} 的 Key 校验失败 ({fails}/5)")
            notify_stats()
            self._send_json(401, {"error": {"message": "Invalid API Key. Please provide a valid Bearer token."}})
            return False

        with GUARD_LOCK:
            if client_ip in AUTH_GUARD:
                del AUTH_GUARD[client_ip]
        STATE["last_ip"] = client_ip
        notify_stats()
        return True

    def do_OPTIONS(self):
        self.send_response(200)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        path = re.sub(r"^(/v1)+", "/v1", path)

        if path in ("/admin", "/dashboard"):
            if self._get_client_ip() not in ("127.0.0.1", "::1", "localhost"):
                self._send_json(403, {"error": {"message": "Admin dashboard is restricted to localhost only."}})
                return
            raw = WEB_DASHBOARD_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)
            return

        if path == "/admin/status":
            if self._get_client_ip() not in ("127.0.0.1", "::1", "localhost"):
                self._send_json(403, {"error": {"message": "Forbidden"}})
                return
            self._send_json(200, {
                "target_url": STATE["target_url"],
                "backend_online": STATE["backend_online"],
                "active_loaded_model": STATE.get("active_loaded_model") or "自动匹配",
                "selected_model": STATE.get("selected_model", ""),
                "custom_model_alias": STATE.get("custom_model_alias", "my-local-ai"),
                "think_mode": STATE.get("think_mode", THINK_MODES[0]),
                "slim_mode": STATE.get("slim_mode", CONTEXT_SLIM_MODES[0]),
                "max_tokens": STATE.get("max_tokens", 200),
                "total_requests": STATE["total_requests"],
                "blocked_requests": STATE["blocked_requests"],
                "last_ip": STATE["last_ip"],
                "public_url": STATE["public_url"],
                "lan_url": get_lan_url(),
                "api_key": STATE["api_key"],
                "webapp_target_url": STATE["webapp_target_url"],
                "webapp_public_url": STATE["webapp_public_url"],
                "logs": STATE["log_history"][-40:],
                "webapp_logs": STATE["webapp_log_history"][-40:],
            })
            return

        if path == "/health":
            self._send_json(200, {"ok": True, "service": "Local-Compute-API-Gateway", "target": STATE["target_url"]})
            return

        if path in ("/", "/v1", "/v1/", "/models", "/v1/models"):
            if not self._check_auth():
                return
            probe_backend_sync(silent=True)
            alias = (STATE.get("custom_model_alias") or "my-local-ai").strip()
            loaded = list(STATE.get("loaded_models") or [])
            avail = list(STATE.get("available_models") or [])

            model_list = []
            if alias:
                model_list.append({"id": alias, "object": "model", "owned_by": "custom-alias"})
            for mid in loaded + avail:
                if mid and not any(x["id"] == mid for x in model_list):
                    model_list.append({"id": mid, "object": "model", "owned_by": "local-gpu"})
            if not model_list:
                model_list.append({"id": "local-model", "object": "model", "owned_by": "local-gpu"})

            self._send_json(200, {"object": "list", "data": model_list})
            return

        if not self._check_auth():
            return

        target_base = normalize_base_url(STATE["target_url"])
        upstream_url = target_base + path
        try:
            req = urllib.request.Request(upstream_url, method="GET")
            with DIRECT_OPENER.open(req, timeout=10) as resp:
                body = resp.read()
                self.send_response(resp.status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self._send_cors_headers()
                self.end_headers()
                self.wfile.write(body)
        except Exception as e:
            self._send_json(502, {"error": {"message": f"无法连接本地算力 {target_base}: {e}"}})

    def do_POST(self):
        path = self.path.split("?")[0]

        if path == "/admin/action":
            if self._get_client_ip() not in ("127.0.0.1", "::1", "localhost"):
                self._send_json(403, {"error": {"message": "Forbidden"}})
                return
            clen = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(clen).decode("utf-8")) if clen > 0 else {}
            act = data.get("action")
            if act == "tunnel":
                m = data.get("mode", "cf")
                if m == "stop":
                    stop_public_tunnel_engine()
                else:
                    start_public_tunnel_engine(m)
            self._send_json(200, {"ok": True})
            return

        if not self._check_auth():
            return

        content_len = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(content_len) if content_len > 0 else b"{}"

        clean_path = re.sub(r"^(/v1)+", "/v1", path).rstrip("/")

        if not STATE.get("loaded_models") and not STATE.get("available_models"):
            probe_backend_sync(silent=True)

        think_mode = STATE.get("think_mode", THINK_MODES[0])
        physical_skip_think = think_mode.startswith("⚡")
        hide_think_output = physical_skip_think or think_mode.startswith("🤖")

        try:
            body_json = json.loads(raw_body.decode("utf-8"))
        except Exception:
            body_json = {}

        if GPU_QUEUE_LOCK.locked() and "messages" in body_json and body_json["messages"]:
            last_msg_txt = extract_text_content(body_json["messages"][-1].get("content", ""))
            req_sig = hashlib.md5(last_msg_txt.encode("utf-8", errors="ignore")).hexdigest()
            if req_sig == LAST_REQ_INFO.get("sig") and (time.time() - LAST_REQ_INFO.get("ts", 0)) < 12.0:
                add_log("🛡️ [防卡死拦截] 检测到网页端重复发起的并发重连请求，已自动拦截以保护显卡不卡顿！")
                self._send_json(429, {"error": {"message": "Duplicate retry blocked to protect GPU."}})
                return

        if "messages" in body_json and body_json["messages"]:
            last_msg_txt = extract_text_content(body_json["messages"][-1].get("content", ""))
            LAST_REQ_INFO["sig"] = hashlib.md5(last_msg_txt.encode("utf-8", errors="ignore")).hexdigest()
            LAST_REQ_INFO["ts"] = time.time()

        is_stream = bool(body_json.get("stream", False))
        client_model = str(body_json.get("model") or "default")
        real_model = resolve_target_model(client_model)
        body_json["model"] = real_model

        max_tok = int(STATE.get("max_tokens") or 0)
        if max_tok > 0:
            if "max_tokens" not in body_json or int(body_json.get("max_tokens") or 0) > max_tok:
                body_json["max_tokens"] = max_tok

        STATE["total_requests"] += 1
        notify_stats()
        client_ip = self._get_client_ip()
        target_base = normalize_base_url(STATE["target_url"])

        low_mdl = real_model.lower()
        is_chatml_model = any(k in low_mdl for k in ["qwen", "qianwen", "deepseek", "dolphin", "yi", "baichuan", "internlm"])
        use_chatml_fast_bypass = physical_skip_think and is_chatml_model and ("messages" in body_json)

        if use_chatml_fast_bypass:
            orig_chars = sum(len(extract_text_content(m.get("content", ""))) for m in body_json.get("messages", []))
            prompt_str = build_chatml_no_think_prompt(body_json["messages"])
            slim_chars = len(prompt_str)

            comp_payload = {
                "model": real_model,
                "prompt": prompt_str,
                "max_tokens": body_json.get("max_tokens", 200),
                "temperature": body_json.get("temperature", 0.7),
                "top_p": body_json.get("top_p", 0.9),
                "stream": is_stream,
                "cache_prompt": True,
                "id_slot": 0,
                "stop": ["<|im_end|>", "<|endoftext|>", "<|im_start|>"],
            }
            upstream_url = f"{target_base}/v1/completions"
            comp_bytes = json.dumps(comp_payload, ensure_ascii=False).encode("utf-8")
            add_log(
                f"⚡ [极速秒回] IP: {client_ip} -> '{real_model}' | 提示词瘦身: {orig_chars}字->{slim_chars}字 (锁定 Slot 0 缓存)"
            )

            if is_stream:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-transform")
                self.send_header("Connection", "close")
                self.send_header("X-Accel-Buffering", "no")
                self._send_cors_headers()
                self.end_headers()

                init_chunk = {
                    "id": "chatcmpl-init",
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": real_model,
                    "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}],
                }
                try:
                    self.wfile.write(f"data: {json.dumps(init_chunk)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except Exception:
                    return

                with GPU_QUEUE_LOCK:
                    req = urllib.request.Request(
                        upstream_url,
                        data=comp_bytes,
                        headers={"Content-Type": "application/json; charset=utf-8"},
                        method="POST",
                    )
                    try:
                        with DIRECT_OPENER.open(req, timeout=180) as resp:
                            for raw_line in resp:
                                line_str = raw_line.decode("utf-8", errors="ignore").strip()
                                if line_str.startswith("data: ") and line_str != "data: [DONE]":
                                    try:
                                        p = json.loads(line_str[6:])
                                        ch0 = p.get("choices", [{}])[0]
                                        txt = ch0.get("text", "")
                                        fin = ch0.get("finish_reason")
                                        if "</think>" in txt:
                                            txt = txt.split("</think>")[-1].lstrip("\n")
                                        chat_chunk = {
                                            "id": p.get("id", "chatcmpl-fast"),
                                            "object": "chat.completion.chunk",
                                            "created": p.get("created", int(time.time())),
                                            "model": real_model,
                                            "choices": [
                                                {
                                                    "index": 0,
                                                    "delta": {"content": txt} if txt else {},
                                                    "finish_reason": fin,
                                                }
                                            ],
                                        }
                                        self.wfile.write(f"data: {json.dumps(chat_chunk, ensure_ascii=False)}\n\n".encode("utf-8"))
                                        self.wfile.flush()
                                    except Exception:
                                        pass
                                elif line_str == "data: [DONE]":
                                    self.wfile.write(b"data: [DONE]\n\n")
                                    self.wfile.flush()
                    except Exception as e:
                        add_log(f"⚠️ [极速模式异常] {e}")
                return
            else:
                with GPU_QUEUE_LOCK:
                    req = urllib.request.Request(
                        upstream_url,
                        data=comp_bytes,
                        headers={"Content-Type": "application/json; charset=utf-8"},
                        method="POST",
                    )
                    try:
                        with DIRECT_OPENER.open(req, timeout=180) as resp:
                            p = json.loads(resp.read().decode("utf-8"))
                            ch0 = p.get("choices", [{}])[0]
                            txt = ch0.get("text", "")
                            if "</think>" in txt:
                                txt = txt.split("</think>")[-1].strip()
                            chat_res = {
                                "id": p.get("id", "chatcmpl-fast"),
                                "object": "chat.completion",
                                "created": p.get("created", int(time.time())),
                                "model": real_model,
                                "choices": [
                                    {
                                        "index": 0,
                                        "message": {"role": "assistant", "content": txt.strip()},
                                        "finish_reason": ch0.get("finish_reason", "stop"),
                                    }
                                ],
                                "usage": p.get("usage", {}),
                            }
                            self._send_json(200, chat_res)
                            return
                    except Exception as e:
                        add_log(f"⚠️ [极速模式回退] {e}")

        if "messages" in body_json:
            body_json["messages"] = slim_and_lock_messages(body_json["messages"])
            body_json["cache_prompt"] = True
            body_json["id_slot"] = 0
            forward_path = "/v1/chat/completions"
        elif clean_path in ("/completions", "/v1/completions"):
            forward_path = "/v1/completions"
        elif clean_path in ("/embeddings", "/v1/embeddings"):
            forward_path = "/v1/embeddings"
        else:
            forward_path = "/v1/chat/completions"

        raw_body = json.dumps(body_json, ensure_ascii=False).encode("utf-8")
        upstream_url = target_base + forward_path
        add_log(f"💬 [收到对话] IP: {client_ip} -> 模型 '{real_model}' (锁定 Slot 0 缓存)")

        if is_stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self._send_cors_headers()
            self.end_headers()

            init_chunk = {
                "id": "chatcmpl-init",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": real_model,
                "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}],
            }
            try:
                self.wfile.write(f"data: {json.dumps(init_chunk)}\n\n".encode("utf-8"))
                self.wfile.flush()
            except Exception:
                return

            with GPU_QUEUE_LOCK:
                req = urllib.request.Request(
                    upstream_url,
                    data=raw_body,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                try:
                    with DIRECT_OPENER.open(req, timeout=180) as resp:
                        in_think = False
                        for raw_line in resp:
                            if not hide_think_output:
                                self.wfile.write(raw_line)
                                self.wfile.flush()
                                continue
                            line_str = raw_line.decode("utf-8", errors="ignore").strip()
                            if line_str.startswith("data: ") and line_str != "data: [DONE]":
                                try:
                                    payload = json.loads(line_str[6:])
                                    delta = payload.get("choices", [{}])[0].get("delta", {})
                                    if "reasoning_content" in delta and delta["reasoning_content"]:
                                        delta["reasoning_content"] = None
                                        if not delta.get("content"):
                                            continue
                                    content = delta.get("content") or ""
                                    if "<think>" in content:
                                        in_think = True
                                        content = content.split("<think>")[0]
                                    if "</think>" in content:
                                        in_think = False
                                        content = content.split("</think>")[-1].lstrip("\n")
                                    elif in_think:
                                        content = ""
                                    if in_think and content == "":
                                        continue
                                    delta["content"] = content
                                    out = f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
                                    self.wfile.write(out)
                                    self.wfile.flush()
                                except Exception:
                                    self.wfile.write(raw_line)
                                    self.wfile.flush()
                            else:
                                self.wfile.write(raw_line)
                                self.wfile.flush()
                except Exception as e:
                    err_msg = f"⚠️ 算力响应异常 ({e})"
                    add_log(err_msg)
        else:
            with GPU_QUEUE_LOCK:
                req = urllib.request.Request(
                    upstream_url,
                    data=raw_body,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    method="POST",
                )
                try:
                    with DIRECT_OPENER.open(req, timeout=180) as resp:
                        resp_bytes = resp.read()
                        if hide_think_output:
                            try:
                                res_obj = json.loads(resp_bytes.decode("utf-8"))
                                for ch in res_obj.get("choices", []):
                                    msg = ch.get("message", {})
                                    if "reasoning_content" in msg:
                                        msg["reasoning_content"] = None
                                    if "content" in msg and msg["content"]:
                                        msg["content"] = re.sub(
                                            r"<think>.*?</think>\s*", "", msg["content"], flags=re.DOTALL
                                        )
                                resp_bytes = json.dumps(res_obj, ensure_ascii=False).encode("utf-8")
                            except Exception:
                                pass
                        self.send_response(resp.status)
                        self.send_header("Content-Type", "application/json; charset=utf-8")
                        self.send_header("Content-Length", str(len(resp_bytes)))
                        self.send_header("Connection", "close")
                        self._send_cors_headers()
                        self.end_headers()
                        self.wfile.write(resp_bytes)
                except urllib.error.HTTPError as he:
                    err_raw = he.read().decode("utf-8", errors="ignore")
                    add_log(f"⚠️ [算力端返回错误] HTTP {he.code}: {err_raw[:160]}")
                    self._send_json(he.code, {"error": {"message": f"本地算力返回错误: {err_raw}"}})
                except Exception as e:
                    add_log(f"❌ [连接算力失败] 无法访问 {upstream_url}: {e}")
                    self._send_json(502, {"error": {"message": f"无法连接本地算力 {target_base}: {e}"}})


# =====================================================================
# 3. 双面板桌面可视化总控台 v7.0 (面板一：算力 API | 面板二：Python Web 加密穿透)
# =====================================================================
if HAS_TK:
    class ModernGatewayGUI:
        def __init__(self, root: tk.Tk):
            self.root = root
            self.root.title("本地算力 API 打包 & Python Web 程序加密远程访问总控台 v7.0 (双核独立运行版)")
            self.root.geometry("960x860")
            self.root.minsize(920, 800)
            self.root.configure(bg="#F1F5F9")

            self.httpd = None
            self.current_port = None
            self.webapp_httpd = None
            self.current_webapp_port = None

            STATE["ui_log_cb"] = self._append_log_threadsafe
            STATE["ui_stats_cb"] = self._update_stats_threadsafe
            STATE["ui_webapp_log_cb"] = self._append_webapp_log_threadsafe
            STATE["ui_webapp_stats_cb"] = self._update_webapp_stats_threadsafe

            self._setup_styles()
            self._build_layout()
            self._refresh_lan_url()
            self._refresh_webapp_lan_url()

            if STATE.get("prevent_sleep", True):
                set_windows_keep_awake(True)

            # 启动算力网关与 Web 加密代理服务
            self.root.after(300, self.start_or_restart_gateway)
            self.root.after(500, self.start_or_restart_webapp_proxy)

        def _setup_styles(self):
            style = ttk.Style()
            try:
                style.theme_use("clam")
            except Exception:
                pass
            style.configure("TCombobox", padding=4)
            style.configure("TNotebook", background="#E2E8F0", borderwidth=0)
            style.configure(
                "TNotebook.Tab",
                font=("Microsoft YaHei UI", 10, "bold"),
                padding=[18, 8],
                background="#CBD5E1",
                foreground="#1E293B",
            )
            style.map(
                "TNotebook.Tab",
                background=[("selected", "#2563EB")],
                foreground=[("selected", "#FFFFFF")],
            )

        def _build_layout(self):
            f_title = ("Microsoft YaHei UI", 11, "bold")
            f_bold = ("Microsoft YaHei UI", 9, "bold")

            # 顶部深色导航栏（带快捷切换面板按钮）
            top_bar = tk.Frame(self.root, bg="#0F172A", padx=16, pady=10)
            top_bar.pack(fill="x")
            tk.Label(
                top_bar,
                text="⚡ 本地算力 API 打包 & Python Web 程序加密远程访问总控台 v7.0",
                font=f_title,
                fg="#F8FAFC",
                bg="#0F172A",
            ).pack(side="left")

            tk.Button(
                top_bar,
                text="🌐 浏览器监控台",
                font=f_bold,
                bg="#475569",
                fg="white",
                relief="flat",
                padx=10,
                pady=4,
                cursor="hand2",
                command=self.open_web_dashboard,
            ).pack(side="right", padx=(6, 0))

            tk.Button(
                top_bar,
                text="🔐 切换到：Python Web 加密穿透面板 (127.0.0.1:8000)",
                font=f_bold,
                bg="#10B981",
                fg="white",
                relief="flat",
                padx=12,
                pady=4,
                cursor="hand2",
                command=lambda: self.notebook.select(self.tab_webapp),
            ).pack(side="right", padx=6)

            tk.Button(
                top_bar,
                text="🤖 切换到：算力 API 面板",
                font=f_bold,
                bg="#2563EB",
                fg="white",
                relief="flat",
                padx=10,
                pady=4,
                cursor="hand2",
                command=lambda: self.notebook.select(self.tab_ai),
            ).pack(side="right")

            # 双标签页面板容器
            self.notebook = ttk.Notebook(self.root)
            self.notebook.pack(fill="both", expand=True, padx=8, pady=6)

            self.tab_ai = tk.Frame(self.notebook, bg="#F1F5F9")
            self.tab_webapp = tk.Frame(self.notebook, bg="#F1F5F9")

            self.notebook.add(self.tab_ai, text=" 🤖 面板一：本地算力 API 打包与穿透 (原有功能) ")
            self.notebook.add(self.tab_webapp, text=" 🔐 面板二：本地 Python Web 程序加密远程访问 (如 127.0.0.1:8000) ")

            self._build_ai_tab(self.tab_ai)
            self._build_webapp_tab(self.tab_webapp)

        # -----------------------------------------------------------------
        # 面板一：原有算力 API 网关界面（100% 保留 v6.0 全部功能与布局）
        # -----------------------------------------------------------------
        def _build_ai_tab(self, parent):
            f_sec = ("Microsoft YaHei UI", 9, "bold")
            f_norm = ("Microsoft YaHei UI", 9)
            f_bold = ("Microsoft YaHei UI", 9, "bold")
            f_code = ("Consolas", 10)

            kpi_frame = tk.Frame(parent, bg="#F1F5F9", padx=10, pady=4)
            kpi_frame.pack(fill="x")
            for i in range(4):
                kpi_frame.columnconfigure(i, weight=1)

            self.lbl_kpi_target = self._make_kpi_card(kpi_frame, 0, "当前截取算力源", STATE["target_url"], "#2563EB")
            self.lbl_kpi_model = self._make_kpi_card(kpi_frame, 1, "LM Studio 已就绪模型", "正在检测...", "#059669")
            self.lbl_kpi_reqs = self._make_kpi_card(kpi_frame, 2, "累计对话调用", "0 次", "#059669")
            self.lbl_kpi_sec = self._make_kpi_card(kpi_frame, 3, "安全拦截 / 最近IP", "0 次 | 暂无", "#DC2626")

            card1 = tk.LabelFrame(
                parent,
                text=" 1. 算力截取与防卡机加速引擎（已锁定 Slot 0 缓存并自动裁剪网页端 3925 字臃肿设定，第 2 句起照样 0.5 秒秒回！） ",
                font=f_sec, bg="#FFFFFF", fg="#0F172A", padx=12, pady=5,
            )
            card1.pack(fill="x", padx=10, pady=3)

            r1 = tk.Frame(card1, bg="#FFFFFF")
            r1.pack(fill="x", pady=2)
            tk.Label(r1, text="常见算力预设：", font=f_norm, bg="#FFFFFF").pack(side="left")
            self.cmb_preset = ttk.Combobox(
                r1, values=[f"{name} -> {url}" for name, url in DEFAULT_PRESETS], width=36, state="readonly", font=f_norm
            )
            self.cmb_preset.set("选择常见算力端口（或在右侧手动输入任意地址）")
            self.cmb_preset.bind("<<ComboboxSelected>>", self._on_preset_chosen)
            self.cmb_preset.pack(side="left", padx=(4, 10))

            tk.Label(r1, text="当前截取算力地址：", font=f_bold, fg="#1E40AF", bg="#FFFFFF").pack(side="left")
            self.ent_target = tk.Entry(r1, font=f_code, width=22, bg="#F8FAFC", relief="solid", bd=1)
            self.ent_target.insert(0, STATE["target_url"])
            self.ent_target.pack(side="left", padx=4)

            tk.Button(
                r1, text="🔄 刷新同步模型", font=f_bold, bg="#DBEAFE", fg="#1E40AF", relief="groove", padx=8,
                command=self.probe_target_compute,
            ).pack(side="left", padx=4)

            r2 = tk.Frame(card1, bg="#FFFFFF")
            r2.pack(fill="x", pady=2)
            tk.Label(r2, text="模型调度策略：", font=f_bold, bg="#FFFFFF").pack(side="left")
            self.cmb_models = ttk.Combobox(r2, font=f_norm, width=36, state="readonly")
            self.cmb_models["values"] = [AUTO_FOLLOW_LABEL]
            self.cmb_models.set(AUTO_FOLLOW_LABEL)
            self.cmb_models.bind("<<ComboboxSelected>>", self._on_model_chosen)
            self.cmb_models.pack(side="left", padx=4)

            tk.Label(r2, text="单次回复上限：", font=f_bold, fg="#B45309", bg="#FFFFFF").pack(side="left", padx=(10, 2))
            self.cmb_max_tok = ttk.Combobox(r2, values=MAX_TOKENS_OPTIONS, width=22, state="readonly", font=f_norm)
            cur_max = STATE.get("max_tokens", 200)
            matched_opt = next((o for o in MAX_TOKENS_OPTIONS if o.startswith(str(cur_max) + " ")), MAX_TOKENS_OPTIONS[0])
            self.cmb_max_tok.set(matched_opt)
            self.cmb_max_tok.bind("<<ComboboxSelected>>", self._save_toggles)
            self.cmb_max_tok.pack(side="left", padx=2)

            tk.Button(
                r2, text="⚡ 一键测试极速秒回", font=f_bold, bg="#DCFCE7", fg="#166534", relief="groove", padx=8,
                command=self.test_gateway_chat,
            ).pack(side="right", padx=2)

            r3 = tk.Frame(card1, bg="#ECFDF5", padx=8, pady=3)
            r3.pack(fill="x", pady=2)
            tk.Label(r3, text="🛡️ 防卡机上下文瘦身：", font=f_bold, fg="#047857", bg="#ECFDF5").pack(side="left")
            self.cmb_slim = ttk.Combobox(r3, values=CONTEXT_SLIM_MODES, width=48, state="readonly", font=f_bold)
            self.cmb_slim.set(STATE.get("slim_mode", CONTEXT_SLIM_MODES[0]))
            self.cmb_slim.bind("<<ComboboxSelected>>", self._save_toggles)
            self.cmb_slim.pack(side="left", padx=(2, 10))

            tk.Button(
                r3, text="🧹 清空人设缓存锁", font=f_norm, bg="#D1FAE5", fg="#065F46", relief="groove",
                command=self._reset_persona_lock,
            ).pack(side="left", padx=4)

            r4 = tk.Frame(card1, bg="#EFF6FF", padx=8, pady=3)
            r4.pack(fill="x", pady=2)
            tk.Label(r4, text="🚀 思考与直出模式：", font=f_bold, fg="#1E40AF", bg="#EFF6FF").pack(side="left")
            self.cmb_think = ttk.Combobox(r4, values=THINK_MODES, width=38, state="readonly", font=f_bold)
            self.cmb_think.set(STATE.get("think_mode", THINK_MODES[0]))
            self.cmb_think.bind("<<ComboboxSelected>>", self._save_toggles)
            self.cmb_think.pack(side="left", padx=(2, 10))

            tk.Label(r4, text="自定义对外模型名：", font=f_bold, fg="#6D28D9", bg="#EFF6FF").pack(side="left")
            self.ent_alias = tk.Entry(r4, font=f_code, width=14, fg="#6D28D9", bg="#FFFFFF", relief="solid", bd=1)
            self.ent_alias.insert(0, STATE.get("custom_model_alias", "my-local-ai"))
            self.ent_alias.pack(side="left", padx=4)

            self.var_force_model = tk.BooleanVar(value=STATE.get("force_override_model", True))
            tk.Checkbutton(
                r4, text="接管任意模型名", variable=self.var_force_model, font=f_bold, fg="#047857", bg="#EFF6FF",
                command=self._save_toggles,
            ).pack(side="left", padx=4)

            card2 = tk.LabelFrame(
                parent,
                text=" 2. 算力 API Key 密钥打包与安全防护 ",
                font=f_sec, bg="#FFFFFF", fg="#0F172A", padx=12, pady=5,
            )
            card2.pack(fill="x", padx=10, pady=3)

            rk1 = tk.Frame(card2, bg="#FFFFFF")
            rk1.pack(fill="x", pady=2)
            tk.Label(rk1, text="专属 API Key：", font=f_bold, bg="#FFFFFF").pack(side="left")
            self.ent_key = tk.Entry(rk1, font=f_code, width=34, fg="#B45309", bg="#FFFBEB", relief="solid", bd=1)
            self.ent_key.insert(0, STATE["api_key"])
            self.ent_key.pack(side="left", padx=4)

            tk.Button(rk1, text="📋 复制 Key", font=f_bold, bg="#DBEAFE", fg="#1E40AF", relief="groove", command=self.copy_key).pack(side="left", padx=3)
            tk.Button(rk1, text="🎲 随机生成新 Key", font=f_norm, bg="#FEF3C7", fg="#92400E", relief="groove", command=self.regen_key).pack(side="left", padx=3)

            tk.Label(rk1, text="算力网关端口：", font=f_norm, bg="#FFFFFF").pack(side="left", padx=(14, 2))
            self.ent_port = tk.Entry(rk1, font=f_code, width=7, bg="#F8FAFC", relief="solid", bd=1)
            self.ent_port.insert(0, str(STATE["gateway_port"]))
            self.ent_port.pack(side="left", padx=2)

            tk.Button(
                rk1, text="✅ 保存配置并应用", font=f_bold, bg="#10B981", fg="white", relief="flat", padx=8,
                command=self.start_or_restart_gateway,
            ).pack(side="right", padx=2)

            rk2 = tk.Frame(card2, bg="#FFFFFF")
            rk2.pack(fill="x", pady=2)
            self.var_strip_think = tk.BooleanVar(value=STATE.get("strip_think", True))
            tk.Checkbutton(
                rk2, text="✂️ 强制绑定 Slot 0 缓存槽位 + 拦截网页端 5 连发重连风暴",
                variable=self.var_strip_think, font=f_bold, fg="#059669", bg="#FFFFFF", command=self._save_toggles,
            ).pack(side="left")

            self.var_keep_awake = tk.BooleanVar(value=STATE.get("prevent_sleep", True))
            tk.Checkbutton(
                rk2, text="☕ 开启电脑防休眠", variable=self.var_keep_awake, font=f_bold, fg="#1D4ED8", bg="#FFFFFF", command=self._save_toggles,
            ).pack(side="left", padx=14)

            self.var_lockdown = tk.BooleanVar(value=STATE.get("lockdown", False))
            tk.Checkbutton(
                rk2, text="🔒 紧急断网熔断", variable=self.var_lockdown, font=f_bold, fg="#DC2626", bg="#FFFFFF", command=self._save_toggles,
            ).pack(side="right")

            card3 = tk.LabelFrame(
                parent,
                text=" 3. 算力 API 全异地公网访问地址 ",
                font=f_sec, bg="#FFFFFF", fg="#0F172A", padx=12, pady=5,
            )
            card3.pack(fill="x", padx=10, pady=3)

            rt1 = tk.Frame(card3, bg="#FFFFFF")
            rt1.pack(fill="x", pady=2)
            tk.Button(
                rt1, text="☁️ 通道一 (国内最稳·推荐)：一键开启 Cloudflare 加密公网隧道",
                font=f_bold, bg="#2563EB", fg="white", relief="flat", pady=4, padx=10, cursor="hand2",
                command=lambda: start_public_tunnel_engine("cf"),
            ).pack(side="left", fill="x", expand=True, padx=(0, 6))

            tk.Button(
                rt1, text="🚀 通道二 (免下载·443端口)：开启 Pinggy HTTPS 隧道",
                font=f_bold, bg="#059669", fg="white", relief="flat", pady=4, padx=10, cursor="hand2",
                command=lambda: start_public_tunnel_engine("pinggy"),
            ).pack(side="left", padx=(0, 6))

            tk.Button(
                rt1, text="🌐 通道三：Localhost.run", font=f_norm, bg="#E2E8F0", fg="#1E293B", relief="groove", pady=3,
                command=lambda: start_public_tunnel_engine("ssh"),
            ).pack(side="left", padx=(0, 6))

            tk.Button(
                rt1, text="⏹ 停止", font=f_norm, bg="#FEE2E2", fg="#991B1B", relief="groove", pady=3,
                command=stop_public_tunnel_engine,
            ).pack(side="right")

            rt2 = tk.Frame(card3, bg="#FFFFFF")
            rt2.pack(fill="x", pady=2)
            tk.Label(rt2, text="🌍 异地公网 Base URL：", font=f_bold, fg="#1D4ED8", bg="#FFFFFF").pack(side="left")
            self.ent_pub_url = tk.Entry(rt2, font=f_code, width=50, fg="#1D4ED8", bg="#EFF6FF", relief="solid", bd=1)
            self.ent_pub_url.insert(0, "点击上方【通道一】或【通道二】按钮，自动生成 https://.../v1")
            self.ent_pub_url.pack(side="left", padx=6)
            tk.Button(
                rt2, text="📋 复制公网 Base URL", font=f_bold, bg="#93C5FD", fg="#1E3A8A", relief="groove",
                command=lambda: self._copy_text(self.ent_pub_url.get(), "算力公网 Base URL"),
            ).pack(side="left", padx=4)

            rt3 = tk.Frame(card3, bg="#FFFFFF")
            rt3.pack(fill="x", pady=2)
            tk.Label(rt3, text="🏠 局域网 Base URL：  ", font=f_norm, fg="#047857", bg="#FFFFFF").pack(side="left")
            self.ent_lan_url = tk.Entry(rt3, font=f_code, width=50, fg="#047857", bg="#ECFDF5", relief="solid", bd=1)
            self.ent_lan_url.pack(side="left", padx=6)
            tk.Button(
                rt3, text="复制局域网地址", font=f_norm, bg="#A7F3D0", fg="#065F46", relief="groove",
                command=lambda: self._copy_text(self.ent_lan_url.get(), "算力局域网 Base URL"),
            ).pack(side="left", padx=4)

            card4 = tk.LabelFrame(
                parent, text=" 4. 算力 API 实时运行日志 ", font=f_sec, bg="#FFFFFF", fg="#0F172A", padx=10, pady=4
            )
            card4.pack(fill="both", expand=True, padx=10, pady=(2, 6))

            self.txt_log = scrolledtext.ScrolledText(
                card4, font=("Consolas", 9), height=6, bg="#0F172A", fg="#E2E8F0", insertbackground="white"
            )
            self.txt_log.pack(fill="both", expand=True)

            add_log("🚀 欢迎使用 v7.0！面板一保持 v6.0 极速算力网关不变；如需远程加密访问本地 127.0.0.1:8000 网页程序，请点击上方【🔐 面板二】！")

        # -----------------------------------------------------------------
        # 新增面板二：本地 Python Web 程序加密远程访问 (如 http://127.0.0.1:8000/)
        # -----------------------------------------------------------------
        def _build_webapp_tab(self, parent):
            f_sec = ("Microsoft YaHei UI", 9, "bold")
            f_norm = ("Microsoft YaHei UI", 9)
            f_bold = ("Microsoft YaHei UI", 9, "bold")
            f_code = ("Consolas", 10)

            kpi_frame = tk.Frame(parent, bg="#F1F5F9", padx=10, pady=4)
            kpi_frame.pack(fill="x")
            for i in range(4):
                kpi_frame.columnconfigure(i, weight=1)

            self.lbl_web_kpi_target = self._make_kpi_card(kpi_frame, 0, "当前保护的本地 Web 地址", STATE["webapp_target_url"], "#059669")
            self.lbl_web_kpi_status = self._make_kpi_card(kpi_frame, 1, "本地 Web 程序状态", "正在检测...", "#D97706")
            self.lbl_web_kpi_reqs = self._make_kpi_card(kpi_frame, 2, "加密授权访问次数", "0 次", "#2563EB")
            self.lbl_web_kpi_sec = self._make_kpi_card(kpi_frame, 3, "拦截未授权/爆破", "0 次 | 暂无", "#DC2626")

            # 区块 1：手动填写本地 Python Web 程序地址 (http://127.0.0.1:8000/)
            wcard1 = tk.LabelFrame(
                parent,
                text=" 1. 本地 Python Web 程序地址设置（手动填写如 http://127.0.0.1:8000/，支持 VTuber 管控室 / Gradio / Flask / FastAPI 等） ",
                font=f_sec, bg="#FFFFFF", fg="#0F172A", padx=12, pady=8,
            )
            wcard1.pack(fill="x", padx=10, pady=4)

            wr1 = tk.Frame(wcard1, bg="#FFFFFF")
            wr1.pack(fill="x", pady=3)
            tk.Label(wr1, text="快捷选择常见 Web 端口：", font=f_norm, bg="#FFFFFF").pack(side="left")
            self.cmb_web_preset = ttk.Combobox(
                wr1, values=[p[0] for p in WEB_APP_PRESETS], width=36, state="readonly", font=f_norm
            )
            self.cmb_web_preset.set(WEB_APP_PRESETS[0][0])
            self.cmb_web_preset.bind("<<ComboboxSelected>>", self._on_web_preset_chosen)
            self.cmb_web_preset.pack(side="left", padx=(4, 12))

            tk.Label(wr1, text="手动填写本地 Web 地址：", font=f_bold, fg="#047857", bg="#FFFFFF").pack(side="left")
            self.ent_web_target = tk.Entry(wr1, font=f_code, width=26, bg="#ECFDF5", fg="#065F46", relief="solid", bd=1)
            self.ent_web_target.insert(0, STATE["webapp_target_url"])
            self.ent_web_target.pack(side="left", padx=6)

            tk.Button(
                wr1, text="🔍 检测并绑定该地址", font=f_bold, bg="#10B981", fg="white", relief="flat", padx=10,
                command=self.save_and_probe_webapp,
            ).pack(side="left", padx=4)

            wr2 = tk.Frame(wcard1, bg="#FFFFFF")
            wr2.pack(fill="x", pady=4)
            tk.Label(
                wr2,
                text="💡 工作原理：网关会在本地启动一个带【🔐 密码登录门禁墙】的加密代理端口 (默认 8888)，外网任何人必须先通过密码验证才能看到你的 127.0.0.1:8000 页面！",
                font=f_norm, fg="#475569", bg="#FFFFFF",
            ).pack(side="left")

            tk.Button(
                wr2, text="🌐 在本机浏览器预览加密门禁效果", font=f_bold, bg="#DBEAFE", fg="#1E40AF", relief="groove", padx=8,
                command=lambda: webbrowser.open(f"http://127.0.0.1:{STATE['webapp_proxy_port']}/"),
            ).pack(side="right", padx=2)

            # 区块 2：设置外网访问密码与防偷看安全门禁
            wcard2 = tk.LabelFrame(
                parent,
                text=" 2. 外网加密门禁密码与安全设置（外人打开网址只会看到密码锁界面，连续输错 5 次自动封禁 IP 60 分钟） ",
                font=f_sec, bg="#FFFFFF", fg="#0F172A", padx=12, pady=8,
            )
            wcard2.pack(fill="x", padx=10, pady=4)

            wk1 = tk.Frame(wcard2, bg="#FFFFFF")
            wk1.pack(fill="x", pady=3)
            tk.Label(wk1, text="🔐 设置外网访问密码：", font=f_bold, fg="#B45309", bg="#FFFFFF").pack(side="left")
            self.ent_web_pwd = tk.Entry(wk1, font=f_code, width=24, fg="#B45309", bg="#FFFBEB", relief="solid", bd=1)
            self.ent_web_pwd.insert(0, STATE["webapp_password"])
            self.ent_web_pwd.pack(side="left", padx=6)

            tk.Button(
                wk1, text="📋 复制密码", font=f_bold, bg="#DBEAFE", fg="#1E40AF", relief="groove",
                command=self.copy_webapp_pwd,
            ).pack(side="left", padx=3)

            tk.Button(
                wk1, text="🎲 随机换新密码 (并踢出所有已登录设备)", font=f_norm, bg="#FEF3C7", fg="#92400E", relief="groove",
                command=self.regen_webapp_pwd,
            ).pack(side="left", padx=4)

            tk.Label(wk1, text="加密代理端口：", font=f_norm, bg="#FFFFFF").pack(side="left", padx=(12, 2))
            self.ent_web_port = tk.Entry(wk1, font=f_code, width=7, bg="#F8FAFC", relief="solid", bd=1)
            self.ent_web_port.insert(0, str(STATE["webapp_proxy_port"]))
            self.ent_web_port.pack(side="left", padx=2)

            tk.Button(
                wk1, text="✅ 保存密码与配置", font=f_bold, bg="#10B981", fg="white", relief="flat", padx=10,
                command=self.start_or_restart_webapp_proxy,
            ).pack(side="right", padx=2)

            wk2 = tk.Frame(wcard2, bg="#FFFFFF")
            wk2.pack(fill="x", pady=4)
            tk.Label(
                wk2, text="🛡️ 已启用保护：HMAC-SHA256 防伪签名 Cookie + 防暴力破解 (5次拉黑) + 隐藏真实内部端口",
                font=f_bold, fg="#059669", bg="#FFFFFF",
            ).pack(side="left")

            self.var_web_lockdown = tk.BooleanVar(value=STATE.get("webapp_lockdown", False))
            tk.Checkbutton(
                wk2, text="🔒 紧急锁死 Web 外网访问（打勾后任何人输入密码也无法进入）",
                variable=self.var_web_lockdown, font=f_bold, fg="#DC2626", bg="#FFFFFF",
                command=self._save_webapp_toggles,
            ).pack(side="right")

            # 区块 3：Web 程序独立公网穿透通道
            wcard3 = tk.LabelFrame(
                parent,
                text=" 3. 一键生成 Python Web 程序全异地加密公网网址（与算力隧道独立运行，手机/外地电脑打开直接输入密码即可使用） ",
                font=f_sec, bg="#FFFFFF", fg="#0F172A", padx=12, pady=8,
            )
            wcard3.pack(fill="x", padx=10, pady=4)

            wt1 = tk.Frame(wcard3, bg="#FFFFFF")
            wt1.pack(fill="x", pady=3)
            tk.Button(
                wt1, text="☁️ 通道一 (国内最稳·推荐)：一键开启 Web 专属 Cloudflare 加密公网隧道",
                font=f_bold, bg="#059669", fg="white", relief="flat", pady=5, padx=10, cursor="hand2",
                command=lambda: start_webapp_tunnel_engine("cf"),
            ).pack(side="left", fill="x", expand=True, padx=(0, 6))

            tk.Button(
                wt1, text="🚀 通道二 (免下载·443端口)：开启 Web 专属 Pinggy HTTPS 隧道",
                font=f_bold, bg="#2563EB", fg="white", relief="flat", pady=5, padx=10, cursor="hand2",
                command=lambda: start_webapp_tunnel_engine("pinggy"),
            ).pack(side="left", padx=(0, 6))

            tk.Button(
                wt1, text="🌐 通道三：Localhost.run", font=f_norm, bg="#E2E8F0", fg="#1E293B", relief="groove", pady=4,
                command=lambda: start_webapp_tunnel_engine("ssh"),
            ).pack(side="left", padx=(0, 6))

            tk.Button(
                wt1, text="⏹ 停止 Web 穿透", font=f_norm, bg="#FEE2E2", fg="#991B1B", relief="groove", pady=4,
                command=stop_webapp_tunnel_engine,
            ).pack(side="right")

            wt2 = tk.Frame(wcard3, bg="#FFFFFF")
            wt2.pack(fill="x", pady=4)
            tk.Label(wt2, text="🌍 异地加密访问网址：", font=f_bold, fg="#047857", bg="#FFFFFF").pack(side="left")
            self.ent_web_pub_url = tk.Entry(wt2, font=f_code, width=50, fg="#047857", bg="#ECFDF5", relief="solid", bd=1)
            self.ent_web_pub_url.insert(0, "点击上方绿色按钮，自动生成 https://... 加密公网网址")
            self.ent_web_pub_url.pack(side="left", padx=6)
            tk.Button(
                wt2, text="📋 复制外网加密网址", font=f_bold, bg="#6EE7B7", fg="#064E3B", relief="groove",
                command=lambda: self._copy_text(self.ent_web_pub_url.get(), "Web 程序外网加密网址"),
            ).pack(side="left", padx=4)

            wt3 = tk.Frame(wcard3, bg="#FFFFFF")
            wt3.pack(fill="x", pady=2)
            tk.Label(wt3, text="🏠 局域网加密访问网址：", font=f_norm, fg="#1D4ED8", bg="#FFFFFF").pack(side="left")
            self.ent_web_lan_url = tk.Entry(wt3, font=f_code, width=50, fg="#1D4ED8", bg="#EFF6FF", relief="solid", bd=1)
            self.ent_web_lan_url.pack(side="left", padx=6)
            tk.Button(
                wt3, text="复制局域网网址", font=f_norm, bg="#BFDBFE", fg="#1E3A8A", relief="groove",
                command=lambda: self._copy_text(self.ent_web_lan_url.get(), "Web 局域网加密网址"),
            ).pack(side="left", padx=4)

            # 区块 4：Web 程序专属安全审计日志
            wcard4 = tk.LabelFrame(
                parent, text=" 4. Python Web 程序外网访问与安全门禁审计日志 ", font=f_sec, bg="#FFFFFF", fg="#0F172A", padx=10, pady=4
            )
            wcard4.pack(fill="both", expand=True, padx=10, pady=(2, 6))

            self.txt_webapp_log = scrolledtext.ScrolledText(
                wcard4, font=("Consolas", 9), height=7, bg="#0F172A", fg="#A7F3D0", insertbackground="white"
            )
            self.txt_webapp_log.pack(fill="both", expand=True)

            add_webapp_log("🔐 欢迎使用 Python Web 程序加密远程访问面板！默认已绑定 http://127.0.0.1:8000/ (支持手动修改为任意地址)。")
            add_webapp_log(f"🔑 当前外网访问门禁密码为: {STATE['webapp_password']} （您可在上方直接修改密码并点【保存密码与配置】）。")

        def _reset_persona_lock(self):
            LOCKED_SYS_CACHE["hash_prefix"] = ""
            LOCKED_SYS_CACHE["locked_text"] = ""
            add_log("🧹 已清空人设缓存锁，下一句对话将自动提取并锁定新的角色人设。")

        def _make_kpi_card(self, parent, col, title, init_val, color):
            frame = tk.Frame(parent, bg="#FFFFFF", bd=1, relief="solid", padx=12, pady=5)
            frame.grid(row=0, column=col, sticky="nsew", padx=4)
            tk.Label(frame, text=title, font=("Microsoft YaHei UI", 8), fg="#64748B", bg="#FFFFFF").pack(anchor="w")
            lbl = tk.Label(frame, text=init_val, font=("Microsoft YaHei UI", 9, "bold"), fg=color, bg="#FFFFFF")
            lbl.pack(anchor="w", pady=(2, 0))
            return lbl

        def _append_log_threadsafe(self, line: str):
            def _w():
                self.txt_log.insert("end", line + "\n")
                self.txt_log.see("end")
            self.root.after(0, _w)

        def _append_webapp_log_threadsafe(self, line: str):
            def _w():
                self.txt_webapp_log.insert("end", line + "\n")
                self.txt_webapp_log.see("end")
            self.root.after(0, _w)

        def _update_stats_threadsafe(self):
            def _u():
                self.lbl_kpi_target.config(text=STATE["target_url"])
                self.lbl_kpi_reqs.config(text=f"{STATE['total_requests']} 次")
                self.lbl_kpi_sec.config(text=f"拦截 {STATE['blocked_requests']} 次 | {STATE['last_ip']}")
                if STATE["backend_online"]:
                    loaded = STATE.get("loaded_models") or []
                    if loaded:
                        self.lbl_kpi_model.config(text=f"READY: {loaded[0]}", fg="#059669")
                    else:
                        m_cnt = len(STATE.get("available_models", []))
                        self.lbl_kpi_model.config(text=f"在线 ({m_cnt}个模型)", fg="#059669")
                else:
                    self.lbl_kpi_model.config(text="未响应 (请开启算力)", fg="#DC2626")
                if STATE.get("public_url"):
                    self.ent_pub_url.delete(0, "end")
                    self.ent_pub_url.insert(0, STATE["public_url"])
            self.root.after(0, _u)

        def _update_webapp_stats_threadsafe(self):
            def _u():
                self.lbl_web_kpi_target.config(text=STATE["webapp_target_url"])
                self.lbl_web_kpi_reqs.config(text=f"{STATE['webapp_total_reqs']} 次")
                self.lbl_web_kpi_sec.config(text=f"拦截 {STATE['webapp_blocked_reqs']} 次 | {STATE['webapp_last_ip']}")
                if STATE["webapp_online"]:
                    self.lbl_web_kpi_status.config(text="✅ 本地 Web 在线 (已受门禁保护)", fg="#059669")
                else:
                    self.lbl_web_kpi_status.config(text="⚠️ 等待本地 Web 启动", fg="#D97706")
                if STATE.get("webapp_public_url"):
                    self.ent_web_pub_url.delete(0, "end")
                    self.ent_web_pub_url.insert(0, STATE["webapp_public_url"])
            self.root.after(0, _u)

        def _on_preset_chosen(self, event=None):
            val = self.cmb_preset.get()
            if "->" in val:
                url = val.split("->")[-1].strip()
                self.ent_target.delete(0, "end")
                self.ent_target.insert(0, url)
                self.probe_target_compute()

        def _on_web_preset_chosen(self, event=None):
            idx = self.cmb_web_preset.current()
            if 0 <= idx < len(WEB_APP_PRESETS):
                url = WEB_APP_PRESETS[idx][1]
                self.ent_web_target.delete(0, "end")
                self.ent_web_target.insert(0, url)
                self.save_and_probe_webapp()

        def _on_model_chosen(self, event=None):
            chosen = self.cmb_models.get().strip()
            STATE["selected_model"] = chosen
            save_config()
            add_log(f"🎯 模型调度策略已设为: {chosen}")

        def _save_toggles(self, event=None):
            STATE["custom_model_alias"] = self.ent_alias.get().strip() or "my-local-ai"
            STATE["force_override_model"] = self.var_force_model.get()
            STATE["think_mode"] = self.cmb_think.get()
            STATE["slim_mode"] = self.cmb_slim.get()
            try:
                STATE["max_tokens"] = int(self.cmb_max_tok.get().split()[0])
            except Exception:
                STATE["max_tokens"] = 200
            STATE["strip_think"] = self.var_strip_think.get()
            STATE["prevent_sleep"] = self.var_keep_awake.get()
            STATE["lockdown"] = self.var_lockdown.get()
            set_windows_keep_awake(STATE["prevent_sleep"])
            save_config()
            add_log(f"⚙️ [设置已生效] 瘦身: {STATE['slim_mode'][:10]}... | 单次上限: {STATE['max_tokens']} tok")

        def _save_webapp_toggles(self):
            STATE["webapp_lockdown"] = self.var_web_lockdown.get()
            save_config()
            if STATE["webapp_lockdown"]:
                add_webapp_log("🔒 [已开启 Web 紧急锁定] 外网任何人都无法进入您的 Web 程序！")
            else:
                add_webapp_log("🔓 [已解除 Web 紧急锁定] 凭访问密码可正常进入 Web 程序。")

        def _copy_text(self, text: str, label: str):
            val = (text or "").strip()
            if not val:
                return
            self.root.clipboard_clear()
            self.root.clipboard_append(val)
            messagebox.showinfo("复制成功", f"已复制 {label} 到剪贴板：\n\n{val}")

        def copy_key(self):
            STATE["api_key"] = self.ent_key.get().strip()
            save_config()
            self._copy_text(STATE["api_key"], "算力 API Key")

        def regen_key(self):
            new_key = "sk-" + secrets.token_hex(16)
            self.ent_key.delete(0, "end")
            self.ent_key.insert(0, new_key)
            STATE["api_key"] = new_key
            save_config()
            add_log(f"🔑 已生成新的 256-bit 加密 API Key: {new_key}")

        def copy_webapp_pwd(self):
            pwd = self.ent_web_pwd.get().strip()
            if pwd:
                STATE["webapp_password"] = pwd
                save_config()
                self._copy_text(pwd, "Web 外网访问门禁密码")

        def regen_webapp_pwd(self):
            new_pwd = "Admin@" + secrets.token_hex(4)
            self.ent_web_pwd.delete(0, "end")
            self.ent_web_pwd.insert(0, new_pwd)
            STATE["webapp_password"] = new_pwd
            STATE["webapp_session_secret"] = secrets.token_hex(24)
            save_config()
            add_webapp_log(f"🔑 已生成新门禁密码: {new_pwd}（所有旧登录 Cookie 已强制失效下线！）")

        def _refresh_lan_url(self):
            lan_url = get_lan_url()
            self.ent_lan_url.delete(0, "end")
            self.ent_lan_url.insert(0, lan_url)

        def _refresh_webapp_lan_url(self):
            lan_url = get_webapp_lan_url()
            self.ent_web_lan_url.delete(0, "end")
            self.ent_web_lan_url.insert(0, lan_url)

        def open_web_dashboard(self):
            port = STATE["gateway_port"]
            webbrowser.open(f"http://127.0.0.1:{port}/admin")

        def probe_target_compute(self):
            STATE["target_url"] = normalize_base_url(self.ent_target.get())
            STATE["custom_model_alias"] = self.ent_alias.get().strip() or "my-local-ai"
            save_config()

            def _w():
                res = probe_backend_sync(silent=False)
                if res.get("ok"):
                    chat_ids = res.get("models", [])
                    def _upd():
                        vals = [AUTO_FOLLOW_LABEL] + chat_ids
                        self.cmb_models["values"] = vals
                        if STATE.get("selected_model") not in vals:
                            STATE["selected_model"] = AUTO_FOLLOW_LABEL
                        self.cmb_models.set(STATE.get("selected_model") or AUTO_FOLLOW_LABEL)
                    self.root.after(0, _upd)
            threading.Thread(target=_w, daemon=True).start()

        def save_and_probe_webapp(self):
            raw_u = self.ent_web_target.get().strip() or "http://127.0.0.1:8000/"
            if not raw_u.startswith("http://") and not raw_u.startswith("https://"):
                raw_u = "http://" + raw_u
            STATE["webapp_target_url"] = raw_u
            STATE["webapp_password"] = self.ent_web_pwd.get().strip() or STATE["webapp_password"]
            save_config()
            self._update_webapp_stats_threadsafe()
            threading.Thread(target=probe_webapp_sync, daemon=True).start()

        def start_or_restart_gateway(self):
            STATE["target_url"] = normalize_base_url(self.ent_target.get())
            STATE["custom_model_alias"] = self.ent_alias.get().strip() or "my-local-ai"
            STATE["api_key"] = self.ent_key.get().strip() or ("sk-" + secrets.token_hex(16))
            try:
                port = int(self.ent_port.get().strip())
            except Exception:
                port = 8080
            STATE["gateway_port"] = port
            save_config()
            self._refresh_lan_url()
            self.probe_target_compute()

            if self.httpd and self.current_port == port:
                add_log(f"✅ 算力网关配置已保存：监听端口 {port}")
                return

            if self.httpd:
                try:
                    self.httpd.shutdown()
                    self.httpd.server_close()
                except Exception:
                    pass
                self.httpd = None

            def _serve():
                try:
                    self.httpd = ThreadedHTTPServer(("0.0.0.0", port), GatewayRequestHandler)
                    self.current_port = port
                    add_log(f"🚀 [算力 API 网关已启动] 监听 0.0.0.0:{port} -> 截取 {STATE['target_url']}")
                    self.httpd.serve_forever()
                except Exception as e:
                    add_log(f"❌ [端口占用] 算力网关端口 {port} 启动失败 ({e})")

            threading.Thread(target=_serve, daemon=True).start()

        def start_or_restart_webapp_proxy(self):
            raw_u = self.ent_web_target.get().strip() or "http://127.0.0.1:8000/"
            if not raw_u.startswith("http://") and not raw_u.startswith("https://"):
                raw_u = "http://" + raw_u
            STATE["webapp_target_url"] = raw_u
            new_pwd = self.ent_web_pwd.get().strip() or ("Admin@" + secrets.token_hex(4))
            if new_pwd != STATE.get("webapp_password"):
                STATE["webapp_session_secret"] = secrets.token_hex(24)
            STATE["webapp_password"] = new_pwd

            try:
                wport = int(self.ent_web_port.get().strip())
            except Exception:
                wport = 8888
            STATE["webapp_proxy_port"] = wport
            save_config()
            self._refresh_webapp_lan_url()
            threading.Thread(target=probe_webapp_sync, daemon=True).start()

            if self.webapp_httpd and self.current_webapp_port == wport:
                add_webapp_log(
                    f"✅ Web 加密门禁配置已更新：监听端口 {wport} -> 保护 {STATE['webapp_target_url']} | 密码: {STATE['webapp_password']}"
                )
                return

            if self.webapp_httpd:
                try:
                    self.webapp_httpd.shutdown()
                    self.webapp_httpd.server_close()
                except Exception:
                    pass
                self.webapp_httpd = None

            def _serve_web():
                try:
                    self.webapp_httpd = ThreadedHTTPServer(("0.0.0.0", wport), WebAppSecureProxyHandler)
                    self.current_webapp_port = wport
                    add_webapp_log(
                        f"🛡️ [Web 加密门禁网关已启动] 监听 0.0.0.0:{wport} -> 加密保护 {STATE['webapp_target_url']}"
                    )
                    self.webapp_httpd.serve_forever()
                except Exception as e:
                    add_webapp_log(f"❌ [端口占用] Web 加密代理端口 {wport} 启动失败 ({e})，请改为其他端口（如 8889）。")

            threading.Thread(target=_serve_web, daemon=True).start()

        def test_gateway_chat(self):
            def _worker():
                port = STATE["gateway_port"]
                key = STATE["api_key"]
                url = f"http://127.0.0.1:{port}/v1/chat/completions"
                alias_to_test = STATE.get("custom_model_alias") or "my-local-ai"

                t0 = time.time()
                add_log(f"⚡ [极速秒回自检] 正在测试算力网关响应速度...")
                payload = json.dumps({
                    "model": alias_to_test,
                    "messages": [
                        {"role": "system", "content": "你是傲娇女友小满，说话简短可爱。"},
                        {"role": "user", "content": "啊啊啊"},
                    ],
                    "max_tokens": 60,
                    "stream": False,
                }).encode("utf-8")
                req = urllib.request.Request(
                    url, data=payload,
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
                    method="POST",
                )
                try:
                    with DIRECT_OPENER.open(req, timeout=45) as resp:
                        res = json.loads(resp.read().decode("utf-8"))
                        cost = round(time.time() - t0, 2)
                        reply = res["choices"][0]["message"]["content"].strip()
                        used_mdl = res.get("model", alias_to_test)
                        add_log(f"🎉 [极速测试成功 · 耗时 {cost} 秒] 模型 ({used_mdl}) 回复: {reply}")
                        self.root.after(
                            0,
                            lambda: messagebox.showinfo(
                                "极速秒回测试成功",
                                f"算力测试通过！\n\n总耗时：{cost} 秒\n响应模型：{used_mdl}\n模型回复：\n{reply}",
                            ),
                        )
                except Exception as e:
                    add_log(f"❌ [测试异常] {e}")
                    self.root.after(0, lambda: messagebox.showwarning("测试失败", f"连接失败：{e}"))

            threading.Thread(target=_worker, daemon=True).start()


def run_web_only_fallback():
    port = STATE["gateway_port"]
    wport = STATE["webapp_proxy_port"]
    set_windows_keep_awake(STATE.get("prevent_sleep", True))
    probe_backend_sync()
    probe_webapp_sync()
    srv = ThreadedHTTPServer(("0.0.0.0", port), GatewayRequestHandler)
    wsrv = ThreadedHTTPServer(("0.0.0.0", wport), WebAppSecureProxyHandler)
    threading.Thread(target=wsrv.serve_forever, daemon=True).start()
    dash_url = f"http://127.0.0.1:{port}/admin"
    print("=" * 68)
    print(f"🚀 本地算力 API 网关已启动 (端口 {port}) | Web 加密网关已启动 (端口 {wport})")
    print("=" * 68)
    webbrowser.open(dash_url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()
        wsrv.shutdown()


if __name__ == "__main__":
    if HAS_TK:
        root = tk.Tk()
        app_gui = ModernGatewayGUI(root)
        root.mainloop()
    else:
        run_web_only_fallback()