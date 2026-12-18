from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator

from core.views import is_operator, scoped_projects
from projects.models import Project
from .forms import (
    AssignmentStatusForm,
    ExpertAssignmentForm,
    ExpertiseCaseForm,
    ExpertiseCaseStatusForm,
    RemarkForm,
    RemarkResponseForm,
    RemarkStatusForm,
)
from .models import (
    ActionLog,
    ExpertAssignment,
    ExpertiseCase,
    Remark,
    RemarkResponse,
)
from core.notifications import create_notification
from core.models import Notification


def get_profile(request):
    return getattr(request.user, 'profile', None)


def can_manage_case(request, case):
    if is_operator(request):
        return True
    profile = get_profile(request)
    if not profile:
        return False
    return (
        profile.role in ('org_admin', 'manager')
        and profile.organization_id == case.project.organization_id
    )


def can_view_case(request, case):
    if is_operator(request):
        return True
    profile = get_profile(request)
    if not profile:
        return False
    if profile.role == 'expert':
        return case.assignments.filter(expert=request.user).exists()
    if profile.role == 'customer':
        return case.project.created_by_id == request.user.id
    if profile.organization_id == case.project.organization_id:
        return True
    return case.assignments.filter(expert=request.user).exists()


def log_action(request, action, obj):
    ActionLog.objects.create(
        user=request.user,
        action=action,
        content_type=ContentType.objects.get_for_model(obj),
        object_id=obj.pk,
    )


@login_required
def expertise_list(request):
    cases = ExpertiseCase.objects.filter(project__in=scoped_projects(request)).select_related(
        'project', 'manager'
    ).annotate(
        expert_count=Count('assignments', distinct=True),
        open_remarks=Count(
            'assignments__remarks',
            filter=~Q(assignments__remarks__status__in=['accepted', 'rejected', 'closed']),
            distinct=True,
        )
    )
    search = request.GET.get('q', '').strip()
    status = request.GET.get('status')
    if search:
        cases = cases.filter(project__name__icontains=search)
    if status:
        cases = cases.filter(status=status)
    cases = cases.order_by('-created_at', '-id')
    cases = Paginator(cases, 20).get_page(request.GET.get('page'))
    return render(request, 'expertise/expertise_list.html', {
        'page_title': 'Экспертные дела',
        'active_nav': 'expertise',
        'cases': cases,
        'status_choices': ExpertiseCase.STATUS_CHOICES,
    })


@login_required
def remark_list(request):
    remarks = Remark.objects.filter(
        assignment__case__project__in=scoped_projects(request)
    ).select_related('assignment', 'author', 'assignment__case')
    status = request.GET.get('status')
    if status:
        remarks = remarks.filter(status=status)
    remarks = Paginator(remarks, 20).get_page(request.GET.get('page'))
    return render(request, 'expertise/remark_list.html', {
        'page_title': 'Замечания',
        'active_nav': 'remarks',
        'remarks': remarks,
        'status_choices': Remark.STATUS_CHOICES,
    })


