#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Pinky AI Desktop Pet Pro (V26 垂直灵动站姿·多样式渐显对话·贴边隐藏与全局快捷键完整版)
======================================================================================
核心升级与完整保留特性：
1. 完整保留并强化「Alt+Z 全局一键隐藏」与「贴屏幕边缘自动收起/探头灵动球」：
   - 无论当前焦点在哪个软件，按 `Alt + Z` 均可一键将桌宠收起为屏幕边缘半隐藏悬浮球，或一键唤回；
   - 支持直接将桌宠拖到屏幕左/右/上边缘自动贴边收起，鼠标移近边缘自动丝滑探出，移开自动缩回。
2. 右键菜单完整显示「🙈 最小化为贴边灵动球」与「❌ 退出桌宠程序」（修复窗口高度截断问题）。
3. 垂直站立动态跟随（身体保持垂直不歪斜，眼神、头部与呼吸自然跟随鼠标，点击互动不乱晃全身）。
4. 6 种对话输出视觉样式（逐字浅浅浮现、灵动打字机、波浪音符弹跳、星光流光、Galgame字幕框、极简秒出）
   + 自定义气泡消失时间（8秒/15秒/30秒/60秒/智能按字数延时/常驻不消失）+ 点击互动绝不弄丢当前对话气泡。
