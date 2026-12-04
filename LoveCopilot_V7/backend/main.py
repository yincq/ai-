import os
import socket
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import uvicorn

import llm_engine
import memory

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

@app.post("/api/chat")
async def chat_endpoint(request: Request):
    data = await request.json()
    session_id, user_input, image_base64, api_config = data.get("session_id", "默认"), data.get("user_input", ""), data.get("image_base64"), data.get("api_config", {})
    
    raw_history = memory.get_raw_history(session_id, limit=20)
    db_content = user_input.replace('\n', '<br>')
    if image_base64:
        img_tag = f'<img src="{image_base64}" class="chat-img-bubble" />'
        db_content = f"{db_content}<br>{img_tag}" if db_content else img_tag
            
    response_data = await llm_engine.generate_reply(user_input, raw_history, api_config, image_base64)
    msg_id = None
    if db_content or image_base64:
        msg_id = memory.save_message(session_id, "user", db_content, meta_data=response_data)
    
    return {"status": "success", "data": response_data, "msg_id": msg_id, "db_content": db_content}

@app.post("/api/chat/expand")
async def chat_expand_endpoint(request: Request):
    data = await request.json()
    msg_id, session_id, current_meta, api_config = data["msg_id"], data["session_id"], data["current_meta"], data["api_config"]
    raw_history = memory.get_raw_history(session_id, limit=15)
    new_options = await llm_engine.generate_expansion(raw_history, current_meta, api_config)
    
    if new_options and msg_id:
        if "options" not in current_meta: current_meta["options"] = []
        current_meta["options"].extend(new_options)
        memory.update_message_meta(msg_id, current_meta)
    return {"status": "success", "new_meta": current_meta}

@app.post("/api/chat/global_diagnose")
async def global_diagnose_endpoint(request: Request):
    data = await request.json()
    session_id, api_config = data["session_id"], data["api_config"]
    raw_history = memory.get_raw_history(session_id, limit=50)
    history_text = "\n".join([f"{r['role']}: {r['content']}" for r in raw_history])
    if len(raw_history) < 2:
        return {"status": "success", "report": {"status": "数据过少", "warning_level": "安全", "red_flags": [], "core_advice": "多聊几句再来诊断吧"}, "chart": {"dates":[], "scores":[]}}
        
    report = await llm_engine.diagnose_global(history_text, api_config)
    chart = await llm_engine.generate_emotion_analysis(history_text, api_config)
    return {"status": "success", "report": report, "chart": chart}

@app.post("/api/chat/relationship_advice")
async def relationship_advice_endpoint(request: Request):
    data = await request.json()
    raw_history = memory.get_raw_history(data["session_id"], limit=100)
    history_text = "\n".join([f"{r['role']}: {r['content']}" for r in raw_history])
    
    if len(raw_history) < 2:
        return {"status": "success", "report": {"experts": [], "overall_score": 0, "action_items": []}}
        
    report = await llm_engine.generate_relationship_advice(history_text, data["api_config"])
    return {"status": "success", "report": report}

@app.put("/api/sessions/rename")
async def rename_session_endpoint(request: Request):
    data = await request.json()
    memory.rename_session(data["old_id"], data["new_id"])
    return {"status": "success"}

@app.post("/api/chat/reply")
async def save_reply_endpoint(request: Request):
    data = await request.json()
    msg_id = memory.save_message(data["session_id"], "assistant", data["content"].replace('\n', '<br>'))
    return {"status": "success", "msg_id": msg_id}

@app.delete("/api/chat/message/{msg_id}")
async def delete_msg(msg_id: int):
    memory.delete_message(msg_id)
    return {"status": "success"}

@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str):
    memory.delete_session(session_id)
    return {"status": "success"}

@app.get("/api/sessions")
async def get_sessions(): return {"status": "success", "sessions": memory.get_all_sessions()}

@app.get("/api/chat/history")
async def get_history(session_id: str): return {"status": "success", "history": memory.get_session_history(session_id)}

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

def get_local_ip():
    """自动获取本机真实的局域网 IPv4 地址"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # 尝试连接公网 DNS 以确定本机的出口网卡 IP (不会真实发送数据)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

if __name__ == "__main__":
    local_ip = get_local_ip()
    print("\n" + "="*50)
    print("🚀 LoveCopilot 旗舰版已启动！")
    print("="*50)
    print(f"💻 电脑端直接访问: http://127.0.0.1:8000")
    print(f"📱 手机端局域网访问: http://{local_ip}:8000")
    print("="*50 + "\n")
    
    # 保持 0.0.0.0 监听全局流量
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)