@login_required
def expertise_detail(request, pk):
    case = get_object_or_404(
        ExpertiseCase.objects.select_related('project', 'manager').prefetch_related(
            'assignments__expert',
            'assignments__remarks',
        ),
        pk=pk,
    )
    if not can_view_case(request, case):
        raise PermissionDenied

    assignment_form = ExpertAssignmentForm(case=case)
    status_form = ExpertiseCaseStatusForm(initial={'status': case.status})
    if request.method == 'POST' and 'case_status_submit' in request.POST:
        if not can_manage_case(request, case):
            raise PermissionDenied
        status_form = ExpertiseCaseStatusForm(request.POST)
        if status_form.is_valid():
            old_status = case.status
            case.status = status_form.cleaned_data['status']
            case.save(update_fields=['status', 'updated_at'])
            log_action(request, f'Изменён статус экспертного дела: {old_status} → {case.status}', case)
            return redirect('expertise_detail', pk=case.pk)
    if request.method == 'POST' and 'assignment_submit' in request.POST:
        if not can_manage_case(request, case):
            raise PermissionDenied
        assignment_form = ExpertAssignmentForm(request.POST, case=case)
        if assignment_form.is_valid():
            assignment = assignment_form.save(commit=False)
            assignment.case = case
            try:
                assignment.full_clean()
                assignment.save()
            except (ValidationError, IntegrityError) as exc:
                if isinstance(exc, ValidationError):
                    assignment_form.add_error(None, exc.message_dict if hasattr(exc, 'message_dict') else exc.messages)
                else:
                    assignment_form.add_error(None, 'Такое назначение эксперта уже существует.')
            else:
                log_action(request, 'Назначен эксперт', assignment)
                create_notification(
                    recipient=assignment.expert,
                    title='Назначено экспертное дело',
                    text=f'Назначено дело №{case.pk}: {case.project.name}',
                    notification_type=Notification.TYPE_EXPERTISE,
                    route_name='assignment_detail',
                    object_id=assignment.pk,
                    dedupe_key=f'expertise-assigned-{assignment.pk}',
                )
                case.status = 'assignment'
                case.save(update_fields=['status', 'updated_at'])
                log_action(request, 'Изменён статус экспертного дела', case)
                messages.success(request, 'Эксперт успешно назначен.')
                return redirect('expertise_detail', pk=case.pk)

    context = {
        'page_title': f'Экспертное дело №{case.pk}',
        'active_nav': 'expertise',
        'case': case,
        'assignments': case.assignments.select_related('expert').all(),
        'remarks': Remark.objects.filter(assignment__case=case).select_related(
            'assignment', 'author'
        ).prefetch_related('responses'),
        'actions': ActionLog.objects.filter(
            Q(content_type=ContentType.objects.get_for_model(case), object_id=case.pk)
            | Q(
                content_type=ContentType.objects.get_for_model(ExpertAssignment),
                object_id__in=case.assignments.values_list('pk', flat=True),
            )
            | Q(
                content_type=ContentType.objects.get_for_model(Remark),
                object_id__in=Remark.objects.filter(assignment__case=case).values_list('pk', flat=True),
            )
            | Q(
                content_type=ContentType.objects.get_for_model(RemarkResponse),
                object_id__in=RemarkResponse.objects.filter(
                    remark__assignment__case=case
                ).values_list('pk', flat=True),
            )
        ).select_related('user').distinct(),
        'assignment_form': assignment_form,
        'can_manage': can_manage_case(request, case),
        'status_form': status_form,
    }
    return render(request, 'expertise/expertise_detail.html', context)


@login_required
def expertise_create(request, project_pk):
    project = get_object_or_404(scoped_projects(request), pk=project_pk)
    profile = get_profile(request)
    if not is_operator(request) and (
        not profile or profile.role not in ('org_admin', 'manager')
        or profile.organization_id != project.organization_id
    ):
        raise PermissionDenied
    if hasattr(project, 'expertise_case'):
        return redirect('expertise_detail', pk=project.expertise_case.pk)
    if request.method == 'POST':
        form = ExpertiseCaseForm(request.POST)
        if form.is_valid():
            case = form.save(commit=False)
            case.project = project
            case.full_clean()
            case.save()
            log_action(request, 'Создано экспертное дело', case)
            messages.success(request, 'Экспертное дело успешно создано.')
            return redirect('expertise_detail', pk=case.pk)
    else:
        form = ExpertiseCaseForm(initial={'status': 'new'})
    return render(request, 'expertise/expertise_form.html', {
        'page_title': 'Новое экспертное дело',
        'active_nav': 'expertise',
        'project': project,
        'form': form,
    })


@login_required
def my_assignments(request):
    profile = get_profile(request)
    if not is_operator(request) and (not profile or profile.role != 'expert'):
        raise PermissionDenied
    assignments = ExpertAssignment.objects.filter(expert=request.user).select_related(
        'case', 'case__project', 'case__manager'
    ).prefetch_related('remarks')
    status = request.GET.get('status')
    if status:
        assignments = assignments.filter(status=status)
    return render(request, 'expertise/my_assignments.html', {
        'page_title': 'Мои задания',
        'active_nav': 'assignments',
        'assignments': assignments,
        'status_choices': ExpertAssignment.STATUS_CHOICES,
    })