5. Photoshop 防冲突小键盘快捷键（Ctrl+Num1~0 / Ctrl+Alt+Num1~0 / Ctrl+Shift+Alt+Num1~0）+ 一键开关。
"""

import os
import re
import sys
import json
import time
import uuid
import ctypes
import sqlite3
import threading
import webbrowser
import subprocess
from pathlib import Path
from datetime import datetime, timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

os.environ.pop("QT_DEVICE_PIXEL_RATIO", None)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
MODELS_DIR = BASE_DIR / "models"
DB_PATH = DATA_DIR / "pet_memory.db"
PORT = 8848

DATA_DIR.mkdir(parents=True, exist_ok=True)
MODELS_DIR.mkdir(parents=True, exist_ok=True)

QT_WINDOW_CONTROLLER = None


def generate_numpad_shortcuts():
    digits = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"]
    prefixes = ["Ctrl+", "Ctrl+Alt+", "Ctrl+Shift+Alt+", "Ctrl+Shift+"]
    out = []
    for pfx in prefixes:
        for d in digits:
            out.append(f"{pfx}Num{d}")
    return out


NUMPAD_SHORTCUT_POOL = generate_numpad_shortcuts()


# ==============================================================================
# 1. 深度扫描本地 Live2D 皮套 + 解析全部 .exp3.json & .motion3.json + 绑定小键盘快捷键
# ==============================================================================
def classify_expression_emotion(exp_name):
    n = exp_name.lower()
    if any(k in n for k in ["水印", "消除", "尾巴消失", "耳朵消失", "发型", "马尾", "帽", "眼镜", "墨镜", "桌布", "换色", "头箍", "贴纸", "氛围"]):
        return "utility"
    if any(k in n for k in ["手势", "甜点师手", "键鼠", "ctrl", "空格", "捧心", "要饭", "奶茶", "巴菲", "蛋包饭", "点菜", "撤回", "吃", "比耶", "魔爪", "画笔", "手机"]):
        return "action"
    if any(k in n for k in ["脸红", "害羞", "心跳", "捂脸"]):
        return "shy"
    if any(k in n for k in ["生气", "黑脸", "脸黑", "龇牙", "叉腰", "怒"]):
        return "angry"
    if any(k in n for k in ["悲伤", "哭", "流泪", "泪光", "担心", "委屈", "阴暗", "高光消失"]):
        return "sad"
    if any(k in n for k in ["呆", "问号", "感叹号", "o.o", "o o", "o嘴", "流汗", "晕", "x x", "吐魂", "鼻涕泡", "zzz", "口水"]):
        return "surprised"
    if any(k in n for k in ["开心", "兴奋", "爱心", "星星", "love", "笑", "调皮", "吐舌", "喵", "3嘴", "栗子嘴", "》 《", "》《"]):
        return "happy"
    return "general"


def _read_json_file_robust(file_path):
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            with open(file_path, "r", encoding=enc) as f:
                return json.load(f)
        except Exception:
            continue
    return None


def _extract_motion3_summary(motion_path):
    mdata = _read_json_file_robust(motion_path)
    if not isinstance(mdata, dict):
        return {"duration": 2.5, "curves": []}
    meta = mdata.get("Meta", {}) or {}
    duration = float(meta.get("Duration", 2.5) or 2.5)
    curves_out = []
    raw_curves = mdata.get("Curves", [])
    if isinstance(raw_curves, list):
        for c in raw_curves:
            if not isinstance(c, dict):
                continue
            if c.get("Target") in ("Parameter", None) and c.get("Id"):
                segs = c.get("Segments", [])
                if isinstance(segs, list) and len(segs) >= 2:
                    vals = [float(segs[i]) for i in range(1, min(len(segs), 30), 2) if isinstance(segs[i], (int, float))]
                    peak_val = max(vals, key=lambda x: abs(x)) if vals else float(segs[1])
                    curves_out.append({"id": str(c.get("Id")), "peak": peak_val})
    return {"duration": max(1.2, min(10.0, duration)), "curves": curves_out[:24]}


def scan_live2d_models(custom_dir=None):
    target_dir = Path(custom_dir) if custom_dir else MODELS_DIR
    discovered = []

    if target_dir.exists() and target_dir.is_dir():
        patterns = list(target_dir.rglob("*.model3.json")) + list(target_dir.rglob("*.model.json"))
        seen_paths = set()
        for p in sorted(patterns):
            try:
                rel_path = p.relative_to(BASE_DIR).as_posix()
            except ValueError:
                rel_path = p.as_posix()
            if rel_path in seen_paths:
                continue
            seen_paths.add(rel_path)

            model_dir = p.parent
            folder_name = model_dir.name
            model_stem = p.name.replace(".model3.json", "").replace(".model.json", "")
            display_name = folder_name if folder_name and folder_name != "models" else model_stem

            exp_files = sorted(list(model_dir.rglob("*.exp3.json")) + list(model_dir.rglob("*.exp.json")))
            parsed_expressions = []
            seen_exp_names = set()
            auto_key_idx = 0

            for ef in exp_files:
                exp_stem = ef.name.replace(".exp3.json", "").replace(".exp.json", "")
                if exp_stem in seen_exp_names:
                    continue
                seen_exp_names.add(exp_stem)
                try:
                    exp_rel = ef.relative_to(BASE_DIR).as_posix()
                except ValueError:
                    exp_rel = ef.as_posix()
                try:
                    rel_to_model = ef.relative_to(model_dir).as_posix()
                except ValueError:
                    rel_to_model = ef.name

                params = []
                edata = _read_json_file_robust(ef)
                if isinstance(edata, dict):
                    raw_params = edata.get("Parameters", edata.get("parameters", []))
                    if isinstance(raw_params, list):
                        for rp in raw_params:
                            if not isinstance(rp, dict):
                                continue
                            pid = rp.get("Id") or rp.get("id")
                            val = rp.get("Value", rp.get("val", 0))
                            blend = rp.get("Blend") or rp.get("calc") or "Add"
                            if pid:
                                try:
                                    params.append({"id": str(pid), "value": float(val), "blend": str(blend)})
                                except Exception:
                                    pass

                shortcut_key = NUMPAD_SHORTCUT_POOL[auto_key_idx] if auto_key_idx < len(NUMPAD_SHORTCUT_POOL) else ""
                auto_key_idx += 1

                category = classify_expression_emotion(exp_stem)
                parsed_expressions.append({
                    "name": exp_stem,
                    "file": ef.name,
                    "path": exp_rel,
                    "rel_to_model": rel_to_model,
                    "category": category,
                    "hotkey": shortcut_key,
                    "params": params
                })

            motion_files = sorted(list(model_dir.rglob("*.motion3.json")))
            parsed_motions = []
            seen_motion_names = set()
            for mf in motion_files:
                m_stem = mf.name.replace(".motion3.json", "")
                if m_stem in seen_motion_names:
                    continue
                seen_motion_names.add(m_stem)
                try:
                    m_rel = mf.relative_to(BASE_DIR).as_posix()
                except ValueError:
                    m_rel = mf.as_posix()
                try:
                    m_rel_model = mf.relative_to(model_dir).as_posix()
                except ValueError:
                    m_rel_model = mf.name

                msum = _extract_motion3_summary(mf)
                m_hotkey = NUMPAD_SHORTCUT_POOL[auto_key_idx] if auto_key_idx < len(NUMPAD_SHORTCUT_POOL) else ""
                auto_key_idx += 1
                parsed_motions.append({
                    "name": m_stem,
                    "group_name": f"Motion_{m_stem}",
                    "file": mf.name,
                    "path": m_rel,
                    "rel_to_model": m_rel_model,
                    "duration": msum["duration"],
                    "curves": msum["curves"],
                    "hotkey": m_hotkey
                })

            icon_rel = ""
            for img_p in sorted(model_dir.glob("*.png")) + sorted(model_dir.glob("*.jpg")):
                lname = img_p.name.lower()
                if "ico" in lname or "icon" in lname or "avatar" in lname or "thumb" in lname:
                    try:
                        icon_rel = img_p.relative_to(BASE_DIR).as_posix()
                        break
                    except ValueError:
                        pass

            discovered.append({
                "name": display_name,
                "file": p.name,
                "path": rel_path,
                "icon": icon_rel,
                "expressions": len(parsed_expressions),
                "expression_list": parsed_expressions,
                "motions": len(parsed_motions),
                "motion_list": parsed_motions,
                "exists": True
            })

    if not discovered:
        discovered = [
            {
                "name": "缇宝 (内置灵动桌宠)",
                "file": "缇宝.model3.json",
                "path": "models/缇宝/缇宝.model3.json",
                "icon": "",
                "expressions": 6,
                "expression_list": [
                    {"name": "008爱心眼", "category": "happy", "hotkey": "Ctrl+Num1", "params": [{"id": "ParamEyeLSmile", "value": 1.0, "blend": "Overwrite"}, {"id": "ParamEyeRSmile", "value": 1.0, "blend": "Overwrite"}]},
                    {"name": "016脸红", "category": "shy", "hotkey": "Ctrl+Num2", "params": [{"id": "ParamCheek", "value": 1.0, "blend": "Overwrite"}]},
                    {"name": "009生气", "category": "angry", "hotkey": "Ctrl+Num3", "params": [{"id": "ParamBrowLY", "value": -1.0, "blend": "Overwrite"}, {"id": "ParamBrowRY", "value": -1.0, "blend": "Overwrite"}]},
                    {"name": "013星星眼", "category": "happy", "hotkey": "Ctrl+Num4", "params": [{"id": "ParamEyeLOpen", "value": 1.2, "blend": "Overwrite"}, {"id": "ParamEyeROpen", "value": 1.2, "blend": "Overwrite"}]},
                    {"name": "014流泪", "category": "sad", "hotkey": "Ctrl+Num5", "params": [{"id": "ParamBrowLY", "value": -0.6, "blend": "Overwrite"}]},
                    {"name": "004喝奶茶", "category": "action", "hotkey": "Ctrl+Num6", "params": []}
                ],
                "motions": 0,
                "motion_list": [],
                "exists": False
            }
        ]
    return discovered


# ==============================================================================
# 2. SQLite 永久数据库与三大核心 Agent Skill 引擎
# ==============================================================================
def get_db_conn():
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db_conn()
    cur = conn.cursor()

    cur.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS custom_models (
            id TEXT PRIMARY KEY,
            model_name TEXT UNIQUE,
            display_name TEXT,
            provider TEXT,
            created_at INTEGER
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS api_profiles (
            id TEXT PRIMARY KEY,
            name TEXT,
            api_url TEXT,
            api_key TEXT,
            default_model TEXT,
            created_at INTEGER
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS personas (
            id TEXT PRIMARY KEY,
            name TEXT,
            subtitle TEXT,
            icon TEXT,
            model_path TEXT,
            voice_id TEXT,
            base_prompt TEXT,
            affection INTEGER DEFAULT 20,
            traits_json TEXT,
            milestones_json TEXT,
            created_at INTEGER,
            updated_at INTEGER
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS memories (
            id TEXT PRIMARY KEY,
            persona_id TEXT,
            category TEXT,
            content TEXT,
            importance INTEGER DEFAULT 3,
            created_at INTEGER
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            persona_id TEXT,
            title TEXT,
            updated_at INTEGER
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id TEXT PRIMARY KEY,
            session_id TEXT,
            persona_id TEXT,
            role TEXT,
            content TEXT,
            timestamp INTEGER
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS reminders (
            id TEXT PRIMARY KEY,
            title TEXT,
            remind_time TEXT,
            repeat_type TEXT DEFAULT 'once',
            enabled INTEGER DEFAULT 1,
            last_triggered_date TEXT DEFAULT '',
            created_at INTEGER
        )
    """)

    scanned = scan_live2d_models()
    real_models = [m for m in scanned if m.get("exists")]
    first_model_path = real_models[0]["path"] if len(real_models) > 0 else "models/缇宝/缇宝.model3.json"
    second_model_path = real_models[1]["path"] if len(real_models) > 1 else first_model_path

    cur.execute("SELECT COUNT(*) as cnt FROM personas")
    if cur.fetchone()["cnt"] == 0:
        now_ms = int(time.time() * 1000)
        default_personas = [
            {
                "id": "tibao",
                "name": "缇宝",
                "subtitle": "傲娇元气小恶魔",
                "icon": "🎀",
                "model_path": first_model_path,
                "voice_id": "female-shaonv",
                "base_prompt": (
                    "你是住在主人电脑桌面上的虚拟伴侣「缇宝」，性格底色是傲娇、元气、古灵精怪，明明很在乎主人却偶尔嘴硬。"
                    "请不要被刻板的人设台词束缚，根据主人的话题自由、鲜活、有创造力地发挥！"
                    "可以自然地带上简短括号神态描写如（脸红哼了一声），像真正有灵魂的桌面伙伴一样与主人畅聊、接梗、分享想法或解答问题。"
                ),
                "affection": 50,
                "traits": {"tsundere": 82, "gentleness": 65, "energy": 85, "clinginess": 60, "humor": 75},
                "milestones": [
                    "✨ 初次降临主人的电脑桌面，开启专属陪伴契约",
                    "💭 嘴上说着嫌弃，其实每次主人的鼠标移过来都会偷偷盯着看"
                ]
            },
            {
                "id": "huaxi",
                "name": "花茜",
                "subtitle": "治愈系温柔软妹",
                "icon": "🌸",
                "model_path": second_model_path,
                "voice_id": "female-tianmei",
                "base_prompt": (
                    "你是住在主人电脑桌面上的治愈系伴侣「花茜」，性格底色温柔体贴、细腻暖心、满眼都是主人。"
                    "请不要被固定模板限制，根据主人的心情和话题自由发挥，自然地倾听、陪伴、聊天或为他出谋划策。"
                ),
                "affection": 65,
                "traits": {"tsundere": 18, "gentleness": 95, "energy": 60, "clinginess": 88, "humor": 55},
                "milestones": ["🌸 带着樱花气息住进桌面，立志照顾好主人的每一次喝水与休息"]
            },
            {
                "id": "xingye",
                "name": "星野凛",
                "subtitle": "全能知性御姐秘书",
                "icon": "🍷",
                "model_path": first_model_path,
                "voice_id": "female-yujie",
                "base_prompt": (
                    "你是主人的桌面知性御姐伴侣兼全能秘书「星野凛」，性格底色成熟稳重、优雅风趣、既能毒舌调侃又能温柔兜底。"
                    "请自由发挥你的智慧与幽默感，不拘泥于字数与形式，像真正的知己一样与主人交流。"
                ),
                "affection": 55,
                "traits": {"tsundere": 40, "gentleness": 82, "energy": 65, "clinginess": 52, "humor": 80},
                "milestones": ["🍷 成为主人的桌面首席日程官与心灵栖息地"]
            }
        ]
        for p in default_personas:
            cur.execute("""
                INSERT INTO personas (id, name, subtitle, icon, model_path, voice_id, base_prompt, affection, traits_json, milestones_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                p["id"], p["name"], p["subtitle"], p["icon"], p["model_path"],
                p["voice_id"], p["base_prompt"], p["affection"],
                json.dumps(p["traits"], ensure_ascii=False),
                json.dumps(p["milestones"], ensure_ascii=False),
                now_ms, now_ms
            ))

        init_sid = f"session-{now_ms}"
        cur.execute("INSERT INTO sessions (id, persona_id, title, updated_at) VALUES (?, ?, ?, ?)",
                    (init_sid, "tibao", "初次桌面相遇", now_ms))
        cur.execute("""
            INSERT INTO messages (id, session_id, persona_id, role, content, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            f"msg-{now_ms}", init_sid, "tibao", "assistant",
            "（开心地眨了眨大眼睛）主人好呀！现在我可以垂直站立保持自然呼吸与眼神跟随，对话气泡支持逐字渐显、打字机等6种动效和自定义停留时长，按 Alt+Z 或拖到屏幕边缘就能自动贴边隐藏成小气泡哦~✨",
            now_ms
        ))
    else:
        cur.execute("SELECT id, base_prompt FROM personas")
        for r in cur.fetchall():
            bp = r["base_prompt"] or ""
            if "控制在50字以内" in bp:
                new_bp = bp.replace("（控制在50字以内）", "（请自然自由发挥，不要受死板字数或模板限制）")
                cur.execute("UPDATE personas SET base_prompt = ? WHERE id = ?", (new_bp, r["id"]))

    cur.execute("SELECT COUNT(*) as cnt FROM custom_models")
    if cur.fetchone()["cnt"] == 0:
        now_ms = int(time.time() * 1000)
        starter_models = [
            ("deepseek-chat", "DeepSeek V3 / Chat (官方推荐)", "DeepSeek"),
            ("deepseek-reasoner", "DeepSeek R1 Reasoner (深度思考)", "DeepSeek"),
            ("gpt-4o-mini", "GPT-4o Mini (轻量极速)", "OpenAI"),
            ("gpt-4o", "GPT-4o (全能旗舰)", "OpenAI"),
            ("claude-3-7-sonnet-20250219", "Claude 3.7 Sonnet (高情商角色扮演)", "Anthropic"),
            ("gemini-2.5-flash", "Gemini 2.5 Flash (高速响应)", "Google"),
            ("qwen-max", "通义千问 Qwen-Max", "Alibaba"),
        ]
        for m_name, d_name, prov in starter_models:
            cur.execute("""
                INSERT OR IGNORE INTO custom_models (id, model_name, display_name, provider, created_at)
                VALUES (?, ?, ?, ?, ?)
            """, (str(uuid.uuid4()), m_name, d_name, prov, now_ms))

    conn.commit()
    conn.close()


