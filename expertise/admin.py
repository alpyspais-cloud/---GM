from django.contrib import admin
from .models import (
    ActionLog,
    ExpertiseCase,
    ExpertAssignment,
    Remark,
    RemarkResponse
)


@admin.register(ExpertiseCase)
class ExpertiseCaseAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'project',
        'manager',
        'status',
        'deadline',
        'created_at'
    )
    list_filter = ('status', 'created_at')
    search_fields = ('project__name', 'manager__username')


@admin.register(ExpertAssignment)
class ExpertAssignmentAdmin(admin.ModelAdmin):
    list_display = (
        'expert',
        'case',
        'section',
        'status',
        'deadline',
        'conflict_of_interest'
    )
    list_filter = ('section', 'status', 'conflict_of_interest')
    search_fields = ('expert__username', 'case__project__name')

    def save_model(self, request, obj, form, change):
        obj.full_clean()
        super().save_model(request, obj, form, change)


@admin.register(Remark)
class RemarkAdmin(admin.ModelAdmin):
    list_display = (
        'title',
        'assignment',
        'author',
        'category',
        'status',
        'created_at'
    )
    list_filter = ('status', 'category', 'created_at')
    search_fields = ('title', 'description')


@admin.register(RemarkResponse)
class RemarkResponseAdmin(admin.ModelAdmin):
    list_display = ('remark', 'author', 'created_at')
    search_fields = ('response_text', 'author__username')


@admin.register(ActionLog)
class ActionLogAdmin(admin.ModelAdmin):
    list_display = ('action', 'user', 'content_object', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('action', 'user__username')
