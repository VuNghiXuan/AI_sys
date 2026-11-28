/* ==========================================================================
   File Path: chat_ui/static/chat_ui/js/env_switcher.js
   Module: Dieu Khien Hien Thi Va Dong Bo Trang Thai Moi Truong Tren UI
   Linked Files: chat_ui/templates/chat_ui/layout/base.html,
                 chat_ui/templates/chat_ui/layout/index.html,
                 chat_ui/static/chat_ui/css/env_switcher.css,
                 chat_ui/static/chat_ui/js/workbench.js,
                 chat_ui/views/views_vibe.py,
                 chat_ui/views/views_index.py
   Purpose: Hien thi moi truong main/sandbox, chuyen env qua API va tu dong
            lam moi badge moi truong sau khi go lenh dieu khien qua chat.
   ========================================================================== */

(function () {
    function getCsrfToken() {
        const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return match ? decodeURIComponent(match[1]) : "";
    }

    function renderEnvBar(envData) {
        const bar = document.getElementById("env-switcher-bar");
        const badge = document.getElementById("env-current-badge");
        const pathEl = document.getElementById("env-current-path");
        const btnMain = document.getElementById("btn-env-main");
        const btnSandbox = document.getElementById("btn-env-sandbox");

        if (!envData) return;

        const isSandbox = envData.active_env === "sandbox";
        if (bar) {
            bar.classList.toggle("is-sandbox", isSandbox);
        }
        if (badge) {
            badge.textContent = isSandbox ? "SANDBOX: AI_sys_sandbox" : "MAIN: AI_sys";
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
        document.dispatchEvent(new CustomEvent("vnx:env-changed", { detail: envData }));
    }

    async function refreshEnvStatus() {
        try {
            const res = await fetch("/api/env/status/", {
                method: "GET",
                cache: "no-store",
            });
            if (!res.ok) return;
            const data = await res.json();
            if (data && data.ok && data.env) {
                renderEnvBar(data.env);
            }
        } catch (err) {
            console.error("Không thể làm mới trạng thái môi trường:", err);
        }
    }

    async function switchEnv(targetEnv) {
        try {
            const res = await fetch("/api/env/switch/", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "X-CSRFToken": getCsrfToken(),
                },
                body: JSON.stringify({ env: targetEnv }),
            });
            const data = await res.json();
            if (data.ok && data.env) {
                renderEnvBar(data.env);
            }
        } catch (err) {
            console.error("Không thể chuyển môi trường:", err);
        }
    }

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
                renderEnvBar(ev.detail.env);
            } else {
                refreshEnvStatus();
            }
        });
    });
})();