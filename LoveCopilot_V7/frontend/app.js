let currentSessionId = "默认会话";
let apiConfig = {};
let currentPastedImageBase64 = null;
let activeMsgId = null; 
let activeMetaData = null; 

window.onload = async function() {
    loadLocalSettings();
    await loadSessions();
    switchSession(currentSessionId);
    
    document.addEventListener('paste', function(e) {
        if(e.target.type === 'file') return;
        const items = (e.clipboardData || e.originalEvent.clipboardData).items;
        for (let i = 0; i < items.length; i++) {
            if (items[i].type.indexOf('image') !== -1) {
                const reader = new FileReader();
                reader.onload = e => {
                    currentPastedImageBase64 = e.target.result;
                    document.getElementById('image-preview').src = currentPastedImageBase64;
                    document.getElementById('image-preview-container').style.display = 'block';
                    document.getElementById('chat-input').focus();
                };
                reader.readAsDataURL(items[i].getAsFile());
                e.preventDefault();
            }
        }
    });

    const chatInput = document.getElementById('chat-input');
    chatInput.addEventListener('input', function() {
        this.style.height = 'auto';
        this.style.height = (this.scrollHeight < 120 ? this.scrollHeight : 120) + 'px';
    });
};

function handleEnter(e) { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage(); } }
function removeImage() { currentPastedImageBase64 = null; document.getElementById('image-preview-container').style.display = 'none'; document.getElementById('image-preview').src = ""; }

// === 核心：前端无损压缩用户上传的头像图片，防止撑爆内存 ===
window.compressAndSaveAvatar = function(fileInput, avatarKey) {
    const file = fileInput.files[0];
    if(!file) return;
    const reader = new FileReader();
    reader.onload = function(e) {
        const img = new Image();
        img.onload = function() {
            const canvas = document.createElement('canvas');
            const MAX_SIZE = 120; // 压缩成小尺寸即可
            let width = img.width; let height = img.height;
            if (width > height) { if (width > MAX_SIZE) { height *= MAX_SIZE / width; width = MAX_SIZE; } } 
            else { if (height > MAX_SIZE) { width *= MAX_SIZE / height; height = MAX_SIZE; } }
            canvas.width = width; canvas.height = height;
            const ctx = canvas.getContext('2d');
            ctx.drawImage(img, 0, 0, width, height);
            
            const compressedUrl = canvas.toDataURL('image/jpeg', 0.8);
            apiConfig[avatarKey] = compressedUrl;
            localStorage.setItem("lover_copilot_config", JSON.stringify(apiConfig));
            
            const role = avatarKey === 'her_avatar' ? 'her' : 'my';
            const preview = document.getElementById(`setting-${role}-avatar-preview`);
            preview.src = compressedUrl; 
            preview.style.display = 'block';
            switchSession(currentSessionId); // 自动刷新聊天界面头像
        };
        img.src = e.target.result;
    };
    reader.readAsDataURL(file);
};

window.clearAvatar = function(role) {
    const avatarKey = role === 'her' ? 'her_avatar' : 'my_avatar';
    delete apiConfig[avatarKey];
    localStorage.setItem("lover_copilot_config", JSON.stringify(apiConfig));
    document.getElementById(`setting-${role}-avatar`).value = "";
    document.getElementById(`setting-${role}-avatar-preview`).style.display = 'none';
    switchSession(currentSessionId);
};

function loadLocalSettings() {
    const saved = localStorage.getItem("lover_copilot_config");
    if (saved) {
        apiConfig = JSON.parse(saved);
        document.getElementById("setting-base-url").value = apiConfig.base_url || "";
        document.getElementById("setting-api-key").value = apiConfig.api_key || "";
        document.getElementById("setting-text-model").value = apiConfig.text_model || "deepseek-chat";
        document.getElementById("setting-vision-model").value = apiConfig.vision_model || "gpt-4o-mini";
        if(apiConfig.theme) document.getElementById("setting-theme").value = apiConfig.theme;
        if(apiConfig.custom_color) document.getElementById("setting-custom-color").value = apiConfig.custom_color;
        
        if(apiConfig.her_avatar) { const preview = document.getElementById(`setting-her-avatar-preview`); preview.src = apiConfig.her_avatar; preview.style.display = 'block'; }
        if(apiConfig.my_avatar) { const preview = document.getElementById(`setting-my-avatar-preview`); preview.src = apiConfig.my_avatar; preview.style.display = 'block'; }
        applyTheme();
    } else { toggleSettings(true); }
}

