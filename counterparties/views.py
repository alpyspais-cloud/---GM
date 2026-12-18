from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from .forms import CustomerForm, ExecutorForm
from .models import Counterparty, Customer, Executor


def get_profile(request):
    return getattr(request.user, 'profile', None)


def can_manage(request):
    if request.user.is_superuser:
        return True
    profile = get_profile(request)
    return bool(profile and profile.role in ('operator', 'org_admin', 'manager'))


def can_view(request):
    if request.user.is_superuser:
        return True
    profile = get_profile(request)
    return bool(profile and profile.role in (
        'operator', 'org_admin', 'manager', 'auditor', 'director',
    ))


def visible_counterparties(request, kind):
    if kind == 'customer':
        ids = Customer.objects.values_list('counterparty_id', flat=True)
    else:
        ids = Executor.objects.values_list('counterparty_id', flat=True)
    return Counterparty.objects.filter(pk__in=ids)


@login_required
def customer_list(request):
    if not can_view(request):
        raise PermissionDenied
    records = visible_counterparties(request, 'customer')
    search = request.GET.get('q', '').strip()
    party_type = request.GET.get('type')
    status = request.GET.get('status')
    sort = request.GET.get('sort', '-created_at')
    if search:
        records = records.filter(
            Q(full_name__icontains=search)
            | Q(organization_name__icontains=search)
            | Q(iin_bin__icontains=search)
        )
    if party_type:
        records = records.filter(party_type=party_type)
    if status == 'active':
        records = records.filter(is_active=True)
    elif status == 'inactive':
        records = records.filter(is_active=False)
    if sort not in ('created_at', '-created_at', 'display_name', '-display_name'):
        sort = '-created_at'
    if sort in ('display_name', '-display_name'):
        sort_field = 'organization_name' if sort == 'display_name' else '-organization_name'
        records = records.order_by(sort_field, 'full_name')
    else:
        records = records.order_by(sort)
    records = Paginator(records, 20).get_page(request.GET.get('page'))
    return render(request, 'counterparties/customer_list.html', {
        'page_title': 'Заказчики',
        'active_nav': 'customers',
        'records': records,
        'party_choices': Counterparty.PARTY_TYPE_CHOICES,
        'can_manage': can_manage(request),
    })


@login_required
def customer_detail(request, pk):
    if not can_view(request):
        raise PermissionDenied
    record = get_object_or_404(
        Counterparty.objects.select_related('customer'),
        pk=pk,
        customer__isnull=False,
    )
    customer = record.customer
    return render(request, 'counterparties/customer_detail.html', {
        'page_title': record.display_name,
        'active_nav': 'customers',
        'record': record,
        'customer': customer,
        'can_manage': can_manage(request),
        'applications': customer.applications.select_related(
            'executor__counterparty'
        ).order_by('-created_at')[:15],
        'contracts': customer.contracts.select_related(
            'executor__counterparty'
        ).order_by('-created_at')[:15],
        'acts': customer.completion_acts.select_related(
            'contract', 'executor__counterparty'
        ).order_by('-formed_at')[:15],
        'executions': customer.work_executions.select_related(
            'contract', 'executor__counterparty'
        ).order_by('-created_at')[:15],
        'applications_count': customer.applications.count(),
        'contracts_count': customer.contracts.count(),
    })


@login_required
def customer_create(request):
    if not can_manage(request):
        raise PermissionDenied
    if request.method == 'POST':
        form = CustomerForm(request.POST)
        if form.is_valid():
            counterparty = form.save()
            Customer.objects.create(counterparty=counterparty)
            messages.success(request, 'Заказчик успешно создан.')
            return redirect('customer_detail', pk=counterparty.pk)
    else:
        form = CustomerForm()
    return render(request, 'counterparties/customer_form.html', {
        'page_title': 'Новый заказчик',
        'active_nav': 'customers',
        'form': form,
    })


@login_required
def customer_edit(request, pk):
    if not can_manage(request):
        raise PermissionDenied
    record = get_object_or_404(
        Counterparty.objects.select_related('customer'),
        pk=pk,
        customer__isnull=False,
    )
    if request.method == 'POST':
        form = CustomerForm(request.POST, instance=record)
        if form.is_valid():
            form.save()
            messages.success(request, 'Данные заказчика сохранены.')
            return redirect('customer_detail', pk=record.pk)
    else:
        form = CustomerForm(instance=record)
    return render(request, 'counterparties/customer_form.html', {
        'page_title': 'Редактирование заказчика',
        'active_nav': 'customers',
        'form': form,
        'record': record,
    })


@login_required
def customer_toggle(request, pk):
    if not can_manage(request):
        raise PermissionDenied
    record = get_object_or_404(Counterparty, pk=pk, customer__isnull=False)
    if request.method == 'POST':
        record.is_active = not record.is_active
        record.save(update_fields=['is_active', 'updated_at'])
        status = 'активирован' if record.is_active else 'деактивирован'
        messages.success(request, f'Заказчик {status}.')
        return redirect('customer_detail', pk=record.pk)
    raise PermissionDenied


