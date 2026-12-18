from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from accounts.models import Organization
from core.views import is_operator, scoped_projects
from .forms import ProjectForm


@login_required
def project_list(request):
    projects = scoped_projects(request)
    search = request.GET.get('q', '').strip()
    status = request.GET.get('status')
    organization = request.GET.get('organization')
    sort = request.GET.get('sort', '-created_at')

    if search:
        projects = projects.filter(
            Q(number__icontains=search)
            | Q(name__icontains=search)
            | Q(object_name__icontains=search)
        )
    if status:
        projects = projects.filter(status=status)
    if organization:
        projects = projects.filter(organization_id=organization)
    if sort not in (
        'created_at', '-created_at', 'name', '-name', 'number', '-number',
    ):
        sort = '-created_at'
    projects = projects.order_by(sort)
    projects = Paginator(projects, 20).get_page(request.GET.get('page'))

    organizations = Organization.objects.all()
    if not is_operator(request):
        profile = getattr(request.user, 'profile', None)
        if profile and profile.organization_id:
            organizations = organizations.filter(pk=profile.organization_id)
        else:
            organizations = organizations.none()

    return render(request, 'projects/project_list.html', {
        'page_title': 'Проекты',
        'active_nav': 'projects',
        'projects': projects,
        'organizations': organizations,
        'status_choices': __import__('projects.models', fromlist=['Project']).Project.STATUS_CHOICES,
    })


@login_required
def project_detail(request, pk):
    project = get_object_or_404(scoped_projects(request).select_related(
        'organization', 'created_by'
    ), pk=pk)
    return render(request, 'projects/project_detail.html', {
        'page_title': project.name,
        'active_nav': 'projects',
        'project': project,
        'expertise_cases': project.expertise_case.assignments.all() if hasattr(project, 'expertise_case') else [],
    })


@login_required
def project_create(request):
    profile = getattr(request.user, 'profile', None)
    if not is_operator(request) and (not profile or not profile.organization_id):
        return render(request, '403.html', status=403)
    if request.method == 'POST':
        form = ProjectForm(request.POST)
        if form.is_valid():
            project = form.save(commit=False)
            project.created_by = request.user
            organization = profile.organization if profile else Organization.objects.first()
            if organization is None:
                form.add_error(None, 'Для создания проекта необходимо указать организацию.')
            else:
                project.organization = organization
                project.save()
                messages.success(request, 'Проект успешно создан.')
                return redirect('project_detail', pk=project.pk)
    else:
        form = ProjectForm()
    return render(request, 'projects/project_form.html', {
        'page_title': 'Новый проект',
        'active_nav': 'projects',
        'form': form,
    })


@login_required
def project_edit(request, pk):
    project = get_object_or_404(scoped_projects(request), pk=pk)
    if not (is_operator(request) or project.created_by_id == request.user.id):
        return render(request, '403.html', status=403)
    if request.method == 'POST':
        form = ProjectForm(request.POST, instance=project)
        if form.is_valid():
            form.save()
            messages.success(request, 'Изменения проекта сохранены.')
            return redirect('project_detail', pk=project.pk)
    else:
        form = ProjectForm(instance=project)
    return render(request, 'projects/project_form.html', {
        'page_title': 'Редактирование проекта',
        'active_nav': 'projects',
        'form': form,
        'project': project,
    })
