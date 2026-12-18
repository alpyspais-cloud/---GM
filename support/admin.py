from django.contrib import admin

from .models import (
    SupportAttachment,
    SupportMessage,
    SupportTicket,
    SupportTicketEvent,
)


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ('registration_number', 'title', 'author', 'assignee', 'priority', 'status', 'created_at')
    list_filter = ('status', 'priority', 'category')
    search_fields = ('registration_number', 'title', 'description')


@admin.register(SupportTicketEvent)
class SupportTicketEventAdmin(admin.ModelAdmin):
    list_display = ('ticket', 'action', 'user', 'created_at')


@admin.register(SupportMessage)
class SupportMessageAdmin(admin.ModelAdmin):
    list_display = ('ticket', 'author', 'created_at', 'read_at')
    readonly_fields = ('ticket', 'author', 'text', 'created_at', 'read_at')


@admin.register(SupportAttachment)
class SupportAttachmentAdmin(admin.ModelAdmin):
    list_display = ('message', 'original_name', 'mime_type', 'size', 'created_at')
