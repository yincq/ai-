import sqlite3
import llm_engine

async def generate_emotion_trend(session_id: str, api_config: dict):
    """
    读取近期真实对话，通过大模型生成真实的情感走势图数据。
    """
    conn = sqlite3.connect("chat_history.db")
    c = conn.cursor()
    # 提取最近的 20 条记录用于分析情感走势
    c.execute("SELECT role, content FROM messages WHERE session_id=? ORDER BY id ASC LIMIT 20", (session_id,))
    rows = c.fetchall()
    conn.close()

    if not rows or len(rows) < 2:
        return {"dates": ["数据不足", "多聊几句吧"], "scores": [0, 0]}

    # 拼接对话历史交给大模型分析
    history_text = "\n".join([f"{'她' if r[0]=='user' else '我'}: {r[1]}" for r in rows])
    
    # 调用 llm_engine 里的情感分析器
    result_data = await llm_engine.generate_emotion_analysis(history_text, api_config)
    
    return result_data