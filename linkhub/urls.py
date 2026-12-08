from django.urls import path
from . import views
from .neulbom_import import neulbom_import
from .school_apply import apply_toggle, favorite_toggle
from .schedule import schedule_edit

app_name = "linkhub"

urlpatterns = [
    path("", views.post_hub, name="post_hub"),
    path("posts/", views.post_hub, name="post_hub_legacy"),
    path("gwangju/", views.post_hub_gwangju, name="post_hub_gwangju"),
    path("jeonnam/", views.post_hub_jeonnam, name="post_hub_jeonnam"),

    path("collect/", views.collect_posts_view, name="collect"),
    path("delete-all/", views.collectedpost_delete_all, name="delete_all"),
    # 🔥 SourceSite 관리
    path("sources/", views.source_list, name="source_list"),
    path("sources/add/", views.source_create, name="source_add"),
    path("sources/<int:pk>/edit/", views.source_update, name="source_edit"),
    path("sources/<int:pk>/delete/", views.source_delete, name="source_delete"),

    path("source/<int:pk>/toggle/",views.source_toggle_active,name="source_toggle_active",),
    path("neulbom/import/", neulbom_import, name="neulbom_import"),
    path("posts/<int:post_id>/apply/", apply_toggle, name="apply_toggle"),
    path("posts/<int:post_id>/favorite/", favorite_toggle, name="favorite_toggle"),
    path("applies/", views.apply_list, name="apply_list"),
    path("posts/<int:post_id>/schedule/", schedule_edit, name="schedule_edit"),
    
    path("collect-run/", views.collect_run, name="collect_run"),
    path("collect-status/", views.collect_status, name="collect_status"),
    path("posts/<int:post_id>/delete/", views.post_delete, name="post_delete"),
    path("posts/bulk-delete/", views.posts_bulk_delete, name="posts_bulk_delete"),
    path("settings/update/", views.linkhub_settings_update, name="settings_update"),
]