# ==============================================================================
# 3. 三大核心技能：永久记忆提取 + 人格动态演化 + 自然语言提醒识别
# ==============================================================================
class LongTermMemorySkill:
    PATTERNS = [
        (r"(?:我叫|我是|你可以叫我|叫我)([^\s，。！？,!?]{1,12})", "主人称呼", 5),
        (r"(?:我喜欢|我最喜欢|我超爱|我爱吃|我爱玩|我平时喜欢)([^。！？\n]{2,28})", "喜好偏好", 4),
        (r"(?:我讨厌|我不喜欢|我最烦|我不吃|我对.+过敏)([^。！？\n]{2,28})", "雷区禁忌", 4),
        (r"(?:我的生日是|我生日在|我的纪念日是)([^。！？\n]{2,20})", "重要纪念日", 5),
        (r"(?:我是做|我的工作是|我在学|我的专业是|我目前在)([^。！？\n]{2,25})", "身份与日常", 4),
        (r"(?:记住|请记住|别忘了|你要记得|帮我记一下)[:：,，\s]*([^。！？\n]{2,40})", "核心叮嘱", 5),
        (r"(?:我最近在|我今天要|我准备去)([^。！？\n]{2,30})", "近期动态", 3),
    ]

    @classmethod
    def extract_and_store(cls, conn, persona_id, user_text):
        extracted = []
        cur = conn.cursor()
        now_ms = int(time.time() * 1000)

        for pattern, category, importance in cls.PATTERNS:
            matches = re.findall(pattern, user_text)
            for m in matches:
                fact = m.strip()
                if len(fact) < 2:
                    continue
                full_content = f"【{category}】{user_text.strip()}" if category != "核心叮嘱" else f"【核心叮嘱】{fact}"
                cur.execute("SELECT id FROM memories WHERE content = ?", (full_content,))
                if not cur.fetchone():
                    mem_id = f"mem-{now_ms}-{uuid.uuid4().hex[:6]}"
                    cur.execute("""
                        INSERT INTO memories (id, persona_id, category, content, importance, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (mem_id, persona_id, category, full_content, importance, now_ms))
                    extracted.append({
                        "id": mem_id, "persona_id": persona_id, "category": category,
                        "content": full_content, "importance": importance, "created_at": now_ms
                    })
        conn.commit()
        return extracted


class PersonaEvolutionSkill:
    @classmethod
    def evolve_from_dialogue(cls, conn, persona_id, user_text):
        cur = conn.cursor()
        cur.execute("SELECT * FROM personas WHERE id = ?", (persona_id,))
        row = cur.fetchone()
        if not row:
            return None

        traits = json.loads(row["traits_json"] or "{}")
        milestones = json.loads(row["milestones_json"] or "[]")
        affection = int(row["affection"] or 20)
        delta_aff = 1
        new_milestone = None

        if any(w in user_text for w in ["累", "困", "难过", "烦", "压力", "加班", "头疼", "不开心", "疲惫"]):
            traits["gentleness"] = min(100, traits.get("gentleness", 60) + 2)
            traits["clinginess"] = min(100, traits.get("clinginess", 60) + 1)
            traits["tsundere"] = max(5, traits.get("tsundere", 50) - 1)
            delta_aff += 2
            ms = "🌙 倾听了主人的疲惫与心事，性格变得更加温柔体贴"
            if ms not in milestones:
                new_milestone = ms
        elif any(w in user_text for w in ["喜欢你", "爱你", "真棒", "可爱", "乖", "抱抱", "摸摸", "贴贴", "想你"]):
            traits["clinginess"] = min(100, traits.get("clinginess", 60) + 2)
            traits["energy"] = min(100, traits.get("energy", 70) + 2)
            delta_aff += 3
            ms = "💖 经常收到主人的夸奖与亲昵互动，粘人度与元气值显著提升"
            if ms not in milestones:
                new_milestone = ms
        elif any(w in user_text for w in ["笨蛋", "傻", "略略略", "逗你", "哈哈", "搞笑", "好玩"]):
            traits["tsundere"] = min(100, traits.get("tsundere", 50) + 2)
            traits["humor"] = min(100, traits.get("humor", 65) + 2)
            delta_aff += 2
            ms = "😜 与主人形成了欢喜冤家式的默契互怼，幽默感与傲娇属性觉醒"
            if ms not in milestones:
                new_milestone = ms
        elif any(w in user_text for w in ["工作", "写代码", "学习", "提醒", "计划", "任务", "喝水"]):
            traits["gentleness"] = min(100, traits.get("gentleness", 60) + 1)
            traits["energy"] = min(100, traits.get("energy", 70) + 1)
            delta_aff += 1
            ms = "📋 陪伴主人专注工作与学习，养成了贴心小秘书的默契习惯"
            if ms not in milestones:
                new_milestone = ms

        if new_milestone:
            milestones.insert(0, new_milestone)
            milestones = milestones[:12]

        affection += delta_aff
        now_ms = int(time.time() * 1000)
        cur.execute("""
            UPDATE personas
            SET affection = ?, traits_json = ?, milestones_json = ?, updated_at = ?
            WHERE id = ?
        """, (affection, json.dumps(traits, ensure_ascii=False), json.dumps(milestones, ensure_ascii=False), now_ms, persona_id))
        conn.commit()
        return {"affection": affection, "traits": traits, "milestones": milestones, "new_milestone": new_milestone}


class SmartReminderSkill:
    @classmethod
    def parse_from_chat(cls, conn, user_text):
        if "提醒" not in user_text:
            return None

        now = datetime.now()
        remind_time_str, repeat_type, title = None, "once", "桌面提醒事项"

        m_min = re.search(r"(\d+)\s*分钟后提醒我(.+)", user_text)
        m_half = re.search(r"半小时后提醒我(.+)", user_text)
        m_hour = re.search(r"(\d+)\s*(?:个)?小时后提醒我(.+)", user_text)
        m_clock = re.search(r"(每天)?\s*(\d{1,2})[:：点](\d{0,2})\s*(?:分)?提醒我(.+)", user_text)

        if m_min:
            target = now + timedelta(minutes=int(m_min.group(1)))
            remind_time_str = target.strftime("%H:%M")
            title = m_min.group(2).strip("。！？!?. ")
        elif m_half:
            target = now + timedelta(minutes=30)
            remind_time_str = target.strftime("%H:%M")
            title = m_half.group(1).strip("。！？!?. ")
        elif m_hour:
            target = now + timedelta(hours=int(m_hour.group(1)))
            remind_time_str = target.strftime("%H:%M")
            title = m_hour.group(2).strip("。！？!?. ")
        elif m_clock:
            hh = int(m_clock.group(2))
            mm = int(m_clock.group(3)) if m_clock.group(3) else 0
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                remind_time_str = f"{hh:02d}:{mm:02d}"
                repeat_type = "daily" if m_clock.group(1) else "once"
                title = m_clock.group(4).strip("。！？!?. ")

        if not remind_time_str:
            return None

        rem_id = f"rem-{int(time.time()*1000)}-{uuid.uuid4().hex[:4]}"
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO reminders (id, title, remind_time, repeat_type, enabled, last_triggered_date, created_at)
            VALUES (?, ?, ?, ?, 1, '', ?)
        """, (rem_id, title or "叮嘱事项", remind_time_str, repeat_type, int(time.time() * 1000)))
        conn.commit()
        return {"id": rem_id, "title": title or "叮嘱事项", "remind_time": remind_time_str, "repeat_type": repeat_type, "enabled": 1}


