/* ============================================================================
   File Path: chat_ui/static/chat_ui/js/chat_stream_client.js
   Module: Gui Yeu Cau Chat API Va Hien Thi Chu Dan Theo Thoi Gian Thuc
   Linked Files: chat_ui/static/chat_ui/js/workbench.js,
                 chat_ui/static/chat_ui/js/intent_elicitation_ui.js,
                 chat_ui/static/chat_ui/js/telemetry.js,
                 chat_ui/static/chat_ui/js/env_switcher.js
   Purpose: Gui prompt toi api_chat, hien bong chat, stream chu muot ma,
            gan nut chon nhanh theo so thu tu, dong bo thong bao env/checkpoint
            va cap nhat trang thai/telemetry.
   ============================================================================ */

(() => {
    let isBusy = false;
    let abortCtrl = null;

    function byId(id) {
        return document.getElementById(id);
    }

    function getCsrfToken() {
        const el = document.querySelector("[name=csrfmiddlewaretoken]");
        return el ? el.value : "";
    }

    /* Them bong chat cau hoi cua ban */
    function appendPromptBubble(text) {
        const feed = byId("chatFeed");
        if (!feed) return;
        const item = document.createElement("div");
        item.className = "chat-item is-prompt";
        item.innerHTML = `
      <div class="chat-meta">
        <span class="chat-role-badge">BẠN • PROMPT</span>
        <span>${new Date().toLocaleTimeString("vi-VN")}</span>
      </div>
      <div class="chat-bubble"></div>
    `;
        item.querySelector(".chat-bubble").textContent = text;
        feed.appendChild(item);
        const panel = byId("wb-tab-chat");
        if (panel) panel.scrollTop = panel.scrollHeight;
    }

    /* Them bong chat he thong khi co thong bao moi truong/checkpoint tu UI */
    function appendSystemNoticeBubble(noticeText, modeLabel = "ENV_NOTICE") {
        if (!noticeText || isBusy) return;
        const feed = byId("chatFeed");
        if (!feed) return;
        const item = document.createElement("div");
        item.className = "chat-item is-reply";
        item.innerHTML = `
      <div class="chat-meta">
        <span class="chat-role-badge">HỆ THỐNG</span>
        <span>${modeLabel}</span>
      </div>
      <div class="chat-bubble"></div>
    `;
        item.querySelector(".chat-bubble").textContent = noticeText;
        feed.appendChild(item);
        const panel = byId("wb-tab-chat");
        if (panel) panel.scrollTop = panel.scrollHeight;
    }

    /* Tao bong chat tra loi rong truoc khi chay chu */
    function createReplyBubble(metaLabel = "SYSTEM") {
        const feed = byId("chatFeed");
        if (!feed) return { bodyEl: null, metaEl: null };
        const item = document.createElement("div");
        item.className = "chat-item is-reply";
        item.innerHTML = `
      <div class="chat-meta">
        <span class="chat-role-badge">TRẢ LỜI</span>
        <span data-reply-meta>${metaLabel}</span>
      </div>
      <div class="chat-bubble typing-cursor" data-reply-body></div>
    `;
        feed.appendChild(item);
        const panel = byId("wb-tab-chat");
        if (panel) panel.scrollTop = panel.scrollHeight;
        return {
            bodyEl: item.querySelector("[data-reply-body]"),
            metaEl: item.querySelector("[data-reply-meta]"),
        };
    }

    /* Chay chu tu tu de de theo doi */
    function streamText(bodyEl, fullText, onDone) {
        if (!bodyEl) {
            if (onDone) onDone();
            return;
        }
        const text = String(fullText || "");
        if (!text) {
            bodyEl.classList.remove("typing-cursor");
            if (onDone) onDone();
            return;
        }

        const stepSize = text.length > 1500 ? 20 : text.length > 500 ? 9 : 3;
        let idx = 0;

        function step() {
            idx = Math.min(text.length, idx + stepSize);
            bodyEl.textContent = text.slice(0, idx);
            const panel = byId("wb-tab-chat");
            if (panel) panel.scrollTop = panel.scrollHeight;

            if (idx < text.length) {
                requestAnimationFrame(step);
            } else {
                bodyEl.classList.remove("typing-cursor");
                if (onDone) onDone();
            }
        }
        requestAnimationFrame(step);
    }

    /* Gui prompt toi server va xu ly ket qua tra ve */
    async function sendPromptText(promptText) {
        if (isBusy) return;
        const cleanText = (promptText || "").trim();
        if (!cleanText) return;

        const wb = window.WorkbenchUI;
        const input = byId("promptInput");
        const allowWrite = byId("allowWriteCheck");
        const selector = byId("profileSelector");
        const profile = selector ? selector.value : "quality_first_free_first";
        const apiUrl = document.body.dataset.chatApiUrl || "/api/chat/";

        isBusy = true;
        if (input) input.value = "";
        appendPromptBubble(cleanText);
        const reply = createReplyBubble(`Profile: ${profile}`);
        if (wb) wb.setBusy(true, "Đang quét ngữ cảnh & điều phối...", profile, "local_ollama");

        abortCtrl = new AbortController();

        try {
            const res = await fetch(apiUrl, {
                method: "POST",
                signal: abortCtrl.signal,
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": getCsrfToken(),
                },
                body: JSON.stringify({
                    prompt: cleanText,
                    ghi_tep: Boolean(allowWrite && allowWrite.checked),
                    profile,
                }),
            });

            const data = await res.json();
            if (!res.ok && !data.noi_dung) {
                throw new Error(data.error || `HTTP ${res.status}`);
            }

            if (data.profile && byId("topProfileName")) {
                byId("topProfileName").textContent = data.profile;
            }
            if (window.WorkbenchIntentUI) {
                window.WorkbenchIntentUI.syncEnvBadgeFromResponse(data);
            }
            document.dispatchEvent(new CustomEvent("vnx:chat-responded", { detail: data }));

            const content = data.noi_dung || data.reply || data.message || JSON.stringify(data, null, 2);
            const modelUsed = data.provider || data.tier || data.profile || profile;

            if (wb) wb.setBusy(true, "Đang hiển thị phản hồi...", modelUsed, data.provider || "");
            streamText(reply.bodyEl, content, () => {
                if (reply.metaEl) {
                    reply.metaEl.textContent = `${data.che_do || "gateway"} • ${modelUsed}`;
                }
                if (window.WorkbenchIntentUI) {
                    window.WorkbenchIntentUI.attachQuickActions(reply.bodyEl, data, (textToUse, autoSend) => {
                        const inp = byId("promptInput");
                        if (!inp) return;
                        inp.value = textToUse;
                        inp.focus();
                        if (autoSend) sendPromptText(textToUse);
                    });
                }
                if (window.WorkbenchTelemetry) {
                    window.WorkbenchTelemetry.applyServerTelemetry(data);
                }
                isBusy = false;
                if (wb) wb.setBusy(false, "Hoàn tất", modelUsed, data.provider || "");
            });
        } catch (err) {
            const msg = err.name === "AbortError" ? "Đã dừng tác vụ theo yêu cầu." : `Lỗi: ${err.message}`;
            if (reply.bodyEl) {
                reply.bodyEl.textContent = msg;
                reply.bodyEl.classList.remove("typing-cursor");
            }
            isBusy = false;
            if (wb) wb.setBusy(false, "Đã dừng / Lỗi", "--", "");
        }
    }

    /* Gan su kien gui form, phim Enter, nut Dung va thong bao moi truong */
    function bindComposer() {
        const form = byId("chatPromptForm");
        const textarea = byId("promptInput");
        const btnStop = byId("btnStopRun");

        if (form) {
            form.addEventListener("submit", (e) => {
                e.preventDefault();
                sendPromptText(textarea ? textarea.value : "");
            });
        }

        if (textarea) {
            textarea.addEventListener("keydown", (e) => {
                if (e.key === "Enter" && !e.altKey && !e.shiftKey) {
                    e.preventDefault();
                    if (form) form.requestSubmit();
                }
            });
        }

        if (btnStop) {
            btnStop.addEventListener("click", () => {
                if (abortCtrl) abortCtrl.abort();
            });
        }

        document.addEventListener("vnx:env-notice", (ev) => {
            const detail = ev && ev.detail;
            if (detail && detail.notice) {
                appendSystemNoticeBubble(detail.notice, detail.notice_mode || "ENV_NOTICE");
            }
        });
    }

    document.addEventListener("DOMContentLoaded", bindComposer);
    window.WorkbenchChatClient = { sendPromptText };
})();