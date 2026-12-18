from django.contrib import admin

from .models import (
    WorkCompletionAct,
    WorkExecution,
    WorkExecutionAttachment,
    WorkExecutionEvent,
)


@admin.register(WorkExecution)
class WorkExecutionAdmin(admin.ModelAdmin):
    list_display = (
        'registration_number', 'title', 'executor',
        'status', 'progress', 'planned_end_date',
    )
    list_filter = ('status', 'created_at')
    search_fields = ('registration_number', 'title')


@admin.register(WorkExecutionEvent)
class WorkExecutionEventAdmin(admin.ModelAdmin):
    list_display = ('execution', 'action', 'user', 'created_at')
    readonly_fields = ('execution', 'action', 'description', 'user', 'created_at')
    def has_add_permission(self, request):
        return False
    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser
    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(WorkExecutionAttachment)
class WorkExecutionAttachmentAdmin(admin.ModelAdmin):
    list_display = ('execution', 'title', 'uploaded_by', 'created_at')


@admin.register(WorkCompletionAct)
class WorkCompletionActAdmin(admin.ModelAdmin):
    list_display = (
        'registration_number', 'execution', 'customer',
        'executor', 'amount', 'status',
    )
    list_filter = ('status', 'formed_at')
    search_fields = ('registration_number', 'execution__title')
