/* ==========================================================================
   File Path: chat_ui/static/chat_ui/js/env_switcher.js
   Module: Dieu Khien Hien Thi Va Dong Bo Trang Thai Moi Truong Tren UI
   Linked Files: chat_ui/templates/chat_ui/layout/base.html,
                 chat_ui/templates/chat_ui/layout/index.html,
                 chat_ui/static/chat_ui/css/env_switcher.css,
                 chat_ui/static/chat_ui/js/workbench.js,
                 chat_ui/static/chat_ui/js/intent_elicitation_ui.js,
                 chat_ui/static/chat_ui/js/chat_stream_client.js,
                 chat_ui/views/views_vibe.py,
                 chat_ui/views/views_index.py
   Purpose: Hien thi moi truong main/sandbox, chuyen env qua API, phat thong
            bao checkpoint/lech dong bo va tu dong lam moi badge moi truong
            sau khi go lenh dieu khien qua chat.
   ========================================================================== */

(function () {
    function getCsrfToken() {
        const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : "";
    }

    function getStatusUrl() {
        return (document.body && document.body.dataset.envStatusUrl) || "/api/env/status/";
    }

    function getSwitchUrl() {
        return (document.body && document.body.dataset.envSwitchUrl) || "/api/env/switch/";
    }

    /* Hien thi thong bao he thong (checkpoint / lech dong bo) neu co vung hien thi hoac phat event */
    function emitEnvNotice(payload) {
        if (!payload || !payload.notice) return;
        const noticeBox = document.getElementById("env-status-notice");
        if (noticeBox) {
            noticeBox.textContent = payload.notice;
            noticeBox.dataset.noticeMode = payload.notice_mode || "";
            noticeBox.classList.remove("is-hidden");
        }
        document.dispatchEvent(new CustomEvent("vnx:env-notice", { detail: payload }));
    }

    /* Hien thi lai nhan moi truong, duong dan thu muc va class trang thai */
    function renderEnvBar(envData, extraMeta) {
        const bar = document.getElementById("env-switcher-bar");
        const badge = document.getElementById("env-current-badge");
        const pathEl = document.getElementById("env-current-path");
        const btnMain = document.getElementById("btn-env-main");
        const btnSandbox = document.getElementById("btn-env-sandbox");

        if (!envData) return;

        const isSandbox = envData.active_env === "sandbox";
        const hasCheckpoint = Boolean(extraMeta && extraMeta.has_checkpoint);

        if (document.body) {
            document.body.dataset.activeEnv = envData.active_env;
            document.body.dataset.hasCheckpoint = hasCheckpoint ? "1" : "0";
            document.body.classList.toggle("is-sandbox-env", isSandbox);
            document.body.classList.toggle("has-sandbox-checkpoint", hasCheckpoint);
        }
        if (bar) {
            bar.classList.toggle("is-sandbox", isSandbox);
            bar.classList.toggle("has-checkpoint", hasCheckpoint);
        }
        if (badge) {
            const baseLabel = isSandbox ? "SANDBOX: AI_sys_sandbox" : "MAIN: AI_sys";
            badge.textContent = hasCheckpoint && isSandbox ? `${baseLabel} [Checkpoint]` : baseLabel;
        }
        if (pathEl) {
            pathEl.textContent = envData.active_root || "";
        }
        if (btnMain) {
            btnMain.classList.toggle("is-active", !isSandbox);
        }
        if (btnSandbox) {
            btnSandbox.classList.toggle("is-active", isSandbox);
        }

        window.CURRENT_ENV_CONTEXT = envData;
        document.dispatchEvent(
            new CustomEvent("vnx:env-changed", {
                detail: Object.assign({}, envData, { has_checkpoint: hasCheckpoint }),
            })
        );
    }

    /* Goi API lay moi truong hien tai de dong bo giao dien */
    async function refreshEnvStatus() {
        try {
            const res = await fetch(getStatusUrl(), {
                method: "GET",
                cache: "no-store",
            });
            if (!res.ok) return;
            const data = await res.json();
            if (data && data.ok && data.env) {
                renderEnvBar(data.env, { has_checkpoint: data.has_checkpoint });
            }
        } catch (err) {
            console.error("Không thể làm mới trạng thái môi trường:", err);
        }
    }

    /* Goi API chuyen moi truong giua main (AI_sys) va sandbox (AI_sys_sandbox) */
    async function switchEnv(targetEnv) {
        try {
            const res = await fetch(getSwitchUrl(), {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": getCsrfToken(),
                },
                body: JSON.stringify({ env: targetEnv }),
            });
            const data = await res.json();
            if (data.ok && data.env) {
                const hasCheckpoint = data.notice_mode === "checkpoint_pending";
                renderEnvBar(data.env, { has_checkpoint: hasCheckpoint });
                if (data.notice) {
                    emitEnvNotice({
                        env: data.env,
                        notice: data.notice,
                        notice_mode: data.notice_mode || "",
                    });
                }
            }
        } catch (err) {
            console.error("Không thể chuyển môi trường:", err);
        }
    }

    /* Theo doi fetch toi /api/chat/ de lam moi trang thai moi truong ngay sau khi gui */
    function hookChatFetchRefresh() {
        if (typeof window.fetch !== "function" || window.__vnxEnvFetchHooked) return;
        window.__vnxEnvFetchHooked = true;

        const nativeFetch = window.fetch.bind(window);
        window.fetch = async function (input, init) {
            const response = await nativeFetch(input, init);
            const url = typeof input === "string" ? input : (input && input.url) || "";
            if (url.includes("/api/chat/") && response.ok) {
                setTimeout(() => {
                    refreshEnvStatus();
                }, 80);
            }
            return response;
        };
    }

    window.vnxRefreshEnvStatus = refreshEnvStatus;
    window.vnxRenderEnvBar = renderEnvBar;

    hookChatFetchRefresh();

    document.addEventListener("DOMContentLoaded", () => {
        const btnMain = document.getElementById("btn-env-main");
        const btnSandbox = document.getElementById("btn-env-sandbox");

        if (window.INITIAL_ENV_CONTEXT) {
            renderEnvBar(window.INITIAL_ENV_CONTEXT);
        }
        refreshEnvStatus();

        if (btnMain) {
            btnMain.addEventListener("click", () => switchEnv("main"));
        }
        if (btnSandbox) {
            btnSandbox.addEventListener("click", () => switchEnv("sandbox"));
        }

        document.addEventListener("vnx:chat-responded", (ev) => {
            if (ev && ev.detail && ev.detail.env) {
                renderEnvBar(ev.detail.env, { has_checkpoint: ev.detail.has_checkpoint });
            } else {
                refreshEnvStatus();
            }
        });
    });
})();