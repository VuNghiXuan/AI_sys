# ============================================================================
# File Path: chat_ui/urls.py
# Module: Dinh Tuyen URL Cua Ung Dung chat_ui
# Linked Files: chat_ui/views/views_index.py,
#               chat_ui/views_vibe.py,
#               chat_ui/services/chat_command_router.py,
#               chat_ui/services/env_backup_service.py,
#               chat_ui/services/checkpoint_service.py,
#               config/urls.py
# Purpose: Khai bao route trang Workbench, API chat va API quan ly trang
#          thai/chuyen moi truong main/sandbox.
# ============================================================================

from django.urls import path

from .views import views_index, views_vibe

app_name = "chat_ui"

urlpatterns = [
    # Trang Workbench chinh
    path("", views_index.trang_chu, name="trang_chu"),
    path("vibe/", views_vibe.workbench_index, name="workbench_vibe"),

    # API chat chinh
    path("api/chat/", views_vibe.api_chat, name="api_chat"),

    # API kiem tra va chuyen moi truong main (AI_sys) <-> sandbox (AI_sys_sandbox)
    path("api/env/status/", views_vibe.env_status_api, name="env_status"),
    path("api/env/switch/", views_vibe.env_switch_api, name="env_switch"),
]