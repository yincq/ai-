import os
from pathlib import Path
import gradio as gr
from openai import OpenAI
from docx import Document
from docx.shared import Pt
from docx.oxml.ns import qn

# =========================================================================
# 【核心配置】连接 LM Studio 的本地 API
# 默认端口为 1234，只要你点了 Start Server，就能无缝接管算力！
# =========================================================================
LM_STUDIO_URL = "http://127.0.0.1:1234/v1"
OUTPUT_DIR = "./output_reports"
os.makedirs(OUTPUT_DIR, exist_ok=True)

print("==================================================")
print("尝试连接 LM Studio 本地大模型引擎中...")
print("==================================================")

client = OpenAI(base_url=LM_STUDIO_URL, api_key="lm-studio")

def read_document(file_path):
    """兼容读取你之前生成的 .docx 或纯 .txt"""
    ext = Path(file_path).suffix.lower()
    if ext == '.txt':
        try:
            with open(file_path, 'r', encoding='utf-8') as f: return f.read()
        except:
            with open(file_path, 'r', encoding='gbk') as f: return f.read()
    elif ext == '.docx':
        doc = Document(file_path)
        return "\n".join([p.text for p in doc.paragraphs if p.text.strip()])
    return ""

def split_text_by_length(text, max_chars=2000):
    """智能断句切分：专门针对 8G 显存保护设计，每次只喂 2000 字"""
    chunks = []
    start = 0
    while start < len(text):
        end = start + max_chars
        if end >= len(text):
            chunks.append(text[start:])
            break
        # 尽量在句号、叹号或换行处断句，防止把一句话劈成两半导致 AI 识别混乱
        last_punct = max(text.rfind('。', start, end), text.rfind('！', start, end), text.rfind('\n', start, end))
        if last_punct != -1 and last_punct > start + (max_chars // 2):
            end = last_punct + 1
        
        chunks.append(text[start:end])
        start = end
    return chunks

def create_summary_docx(content, original_filename):
    """自动解析 Markdown 生成极其漂亮的精排版 Word"""
    doc = Document()
    doc.styles['Normal'].font.name = u'微软雅黑'
    doc.styles['Normal']._element.rPr.rFonts.set(qn('w:eastAsia'), u'微软雅黑')
    doc.styles['Normal'].font.size = Pt(11)

    title_text = Path(original_filename).stem
    title = doc.add_heading(f"《{title_text}》 核心精华总结", level=1)
    title.alignment = 1 # 居中

    for line in content.split('\n'):
        line = line.strip()
        if not line: continue
        
        # 简单转换 Markdown 标签
        if line.startswith('### '): doc.add_heading(line[4:].replace('**', ''), level=3)
        elif line.startswith('## '): doc.add_heading(line[3:].replace('**', ''), level=2)
        elif line.startswith('# '): doc.add_heading(line[2:].replace('**', ''), level=1)
        elif line.startswith('- ') or line.startswith('* '):
            doc.add_paragraph(line[2:].replace('**', ''), style='List Bullet')
        else:
            doc.add_paragraph(line.replace('**', ''))

    out_path = os.path.join(OUTPUT_DIR, f"{title_text}_AI精排报告.docx")
    doc.save(out_path)
    return out_path

def process_file(file_obj):
    """核心流式处理引擎 (大厂级 Map-Reduce 自动化工作流)"""
    if not file_obj:
        yield "⚠️ 请先上传文件！", "", None
        return

    filename = os.path.basename(file_obj.name)
    live_text = f"⏳ 正在加载超长文档：{filename}\n"
    yield f"准备中...", live_text, None

    content = read_document(file_obj.name)
    if not content:
        yield "❌ 文件为空", live_text + "❌ 无法提取文字。", None
        return

    live_text += f"-> [分析完毕] 原文字数：{len(content)} 字。\n"
    
    # 将长文按照 2000 字一段切分，最适合 P104-100 8G 显存 + 9B 模型，永不爆显存
    chunks = split_text_by_length(content, 2000)
    total_chunks = len(chunks)
    
    live_text += f"-> [化整为零] 已安全将全文切分为 {total_chunks} 个区块排队处理。\n\n"
    yield f"开始分段提炼...", live_text, None

    all_summaries = []
    
    # 【第一阶段：分段提炼干货 (杜绝 AI 变傻)】
    for i, chunk in enumerate(chunks):
        live_text += f"🚀 [脱水阶段] 正在提炼第 {i+1}/{total_chunks} 段干货...\n"
        yield f"进度: {i+1}/{total_chunks}", live_text, None
        
        prompt = f"以下是一段由语音识别生成的文本，其中可能包含个别同音字或专业术语的识别错误。请你结合上下文语境，**自动识别并纠正这些错别字**，然后再提取出核心观点和关键数据。请确保最终提取的内容准确无误、语言精炼，并去掉无关的口水话：\n\n{chunk}"
        
        try:
            response = client.chat.completions.create(
                model="local-model", # 名字随便写，LM Studio 会自动用你加载的那个
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1, # 极低温度，让 AI 绝对老实，禁止自己编造幻觉
                stream=True      # 开启打字机效果
            )
            
            chunk_summary = ""
            for chunk_res in response:
                if chunk_res.choices[0].delta.content:
                    char = chunk_res.choices[0].delta.content
                    chunk_summary += char
                    yield f"正在提炼第 {i+1} 段...", live_text + chunk_summary, None
                    
            all_summaries.append(chunk_summary)
            live_text += chunk_summary + "\n\n"
            
        except Exception as e:
            error_msg = f"❌ 连接失败: {e}\n👉 请检查：LM Studio 左侧栏的 Local Server 是否已开启 Start Server？"
            yield "❌ 发生错误", live_text + error_msg, None
            return

    # 【第二阶段：合并终极排版】
    live_text += "=========================================\n"
    live_text += "🔥 所有片段干货脱水完毕！正在启动全局逻辑重组与 Word 排版...\n\n"
    yield "正在合成最终报告...", live_text, None

    combined_text = "\n\n".join([f"第{i+1}部分要点：\n{s}" for i, s in enumerate(all_summaries)])
    
    final_prompt = f"""以下是一场两小时演讲的分段脱水要点。请将它们融合成一篇完整、结构极其清晰的报告。
请严格按以下结构输出，使用 Markdown 格式排版：

## 【演讲核心主旨】
(用一句话精辟总结最高宗旨)

## 【详细要点归纳】
(按逻辑重组内容，分为 3-5 个大模块作为二级标题 ##，每个模块下用圆点列表 - 详述重点，切勿遗漏前面提到的关键数据)

## 【结论与建议】
(总结最终的行动指南或结论)

需要融合的素材汇总如下：
{combined_text}"""

    final_summary = ""
    try:
        response = client.chat.completions.create(
            model="local-model",
            messages=[
                {"role": "system", "content": "你是一位顶级商业秘书，擅长极其清晰的结构化排版。"},
                {"role": "user", "content": final_prompt}
            ],
            temperature=0.3,
            stream=True
        )
        
        for chunk_res in response:
            if chunk_res.choices[0].delta.content:
                char = chunk_res.choices[0].delta.content
                final_summary += char
                yield "正在排版成文...", live_text + final_summary, None
                
    except Exception as e:
        yield "❌ 排版发生错误", live_text + f"\n{e}", None
        return

    # 【第三阶段：生成本地 Word】
    docx_path = create_summary_docx(final_summary, filename)
    live_text += "\n\n✅ 任务圆满完成！废话已被彻底清洗，排版精美的 Word 文档已生成。"
    yield "✅ 全部完成", live_text, docx_path

# --- 搭建极客感 GUI 网页界面 ---
with gr.Blocks(title="AI 长文自动化总结工作站") as demo:
    gr.Markdown("# 🚀 AI 超长文本自动拆分与排版引擎 (联动版)")
    gr.Markdown("✅ **彻底解放双手**：告别复制粘贴！丢进文档，程序后台自动切片轮流提炼，最终融合输出漂亮 Word。<br>✅ **完美压榨硬件**：按照 P104-100 的 8G 显存黄金法则（每次只吃 2000 字）设计，永不爆显存，杜绝 AI 产出幻觉！<br>⚠️ **【必须前置操作】**：请先在 **LM Studio** 中加载模型，点击左侧 `<->` 图标，点击顶部的绿色的 **Start Server**！")
    
    with gr.Row():
        with gr.Column(scale=1):
            file_input = gr.File(label="📂 拖入要总结的长文档 (支持 .txt 或之前生成的 .docx)")
            submit_btn = gr.Button("⚡ 开始满血提炼 (一键输出 Word)", variant="primary", size="lg")
            status_text = gr.Textbox(label="总体任务状态", lines=2)
            word_output = gr.File(label="📥 任务完成后，在此处下载终极 Word 报告")
        
        with gr.Column(scale=2):
            live_transcript = gr.Textbox(label="📝 AI 实时思考日志面板 (分段脱水 -> 全局重组)", lines=26, max_lines=26)

    submit_btn.click(
        fn=process_file,
        inputs=file_input,
        outputs=[status_text, live_transcript, word_output]
    )

if __name__ == "__main__":
    print("启动网页界面...")
    demo.launch(inbrowser=True)