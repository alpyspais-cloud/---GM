from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse

from accounts.models import UserProfile
from applications.models import Application
from contracts.models import Contract
from counterparties.models import Customer, Executor
from documents.models import Document
from expertise.models import ExpertiseCase
from projects.models import Project
from workflows.models import WorkCompletionAct, WorkExecution

from .views import is_operator, scoped_projects


TYPE_LABELS = {
    'application': 'Заявки',
    'contract': 'Договоры',
    'customer': 'Заказчики',
    'executor': 'Исполнители',
    'project': 'Проекты',
    'expertise': 'Экспертные дела',
    'document': 'Документы',
    'act': 'Акты выполненных работ',
    'execution': 'Выполнение работ',
}


def get_profile(request):
    return getattr(request.user, 'profile', None)


def get_role(request):
    profile = get_profile(request)
    return profile.role if profile else ('operator' if request.user.is_superuser else '')


def can_search_personal_data(request):
    if is_operator(request):
        return True
    return get_role(request) in ('org_admin', 'manager', 'director', 'customer', 'executor')


def application_queryset(request):
    qs = Application.objects.select_related(
        'customer',
        'customer__counterparty',
        'executor',
        'executor__counterparty',
        'organization',
    )
    role = get_role(request)
    if is_operator(request):
        return qs
    profile = get_profile(request)
    if role == 'customer':
        customer = getattr(request.user, 'customer_profile', None)
        return qs.filter(customer=customer) if customer else qs.none()
    if role == 'executor':
        executor = getattr(request.user, 'executor_profile', None)
        return qs.filter(executor=executor) if executor else qs.none()
    if profile and profile.organization_id:
        if role == 'expert':
            return qs.filter(
                project__in=scoped_projects(request),
            ).distinct()
        if role == 'auditor':
            return qs.filter(organization_id=profile.organization_id)
        return qs.filter(organization_id=profile.organization_id)
    return qs.none()


def contract_queryset(request):
    qs = Contract.objects.select_related(
        'application',
        'customer',
        'customer__counterparty',
        'executor',
        'executor__counterparty',
    )
    role = get_role(request)
    if is_operator(request):
        return qs
    profile = get_profile(request)
    if role == 'customer':
        customer = getattr(request.user, 'customer_profile', None)
        return qs.filter(customer=customer) if customer else qs.none()
    if role == 'executor':
        executor = getattr(request.user, 'executor_profile', None)
        return qs.filter(executor=executor) if executor else qs.none()
    if profile and profile.organization_id:
        if role in ('expert', 'auditor'):
            return qs.filter(application__project__in=scoped_projects(request)).distinct()
        return qs.filter(application__organization_id=profile.organization_id)
    return qs.none()


def document_queryset(request):
    qs = Document.objects.select_related(
        'project',
        'application',
        'contract',
        'expertise_case',
        'uploaded_by',
    )
    role = get_role(request)
    if is_operator(request):
        return qs
    profile = get_profile(request)
    if role == 'customer':
        customer = getattr(request.user, 'customer_profile', None)
        if customer:
            return qs.filter(
                Q(application__customer=customer)
                | Q(project__created_by=request.user)
            ).distinct()
        return qs.none()
    if role == 'executor':
        executor = getattr(request.user, 'executor_profile', None)
        return qs.filter(application__executor=executor) if executor else qs.none()
    if profile and profile.organization_id:
        if role == 'expert':
            return qs.filter(project__in=scoped_projects(request)).distinct()
        if role == 'auditor':
            return qs.filter(project__organization_id=profile.organization_id)
        return qs.filter(
            Q(project__organization_id=profile.organization_id)
            | Q(application__organization_id=profile.organization_id)
        ).distinct()
    return qs.none()


def counterparty_queryset(request, model):
    qs = model.objects.select_related('counterparty', 'user', 'user__profile')
    role = get_role(request)
    if is_operator(request):
        return qs
    profile = get_profile(request)
    if role == 'customer' and model is Customer:
        customer = getattr(request.user, 'customer_profile', None)
        return qs.filter(pk=customer.pk) if customer else qs.none()
    if role == 'executor' and model is Executor:
        executor = getattr(request.user, 'executor_profile', None)
        return qs.filter(pk=executor.pk) if executor else qs.none()
    if profile and profile.organization_id:
        if role in ('org_admin', 'manager', 'director'):
            return qs.filter(user__profile__organization_id=profile.organization_id)
    return qs.none()


