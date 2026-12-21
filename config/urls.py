from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "إعدادات المنظومة"
admin.site.site_title = "إعدادات المنظومة"
admin.site.index_title = "الجداول المرجعية والمستخدمون"

urlpatterns = [
    path("settings/", admin.site.urls),
    path("", include("core.urls")),
]
