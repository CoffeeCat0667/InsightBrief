// 查阅视图: 与 LLM 对话的聊天界面 (SSE 实时流式输出)
import { api, toastErr } from "../api.js";
import { streamEvents } from "../sse.js";
import { esc } from "../util.js";

// ── 轻量 Markdown 渲染器 ──────────────────────────────────
function renderMd(text) {
  if (!text) return "";
  let s = esc(text);

  // 代码块: 先抽出内容用占位符替代, 避免内部换行被后续统一替换成 <br>
  // (<pre> 的 white-space: pre 本就保留换行, 再补 <br> 会导致每行后多一个空行)
  const codeParts = [];
  s = s.replace(/```(\w*)\n([\s\S]*?)```/g, (_, lang, code) => {
    const id = `@@CODE${codeParts.length}@@`;
    codeParts.push(code);
    return `<pre class="md-code"><code>${id}</code></pre>`;
  });

  // 行内代码
  s = s.replace(/`([^`]+)`/g, '<code class="md-inline">$1</code>');

  // 加粗
  s = s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");

  // 斜体
  s = s.replace(/\*(.+?)\*/g, "<em>$1</em>");

  // 标题 (### / ## / #) — 块级元素自带换行, 吞掉行尾换行避免再补 <br>
  s = s.replace(/^### (.+)\n?/gm, '<div class="md-h3">$1</div>');
  s = s.replace(/^## (.+)\n?/gm, '<div class="md-h2">$1</div>');
  s = s.replace(/^# (.+)\n?/gm, '<div class="md-h1">$1</div>');

  // 无序列表 — 同上
  s = s.replace(/^- (.+)\n?/gm, '<div class="md-li">• $1</div>');

  // 有序列表 — 同上
  s = s.replace(/^\d+\. (.+)\n?/gm, (m, p1, offset, str) => {
    const idx = str.slice(0, offset).split("\n").filter(l => /^\d+\. /.test(l)).length + 1;
    return `<div class="md-li">${idx}. ${p1}</div>`;
  });

  // 链接
  s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');

  // 水平线 — 块级元素, 吞掉行尾换行
  s = s.replace(/^---\n?/gm, '<hr class="md-hr">');

  // 换行 (普通段落内的换行; 代码块已被占位符保护)
  s = s.replace(/\n/g, "<br>");

  // 还原代码块内容
  s = s.replace(/@@CODE(\d+)@@/g, (_, i) => codeParts[+i]);

  return s;
}

// ── 消息数据 ──────────────────────────────────────────────
const messages = [];

function addMessage(role, content) {
  messages.push({ role, content, time: new Date() });
}

// ── 欢迎消息 ──────────────────────────────────────────────
const WELCOME = `你好，我是 InsightBrief 助手。

我可以帮你：
• 查询和检索数据库中的文章与简报
• 按关键词、来源、分类搜索新闻
• 跟踪新闻事件链的发展脉络
• 归纳总结多篇报道的核心内容