@login_required
def assignment_detail(request, pk):
    assignment = get_object_or_404(
        ExpertAssignment.objects.select_related(
            'case', 'case__project', 'expert', 'case__manager'
        ).prefetch_related('remarks__responses'),
        pk=pk,
    )
    if not is_operator(request) and assignment.expert_id != request.user.id:
        raise PermissionDenied

    status_form = AssignmentStatusForm(initial={'status': assignment.status})
    remark_form = RemarkForm()
    if request.method == 'POST':
        if 'status_submit' in request.POST:
            if assignment.expert_id != request.user.id and not is_operator(request):
                raise PermissionDenied
            status_form = AssignmentStatusForm(request.POST)
            if status_form.is_valid():
                old_status = assignment.status
                assignment.status = status_form.cleaned_data['status']
                assignment.save(update_fields=['status'])
                log_action(request, f'Изменён статус задания: {old_status} → {assignment.status}', assignment)
                messages.success(request, 'Статус задания сохранён.')
                return redirect('assignment_detail', pk=assignment.pk)
        elif 'remark_submit' in request.POST:
            if assignment.expert_id != request.user.id:
                raise PermissionDenied
            remark_form = RemarkForm(request.POST)
            if remark_form.is_valid():
                remark = remark_form.save(commit=False)
                remark.assignment = assignment
                remark.author = request.user
                remark.save()
                log_action(request, 'Создано замечание', remark)
                create_notification(
                    recipient=assignment.case.manager,
                    title='Новое замечание',
                    text=f'Замечание по делу №{assignment.case.pk}: {remark.title}',
                    notification_type=Notification.TYPE_EXPERTISE,
                    route_name='remark_detail',
                    object_id=remark.pk,
                    dedupe_key=f'remark-created-{remark.pk}',
                )
                if remark.status == 'prepared':
                    log_action(request, 'Замечание подготовлено', remark)
                messages.success(request, 'Замечание успешно создано.')
                return redirect('assignment_detail', pk=assignment.pk)

    return render(request, 'expertise/assignment_detail.html', {
        'page_title': 'Карточка задания',
        'active_nav': 'assignments',
        'assignment': assignment,
        'status_form': status_form,
        'remark_form': remark_form,
    })


@login_required
def remark_detail(request, pk):
    remark = get_object_or_404(
        Remark.objects.select_related(
            'assignment', 'assignment__case', 'assignment__case__project', 'author'
        ).prefetch_related('responses'),
        pk=pk,
    )
    if not can_view_case(request, remark.assignment.case):
        raise PermissionDenied

    response_form = RemarkResponseForm()
    status_form = RemarkStatusForm(initial={'status': remark.status})
    profile = get_profile(request)
    can_answer = is_operator(request)
    if profile:
        if profile.role in ('org_admin', 'manager'):
            can_answer = profile.organization_id == remark.assignment.case.project.organization_id
        elif profile.role == 'customer':
            can_answer = remark.assignment.case.project.created_by_id == request.user.id
    can_change_status = is_operator(request) or (
        profile and profile.role in ('org_admin', 'manager')
    )

    if request.method == 'POST':
        if 'response_submit' in request.POST:
            if not can_answer:
                raise PermissionDenied
            response_form = RemarkResponseForm(request.POST)
            if response_form.is_valid():
                response = response_form.save(commit=False)
                response.remark = remark
                response.author = request.user
                response.save()
                remark.status = 'answered'
                remark.save(update_fields=['status', 'updated_at'])
                log_action(request, 'Отправлен ответ на замечание', response)
                log_action(request, 'Изменён статус замечания', remark)
                if remark.assignment.expert_id != request.user.id:
                    create_notification(
                        recipient=remark.assignment.expert,
                        title='Ответ на замечание',
                        text=f'Получен ответ по замечанию: {remark.title}',
                        notification_type=Notification.TYPE_EXPERTISE,
                        route_name='remark_detail',
                        object_id=remark.pk,
                        dedupe_key=f'remark-answer-{response.pk}',
                    )
                messages.success(request, 'Ответ на замечание отправлен.')
                return redirect('remark_detail', pk=remark.pk)
        elif 'status_submit' in request.POST:
            if not can_change_status:
                raise PermissionDenied
            status_form = RemarkStatusForm(request.POST)
            if status_form.is_valid():
                old_status = remark.status
                remark.status = status_form.cleaned_data['status']
                remark.save(update_fields=['status', 'updated_at'])
                log_action(request, f'Изменён статус замечания: {old_status} → {remark.status}', remark)
                return redirect('remark_detail', pk=remark.pk)

    return render(request, 'expertise/remark_detail.html', {
        'page_title': remark.title,
        'active_nav': 'remarks',
        'remark': remark,
        'response_form': response_form,
        'status_form': status_form,
        'can_answer': can_answer,
        'can_change_status': can_change_status,
    })


@login_required
def placeholder_list(request, page_title, active_nav):
    return render(request, 'core/placeholder.html', {
        'page_title': page_title,
        'active_nav': active_nav,
    })