function applyTheme() {
    document.body.className = apiConfig.theme || "theme-light";
    if(apiConfig.custom_color) document.documentElement.style.setProperty('--user-primary', apiConfig.custom_color);
}

function saveSettings() {
    apiConfig.base_url = document.getElementById("setting-base-url").value.trim();
    apiConfig.api_key = document.getElementById("setting-api-key").value.trim();
    apiConfig.text_model = document.getElementById("setting-text-model").value.trim();
    apiConfig.vision_model = document.getElementById("setting-vision-model").value.trim();
    apiConfig.theme = document.getElementById("setting-theme").value;
    apiConfig.custom_color = document.getElementById("setting-custom-color").value;
    
    if(!apiConfig.api_key) return alert("⚠️ 请填写 API Key");
    localStorage.setItem("lover_copilot_config", JSON.stringify(apiConfig));
    applyTheme();
    toggleSettings(false);
}

function toggleSettings(show) { document.getElementById("settings-modal").style.display = show ? "flex" : "none"; }

// === 会话列表与重命名 ===
async function loadSessions() {
    try {
        const response = await fetch("/api/sessions");
        const res = await response.json();
        if (res.status === "success") {
            const listEl = document.getElementById("session-list");
            listEl.innerHTML = "";
            res.sessions.forEach(sid => {
                const item = document.createElement("div");
                item.className = `session-item ${sid === currentSessionId ? 'active' : ''}`;
                item.onclick = () => switchSession(sid);
                // 【加入重命名和小删除按钮】
                item.innerHTML = `
                    <span style="flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${sid}</span>
                    <div class="session-actions">
                        <button class="s-btn" onclick="renameSession('${sid}', event)" title="重命名">✏️</button>
                        <button class="s-btn del" onclick="deleteSession('${sid}', event)" title="删除">🗑️</button>
                    </div>
                `;
                listEl.appendChild(item);
            });
        }
    } catch(e) {}
}

window.renameSession = async function(oldId, event) {
    event.stopPropagation();
    const newId = prompt(`将对话【${oldId}】重命名为：`, oldId);
    if(!newId || newId.trim() === "" || newId === oldId) return;
    try {
        const res = await fetch("/api/sessions/rename", {
            method: 'PUT', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ old_id: oldId, new_id: newId.trim() })
        });
        if(res.ok) {
            if(currentSessionId === oldId) currentSessionId = newId.trim();
            loadSessions();
            if(currentSessionId === newId.trim()) {
                document.getElementById("current-session-title").innerText = `目标：${newId.trim()}`;
            }
        }
    } catch(e) { alert("重命名失败"); }
};

