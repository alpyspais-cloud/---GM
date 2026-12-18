from .models import Notification


def notifications(request):
    if not request.user.is_authenticated:
        return {'unread_notifications': 0, 'recent_notifications': []}
    unread = Notification.objects.filter(
        recipient=request.user,
        is_read=False,
    ).count()
    recent = list(Notification.objects.filter(recipient=request.user)[:5])
    return {
        'unread_notifications': unread,
        'recent_notifications': recent,
    }


def navigation(request):
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return {}
    profile = getattr(user, 'profile', None)
    role = profile.role if profile else ''
    is_superuser = bool(user.is_superuser)
    is_support = role == 'support'
    is_operator = is_superuser or role == 'operator'
    workflow_roles = ('operator', 'org_admin', 'manager', 'customer', 'executor', 'director', 'auditor')
    expertise_roles = ('operator', 'org_admin', 'manager', 'expert', 'customer', 'director', 'auditor')
    registry_roles = ('operator', 'org_admin', 'manager', 'director', 'auditor')
    document_roles = ('operator', 'org_admin', 'manager', 'expert', 'customer', 'executor', 'director', 'auditor')
    analytics_roles = ('operator', 'org_admin', 'manager', 'director', 'auditor')
    people_roles = ('operator', 'org_admin', 'manager', 'director', 'auditor')
    return {
        'nav_role': role,
        'nav_is_superuser': is_superuser,
        'nav_is_support': is_support,
        'nav_show_analytics': is_superuser or role in analytics_roles,
        'nav_show_projects': not is_support,
        'nav_show_workflow': is_superuser or role in workflow_roles,
        'nav_show_expertise': is_superuser or role in expertise_roles,
        'nav_show_assignments': is_superuser or role == 'expert',
        'nav_show_registries': is_superuser or role in registry_roles,
        'nav_show_organizations': not is_support,
        'nav_show_experts': is_superuser or role in people_roles or role == 'expert',
        'nav_show_remarks': is_superuser or role in expertise_roles,
        'nav_show_documents': is_superuser or role in document_roles,
        'nav_show_conclusions': is_superuser or role in document_roles,
        'nav_show_users': is_superuser or role in people_roles,
        'nav_show_settings': is_operator,
        'nav_use_support_staff': is_superuser or role in ('operator', 'org_admin', 'support'),
    }
