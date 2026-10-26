from django.contrib import admin
from .models import Document


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("id", "client_id", "title", "status", "chunk_count", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("client_id", "title")
    readonly_fields = ("chunk_count", "error_message", "created_at")
