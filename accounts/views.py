from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Count
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render

from .forms import RegistrationForm
from .models import Organization, UserProfile
from core.views import is_operator


def register(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    if request.method == 'POST':
        form = RegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(
                request,
                user,
                backend='django.contrib.auth.backends.ModelBackend',
            )
            messages.success(
                request,
                'Регистрация завершена. Добро пожаловать в НЦИС-КВЭ!',
            )
            return redirect('dashboard')
    else:
        form = RegistrationForm()
    return render(request, 'registration/register.html', {
        'page_title': 'Регистрация',
        'form': form,
    })


def visible_profiles(request):
    qs = UserProfile.objects.select_related('user', 'organization')
    if is_operator(request):
        return qs
    profile = getattr(request.user, 'profile', None)
    if profile and profile.role == 'expert':
        return qs.filter(user=request.user)
    if profile and profile.organization_id:
        return qs.filter(organization_id=profile.organization_id)
    return qs.none()


@login_required
def organization_list(request):
    organizations = Organization.objects.annotate(project_count=Count('projects')).order_by('name')
    if not is_operator(request):
        profile = getattr(request.user, 'profile', None)
        if profile and profile.organization_id:
            organizations = organizations.filter(pk=profile.organization_id)
        else:
            organizations = organizations.none()
    organizations = Paginator(organizations, 20).get_page(request.GET.get('page'))
    return render(request, 'accounts/organization_list.html', {
        'page_title': 'Экспертные организации',
        'active_nav': 'organizations',
        'organizations': organizations,
    })


@login_required
def organization_detail(request, pk):
    organizations = Organization.objects.annotate(project_count=Count('projects'))
    if not is_operator(request):
        profile = getattr(request.user, 'profile', None)
        if not profile or profile.organization_id != pk:
            organizations = organizations.none()
    organization = get_object_or_404(organizations, pk=pk)
    return render(request, 'accounts/organization_detail.html', {
        'page_title': organization.name,
        'active_nav': 'organizations',
        'organization': organization,
    })


@login_required
def user_list(request):
    profiles = visible_profiles(request).order_by('user__username')
    role = request.GET.get('role')
    organization = request.GET.get('organization')
    search = request.GET.get('q', '').strip()
    if role:
        profiles = profiles.filter(role=role)
    if organization:
        profiles = profiles.filter(organization_id=organization)
    if search:
        profiles = profiles.filter(user__username__icontains=search)
    profiles = Paginator(profiles, 20).get_page(request.GET.get('page'))
    return render(request, 'accounts/user_list.html', {
        'page_title': 'Пользователи',
        'active_nav': 'users',
        'profiles': profiles,
        'organizations': Organization.objects.all(),
        'role_choices': UserProfile.ROLE_CHOICES,
    })


@login_required
def expert_list(request):
    profiles = visible_profiles(request).filter(role='expert').order_by('user__username')
    organization = request.GET.get('organization')
    search = request.GET.get('q', '').strip()
    if organization:
        profiles = profiles.filter(organization_id=organization)
    if search:
        profiles = profiles.filter(user__username__icontains=search)
    profiles = Paginator(profiles, 20).get_page(request.GET.get('page'))
    return render(request, 'accounts/user_list.html', {
        'page_title': 'Эксперты',
        'active_nav': 'experts',
        'profiles': profiles,
        'organizations': Organization.objects.all(),
        'role_choices': UserProfile.ROLE_CHOICES,
        'experts_only': True,
    })