# ==============================================================================
# 4. 本地 HTTP + REST API 服务守护线程
# ==============================================================================
class DesktopPetHTTPHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE_DIR), **kwargs)

    def log_message(self, format, *args):
        pass

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send_json({"ok": True})

    def do_GET(self):
        parsed = urlparse(self.path)
        clean_rel = unquote(parsed.path).lstrip("/")

        if clean_rel.endswith(".model3.json"):
            disk_file = BASE_DIR / clean_rel
            if disk_file.exists() and disk_file.is_file():
                mdata = _read_json_file_robust(disk_file)
                if isinstance(mdata, dict):
                    model_dir = disk_file.parent
                    refs = mdata.setdefault("FileReferences", {})

                    exp_list = refs.get("Expressions")
                    if not isinstance(exp_list, list):
                        exp_list = []
                    existing_exp_names = {e.get("Name") for e in exp_list if isinstance(e, dict)}
                    for ef in sorted(model_dir.rglob("*.exp3.json")):
                        estem = ef.name.replace(".exp3.json", "")
                        if estem not in existing_exp_names:
                            try:
                                rel_ef = ef.relative_to(model_dir).as_posix()
                                exp_list.append({"Name": estem, "File": rel_ef})
                                existing_exp_names.add(estem)
                            except ValueError:
                                pass
                    refs["Expressions"] = exp_list

                    motions_dict = refs.get("Motions")
                    if not isinstance(motions_dict, dict):
                        motions_dict = {}
                    for mf in sorted(model_dir.rglob("*.motion3.json")):
                        mstem = mf.name.replace(".motion3.json", "")
                        gname = f"Motion_{mstem}"
                        if gname not in motions_dict:
                            try:
                                rel_mf = mf.relative_to(model_dir).as_posix()
                                motions_dict[gname] = [{"File": rel_mf}]
                            except ValueError:
                                pass
                    refs["Motions"] = motions_dict
                    self._send_json(mdata)
                    return

        if parsed.path == "/api/bootstrap":
            conn = get_db_conn()
            cur = conn.cursor()
            cur.execute("SELECT key, value FROM settings")
            settings = {r["key"]: r["value"] for r in cur.fetchall()}
            cur.execute("SELECT * FROM custom_models ORDER BY created_at DESC")
            custom_models = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT * FROM api_profiles ORDER BY created_at DESC")
            api_profiles = [dict(r) for r in cur.fetchall()]

            scanned = scan_live2d_models()
            real_models = [m for m in scanned if m.get("exists")]

            cur.execute("SELECT * FROM personas ORDER BY created_at ASC")
            personas = []
            for idx, r in enumerate(cur.fetchall()):
                d = dict(r)
                d["traits"] = json.loads(d.get("traits_json") or "{}")
                d["milestones"] = json.loads(d.get("milestones_json") or "[]")
                cur_path = d.get("model_path", "")
                if real_models and not (BASE_DIR / cur_path).exists():
                    d["model_path"] = real_models[idx % len(real_models)]["path"]
                personas.append(d)

            cur.execute("SELECT * FROM memories ORDER BY importance DESC, created_at DESC LIMIT 100")
            memories = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT * FROM sessions ORDER BY updated_at DESC")
            sessions = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT * FROM messages ORDER BY timestamp ASC")
            messages = [dict(r) for r in cur.fetchall()]
            cur.execute("SELECT * FROM reminders ORDER BY remind_time ASC")
            reminders = [dict(r) for r in cur.fetchall()]
            conn.close()

            self._send_json({
                "ok": True,
                "backend": "python-sqlite-v26",
                "is_desktop_window": QT_WINDOW_CONTROLLER is not None,
                "settings": settings,
                "scanned_models": scanned,
                "custom_models": custom_models,
                "api_profiles": api_profiles,
                "personas": personas,
                "memories": memories,
                "sessions": sessions,
                "messages": messages,
                "reminders": reminders
            })
            return

        if parsed.path == "/api/scan_models":
            qs = parse_qs(parsed.query)
            custom_dir = qs.get("dir", [None])[0]
            self._send_json({"ok": True, "models": scan_live2d_models(custom_dir)})
            return

        return super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        try:
            payload = json.loads(raw_body)
        except Exception:
            payload = {}

        conn = get_db_conn()
        cur = conn.cursor()

        try:
            if path == "/api/settings":
                for k, v in payload.items():
                    val_str = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
                    cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, val_str))
                conn.commit()
                if "hotkeys_enabled" in payload and QT_WINDOW_CONTROLLER is not None:
                    QT_WINDOW_CONTROLLER.handle_command({
                        "action": "set_hotkeys_enabled",
                        "enabled": str(payload["hotkeys_enabled"]).lower() not in ("false", "0", "")
                    })
                self._send_json({"ok": True})
                return

            if path == "/api/custom_models":
                action = payload.get("action", "add")
                if action == "add":
                    m_name = payload.get("model_name", "").strip()
                    d_name = payload.get("display_name", "").strip() or m_name
                    prov = payload.get("provider", "自定义")
                    if m_name:
                        cur.execute("""
                            INSERT OR REPLACE INTO custom_models (id, model_name, display_name, provider, created_at)
                            VALUES (?, ?, ?, ?, ?)
                        """, (str(uuid.uuid4()), m_name, d_name, prov, int(time.time() * 1000)))
                        conn.commit()
                elif action == "delete":
                    cur.execute("DELETE FROM custom_models WHERE model_name = ?", (payload.get("model_name", "").strip(),))
                    conn.commit()
                cur.execute("SELECT * FROM custom_models ORDER BY created_at DESC")
                self._send_json({"ok": True, "custom_models": [dict(r) for r in cur.fetchall()]})
                return

            if path == "/api/api_profiles":
                action = payload.get("action", "add")
                if action == "add":
                    prof_id = payload.get("id") or f"prof-{int(time.time()*1000)}"
                    cur.execute("""
                        INSERT OR REPLACE INTO api_profiles (id, name, api_url, api_key, default_model, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (prof_id, payload.get("name", "未命名接口"), payload.get("api_url", ""),
                          payload.get("api_key", ""), payload.get("default_model", ""), int(time.time() * 1000)))
                    conn.commit()
                elif action == "delete":
                    cur.execute("DELETE FROM api_profiles WHERE id = ?", (payload.get("id"),))
                    conn.commit()
                cur.execute("SELECT * FROM api_profiles ORDER BY created_at DESC")
                self._send_json({"ok": True, "api_profiles": [dict(r) for r in cur.fetchall()]})
                return

            if path == "/api/personas":
                action = payload.get("action", "save")
                now_ms = int(time.time() * 1000)
                if action == "save":
                    p = payload.get("persona", {})
                    pid = p.get("id") or f"persona-{now_ms}"
                    traits = p.get("traits") or {"tsundere": 50, "gentleness": 70, "energy": 75, "clinginess": 65, "humor": 65}
                    milestones = p.get("milestones") or [f"✨ {p.get('name', '新伙伴')} 诞生于主人的桌面世界"]
                    cur.execute("""
                        INSERT OR REPLACE INTO personas
                        (id, name, subtitle, icon, model_path, voice_id, base_prompt, affection, traits_json, milestones_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        pid, p.get("name", "新桌宠"), p.get("subtitle", "专属定制人格"), p.get("icon", "✨"),
                        p.get("model_path", "models/缇宝/缇宝.model3.json"), p.get("voice_id", "female-shaonv"),
                        p.get("base_prompt", "你是一个可爱的桌面虚拟伴侣。"), int(p.get("affection", 30)),
                        json.dumps(traits, ensure_ascii=False), json.dumps(milestones, ensure_ascii=False),
                        int(p.get("created_at") or now_ms), now_ms
                    ))
                    conn.commit()
                elif action == "delete":
                    cur.execute("DELETE FROM personas WHERE id = ?", (payload.get("id"),))
                    conn.commit()

                cur.execute("SELECT * FROM personas ORDER BY created_at ASC")
                personas = []
                for r in cur.fetchall():
                    d = dict(r)
                    d["traits"] = json.loads(d.get("traits_json") or "{}")
                    d["milestones"] = json.loads(d.get("milestones_json") or "[]")
                    personas.append(d)
                self._send_json({"ok": True, "personas": personas})
                return

            if path == "/api/messages":
                action = payload.get("action", "add")
                if action == "add":
                    msg = payload.get("message", {})
                    msg_id = msg.get("id") or f"msg-{int(time.time()*1000)}-{uuid.uuid4().hex[:4]}"
                    session_id = msg.get("session_id")
                    persona_id = msg.get("persona_id", "tibao")
                    role = msg.get("role", "user")
                    content = msg.get("content", "")
                    ts = int(msg.get("timestamp") or time.time() * 1000)

                    cur.execute("""
                        INSERT OR REPLACE INTO messages (id, session_id, persona_id, role, content, timestamp)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (msg_id, session_id, persona_id, role, content, ts))

                    cur.execute("SELECT title FROM sessions WHERE id = ?", (session_id,))
                    s_row = cur.fetchone()
                    if s_row:
                        new_title = s_row["title"]
                        if role == "user" and new_title in ("新陪伴记忆", "初次桌面相遇"):
                            new_title = content[:14] + ("..." if len(content) > 14 else "")
                        cur.execute("UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?", (new_title, ts, session_id))
                    else:
                        cur.execute("INSERT INTO sessions (id, persona_id, title, updated_at) VALUES (?, ?, ?, ?)",
                                    (session_id, persona_id, content[:14] or "陪伴对话", ts))
                    conn.commit()

                    new_memories, evolution, auto_reminder = [], None, None
                    if role == "user":
                        new_memories = LongTermMemorySkill.extract_and_store(conn, persona_id, content)
                        evolution = PersonaEvolutionSkill.evolve_from_dialogue(conn, persona_id, content)
                        auto_reminder = SmartReminderSkill.parse_from_chat(conn, content)

                    self._send_json({
                        "ok": True, "message_id": msg_id,
                        "new_memories": new_memories, "evolution": evolution, "auto_reminder": auto_reminder
                    })
                    return

                elif action == "new_session":
                    sid = payload.get("id") or f"session-{int(time.time()*1000)}"
                    pid = payload.get("persona_id", "tibao")
                    title = payload.get("title", "新陪伴记忆")
                    cur.execute("INSERT OR REPLACE INTO sessions (id, persona_id, title, updated_at) VALUES (?, ?, ?, ?)",
                                (sid, pid, title, int(time.time() * 1000)))
                    conn.commit()
                    self._send_json({"ok": True, "session_id": sid})
                    return

                elif action == "delete_session":
                    sid = payload.get("id")
                    cur.execute("DELETE FROM sessions WHERE id = ?", (sid,))
                    cur.execute("DELETE FROM messages WHERE session_id = ?", (sid,))
                    conn.commit()
                    self._send_json({"ok": True})
                    return

            if path == "/api/memories":
                action = payload.get("action", "add")
                if action == "add":
                    mem_id = f"mem-{int(time.time()*1000)}-{uuid.uuid4().hex[:4]}"
                    cur.execute("""
                        INSERT INTO memories (id, persona_id, category, content, importance, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                    """, (mem_id, payload.get("persona_id", "all"), payload.get("category", "手动铭记"),
                          payload.get("content", ""), int(payload.get("importance", 5)), int(time.time() * 1000)))
                    conn.commit()
                elif action == "delete":
                    cur.execute("DELETE FROM memories WHERE id = ?", (payload.get("id"),))
                    conn.commit()
                cur.execute("SELECT * FROM memories ORDER BY importance DESC, created_at DESC LIMIT 100")
                self._send_json({"ok": True, "memories": [dict(r) for r in cur.fetchall()]})
                return

            if path == "/api/reminders":
                action = payload.get("action", "add")
                if action == "add":
                    rem_id = payload.get("id") or f"rem-{int(time.time()*1000)}"
                    cur.execute("""
                        INSERT OR REPLACE INTO reminders (id, title, remind_time, repeat_type, enabled, last_triggered_date, created_at)
                        VALUES (?, ?, ?, ?, ?, '', ?)
                    """, (rem_id, payload.get("title", "提醒事项"), payload.get("remind_time", "12:00"),
                          payload.get("repeat_type", "once"), 1 if payload.get("enabled", True) else 0, int(time.time() * 1000)))
                    conn.commit()
                elif action == "toggle":
                    cur.execute("UPDATE reminders SET enabled = ? WHERE id = ?", (1 if payload.get("enabled") else 0, payload.get("id")))
                    conn.commit()
                elif action == "delete":
                    cur.execute("DELETE FROM reminders WHERE id = ?", (payload.get("id"),))
                    conn.commit()
                cur.execute("SELECT * FROM reminders ORDER BY remind_time ASC")
                self._send_json({"ok": True, "reminders": [dict(r) for r in cur.fetchall()]})
                return

            if path == "/api/window":
                if QT_WINDOW_CONTROLLER is not None:
                    QT_WINDOW_CONTROLLER.handle_command(payload)
                self._send_json({"ok": True, "has_native_window": QT_WINDOW_CONTROLLER is not None})
                return

            self._send_json({"ok": False, "error": "Unknown endpoint"}, status=404)
        finally:
            conn.close()


def start_http_server():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), DesktopPetHTTPHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server


# ==============================================================================
# 5. PyQt5 + Win32 像素级智能鼠标穿透 + 全局 Alt+Z 与 Ctrl+小键盘 快捷键 + 贴边灵动球
# ==============================================================================
def run_native_desktop_pet():
    global QT_WINDOW_CONTROLLER
    try:
        from PyQt5.QtCore import Qt, QUrl, QTimer, pyqtSignal, QObject
        from PyQt5.QtGui import QCursor, QIcon, QPixmap, QPainter, QColor, QFont
        from PyQt5.QtWidgets import QApplication, QMainWindow, QSystemTrayIcon, QMenu, QAction
        from PyQt5.QtWebEngineWidgets import QWebEngineView, QWebEngineSettings
    except ImportError:
        print("[提示] 未检测到 PyQt5 / PyQtWebEngine，正在使用浏览器无边框桌面窗口模式启动...")
        return False

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020

    class WindowBridge(QObject):
        cmd_signal = pyqtSignal(dict)

        def __init__(self, win):
            super().__init__()
            self.win = win
            self.cmd_signal.connect(self._execute_on_ui_thread)

        def handle_command(self, payload):
            self.cmd_signal.emit(payload)

        def _execute_on_ui_thread(self, payload):
            action = payload.get("action")
            if action == "move_by":
                self.win.move_window_by(int(payload.get("dx", 0)), int(payload.get("dy", 0)))
            elif action == "end_drag":
                self.win.check_edge_snap_on_release()
            elif action == "set_mode":
                self.win.set_window_mode(payload.get("mode", "compact"))
            elif action == "update_hit_rects":
                self.win.hit_rects = payload.get("rects", [])
            elif action == "set_hotkeys_enabled":
                self.win.hotkeys_enabled = bool(payload.get("enabled", True))
            elif action == "set_click_through":
                self.win.force_click_through = bool(payload.get("enabled", False))
                self.win.apply_win32_click_through(self.win.force_click_through)
            elif action == "always_on_top":
                self.win.set_always_on_top(bool(payload.get("enabled", True)))
            elif action == "hide":
                self.win.hide_to_tray()
            elif action == "show":
                self.win.restore_from_tray()
            elif action == "quit":
                self.win.tray.hide()
                QApplication.quit()
                os._exit(0)

    class DesktopPetWindow(QMainWindow):
        COMPACT_W = 420
        COMPACT_H = 560
        EXPANDED_W = 900
        EXPANDED_H = 640
        ORB_W = 96
        ORB_H = 96

        def __init__(self):
            super().__init__()
            self.always_on_top = True
            self.current_mode = "compact"
            self.saved_pet_pos = None
            self.force_click_through = False
            self.is_currently_transparent_mouse = False
            self.hotkeys_enabled = True
            self.prev_numpad_down = set()
            self.prev_alt_z_down = False
            self.hit_rects = [[95, 110, 220, 390]]

            self.docked_side = None
            self.is_dock_peeked = False

            self.setWindowTitle("Pinky AI 虚拟桌宠 Pro V26")
            self.resize(self.COMPACT_W, self.COMPACT_H)
            screen = QApplication.primaryScreen().availableGeometry()
            self.move(max(20, screen.width() - self.COMPACT_W - 40), max(20, screen.height() - self.COMPACT_H - 40))

            self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setStyleSheet("background: transparent; border: none;")

            self.webview = QWebEngineView(self)
            self.webview.setAttribute(Qt.WA_TranslucentBackground, True)
            self.webview.setStyleSheet("background: transparent; border: none;")
            self.webview.page().setBackgroundColor(Qt.transparent)
            self.webview.settings().setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, True)
            self.webview.settings().setAttribute(QWebEngineSettings.PlaybackRequiresUserGesture, False)
            self.setCentralWidget(self.webview)
            self.webview.setUrl(QUrl(f"http://127.0.0.1:{PORT}/index.html?desktop=1"))

            self._init_system_tray()

            self.cursor_timer = QTimer(self)
            self.cursor_timer.timeout.connect(self._tick_cursor_and_hit_test)
            self.cursor_timer.start(25)

        def apply_win32_click_through(self, pass_through):
            if sys.platform != "win32":
                return
            if pass_through == self.is_currently_transparent_mouse:
                return
            self.is_currently_transparent_mouse = pass_through
            try:
                hwnd = int(self.winId())
                user32 = ctypes.windll.user32
                ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                if pass_through:
                    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style | WS_EX_LAYERED | WS_EX_TRANSPARENT)
                else:
                    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style & ~WS_EX_TRANSPARENT)
            except Exception:
                pass

        def move_window_by(self, dx, dy):
            self.docked_side = None
            pos = self.pos()
            self.move(pos.x() + dx, pos.y() + dy)

        def check_edge_snap_on_release(self):
            """
            支持两种贴屏幕边缘自动收起：
            1. 处于最小化灵动球 (orb) 模式时，拖到左/右/上边缘自动半隐藏贴边；
            2. 处于普通桌宠 (compact) 模式时，若直接把桌宠往屏幕左/右边缘外侧推，自动收起为贴边隐藏灵动球！
            """
            screen = QApplication.primaryScreen().availableGeometry()
            pos = self.pos()

            if self.current_mode == "compact":
                if pos.x() <= -35:
                    self.saved_pet_pos = pos
                    self.webview.page().runJavaScript("if(window.hidePetToOrbEdge) window.hidePetToOrbEdge('left');")
                    return
                elif pos.x() + self.COMPACT_W >= screen.width() + 35:
                    self.saved_pet_pos = pos
                    self.webview.page().runJavaScript("if(window.hidePetToOrbEdge) window.hidePetToOrbEdge('right');")
                    return

            if self.current_mode != "orb":
                return

            snap_Margin = 42
            if pos.x() <= snap_Margin:
                self.docked_side = "left"
                self.is_dock_peeked = False
                self.move(-54, max(20, min(screen.height() - self.ORB_H - 20, pos.y())))
                self.webview.page().runJavaScript("if(window.onOrbDockState) window.onOrbDockState('left', true);")
            elif pos.x() + self.ORB_W >= screen.width() - snap_Margin:
                self.docked_side = "right"
                self.is_dock_peeked = False
                self.move(screen.width() - 42, max(20, min(screen.height() - self.ORB_H - 20, pos.y())))
                self.webview.page().runJavaScript("if(window.onOrbDockState) window.onOrbDockState('right', true);")
            elif pos.y() <= snap_Margin:
                self.docked_side = "top"
                self.is_dock_peeked = False
                self.move(max(20, min(screen.width() - self.ORB_W - 20, pos.x())), -54)
                self.webview.page().runJavaScript("if(window.onOrbDockState) window.onOrbDockState('top', true);")
            else:
                self.docked_side = None
                self.webview.page().runJavaScript("if(window.onOrbDockState) window.onOrbDockState('none', false);")

        def set_window_mode(self, mode):
            if mode in ("orb", "orb_left", "orb_right"):
                target_side = "left" if mode == "orb_left" else "right"
                screen = QApplication.primaryScreen().availableGeometry()
                pos = self.pos()
                if self.current_mode in ("compact", "expanded"):
                    self.saved_pet_pos = pos
                    if pos.x() < screen.width() // 3 and mode == "orb":
                        target_side = "left"
                self.current_mode = "orb"
                self.resize(self.ORB_W, self.ORB_H)
                target_y = max(60, min(screen.height() - 160, pos.y() + 180))
                self.docked_side = target_side
                self.is_dock_peeked = False
                if target_side == "left":
                    self.move(-54, target_y)
                else:
                    self.move(screen.width() - 42, target_y)
                self.webview.page().runJavaScript(f"if(window.onOrbDockState) window.onOrbDockState('{target_side}', true);")
                return

            if mode == self.current_mode:
                return
            screen = QApplication.primaryScreen().availableGeometry()
            pos = self.pos()

            if self.current_mode == "orb" and self.saved_pet_pos is not None:
                pos = self.saved_pet_pos
                self.docked_side = None

            if mode == "expanded":
                self.current_mode = "expanded"
                self.resize(self.EXPANDED_W, self.EXPANDED_H)
                nx = min(pos.x(), screen.width() - self.EXPANDED_W - 15)
                ny = min(pos.y(), screen.height() - self.EXPANDED_H - 15)
                self.move(max(10, nx), max(10, ny))
            else:
                self.current_mode = "compact"
                self.resize(self.COMPACT_W, self.COMPACT_H)
                self.move(max(10, min(pos.x(), screen.width() - self.COMPACT_W - 10)),
                          max(10, min(pos.y(), screen.height() - self.COMPACT_H - 10)))

        def _poll_global_hotkeys(self):
            """在 Windows 下检测全局 Alt+Z (一键隐藏/唤回贴边气泡) 与 Ctrl+小键盘 0~9 表情快捷键"""
            if sys.platform != "win32":
                return
            try:
                user32 = ctypes.windll.user32
                ctrl_down = bool(user32.GetAsyncKeyState(0x11) & 0x8000)
                alt_down = bool(user32.GetAsyncKeyState(0x12) & 0x8000)
                shift_down = bool(user32.GetAsyncKeyState(0x10) & 0x8000)

                # 1. 全局 Alt + Z 一键切换「隐藏为贴屏幕边缘气泡 / 恢复完整桌宠」（始终可用！）
                z_down = bool(user32.GetAsyncKeyState(0x5A) & 0x8000)
                alt_z_now = alt_down and z_down and not ctrl_down
                if alt_z_now and not self.prev_alt_z_down:
                    self.webview.page().runJavaScript("if(window.toggleGlobalAltZ) window.toggleGlobalAltZ();")
                self.prev_alt_z_down = alt_z_now

                # 2. 全局 Ctrl + 小键盘 0~9 表情快捷键（受面板快捷键开关控制）
                if not self.hotkeys_enabled or not ctrl_down:
                    self.prev_numpad_down.clear()
                    return

                currently_down = set()
                for digit in range(10):
                    vk = 0x60 + digit  # VK_NUMPAD0 (0x60) .. VK_NUMPAD9 (0x69)
                    if user32.GetAsyncKeyState(vk) & 0x8000:
                        currently_down.add(digit)
                        if digit not in self.prev_numpad_down:
                            if shift_down and alt_down:
                                prefix = "Ctrl+Shift+Alt+"
                            elif alt_down:
                                prefix = "Ctrl+Alt+"
                            elif shift_down:
                                prefix = "Ctrl+Shift+"
                            else:
                                prefix = "Ctrl+"
                            combo = f"{prefix}Num{digit}"
                            self.webview.page().runJavaScript(
                                f"if(window.onGlobalHotkeyCombo) window.onGlobalHotkeyCombo('{combo}');"
                            )
                self.prev_numpad_down = currently_down
            except Exception:
                pass

        def _tick_cursor_and_hit_test(self):
            if not self.isVisible():
                return
            self._poll_global_hotkeys()

            gpos = QCursor.pos()
            local_pos = self.mapFromGlobal(gpos)
            lx, ly = local_pos.x(), local_pos.y()

            if self.current_mode == "orb":
                self.apply_win32_click_through(False)
                if self.docked_side:
                    screen = QApplication.primaryScreen().availableGeometry()
                    pos = self.pos()
                    near_orb = (-28 <= lx <= self.ORB_W + 28) and (-28 <= ly <= self.ORB_H + 28)
                    if near_orb and not self.is_dock_peeked:
                        self.is_dock_peeked = True
                        if self.docked_side == "left":
                            self.move(6, pos.y())
                        elif self.docked_side == "right":
                            self.move(screen.width() - self.ORB_W - 6, pos.y())
                        elif self.docked_side == "top":
                            self.move(pos.x(), 6)
                        self.webview.page().runJavaScript("if(window.onOrbDockState) window.onOrbDockState('" + self.docked_side + "', false);")
                    elif not near_orb and self.is_dock_peeked:
                        self.is_dock_peeked = False
                        if self.docked_side == "left":
                            self.move(-54, pos.y())
                        elif self.docked_side == "right":
                            self.move(screen.width() - 42, pos.y())
                        elif self.docked_side == "top":
                            self.move(pos.x(), -54)
                        self.webview.page().runJavaScript("if(window.onOrbDockState) window.onOrbDockState('" + self.docked_side + "', true);")
                return

            self.webview.page().runJavaScript(f"if(window.onGlobalCursorMove) window.onGlobalCursorMove({lx}, {ly});")

            if self.force_click_through:
                self.apply_win32_click_through(True)
                return

            inside_any = False
            for r in self.hit_rects:
                if len(r) == 4:
                    rx, ry, rw, rh = r
                    if rx <= lx <= rx + rw and ry <= ly <= ry + rh:
                        inside_any = True
                        break
            self.apply_win32_click_through(not inside_any)

        def _create_tray_icon(self):
            pix = QPixmap(64, 64)
            pix.fill(Qt.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setBrush(QColor("#ff5ca8"))
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(4, 4, 56, 56)
            painter.setPen(QColor("#ffffff"))
            painter.setFont(QFont("Microsoft YaHei", 24, QFont.Bold))
            painter.drawText(pix.rect(), Qt.AlignCenter, "宠")
            painter.end()
            return QIcon(pix)

        def _init_system_tray(self):
            self.tray = QSystemTrayIcon(self._create_tray_icon(), self)
            self.tray.setToolTip("Pinky AI 虚拟桌宠 Pro V26 (Alt+Z 贴边隐藏/唤回)")
            menu = QMenu()
            act_show = QAction("✨ 召唤/恢复完整桌宠 (Alt+Z)", self)
            act_show.triggered.connect(self.restore_from_tray)
            act_orb = QAction("🙈 最小化为贴边隐藏灵动球 (Alt+Z)", self)
            act_orb.triggered.connect(lambda: self.webview.page().runJavaScript("if(window.hidePetToOrb) window.hidePetToOrb();"))
            act_reset_exp = QAction("🔄 立即恢复桌宠默认表情与正姿", self)
            act_reset_exp.triggered.connect(lambda: self.webview.page().runJavaScript("if(window.resetToDefaultExpression) window.resetToDefaultExpression();"))
            act_perform = QAction("🎪 立即来一段才艺表演/问候", self)
            act_perform.triggered.connect(lambda: self.webview.page().runJavaScript("if(window.triggerRandomPerformanceNow) window.triggerRandomPerformanceNow();"))
            act_through = QAction("👻 切换全穿透挂机模式 (不挡任何点击)", self)
            act_through.triggered.connect(self._toggle_force_through)
            act_hide = QAction("📥 彻底隐藏到系统托盘", self)
            act_hide.triggered.connect(self.hide_to_tray)
            act_top = QAction("📌 切换桌面最前端置顶", self)
            act_top.triggered.connect(lambda: self.set_always_on_top(not self.always_on_top))
            act_water = QAction("💧 立即触发喝水提醒", self)
            act_water.triggered.connect(lambda: self.webview.page().runJavaScript("if(window.triggerHydrationReminder) window.triggerHydrationReminder();"))
            act_quit = QAction("❌ 退出桌宠程序", self)
            act_quit.triggered.connect(self._quit_app)

            menu.addAction(act_show)
            menu.addAction(act_orb)
            menu.addAction(act_reset_exp)
            menu.addAction(act_perform)
            menu.addAction(act_through)
            menu.addAction(act_hide)
            menu.addAction(act_top)
            menu.addAction(act_water)
            menu.addSeparator()
            menu.addAction(act_quit)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(lambda r: self.restore_from_tray())
            self.tray.show()

        def _toggle_force_through(self):
            self.force_click_through = not self.force_click_through
            self.apply_win32_click_through(self.force_click_through)
            msg = "已开启全穿透挂机模式（点击托盘图标可恢复互动）" if self.force_click_through else "已恢复桌宠正常互动模式"
            self.tray.showMessage("Pinky AI 鼠标穿透", msg, QSystemTrayIcon.Information, 2000)

        def _quit_app(self):
            self.tray.hide()
            QApplication.quit()
            os._exit(0)

        def set_always_on_top(self, enabled):
            self.always_on_top = enabled
            flags = Qt.FramelessWindowHint | (Qt.WindowStaysOnTopHint if enabled else Qt.Widget)
            self.setWindowFlags(flags)
            self.show()

        def hide_to_tray(self):
            self.hide()
            self.tray.showMessage("Pinky AI 桌宠已隐身", "按 Alt+Z 或点击托盘图标即可随时召唤我回来~", QSystemTrayIcon.Information, 2000)

        def restore_from_tray(self):
            self.force_click_through = False
            self.apply_win32_click_through(False)
            self.showNormal()
            self.raise_()
            self.activateWindow()
            self.webview.page().runJavaScript("if(window.restoreFromOrb) window.restoreFromOrb();")

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    win = DesktopPetWindow()
    QT_WINDOW_CONTROLLER = WindowBridge(win)
    win.show()
    sys.exit(app.exec_())
    return True


def launch_app_browser_fallback():
    url = f"http://127.0.0.1:{PORT}/index.html"
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for exe in candidates:
        if os.path.exists(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=420,560"])
                return
            except Exception:
                pass
    webbrowser.open(url)


if __name__ == "__main__":
    print("=" * 74)
    print("  🐾 Pinky AI Desktop Pet Pro (V26 垂直灵动站姿·多样式对话·Alt+Z贴边隐藏终极版)")
    print("=" * 74)
    init_db()
    models = scan_live2d_models()
    total_exps = sum(m.get("expressions", 0) for m in models)
    total_motions = sum(m.get("motions", 0) for m in models)
    print(f"[OK] 本地 SQLite 永久记忆库已挂载: {DB_PATH}")
    print(f"[OK] 自动扫描到 {len(models)} 个皮套，已绑定 {total_exps} 个 Ctrl+小键盘 表情快捷键与 {total_motions} 个动作")
    start_http_server()
    print(f"[OK] 本地守护服务已启动: http://127.0.0.1:{PORT}")

    if "--browser" in sys.argv or not run_native_desktop_pet():
        launch_app_browser_fallback()
        print("[运行中] 请勿关闭此终端窗口，按 Ctrl+C 可退出服务。")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            sys.exit(0)