from django.urls import path

from . import views as v

urlpatterns = [
    # No sign-in: these old addresses just open the dashboard.
    path("setup/", v.to_dashboard, name="first_run"),
    path("login/", v.to_dashboard, name="login"),
    path("logout/", v.to_dashboard, name="logout"),
    path("", v.dashboard, name="dashboard"),
    path("members/", v.member_list, name="member_list"),
    path("members/new/", v.member_create, name="member_create"),
    path("members/import/", v.import_members, name="import_members"),
    path("members/import/template.csv", v.import_template, name="import_template"),
    path("members/<int:pk>/", v.member_detail, name="member_detail"),
    path("members/<int:pk>/edit/", v.member_edit, name="member_edit"),
    path("members/<int:pk>/archive/", v.member_archive, name="member_archive"),
    path("members/<int:member_pk>/documents/new/", v.document_upload, name="document_upload"),
    path("members/<int:member_pk>/<str:kind>/new/", v.child_edit, name="child_new"),
    path("members/<int:member_pk>/<str:kind>/<int:pk>/", v.child_edit, name="child_edit"),
    path("members/<int:member_pk>/<str:kind>/<int:pk>/delete/", v.child_delete, name="child_delete"),
    path("documents/<int:pk>/", v.document_edit, name="document_edit"),
    path("files/<int:version_pk>/", v.document_download, name="document_download"),
    path("promotions/<int:pk>/", v.promotion_detail, name="promotion_detail"),
    path("reports/", v.reports, name="reports"),
    path("reports/<str:kind>/", v.reports, name="report"),
    path("help/", v.help_page, name="help"),
    path("sync/", v.sync_page, name="sync"),
    path("approvals/", v.approvals, name="approvals"),
    path("approvals/restore/<int:pk>/", v.restore_edit, name="restore_edit"),
    path("backup/", v.backup, name="backup"),
    path("backup/<str:name>", v.backup_download, name="backup_download"),
]
