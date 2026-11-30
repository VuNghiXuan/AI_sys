/* ==========================================================================
   File Path: chat_ui/static/chat_ui/js/workbench.js
   Module: Dieu Phoi Giao Dien Workbench, Tab Co Dinh, Sidebar Va Trang Thai
   Linked Files: chat_ui/templates/chat_ui/layout/base.html,
                 chat_ui/templates/chat_ui/layout/index.html,
                 chat_ui/templates/chat_ui/partials/sidebar.html,
                 chat_ui/static/chat_ui/js/chat_stream_client.js,
                 chat_ui/static/chat_ui/js/telemetry.js,
                 chat_ui/static/chat_ui/js/env_switcher.js
   Purpose: Thu gon/mo rong sidebar, ngan xep action tren sidebar, chuyen tab,
            cap nhat trang thai chay/dong ho giay va dong bo thong bao env.
   ========================================================================== */

(() => {
    let elapsedInterval = null;
    let startTimeMs = 0;

    function byId(id) {
        return document.getElementById(id);
    }

    /* Thu gon hoac mo rong cot sidebar ben trai */
    function bindSidebarToggle() {
        const btn = byId("btnToggleSidebar");
        const grid = byId("workbenchGrid");
        if (!btn || !grid) return;

        btn.addEventListener("click", () => {
            const collapsed = grid.classList.toggle("sidebar-collapsed");
            btn.setAttribute("aria-expanded", String(!collapsed));
            btn.dataset.state = collapsed ? "collapsed" : "expanded";
        });
    }

    /* Kich hoat tab va khu vuc noi dung tuong ung */
    function activateWorkbenchTab(tabId) {
        if (!tabId) return;
        const buttons = document.querySelectorAll("[data-wb-tab]");
        const panels = document.querySelectorAll("[data-wb-panel], .wb-tab-view");

        buttons.forEach((b) => {
            const isMatch = b.getAttribute("data-wb-tab") === tabId;
            b.classList.toggle("active", isMatch);
            b.setAttribute("aria-selected", String(isMatch));
        });

        panels.forEach((p) => {
            p.classList.toggle("active", p.id === tabId);
        });
    }

    /* Ngan xep action tren sidebar: dong bo tab / dieu huong / dien san cau lenh */
    function bindSidebarActionStack() {
        const links = document.querySelectorAll(".dj-nav-link, [data-sidebar-action]");
        if (!links.length) return;

        const actionTabMap = {
            workbench: "wb-tab-chat",
            policy: "wb-tab-plan",
            ast: "wb-tab-repo",
            logs: "wb-tab-plan",
        };

        links.forEach((link) => {
            link.addEventListener("click", (e) => {
                const actionKey = (link.getAttribute("data-sidebar-action") || "").trim().toLowerCase();
                const targetTab = link.getAttribute("data-target-tab") || actionTabMap[actionKey];

                if (link.getAttribute("href") === "#" || targetTab || actionKey) {
                    e.preventDefault();
                }

                links.forEach((item) => item.classList.remove("active"));
                link.classList.add("active");

                if (targetTab) {
                    activateWorkbenchTab(targetTab);
                }

                const sendPrompt = link.getAttribute("data-send-prompt");
                const presetPrompt = link.getAttribute("data-preset-prompt");
                const input = byId("promptInput");

                if (sendPrompt && window.WorkbenchChatClient && typeof window.WorkbenchChatClient.sendPromptText === "function") {
                    window.WorkbenchChatClient.sendPromptText(sendPrompt);
                } else if (presetPrompt && input) {
                    input.value = presetPrompt;
                    input.focus();
                }
            });
        });
    }

    function bindStickyTabs() {
        const buttons = document.querySelectorAll("[data-wb-tab]");
        buttons.forEach((btn) => {
            btn.addEventListener("click", () => {
                activateWorkbenchTab(btn.getAttribute("data-wb-tab"));
            });
        });
    }

    /* Hien thi thong bao moi truong/checkpoint khi chuyen env qua UI */
    function bindEnvNoticeListener() {
        document.addEventListener("vnx:env-notice", (ev) => {
            const detail = ev && ev.detail;
            if (!detail || !detail.notice) return;
            const stepLbl = byId("liveStepText");
            const strip = byId("liveStatusBanner");
            if (stepLbl && strip && strip.classList.contains("is-hidden")) {
                stepLbl.textContent = detail.notice.split("\n")[0];
            }
        });
    }

    /* Cap nhat trang thai dang chay, dong ho giay va nut Dung */
    function setBusy(busy, stepMsg = "", modelName = "", providerName = "") {
        const badge = byId("globalRunStatus");
        const strip = byId("liveStatusBanner");
        const stepLbl = byId("liveStepText");
        const modelLbl = byId("liveModelText");
        const timerLbl = byId("liveElapsedText");
        const btnSend = byId("btnSendPrompt");
        const btnStop = byId("btnStopRun");

        if (badge) {
            badge.textContent = busy ? "Đang chạy" : "Hoàn tất";
            badge.classList.toggle("is-running", busy);
        }
        if (strip) strip.classList.toggle("is-hidden", !busy);
        if (stepLbl && stepMsg) stepLbl.textContent = stepMsg;
        if (modelLbl) modelLbl.textContent = modelName ? `Model: ${modelName}` : "Model: đang định tuyến";
        if (btnSend) btnSend.disabled = busy;
        if (btnStop) btnStop.classList.toggle("is-hidden", !busy);

        if (window.WorkbenchTelemetry) {
            window.WorkbenchTelemetry.setRunningState(busy, modelName, providerName);
        }

        clearInterval(elapsedInterval);
        if (busy) {
            startTimeMs = performance.now();
            elapsedInterval = setInterval(() => {
                const sec = ((performance.now() - startTimeMs) / 1000).toFixed(1);
                if (timerLbl) timerLbl.textContent = `${sec}s`;
                if (byId("topLatencyBadge")) byId("topLatencyBadge").textContent = `${sec}s`;
            }, 100);
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        bindSidebarToggle();
        bindSidebarActionStack();
        bindStickyTabs();
        bindEnvNoticeListener();
    });

    window.WorkbenchUI = { setBusy, activateWorkbenchTab };
})();