请在下方输入你的问题。`;

// ── 视图入口 ──────────────────────────────────────────────
export async function consultView(root) {
  if (messages.length === 0) {
    addMessage("assistant", WELCOME);
  }

  root.innerHTML = `
    <div class="consult-wrap">
      <div class="consult-debug" id="consult-debug"></div>
      <div class="consult-messages" id="consult-messages"></div>
      <div class="consult-status" id="consult-status"></div>
      <div class="consult-input-bar">
        <textarea class="consult-input" id="consult-input" placeholder="输入消息... (Enter 发送, Shift+Enter 换行)" rows="1"></textarea>
        <button class="btn consult-send" id="consult-send">发送</button>
      </div>
    </div>
  `;

  const debugEl = root.querySelector("#consult-debug");
  const msgEl = root.querySelector("#consult-messages");
  const statusEl = root.querySelector("#consult-status");
  const inputEl = root.querySelector("#consult-input");
  const sendBtn = root.querySelector("#consult-send");

  let sending = false;
  let currentController = null;

  // ── Debug 栏: 只显示最新一行 ──
  function setDebug(text) {
    debugEl.textContent = text;
    debugEl.style.display = text ? "block" : "none";
  }

  // ── Status 栏: LLM 状态 ──
  function setStatus(text) {
    statusEl.textContent = text;
    statusEl.style.display = text ? "flex" : "none";
  }

  // ── 渲染消息列表 (只渲染 user + assistant 正式输出) ──
  // 仅在"消息集合变化"时全量重建 (新消息/新回复/压缩), 避免每 token 整屏重绘
  function renderMessages() {
    msgEl.innerHTML = messages.map((m) => {
      const isUser = m.role === "user";
      const avatar = isUser ? "👤" : "🤖";
      const cls = isUser ? "consult-msg user" : "consult-msg assistant";
      const body = isUser
        ? `<div class="consult-text">${esc(m.content)}</div>`
        : `<div class="consult-text md-body">${renderMd(m.content)}</div>`;
      return `
        <div class="${cls}">
          <div class="consult-avatar">${avatar}</div>
          <div class="consult-bubble">${body}</div>
        </div>`;
    }).join("");
    scrollToBottom(true);
  }

  // 只替换单个气泡的内容 (token 流式增量更新, 复用节点避免触发动画重放)
  function renderBubble(el, html) {
    if (el) el.innerHTML = html;
  }

  // 滚动: 默认仅当接近底部时才自动跟随; force=true 强制滚到底
  function scrollToBottom(force = false) {
    const nearBottom = msgEl.scrollHeight - msgEl.scrollTop - msgEl.clientHeight < 60;
    if (force || nearBottom) msgEl.scrollTop = msgEl.scrollHeight;
  }

  // ── 自适应输入框高度 ──
  function autoResize() {
    inputEl.style.height = "auto";
    inputEl.style.height = Math.min(inputEl.scrollHeight, 120) + "px";
  }

  // ── 发送消息 ──
  async function send() {
    const text = inputEl.value.trim();
    if (!text || sending) return;

    // /compact 指令
    if (text === "/compact") {
      addMessage("user", text);
      inputEl.value = "";
      autoResize();
      renderMessages();
      setStatus("正在压缩上下文...");
      try {
        await api.post("/api/consult/compact");
        addMessage("assistant", "上下文已压缩。");
      } catch (e) {
        addMessage("assistant", `压缩失败: ${e.message}`);
      }
      setStatus("");
      renderMessages();
      return;
    }

    sending = true;
    sendBtn.disabled = true;
    inputEl.value = "";
    autoResize();

    addMessage("user", text);
    renderMessages();

    // AI 消息占位 (只有正式输出)
    addMessage("assistant", "");
    const aiIdx = messages.length - 1;

    // 全量渲染一次以建立 AI 气泡节点, 供后续 token 增量更新复用 (避免每 token 整屏重绘)
    renderMessages();
    const streamEl = msgEl.querySelector(".consult-msg.assistant:last-child .consult-bubble");

    setDebug("");
    setStatus("正在思考...");

    try {
      const { session_id } = await api.post("/api/consult/send", { message: text });

      currentController = new AbortController();

      await streamEvents(`/api/consult/stream/${session_id}`, {
        signal: currentController.signal,
        onEvent(event, data) {
          switch (event) {
            case "token":
              // 正式输出追加到 AI 消息, 仅增量更新该气泡, 不触发整屏重建/动画重放
              messages[aiIdx].content += data.content || "";
              setStatus("正在输入...");
              renderBubble(streamEl, `<div class="consult-text md-body">${renderMd(messages[aiIdx].content)}</div>`);
              scrollToBottom();
              break;

            case "tool_call":
              // 工具调用显示到 debug 栏
              if (data.phase === "start") {
                setDebug(`🔧 调用工具: ${data.tool_name}`);
                setStatus("正在执行工具...");
              } else if (data.phase === "end") {
                setDebug("");
                setStatus("正在思考...");
              }
              break;

            case "compaction":
              setDebug(`📦 上下文已压缩`);
              setTimeout(() => setDebug(""), 3000);
              break;

            case "done":
              break;

            case "error":
              toastErr(data.message || "LLM 处理异常");
              break;
          }
        },
      });
    } catch (e) {
      if (e.name !== "AbortError") {
        messages[aiIdx].content = `请求失败: ${e.message}`;
        renderMessages();
      }
    } finally {
      sending = false;
      sendBtn.disabled = false;
      currentController = null;
      setDebug("");
      setStatus("");
      // 不再调用 renderMessages(): AI 气泡已在流式期间增量渲染到最终内容,
      // 此处全量重建会触发所有气泡重播 consult-in 动画, 造成"输出完成后闪一下"
    }
  }

  // ── 事件绑定 ──
  sendBtn.addEventListener("click", send);

  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  });

  inputEl.addEventListener("input", autoResize);

  renderMessages();
  inputEl.focus();
}
