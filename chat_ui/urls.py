# ============================================================================
# File Path: chat_ui/urls.py
# Module: Dinh Tuyen URL Cua Ung Dung chat_ui
# Linked Files: chat_ui/views/views_index.py,
#               chat_ui/views/views_vibe.py,
#               config/urls.py
# Purpose: Khai bao route trang chu, API chat va API quan ly moi truong.
# ============================================================================

from django.urls import path

from .views import views_index, views_vibe

app_name = "chat_ui"

urlpatterns = [
    # View chinh
    path("", views_index.trang_chu, name="trang_chu"),
    path("api/chat/", views_index.api_chat, name="api_chat"),

    # View vibe
    path("api/env/status/", views_vibe.env_status_api, name="env_status"),
    path("api/env/switch/", views_vibe.env_switch_api, name="env_switch"),
]