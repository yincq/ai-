import sqlite3
import json
from datetime import datetime

DB_PATH = "chat_history.db"

def init_sqlite():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS messages
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  session_id TEXT,
                  role TEXT,
                  content TEXT,
                  timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)''')
    try:
        c.execute("ALTER TABLE messages ADD COLUMN meta_data TEXT")
    except sqlite3.OperationalError:
        pass 
    conn.commit()
    conn.close()

init_sqlite()

def save_message(session_id: str, role: str, content: str, meta_data: dict = None):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    meta_str = json.dumps(meta_data, ensure_ascii=False) if meta_data else None
    c.execute("INSERT INTO messages (session_id, role, content, meta_data) VALUES (?, ?, ?, ?)", 
              (session_id, role, content, meta_str))
    msg_id = c.lastrowid
    conn.commit()
    conn.close()
    return msg_id

def update_message_meta(msg_id: int, meta_data: dict):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    meta_str = json.dumps(meta_data, ensure_ascii=False)
    c.execute("UPDATE messages SET meta_data=? WHERE id=?", (meta_str, msg_id))
    conn.commit()
    conn.close()

def delete_message(msg_id: int):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("DELETE FROM messages WHERE id=?", (msg_id,))
    conn.commit()
    conn.close()

def delete_session(session_id: str):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
    conn.commit()
    conn.close()

# 【新增】：无损重命名对局
def rename_session(old_id: str, new_id: str):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("UPDATE messages SET session_id=? WHERE session_id=?", (new_id, old_id))
    conn.commit()
    conn.close()

def get_raw_history(session_id: str, limit: int = 20) -> list:
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT role, content FROM messages WHERE session_id=? ORDER BY timestamp DESC LIMIT ?", (session_id, limit))
    rows = c.fetchall()[::-1] 
    conn.close()
    return [{"role": r[0], "content": r[1]} for r in rows]

def get_all_sessions():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT DISTINCT session_id FROM messages ORDER BY id DESC")
    rows = c.fetchall()
    conn.close()
    return [r[0] for r in rows] if rows else ["默认会话"]

def get_session_history(session_id: str):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT id, role, content, meta_data FROM messages WHERE session_id=? ORDER BY id ASC", (session_id,))
    rows = c.fetchall()
    conn.close()
    return [{"id": r[0], "role": r[1], "content": r[2], "meta_data": json.loads(r[3]) if r[3] else None} for r in rows]