def result_item(category, title, number, created, status, summary, url, identifier=''):
    return {
        'category': category,
        'category_label': TYPE_LABELS[category],
        'title': title,
        'number': number,
        'created': created,
        'status': status,
        'summary': summary,
        'url': url,
        'identifier': identifier,
    }


def matching_status_values(query, choices):
    query_lower = query.casefold()
    return [
        value
        for value, label in choices
        if query_lower in str(label).casefold() or query_lower in str(value).casefold()
    ]


def search_results(request, query):
    query = query.strip()
    if not query:
        return []
    results = []
    application_statuses = matching_status_values(query, Application.STATUS_CHOICES)
    contract_statuses = matching_status_values(query, Contract.STATUS_CHOICES)
    project_statuses = matching_status_values(query, Project.STATUS_CHOICES)
    case_statuses = matching_status_values(query, ExpertiseCase.STATUS_CHOICES)
    document_statuses = matching_status_values(query, Document.STATUS_CHOICES)
    execution_statuses = matching_status_values(query, WorkExecution.STATUS_CHOICES)
    act_statuses = matching_status_values(query, WorkCompletionAct.STATUS_CHOICES)
    application_qs = application_queryset(request)
    applications = application_qs.filter(
        Q(registration_number__icontains=query)
        | Q(title__icontains=query)
        | Q(description__icontains=query)
        | Q(status__icontains=query)
        | Q(status__in=application_statuses)
    ).select_related(
        'customer__counterparty',
        'executor__counterparty',
    )[:200]
    for item in applications:
        results.append(result_item(
            'application', item.title, item.registration_number,
            item.created_at, item.get_status_display(),
            item.description,
            reverse('application_detail', args=[item.pk]),
        ))

    contracts = contract_queryset(request).filter(
        Q(registration_number__icontains=query)
        | Q(subject__icontains=query)
        | Q(work_description__icontains=query)
        | Q(status__icontains=query)
        | Q(status__in=contract_statuses)
    ).select_related('application')[:200]
    for item in contracts:
        results.append(result_item(
            'contract', item.subject, item.registration_number,
            item.created_at, item.get_status_display(),
            item.work_description,
            reverse('contract_detail', args=[item.pk]),
        ))

    customer_qs = counterparty_queryset(request, Customer).filter(
        Q(counterparty__organization_name__icontains=query)
        | Q(counterparty__full_name__icontains=query)
    )
    if can_search_personal_data(request):
        customer_qs = customer_qs.filter(
            Q(counterparty__iin_bin__icontains=query)
            | Q(counterparty__organization_name__icontains=query)
            | Q(counterparty__full_name__icontains=query)
        )
    for item in customer_qs[:200]:
        cp = item.counterparty
        results.append(result_item(
            'customer', cp.display_name, '',
            cp.created_at, 'Активен' if cp.is_active else 'Неактивен',
            cp.organization_name or cp.full_name,
            reverse('customer_detail', args=[item.pk]),
            cp.iin_bin if can_search_personal_data(request) else '',
        ))

    executor_qs = counterparty_queryset(request, Executor).filter(
        Q(counterparty__organization_name__icontains=query)
        | Q(counterparty__full_name__icontains=query)
    )
    if can_search_personal_data(request):
        executor_qs = executor_qs.filter(
            Q(counterparty__iin_bin__icontains=query)
            | Q(counterparty__organization_name__icontains=query)
            | Q(counterparty__full_name__icontains=query)
        )
    for item in executor_qs[:200]:
        cp = item.counterparty
        results.append(result_item(
            'executor', cp.display_name, '',
            cp.created_at, 'Активен' if cp.is_active else 'Неактивен',
            cp.organization_name or cp.full_name,
            reverse('executor_detail', args=[item.pk]),
            cp.iin_bin if can_search_personal_data(request) else '',
        ))

    projects = scoped_projects(request).filter(
        Q(number__icontains=query)
        | Q(name__icontains=query)
        | Q(object_name__icontains=query)
        | Q(location__icontains=query)
        | Q(customer_name__icontains=query)
        | Q(status__icontains=query)
        | Q(status__in=project_statuses)
    )[:200]
    for item in projects:
        results.append(result_item(
            'project', item.name, item.number,
            item.created_at, item.get_status_display(),
            item.object_name,
            reverse('project_detail', args=[item.pk]),
        ))

    cases = ExpertiseCase.objects.select_related(
        'project',
        'manager',
    ).filter(
        project__in=scoped_projects(request),
    ).filter(
        Q(project__number__icontains=query)
        | Q(project__name__icontains=query)
        | Q(description__icontains=query)
        | Q(status__icontains=query)
        | Q(status__in=case_statuses)
    ).distinct()[:200]
    for item in cases:
        results.append(result_item(
            'expertise', f'Экспертное дело №{item.pk}', f'Дело-{item.pk}',
            item.created_at, item.get_status_display(),
            item.project.name,
            reverse('expertise_detail', args=[item.pk]),
        ))

    documents = document_queryset(request).filter(
        Q(title__icontains=query)
        | Q(document_number__icontains=query)
        | Q(description__icontains=query)
        | Q(status__icontains=query)
        | Q(status__in=document_statuses)
    )[:200]
    for item in documents:
        results.append(result_item(
            'document', item.title, item.document_number,
            item.uploaded_at, item.get_status_display(),
            item.description,
            reverse('document_detail', args=[item.pk]),
        ))

    executions = WorkExecution.objects.select_related(
        'application',
        'executor',
        'executor__counterparty',
        'customer',
    )
    role = get_role(request)
    profile = get_profile(request)
    if not is_operator(request):
        if role == 'customer':
            customer = getattr(request.user, 'customer_profile', None)
            executions = executions.filter(customer=customer) if customer else executions.none()
        elif role == 'executor':
            executor = getattr(request.user, 'executor_profile', None)
            executions = executions.filter(executor=executor) if executor else executions.none()
        elif profile and profile.organization_id:
            executions = executions.filter(application__organization_id=profile.organization_id)
        else:
            executions = executions.none()
    executions = executions.filter(
        Q(registration_number__icontains=query)
        | Q(title__icontains=query)
        | Q(description__icontains=query)
        | Q(status__icontains=query)
        | Q(status__in=execution_statuses)
    )[:200]
    for item in executions:
        results.append(result_item(
            'execution', item.title, item.registration_number,
            item.created_at, item.get_status_display(),
            item.description,
            reverse('execution_detail', args=[item.pk]),
        ))

    acts = WorkCompletionAct.objects.select_related(
        'application',
        'customer',
        'executor',
    )
    if not is_operator(request):
        if role == 'customer':
            customer = getattr(request.user, 'customer_profile', None)
            acts = acts.filter(customer=customer) if customer else acts.none()
        elif role == 'executor':
            executor = getattr(request.user, 'executor_profile', None)
            acts = acts.filter(executor=executor) if executor else acts.none()
        elif profile and profile.organization_id:
            acts = acts.filter(application__organization_id=profile.organization_id)
        else:
            acts = acts.none()
    acts = acts.filter(
        Q(registration_number__icontains=query)
        | Q(description__icontains=query)
        | Q(status__icontains=query)
        | Q(status__in=act_statuses)
    )[:200]
    for item in acts:
        results.append(result_item(
            'act', f'АВР {item.registration_number}', item.registration_number,
            item.formed_at, item.get_status_display(),
            item.description,
            reverse('act_detail', args=[item.pk]),
        ))

    return results


@login_required
def global_search(request):
    query = request.GET.get('q', '').strip()
    category = request.GET.get('type', '').strip()
    sort = request.GET.get('sort', 'relevance')
    results = search_results(request, query)
    if category:
        results = [item for item in results if item['category'] == category]
    if sort == 'title':
        results.sort(key=lambda item: item['title'].lower())
    elif sort == 'number':
        results.sort(key=lambda item: item['number'])
    else:
        results.sort(key=lambda item: item['created'] or item['created'], reverse=True)
    page = Paginator(results, 20).get_page(request.GET.get('page'))
    grouped = {}
    for item in page.object_list:
        grouped.setdefault(item['category'], []).append(item)
    return render(request, 'core/search.html', {
        'page_title': 'Поиск',
        'active_nav': '',
        'query': query,
        'results': page,
        'grouped_results': grouped,
        'type_choices': TYPE_LABELS,
    })


@login_required
def global_search_suggest(request):
    query = request.GET.get('q', '').strip()
    if not query:
        return JsonResponse({'results': []})
    results = search_results(request, query)[:8]
    return JsonResponse({'results': results})
