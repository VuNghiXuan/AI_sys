/* ============================================================================
   File Path: chat_ui/static/chat_ui/js/intent_elicitation_ui.js
   Module: Ho Tro Chon Nhanh Theo So Thu Tu, Sua 2A, Checkpoint & Dong Bo Env
   Linked Files: chat_ui/static/chat_ui/js/workbench.js,
                 chat_ui/static/chat_ui/js/env_switcher.js,
                 chat_ui/static/chat_ui/js/chat_stream_client.js,
                 chat_ui/templates/chat_ui/layout/index.html
   Purpose: Hien thi nut chon nhanh theo so (1, 2, 3... va so tiep theo),
            checkpoint (Tiep tuc / Huy / chay tiep), dong bo Sandbox lech, mau
            nhap "2A: ...", lo trinh 4 buoc vibe code va dong bo nhan moi truong.
   ============================================================================ */
(() => {
    function byId(id) {
        return document.getElementById(id);
    }

    function lockAllPreviousQuickActions() {
        document.querySelectorAll(".intent-quick-actions .btn-quick-intent").forEach((btn) => {
            btn.disabled = true;
            btn.style.opacity = "0.55";
            btn.style.cursor = "default";
        });
    }

    function syncEnvBadgeFromResponse(data) {
        if (!data || !data.env) return;
        const activeEnv = data.env.active_env || data.active_env;
        const activeRoot = data.env.active_root || "";
        if (!activeEnv) return;

        const isSandbox = activeEnv === "sandbox";
        const hasCheckpoint =
            Boolean(data.has_checkpoint) ||
            data.che_do === "sandbox_checkpoint_pending" ||
            data.che_do === "checkpoint_awaiting_final_confirm";

        document.body.dataset.activeEnv = activeEnv;
        document.body.dataset.hasCheckpoint = hasCheckpoint ? "1" : "0";
        document.body.classList.toggle("is-sandbox-env", isSandbox);
        document.body.classList.toggle("has-sandbox-checkpoint", hasCheckpoint);

        const banner = byId("env-switcher-bar");
        if (banner) {
            banner.classList.toggle("is-sandbox", isSandbox);
            banner.classList.toggle("has-checkpoint", hasCheckpoint);
        }

        const badge = byId("env-current-badge");
        if (badge) {
            const baseLabel = isSandbox ? "SANDBOX: AI_sys_sandbox" : "MAIN: AI_sys";
            badge.textContent = hasCheckpoint && isSandbox ? `${baseLabel} [Checkpoint]` : baseLabel;
            badge.dataset.env = activeEnv;
        }

        const rootEl = byId("env-current-path");
        if (rootEl && activeRoot) {
            rootEl.textContent = activeRoot;
        }
    }

    function buildQuickActionBar(data, onPickText) {
        const mode = (data && data.che_do) || "";
        const wrap = document.createElement("div");
        wrap.className = "intent-quick-actions";
        wrap.style.marginTop = "8px";
        wrap.style.display = "flex";
        wrap.style.flexWrap = "wrap";
        wrap.style.gap = "6px";

        let buttons = [];
        if (Array.isArray(data && data.options) && data.options.length > 0) {
            buttons = data.options.map((opt, i) => {
                const idx = opt.index || i + 1;
                return {
                    label: `${idx}. ${opt.label}`,
                    sendText: opt.command || String(idx),
                };
            });
        } else if (mode === "env_clarify_1a_2c" || mode === "env_clarify") {
            const candidateCount = Array.isArray(data && data.candidates) && data.candidates.length
                ? data.candidates.length
                : 3;
            for (let i = 1; i <= candidateCount; i += 1) {
                buttons.push({ label: `${i}. Chọn ${i}`, sendText: String(i) });
            }
            const nextNum = String(candidateCount + 1);
            buttons.push({ label: `${nextNum}. Không có ý nào ở trên`, sendText: nextNum });
        } else if (mode === "intent_new_proposal") {
            buttons = [
                { label: "1. Chốt thêm mới & chuyển Sandbox", sendText: "chốt thêm mới" },
                { label: "2. Sửa tên file (mẫu 2A: ...)", fillText: "2A: đặt lại tên file là " },
            ];
        } else if (mode === "sandbox_checkpoint_pending") {
            buttons = [
                { label: "1. Tiếp tục", sendText: "Tiếp tục" },
                { label: "2. Hủy", sendText: "Hủy" },
            ];
        } else if (mode === "checkpoint_awaiting_final_confirm") {
            buttons = [
                { label: "1. Xác nhận chạy tiếp", sendText: "chạy tiếp" },
                { label: "2. Hủy checkpoint", sendText: "Hủy" },
            ];
        } else if (mode === "sandbox_sync_diverged") {
            buttons = [
                { label: "1. Đồng bộ lại từ AI_sys", sendText: "đồng bộ sandbox" },
                { label: "2. Giữ nguyên Sandbox", sendText: "giữ nguyên" },
            ];
        } else if (mode === "env_confirm_promote") {
            buttons = [
                { label: "1. Xác nhận xoay vòng 3 backup & đẩy AI_sys", sendText: "xác nhận đẩy sang AI_sys" },
                { label: "2. Hủy", sendText: "Hủy" },
            ];
        } else if (mode === "main_write_guarded") {
            buttons = [
                { label: "1. Chuyển sang Sandbox ngay", sendText: "chuyển sang sandbox" },
            ];
            if (data && data.sandbox_starter_prompt) {
                buttons.push({
                    label: "2. Điền kế hoạch 4 bước cho Sandbox",
                    fillText: data.sandbox_starter_prompt,
                });
            }
        }

        if (!buttons.length) return null;

        buttons.forEach((cfg) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "btn-quick-intent";
            btn.textContent = cfg.label;
            btn.style.padding = "4px 10px";
            btn.style.fontSize = "12px";
            btn.style.cursor = "pointer";

            btn.addEventListener("click", () => {
                if (btn.disabled) return;
                lockAllPreviousQuickActions();
                if (cfg.sendText && typeof onPickText === "function") {
                    onPickText(cfg.sendText, true);
                } else if (cfg.fillText && typeof onPickText === "function") {
                    onPickText(cfg.fillText, false);
                }
            });
            wrap.appendChild(btn);
        });

        return wrap;
    }

    function attachQuickActions(replyBodyEl, data, onPickText) {
        if (!replyBodyEl || !replyBodyEl.parentElement) return;
        const oldBar = replyBodyEl.parentElement.querySelector(".intent-quick-actions");
        if (oldBar) oldBar.remove();

        const bar = buildQuickActionBar(data, onPickText);
        if (bar) {
            replyBodyEl.parentElement.appendChild(bar);
        }
    }

    window.WorkbenchIntentUI = {
        syncEnvBadgeFromResponse,
        attachQuickActions,
        lockAllPreviousQuickActions,
    };
})();