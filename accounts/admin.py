from django.contrib import admin

from .models import Organization, UserProfile


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ('name', 'bin', 'phone', 'email', 'created_at')
    search_fields = ('name', 'bin', 'email')
    ordering = ('name',)


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'role', 'organization', 'phone', 'iin')
    list_filter = ('role', 'organization')
    search_fields = (
        'user__username',
        'user__first_name',
        'user__last_name',
        'user__email',
        'iin',
        'phone',
    )
    list_select_related = ('user', 'organization')
    ordering = ('user__username',)
