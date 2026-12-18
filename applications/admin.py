from django.contrib import admin

from .models import (
    Application,
    ApplicationComment,
    ApplicationEvent,
    ApplicationStatusHistory,
    Conversation,
    Message,
    MessageAttachment,
)


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = (
        'registration_number', 'title', 'customer', 'executor',
        'status', 'created_at',
    )
    list_filter = ('status', 'created_at')
    search_fields = (
        'registration_number', 'title',
        'customer__counterparty__full_name',
        'customer__counterparty__organization_name',
    )


@admin.register(ApplicationStatusHistory)
class ApplicationStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ('application', 'old_status', 'new_status', 'user', 'created_at')


@admin.register(ApplicationEvent)
class ApplicationEventAdmin(admin.ModelAdmin):
    list_display = ('application', 'action', 'user', 'created_at')


@admin.register(ApplicationComment)
class ApplicationCommentAdmin(admin.ModelAdmin):
    list_display = ('application', 'author', 'created_at')


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ('application', 'created_at', 'updated_at')
    readonly_fields = ('application', 'created_at', 'updated_at')


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ('conversation', 'author', 'created_at', 'read_at')
    readonly_fields = ('conversation', 'author', 'text', 'created_at', 'read_at')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(MessageAttachment)
class MessageAttachmentAdmin(admin.ModelAdmin):
    list_display = ('message', 'original_name', 'mime_type', 'size', 'created_at')
    readonly_fields = ('message', 'file', 'original_name', 'mime_type', 'size', 'created_at')
