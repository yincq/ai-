import json
import base64
import re
from openai import AsyncOpenAI

def extract_json_from_text(text: str) -> dict:
    try:
        match = re.search(r'\{[\s\S]*\}', text)
        return json.loads(match.group(0)) if match else json.loads(text)
    except Exception as e:
        raise ValueError(f"解析 JSON 失败: {e}\n输出: {text[:200]}")

async def generate_reply(user_input: str, history: list, api_config: dict, image_base64: str = None) -> dict:
    client = AsyncOpenAI(api_key=api_config.get("api_key"), base_url=api_config.get("base_url"))
    model = api_config.get("vision_model", "gpt-4o-mini") if image_base64 else api_config.get("text_model", "deepseek-chat")
    
    system_prompt = """
    你是一个由3位顶尖心理学和情感专家组成的【多模态联合分析工作站】。
    严禁说教、严禁油腻词汇（傻瓜/笨蛋/乖）、把对方当成年人尊重。
    
    输出严格 JSON:
    {
        "agents": [
            {"name": "EFT情绪专家", "analysis": "分析底层的依恋需求..."},
            {"name": "动力学心理专家", "analysis": "分析心理防御机制..."},
            {"name": "非暴力沟通专家", "analysis": "分析真实的感受与请求，给出避坑警告..."}
        ],
        "options": [
            {"style": "提供安全容器", "text": "倾听接纳的话术"},
            {"style": "精准情绪镜像", "text": "共情复述的话术"},
            {"style": "真诚自我暴露", "text": "展示脆弱和真诚的话术"}
        ]
    }
    """
    
    messages = [{"role": "system", "content": system_prompt}]
    for msg in history:
        content = re.sub(r'<img[^>]*>', '[截图]', msg['content']).replace('<br>', '\n')
        messages.append({"role": "assistant" if msg["role"] == "assistant" else "user", "content": content})
        
    current_content = []
    if user_input: current_content.append({"type": "text", "text": user_input})
    if image_base64:
        b64_data = image_base64.split(",")[-1] if "," in image_base64 else image_base64
        current_content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_data}"}})
    if not current_content: current_content.append({"type": "text", "text": "继续分析"})
    messages.append({"role": "user", "content": current_content})

    try:
        response = await client.chat.completions.create(model=model, messages=messages, temperature=0.75)
        res_text = response if isinstance(response, str) else response.choices[0].message.content
        return extract_json_from_text(res_text)
    except Exception as e:
        return {"agents": [{"name": "系统", "analysis": f"调用失败: {e}"}], "options": []}

async def generate_expansion(history: list, current_analysis: dict, api_config: dict) -> list:
    """【新功能】根据现有的分析报告，进行思维发散，生成 3 个全新的、角度更刁钻的回复选项"""
    client = AsyncOpenAI(api_key=api_config.get("api_key"), base_url=api_config.get("base_url"))
    model = api_config.get("text_model", "deepseek-chat")
    
    existing_styles = [opt.get('style', '') for opt in current_analysis.get('options', [])]
    prompt = f"""
    基于已有的心理学分析：{json.dumps(current_analysis.get('agents', []), ensure_ascii=False)}
    请进行思维发散，跳出常规思维，再提供 3 个【全新风格、极其高明、绝不油腻】的回复选项。
    绝对不要使用以下已有风格：{', '.join(existing_styles)}。
    可以尝试：破局反转、降维共情、高情绪价值推拉、幽默曲解等进阶技巧。
    
    返回严格的 JSON 格式：
    {{
        "expanded_options": [
            {{"style": "拓展: 新风格1", "text": "..."}},
            {{"style": "拓展: 新风格2", "text": "..."}},
            {{"style": "拓展: 新风格3", "text": "..."}}
        ]
    }}
    """
    
    messages = []
    for msg in history[-10:]:
        content = re.sub(r'<img[^>]*>', '[图片截图]', msg['content']).replace('<br>', '\n')
        messages.append({"role": "assistant" if msg["role"] == "assistant" else "user", "content": content})
    messages.append({"role": "user", "content": prompt})
    
    try:
        response = await client.chat.completions.create(model=model, messages=messages, temperature=0.9)
        res_text = response if isinstance(response, str) else response.choices[0].message.content
        return extract_json_from_text(res_text).get("expanded_options", [])
    except Exception:
        return []

async def diagnose_global(history_text: str, api_config: dict) -> dict:
    """【新功能】全局情感危机诊断，出具终极评估报告"""
    client = AsyncOpenAI(api_key=api_config.get("api_key"), base_url=api_config.get("base_url"))
    model = api_config.get("text_model", "deepseek-chat")
    
    prompt = f"""
    你是顶尖情感风控大师。请评估以下全部历史对话，进行全局诊断。
    {history_text}
    
    返回严格 JSON:
    {{
        "status": "当前感情状态定性 (如: 边缘破裂期 / 情绪内耗期 / 升温暧昧期)",
        "warning_level": "危险评级 (安全 / 警告预警 / 高危红牌)",
        "red_flags": ["雷区预警1", "雷区预警2"],
        "core_advice": "接下来宏观上的最高指导原则(100字以内)"
    }}
    """
    try:
        response = await client.chat.completions.create(model=model, messages=[{"role": "user", "content": prompt}], temperature=0.5)
        res_text = response if isinstance(response, str) else response.choices[0].message.content
        return extract_json_from_text(res_text)
    except Exception:
        return {"status": "分析失败", "warning_level": "未知", "red_flags": [], "core_advice": "大模型调用失败"}

async def generate_emotion_analysis(history_text: str, api_config: dict) -> dict:
    client = AsyncOpenAI(api_key=api_config.get("api_key"), base_url=api_config.get("base_url"))
    text_model = api_config.get("text_model", "deepseek-chat")
    prompt = f"分析聊天记录情绪走势，选出最多5个节点评估情绪分(-10到10)。返回JSON:\n{{\"dates\": [\"节1\", \"节2\"], \"scores\": [1, 2]}}\n\n{history_text}"
    try:
        response = await client.chat.completions.create(model=text_model, messages=[{"role": "user", "content": prompt}], temperature=0.3)
        res_text = response if isinstance(response, str) else response.choices[0].message.content
        return extract_json_from_text(res_text)
    except Exception:
        return {"dates": ["暂无数据"], "scores": [0]}

async def generate_relationship_advice(history_text: str, api_config: dict) -> dict:
    """【新功能】双专家恋爱发展建议与规划"""
    client = AsyncOpenAI(api_key=api_config.get("api_key"), base_url=api_config.get("base_url"))
    model = api_config.get("text_model", "deepseek-chat")
    
    prompt = f"""
    你是顶尖的恋爱关系指导智囊团。请通读以下全部聊天卷宗，出具一份高维度的【恋爱发展规划书】。
    {history_text}
    
    返回严格 JSON:
    {{
        "overall_score": 85,
        "experts": [
            {{"name": "深度亲密关系专家", "advice": "分析现阶段核心情感羁绊及突破瓶颈建议(150字)"}},
            {{"name": "长线恋爱规划师", "advice": "针对现实发展阶段，给出未来长线建设不可替代性的规划(150字)"}}
        ],
        "action_items": ["具体落地行动1", "约会/互动建议2", "心态建设建议3"]
    }}
    """
    try:
        response = await client.chat.completions.create(model=model, messages=[{"role": "user", "content": prompt}], temperature=0.6)
        res_text = response if isinstance(response, str) else response.choices[0].message.content
        return extract_json_from_text(res_text)
    except Exception:
        return {"overall_score": 0, "experts": [], "action_items": []}