@login_required
def executor_list(request):
    if not can_view(request):
        raise PermissionDenied
    records = Counterparty.objects.filter(executor__isnull=False).distinct()
    search = request.GET.get('q', '').strip()
    party_type = request.GET.get('type')
    status = request.GET.get('status')
    sort = request.GET.get('sort', '-created_at')
    if search:
        records = records.filter(
            Q(full_name__icontains=search)
            | Q(organization_name__icontains=search)
            | Q(iin_bin__icontains=search)
            | Q(executor__specializations__name__icontains=search)
        ).distinct()
    if party_type:
        records = records.filter(party_type=party_type)
    if status == 'active':
        records = records.filter(is_active=True)
    elif status == 'inactive':
        records = records.filter(is_active=False)
    if sort not in ('created_at', '-created_at'):
        sort = '-created_at'
    records = records.order_by(sort)
    records = Paginator(records, 20).get_page(request.GET.get('page'))
    return render(request, 'counterparties/executor_list.html', {
        'page_title': 'Исполнители',
        'active_nav': 'executors',
        'records': records,
        'party_choices': Counterparty.PARTY_TYPE_CHOICES,
        'can_manage': can_manage(request),
    })


@login_required
def executor_detail(request, pk):
    if not can_view(request):
        raise PermissionDenied
    record = get_object_or_404(
        Counterparty.objects.select_related('executor').prefetch_related(
            'executor__specializations'
        ),
        pk=pk,
        executor__isnull=False,
    )
    executor = record.executor
    return render(request, 'counterparties/executor_detail.html', {
        'page_title': record.display_name,
        'active_nav': 'executors',
        'record': record,
        'executor': executor,
        'can_manage': can_manage(request),
        'applications': executor.applications.select_related(
            'customer__counterparty'
        ).order_by('-created_at')[:15],
        'contracts': executor.contracts.select_related(
            'customer__counterparty'
        ).order_by('-created_at')[:15],
        'acts': executor.completion_acts.select_related(
            'contract', 'customer__counterparty'
        ).order_by('-formed_at')[:15],
        'executions': executor.work_executions.select_related(
            'contract', 'customer__counterparty'
        ).order_by('-created_at')[:15],
        'applications_count': executor.applications.count(),
        'contracts_count': executor.contracts.count(),
    })


@login_required
def executor_create(request):
    if not can_manage(request):
        raise PermissionDenied
    if request.method == 'POST':
        form = ExecutorForm(request.POST)
        if form.is_valid():
            counterparty = form.save()
            executor = Executor.objects.create(
                counterparty=counterparty,
                description=form.cleaned_data.get('description', ''),
            )
            executor.specializations.set(form.cleaned_data.get('specializations', []))
            messages.success(request, 'Исполнитель успешно создан.')
            return redirect('executor_detail', pk=counterparty.pk)
    else:
        form = ExecutorForm()
    return render(request, 'counterparties/executor_form.html', {
        'page_title': 'Новый исполнитель',
        'active_nav': 'executors',
        'form': form,
    })


@login_required
def executor_edit(request, pk):
    if not can_manage(request):
        raise PermissionDenied
    record = get_object_or_404(
        Counterparty.objects.select_related('executor').prefetch_related(
            'executor__specializations'
        ),
        pk=pk,
        executor__isnull=False,
    )
    executor = record.executor
    initial = {
        'description': executor.description,
        'specializations': executor.specializations.all(),
    }
    if request.method == 'POST':
        form = ExecutorForm(request.POST, instance=record)
        if form.is_valid():
            form.save()
            executor.description = form.cleaned_data.get('description', '')
            executor.save(update_fields=['description'])
            executor.specializations.set(form.cleaned_data.get('specializations', []))
            messages.success(request, 'Данные исполнителя сохранены.')
            return redirect('executor_detail', pk=record.pk)
    else:
        form = ExecutorForm(instance=record, initial=initial)
    return render(request, 'counterparties/executor_form.html', {
        'page_title': 'Редактирование исполнителя',
        'active_nav': 'executors',
        'form': form,
        'record': record,
    })


@login_required
def executor_toggle(request, pk):
    if not can_manage(request):
        raise PermissionDenied
    record = get_object_or_404(Counterparty, pk=pk, executor__isnull=False)
    if request.method == 'POST':
        record.is_active = not record.is_active
        record.save(update_fields=['is_active', 'updated_at'])
        status = 'активирован' if record.is_active else 'деактивирован'
        messages.success(request, f'Исполнитель {status}.')
        return redirect('executor_detail', pk=record.pk)
    raise PermissionDenied