async function deleteSession(sessionId, event) {
    event.stopPropagation();
    if(!confirm(`⚠️ 确定要彻底销毁【${sessionId}】的记录吗？`)) return;
    try {
        const res = await fetch(`/api/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' });
        if(res.ok) { if(currentSessionId === sessionId) switchSession("默认会话"); else loadSessions(); }
    } catch(e) {}
}

function createNewSession() {
    const name = prompt("请输入新咨询对局代号：", "Case-" + new Date().getTime().toString().slice(-4));
    if (name) switchSession(name.trim());
}

async function switchSession(sessionId) {
    currentSessionId = sessionId;
    document.getElementById("current-session-title").innerText = `目标：${sessionId}`;
    document.getElementById('chat-window').innerHTML = "";
    document.getElementById("agent-dashboard").innerHTML = "<div class='empty-hint'>发送消息，或点击 💡 提取旧档案。</div>";
    document.getElementById("options-container").innerHTML = "<div class='empty-hint'>等待数据...</div>";
    document.getElementById("btn-expand").style.display = "none";
    removeImage();
    
    try {
        const response = await fetch(`/api/chat/history?session_id=${encodeURIComponent(sessionId)}`);
        const res = await response.json();
        if (res.status === "success" && res.history) {
            res.history.forEach(msg => appendBubble(msg.role, msg.content, msg.id, msg.meta_data));
        }
    } catch(e) {}
    loadSessions();
}

function appendBubble(role, htmlContent, msgId = null, metaData = null) {
    const container = document.getElementById('chat-window');
    const row = document.createElement('div');
    row.className = `msg-row ${role === 'user' ? 'her' : 'me'}`;
    
    // 自定义头像加载
    let avatarStyle = '';
    let avatarText = role === 'user' ? '她' : '我';
    if (role === 'user' && apiConfig.her_avatar) { avatarStyle = `background-image:url(${apiConfig.her_avatar}); background-size:cover; background-position:center; color:transparent;`; avatarText = ''; }
    if (role !== 'user' && apiConfig.my_avatar) { avatarStyle = `background-image:url(${apiConfig.my_avatar}); background-size:cover; background-position:center; color:transparent;`; avatarText = ''; }

    let badgeHtml = '';
    if (role === 'user' && metaData && metaData.agents) {
        const safeMeta = encodeURIComponent(JSON.stringify(metaData));
        badgeHtml = `<div class="analysis-badge" onclick="restoreAnalysisData(${msgId}, '${safeMeta}', this)">💡</div>`;
    }
    const delBtnHtml = msgId ? `<button class="msg-del-btn" onclick="deleteMessage(${msgId}, this, event)">🗑️</button>` : '';
    
    row.innerHTML = `
        <div class="avatar" style="${avatarStyle}">${avatarText}</div>
        <div class="bubble-wrapper">${badgeHtml}<div class="bubble" id="bubble-${msgId}">${htmlContent}</div></div>
        ${delBtnHtml}
    `;
    container.appendChild(row);
    container.scrollTop = container.scrollHeight;
}

window.restoreAnalysisData = function(msgId, metaStr, badgeEl) {
    activeMsgId = msgId; activeMetaData = JSON.parse(decodeURIComponent(metaStr));
    document.querySelectorAll('.bubble').forEach(b => b.classList.remove('selected-bubble'));
    if(badgeEl && badgeEl.nextElementSibling) badgeEl.nextElementSibling.classList.add('selected-bubble');
    renderAgentDashboard(activeMetaData);
};

window.deleteMessage = async function(msgId, btnElement, event) {
    if(event) event.stopPropagation();
    if(!confirm("确定抹除这句话的记忆吗？")) return;
    try {
        const res = await fetch(`/api/chat/message/${msgId}`, { method: 'DELETE' });
        if(res.ok) { btnElement.closest('.msg-row').style.opacity='0'; setTimeout(() => btnElement.closest('.msg-row').remove(), 200); }
    } catch(e) {}
}

async function sendMessage() {
    const text = document.getElementById('chat-input').value.trim();
    if (!text && !currentPastedImageBase64) return;
    if(!apiConfig.api_key) return toggleSettings(true);

    const imgToSend = currentPastedImageBase64;
    document.getElementById('chat-input').value = ''; document.getElementById('chat-input').style.height = 'auto'; removeImage();
    
    const btn = document.getElementById('btn-send');
    btn.disabled = true; btn.innerText = "研判中...";
    document.getElementById("btn-expand").style.display = "none";
    document.getElementById("agent-dashboard").innerHTML = "<div class='empty-hint' style='color:var(--primary); font-weight:bold;'>🧠 专家智囊团研判并存档中...</div>";

    try {
        const response = await fetch('/api/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: currentSessionId, user_input: text, image_base64: imgToSend, api_config: apiConfig }) });
        const resData = await response.json();
        if (resData.status === "success") {
            activeMsgId = resData.msg_id; activeMetaData = resData.data;
            appendBubble('user', resData.db_content, resData.msg_id, resData.data);
            document.querySelectorAll('.bubble').forEach(b => b.classList.remove('selected-bubble'));
            const b = document.getElementById(`bubble-${resData.msg_id}`); if(b) b.classList.add('selected-bubble');
            renderAgentDashboard(resData.data);
            loadSessions();
        }
    } catch (e) { document.getElementById("agent-dashboard").innerHTML = "<div class='empty-hint' style='color:var(--danger);'>❌ 研判失败</div>"; } 
    finally { btn.disabled = false; btn.innerText = "专家解构 🚀"; }
}

function renderAgentDashboard(data) {
    const dash = document.getElementById("agent-dashboard");
    const container = document.getElementById("options-container");
    if(data.agents && data.agents.length > 0) {
        dash.innerHTML = "";
        data.agents.forEach(a => dash.innerHTML += `<div class="agent-card"><div class="agent-header">${a.name}</div><div class="agent-content">${a.analysis}</div></div>`);
    }
    container.innerHTML = "";
    if(data.options && data.options.length > 0) {
        document.getElementById("btn-expand").style.display = "block";
        data.options.forEach(opt => {
            const card = document.createElement("div"); card.className = "opt-card";
            if(opt.style.includes('拓展') || opt.style.includes('新风格')) card.style.borderLeftColor = "#ff9f0a";
            card.innerHTML = `<div class="opt-tag" ${opt.style.includes('拓展')?'style="color:#ff9f0a; background:rgba(255,159,10,0.1);"':''}>${opt.style}</div><div class="opt-text">${opt.text}</div>`;
            card.onclick = async () => {
                const res = await fetch('/api/chat/reply', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: currentSessionId, content: opt.text }) });
                const resData = await res.json();
                if(resData.status === "success") { appendBubble('assistant', opt.text.replace(/\n/g, '<br>'), resData.msg_id); document.getElementById("btn-expand").style.display = "none"; }
            };
            container.appendChild(card);
        });
    }
}

window.expandOptions = async function() {
    if (!activeMsgId || !activeMetaData) return;
    const btn = document.getElementById("btn-expand"); btn.innerText = "🧠 疯狂裂变中..."; btn.disabled = true;
    try {
        const response = await fetch('/api/chat/expand', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: currentSessionId, msg_id: activeMsgId, current_meta: activeMetaData, api_config: apiConfig }) });
        const resData = await response.json();
        if (resData.status === "success") {
            activeMetaData = resData.new_meta; renderAgentDashboard(activeMetaData); 
            document.getElementById("options-container").insertAdjacentHTML('beforeend', '<div style="text-align:center; color:var(--primary); font-size:12px; margin-top:10px;">✅ 拓展已保存。</div>');
            switchSession(currentSessionId); 
        }
    } catch(e){} finally { btn.innerText = "🧠 思维拓展"; btn.disabled = false; }
};

window.runGlobalDiagnosis = async function() {
    if(!apiConfig.api_key) return alert("配置 API");
    document.getElementById('diagnosis-modal').style.display = 'flex';
    document.getElementById('diag-level-text').innerText = "🔄 通读卷宗...";
    try {
        const response = await fetch('/api/chat/global_diagnose', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: currentSessionId, api_config: apiConfig }) });
        const res = await response.json();
        if(res.status === "success" && res.report) {
            const r = res.report; let color = "var(--text-main)";
            if(r.warning_level && r.warning_level.includes("危险")) color = "var(--danger)";
            else if(r.warning_level && r.warning_level.includes("安全")) color = "#34c759";
            document.getElementById('diag-level-text').innerText = r.warning_level || "完成"; document.getElementById('diag-level-text').style.color = color;
            document.getElementById('diag-summary').innerText = r.status;
            document.getElementById('diag-flags').innerHTML = r.red_flags ? r.red_flags.map(f => `<li>${f}</li>`).join("") : "无";
            document.getElementById('diag-advice').innerText = r.core_advice;
            if(res.chart && res.chart.dates) {
                echarts.init(document.getElementById('diag-chart')).setOption({ xAxis: { data: res.chart.dates }, yAxis: { min: -10, max: 10 }, series: [{ data: res.chart.scores, type: 'line', smooth: true }] });
            }
        }
    } catch(e) { document.getElementById('diag-summary').innerText = "提取失败"; }
};

// 【全新】恋爱发展建议 API
window.runAdvice = async function() {
    if(!apiConfig.api_key) return alert("配置 API Key");
    document.getElementById('advice-modal').style.display = 'flex';
    document.getElementById('advice-score').innerText = "🔄";
    document.getElementById('advice-expert1-text').innerText = "研判中...";
    document.getElementById('advice-expert2-text').innerText = "研判中...";
    document.getElementById('advice-actions').innerHTML = "<li>提取中...</li>";

    try {
        const response = await fetch('/api/chat/relationship_advice', { 
            method: 'POST', headers: { 'Content-Type': 'application/json' }, 
            body: JSON.stringify({ session_id: currentSessionId, api_config: apiConfig }) 
        });
        const res = await response.json();
        if(res.status === "success" && res.report) {
            const r = res.report;
            document.getElementById('advice-score').innerText = r.overall_score || "N/A";
            document.getElementById('advice-expert1-name').innerText = `👨‍🏫 ${r.expert1?.name || '专家'}`;
            document.getElementById('advice-expert1-text').innerText = r.expert1?.advice || '无';
            document.getElementById('advice-expert2-name').innerText = `🔮 ${r.expert2?.name || '专家'}`;
            document.getElementById('advice-expert2-text').innerText = r.expert2?.advice || '无';
            document.getElementById('advice-actions').innerHTML = r.action_items && r.action_items.length > 0 ? r.action_items.map(a => `<li>✔️ ${a}</li>`).join("") : "<li>暂无</li>";
        } else {
            document.getElementById('advice-expert1-text').innerText = "数据不足，多聊几句。";
            document.getElementById('advice-expert2-text').innerText = "数据不足，多聊几句。";
        }
    } catch(e) { document.getElementById('advice-expert1-text').innerText = "请求超时或网络错误。"; }
};