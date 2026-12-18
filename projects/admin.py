from django.contrib import admin

from .models import Project


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = (
        'number', 'name', 'organization', 'stage', 'status', 'created_at',
    )
    list_filter = ('status', 'stage', 'organization')
    search_fields = (
        'number', 'name', 'object_name', 'customer_name', 'designer_name',
    )
    readonly_fields = ('number', 'uid', 'created_at', 'updated_at')
