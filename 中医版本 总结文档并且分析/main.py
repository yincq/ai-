import os
import sqlite3
import json
import io
import re
from datetime import datetime
from urllib.parse import quote  # 新增：用于确保中文文件名的绝对安全传输
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel
from openai import OpenAI
from docx import Document
from docx.shared import Pt
from docx.oxml.ns import qn
import PyPDF2
import uvicorn

app = FastAPI()

os.makedirs("data", exist_ok=True)
os.makedirs("exports", exist_ok=True)
os.makedirs("static", exist_ok=True)

app.mount("/static", StaticFiles(directory="static"), name="static")
DB_FILE = "data/tcm_learning.db"

def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS config (id INTEGER PRIMARY KEY, api_url TEXT, api_key TEXT, model TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS notes (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, created_at TEXT, raw_text TEXT, summary_text TEXT, experts_json TEXT)''')
    
    if c.execute("SELECT COUNT(*) FROM config").fetchone()[0] == 0:
        c.execute("INSERT INTO config (api_url, api_key, model) VALUES ('https://api.openai.com/v1', '', 'qwen3.7-max')")
    conn.commit()
    conn.close()

init_db()

@app.get("/")
def index():
    return FileResponse("static/index.html")

class ConfigData(BaseModel):
    api_url: str
    api_key: str
    model: str

@app.post("/api/config")
def save_config(item: ConfigData):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("UPDATE config SET api_url=?, api_key=?, model=? WHERE id=1", (item.api_url, item.api_key, item.model))
    conn.commit()
    conn.close()
    return {"status": "success"}

@app.get("/api/config")
def get_config():
    conn = sqlite3.connect(DB_FILE)
    row = conn.cursor().execute("SELECT api_url, api_key, model FROM config WHERE id=1").fetchone()
    conn.close()
    return {"api_url": row[0], "api_key": row[1], "model": row[2]}

@app.post("/api/upload")
async def upload_files(title: str = Form(...), files: list[UploadFile] = File(...)):
    combined_text = ""
    for file in files:
        content = await file.read()
        filename = file.filename.lower()
        
        if filename.endswith(".docx"):
            doc = Document(io.BytesIO(content))
            combined_text += "\n".join([p.text for p in doc.paragraphs if p.text.strip()]) + "\n\n"
        elif filename.endswith(".pdf"):
            try:
                pdf_reader = PyPDF2.PdfReader(io.BytesIO(content))
                for page in pdf_reader.pages:
                    extracted = page.extract_text()
                    if extracted:
                        combined_text += extracted + "\n"
            except Exception as e:
                combined_text += f"\n[PDF解析跳过: {str(e)}]\n"
        elif filename.endswith(".txt"):
            try: combined_text += content.decode("utf-8") + "\n\n"
            except: combined_text += content.decode("gbk", errors="ignore") + "\n\n"
            
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT INTO notes (title, created_at, raw_text) VALUES (?, ?, ?)", (title, created_at, combined_text))
    note_id = c.lastrowid
    conn.commit()
    conn.close()
    return {"status": "success", "id": note_id}

@app.get("/api/notes")
def get_notes():
    conn = sqlite3.connect(DB_FILE)
    rows = conn.cursor().execute("SELECT id, title, created_at FROM notes ORDER BY id DESC").fetchall()
    conn.close()
    return [{"id": r[0], "title": r[1], "created_at": r[2]} for r in rows]

@app.get("/api/note/{note_id}")
def get_note(note_id: int):
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    row = conn.cursor().execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()
    conn.close()
    if row: return dict(row)
    return {"error": "not found"}

@app.delete("/api/note/{note_id}")
def delete_note(note_id: int):
    conn = sqlite3.connect(DB_FILE)
    conn.cursor().execute("DELETE FROM notes WHERE id=?", (note_id,))
    conn.commit()
    conn.close()
    return {"status": "success"}

class RenameRequest(BaseModel):
    title: str

@app.put("/api/note/{note_id}/rename")
def rename_note(note_id: int, req: RenameRequest):
    conn = sqlite3.connect(DB_FILE)
    conn.cursor().execute("UPDATE notes SET title=? WHERE id=?", (req.title, note_id))
    conn.commit()
    conn.close()
    return {"status": "success"}

def extract_json_from_text(text):
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)
    match = re.search(r'```(?:json)?\s*(.*?)\s*```', text, re.DOTALL)
    if match: return match.group(1)
    match = re.search(r'\{.*\}', text, re.DOTALL)
    if match: return match.group(0)
    return text

def call_llm(prompt: str):
    conn = sqlite3.connect(DB_FILE)
    cfg = conn.cursor().execute("SELECT api_url, api_key, model FROM config WHERE id=1").fetchone()
    conn.close()
    if not cfg[1]: raise Exception("请先配置 API Key")
    
    base_url = cfg[0].strip().rstrip('/')
    if base_url.endswith('/chat/completions'):
        base_url = base_url.replace('/chat/completions', '')
    if not base_url.endswith('/v1'):
        base_url += '/v1'
        
    client = OpenAI(base_url=base_url, api_key=cfg[1])
    try:
        res = client.chat.completions.create(
            model=cfg[2],
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3
        )
        return res.choices[0].message.content
    except Exception as e:
        raise Exception(f"请求失败: {str(e)}")

@app.post("/api/analyze/summary/{note_id}")
def analyze_summary(note_id: int):
    conn = sqlite3.connect(DB_FILE)
    row = conn.cursor().execute("SELECT raw_text FROM notes WHERE id=?", (note_id,)).fetchone()
    if not row or not row[0]:
        conn.close(); raise HTTPException(status_code=400, detail="文稿为空")
    
    prompt = f"""你是一位精通中医理法方药的国医大师。请对以下中医讲义/医案/典籍的原文进行极其精细的梳理。
【要求】绝对不要跳过任何方剂、核心病机或医案细节！请使用 Markdown 进行长篇幅结构化输出。
请严格按照以下结构排版：
# 🎯 核心病机与医理总纲
(一两句话精辟总结这份材料的主旨、辨证思路或医学本质)
# 📚 理法方药全景展开
(分为多个二级标题 ##，极其详尽地还原材料中的病症分析、用药规律、剂量、加减法及经典引述，如教科书般严谨)
# 💡 临证启示与复盘
(总结这份材料对现代中医临床辩证、养生或用药的实际指导意义)

原始文稿：\n{row[0][:100000]}"""
    try:
        result = call_llm(prompt)
        text = re.sub(r'<think>.*?</think>', '', result, flags=re.DOTALL).strip()
        if text.startswith('```'):
            text = re.sub(r'^```(?:markdown)?\s*', '', text)
            text = re.sub(r'\s*```$', '', text)
        conn.cursor().execute("UPDATE notes SET summary_text=? WHERE id=?", (text, note_id))
        conn.commit()
    except Exception as e:
        conn.close(); raise HTTPException(status_code=500, detail=str(e))
    conn.close()
    return {"status": "success"}

@app.post("/api/analyze/experts/{note_id}")
def analyze_experts(note_id: int):
    conn = sqlite3.connect(DB_FILE)
    row = conn.cursor().execute("SELECT raw_text FROM notes WHERE id=?", (note_id,)).fetchone()
    if not row or not row[0]:
        conn.close(); raise HTTPException(status_code=400, detail="文稿为空")
    
    prompt = f"""请扮演9位历代与现代中医大家，对以下材料进行多维度的深度拆解与会诊。必须返回合法纯JSON对象，绝不要包含Markdown格式。字段必须如下：
{{
    "zhangzhongjing": "【医圣张仲景（六经辨证/伤寒杂病论）视角】...",
    "sunsimiao": "【药王孙思邈（大医精诚/药食同源/千金方）视角】...",
    "chenxiuyuan": "【陈修园（经典普及/方剂浅释/医学三字经）视角】...",
    "zhangxichun": "【张锡纯（中西汇通/衷中参西/用药独到）视角】...",
    "like": "【李可老中医（破格救心/急危重症/纯阳救逆）视角】...",
    "nihaixia": "【倪海厦（正统经方/针灸大家/天纪人纪）视角】...",
    "xuwenbing": "【徐文兵（黄帝内经/字里藏医/中医心理）视角】...",
    "zhangbutao": "【张步桃（平民化中医/仲景方活用）视角】...",
    "wenzhi": "【问止中医（AI中医大脑/现代重症数据验证）视角】..."
}}
不要输出任何这9个字段之外的内容。
原始材料：\n{row[0][:80000]}"""
    try:
        result = call_llm(prompt)
        json_str = extract_json_from_text(result)
        json.loads(json_str)
        conn.cursor().execute("UPDATE notes SET experts_json=? WHERE id=?", (json_str, note_id))
        conn.commit()
    except Exception as e:
        conn.close(); raise HTTPException(status_code=500, detail=str(e))
    conn.close()
    return json.loads(json_str)

@app.get("/api/export/{note_id}")
def export_word(note_id: int):
    conn = sqlite3.connect(DB_FILE)
    row = conn.cursor().execute("SELECT title, raw_text, summary_text, experts_json FROM notes WHERE id=?", (note_id,)).fetchone()
    conn.close()
    if not row: raise HTTPException(status_code=404, detail="笔记不存在")
        
    title, raw_text, summary_text, experts_json = row

    doc = Document()
    doc.styles['Normal'].font.name = u'微软雅黑'
    doc.styles['Normal']._element.rPr.rFonts.set(qn('w:eastAsia'), u'微软雅黑')
    
    title_heading = doc.add_heading(f"☯️ 岐黄中医智库典籍录 - {title}", 0)
    title_heading.alignment = 1

    if summary_text:
        doc.add_heading("【理法方药深度精排】", level=1)
        for line in summary_text.split('\n'):
            line = line.strip()
            if not line: continue
            if line.startswith('### '): doc.add_heading(line[4:].replace('**', ''), level=3)
            elif line.startswith('## '): doc.add_heading(line[3:].replace('**', ''), level=2)
            elif line.startswith('# '): doc.add_heading(line[2:].replace('**', ''), level=2)
            elif line.startswith('- ') or line.startswith('* '): doc.add_paragraph(line[2:].replace('**', ''), style='List Bullet')
            else: doc.add_paragraph(line.replace('**', ''))
            
    if experts_json:
        doc.add_heading("【9大历代中医名家跨界会诊】", level=1)
        try:
            experts = json.loads(experts_json)
            roles = {
                'zhangzhongjing': "📜 张仲景 (六经辨证/医圣)",
                'sunsimiao': "💊 孙思邈 (药王/大医精诚)",
                'chenxiuyuan': "📖 陈修园 (普及经典/方剂)",
                'zhangxichun': "⚖️ 张锡纯 (中西汇通/衷中参西)",
                'like': "🔥 李可 (急危重症/纯阳救逆)",
                'nihaixia': "☯️ 倪海厦 (正统经方/针灸)",
                'xuwenbing': "🍵 徐文兵 (黄帝内经/心理)",
                'zhangbutao': "🌿 张步桃 (平民化/仲景活用)",
                'wenzhi': "💻 问止中医 (AI大脑/重症验证)"
            }
            for k, v in experts.items():
                doc.add_heading(roles.get(k, k), level=2)
                doc.add_paragraph(v)
        except:
            pass

    if raw_text:
        doc.add_page_break()
        doc.add_heading("【附录：原始典籍/医案】", level=1)
        truncated_raw = raw_text[:80000] + ("\n\n...(内容过长已截断)" if len(raw_text) > 80000 else "")
        doc.add_paragraph(truncated_raw)

    filepath = f"exports/中医智库笔记_{note_id}.docx"
    doc.save(filepath)
    
    # 【核心修复】：为文件名做 URL 强力安全编码，配合前端静默下载，永不崩溃
    safe_filename = quote(f"{title}_岐黄智库笔记.docx")
    return FileResponse(
        filepath, 
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename*=utf-8''{safe_filename}"}
    )

if __name__ == "__main__":
    uvicorn.run("main:app", host="127.0.0.1", port=8000)