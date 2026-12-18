import os
from xml.sax.saxutils import escape

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from applications.models import Application

from counterparties.models import Executor
from contracts.models import Contract
from .forms import (
    WorkCompletionActForm,
    WorkExecutionAttachmentForm,
    WorkExecutionCommentForm,
    WorkProgressForm,
)
from .models import (
    WorkCompletionAct,
    WorkExecution,
    WorkExecutionAttachment,
    WorkExecutionEvent,
)
from core.notifications import create_notification
from core.models import Notification


def get_profile(request):
    return getattr(request.user, 'profile', None)


def is_manager(request):
    if request.user.is_superuser:
        return True
    profile = get_profile(request)
    return bool(profile and profile.role in ('operator', 'org_admin', 'manager'))


def get_customer(request):
    profile = get_profile(request)
    if profile and profile.role == 'customer':
        return getattr(request.user, 'customer_profile', None)
    return None


def get_executor(request):
    profile = get_profile(request)
    if profile and profile.role == 'executor':
        return getattr(request.user, 'executor_profile', None)
    return None


def is_observer(request):
    """Руководитель организации и аудитор: просмотр в пределах организации."""
    profile = get_profile(request)
    return bool(
        profile
        and profile.role in ('director', 'auditor')
        and profile.organization_id
    )


def observer_can_view_application(request, application):
    if not is_observer(request):
        return False
    profile = get_profile(request)
    return application.organization_id in (None, profile.organization_id)


def can_view_execution(request, execution):
    if is_manager(request):
        return True
    customer = get_customer(request)
    if customer and execution.customer_id == customer.pk:
        return True
    executor = get_executor(request)
    if executor and execution.executor_id == executor.pk:
        return True
    return observer_can_view_application(request, execution.application)


def can_manage_execution(request, execution):
    if is_manager(request):
        return True
    executor = get_executor(request)
    return bool(executor and execution.executor_id == executor.pk)


def can_customer_act(request, execution):
    customer = get_customer(request)
    return bool(customer and execution.customer_id == customer.pk)


def log_execution_event(execution, user, action, description=''):
    WorkExecutionEvent.objects.create(
        execution=execution,
        user=user,
        action=action,
        description=description,
    )


@login_required
def attachment_download(request, pk):
    attachment = get_object_or_404(
        WorkExecutionAttachment.objects.select_related(
            'execution',
            'execution__customer',
            'execution__executor',
        ),
        pk=pk,
    )
    if not can_view_execution(request, attachment.execution):
        raise PermissionDenied
    return FileResponse(
        attachment.file.open('rb'),
        as_attachment=True,
        filename=os.path.basename(attachment.file.name),
    )


@login_required
def execution_list(request):
    executions = WorkExecution.objects.select_related(
        'application',
        'contract',
        'customer',
        'customer__counterparty',
        'executor',
        'executor__counterparty',
        'responsible',
    )

    customer = get_customer(request)
    executor = get_executor(request)
    if not is_manager(request):
        if customer:
            executions = executions.filter(customer=customer)
        elif executor:
            executions = executions.filter(executor=executor)
        elif is_observer(request):
            profile = get_profile(request)
            executions = executions.filter(
                application__organization_id__in=(None, profile.organization_id)
            )
        else:
            executions = executions.none()

    search = request.GET.get('q', '').strip()
    status = request.GET.get('status')
    executor_id = request.GET.get('executor')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    sort = request.GET.get('sort', '-created_at')

    if search:
        executions = executions.filter(
            Q(registration_number__icontains=search)
            | Q(title__icontains=search)
        )
    if status:
        executions = executions.filter(status=status)
    if executor_id:
        executions = executions.filter(executor_id=executor_id)
    if date_from:
        executions = executions.filter(created_at__date__gte=date_from)
    if date_to:
        executions = executions.filter(created_at__date__lte=date_to)
    if sort not in ('created_at', '-created_at', 'title', '-title'):
        sort = '-created_at'
    executions = executions.order_by(sort)
    executions = Paginator(executions, 20).get_page(request.GET.get('page'))

    executors = Executor.objects.select_related('counterparty')
    if executor:
        executors = executors.filter(pk=executor.pk)

    return render(request, 'workflows/execution_list.html', {
        'page_title': 'Выполнение работ',
        'active_nav': 'work_executions',
        'executions': executions,
        'status_choices': WorkExecution.STATUS_CHOICES,
        'executors': executors,
    })


@login_required
def execution_create(request, contract_pk):
    contract = get_object_or_404(
        Contract.objects.select_related(
            'application',
            'customer',
            'executor',
        ),
        pk=contract_pk,
    )
    if not is_manager(request):
        raise PermissionDenied
    if hasattr(contract, 'work_executions') and contract.work_executions.exists():
        return redirect(
            'execution_detail',
            pk=contract.work_executions.order_by('-created_at').first().pk,
        )

    if request.method == 'POST':
        title = request.POST.get('title', '').strip()
        description = request.POST.get('description', '').strip()
        start_date = request.POST.get('start_date') or None
        planned_end_date = request.POST.get('planned_end_date') or None
        progress = int(request.POST.get('progress', 0))
        if not title:
            messages.error(request, 'Название выполнения работ обязательно.')
        elif progress < 0 or progress > 100:
            messages.error(request, 'Процент выполнения должен быть от 0 до 100.')
        else:
            execution = WorkExecution(
                application=contract.application,
                contract=contract,
                customer=contract.customer,
                executor=contract.executor,
                title=title,
                description=description,
                start_date=start_date,
                planned_end_date=planned_end_date,
                progress=progress,
                responsible=contract.executor.user or request.user,
            )
            try:
                execution.full_clean()
                execution.save()
            except ValidationError as exc:
                messages.error(request, '; '.join(
                    exc.messages if hasattr(exc, 'messages') else [str(exc)]
                ))
            else:
                log_execution_event(
                    execution,
                    request.user,
                    'Создание выполнения работ',
                    'Карточка выполнения работ создана.',
                )
                messages.success(request, 'Выполнение работ создано.')
                return redirect('execution_detail', pk=execution.pk)

    return render(request, 'workflows/execution_form.html', {
        'page_title': 'Новое выполнение работ',
        'active_nav': 'work_executions',
        'contract': contract,
    })


@login_required
def execution_detail(request, pk):
    execution = get_object_or_404(
        WorkExecution.objects.select_related(
            'application',
            'contract',
            'customer',
            'customer__counterparty',
            'executor',
            'executor__counterparty',
            'responsible',
        ).prefetch_related('events'),
        pk=pk,
    )
    if not can_view_execution(request, execution):
        raise PermissionDenied

    progress_form = WorkProgressForm(initial={'progress': execution.progress})
    comment_form = WorkExecutionCommentForm()
    attachment_form = WorkExecutionAttachmentForm()
    can_manage = can_manage_execution(request, execution)

    if request.method == 'POST':
        action = request.POST.get('action')
        if action:
            return handle_execution_action(request, execution, action)
        if 'progress_submit' in request.POST:
            if not can_manage:
                raise PermissionDenied
            progress_form = WorkProgressForm(request.POST)
            if progress_form.is_valid():
                old_progress = execution.progress
                execution.progress = progress_form.cleaned_data['progress']
                execution.save(update_fields=['progress', 'updated_at'])
                log_execution_event(
                    execution,
                    request.user,
                    'Изменение процента выполнения',
                    f'{old_progress}% → {execution.progress}%'
                    + (f". {progress_form.cleaned_data['description']}"
                       if progress_form.cleaned_data['description'] else ''),
                )
                messages.success(request, 'Прогресс выполнения обновлён.')
                return redirect('execution_detail', pk=execution.pk)
        if 'comment_submit' in request.POST:
            comment_form = WorkExecutionCommentForm(request.POST)
            if comment_form.is_valid():
                log_execution_event(
                    execution,
                    request.user,
                    'Комментарий',
                    comment_form.cleaned_data['text'],
                )
                messages.success(request, 'Комментарий добавлен.')
                return redirect('execution_detail', pk=execution.pk)
        if 'attachment_submit' in request.POST:
            if not can_manage:
                raise PermissionDenied
            attachment_form = WorkExecutionAttachmentForm(request.POST, request.FILES)
            if attachment_form.is_valid():
                attachment = WorkExecutionAttachment.objects.create(
                    execution=execution,
                    file=attachment_form.cleaned_data['file'],
                    title=attachment_form.cleaned_data['title'],
                    description=attachment_form.cleaned_data['description'],
                    uploaded_by=request.user,
                )
                log_execution_event(
                    execution,
                    request.user,
                    'Прикрепление результата',
                    f'{attachment.title}: {attachment.file.name}',
                )
                messages.success(request, 'Результат работы прикреплён.')
                return redirect('execution_detail', pk=execution.pk)

    act = getattr(execution, 'act', None)
    return render(request, 'workflows/execution_detail.html', {
        'page_title': execution.registration_number,
        'active_nav': 'work_executions',
        'execution': execution,
        'progress_form': progress_form,
        'comment_form': comment_form,
        'attachment_form': attachment_form,
        'can_manage': can_manage,
        'can_customer_act': can_customer_act(request, execution),
        'act': act,
    })


def handle_execution_action(request, execution, action):
    old_status = execution.status
    is_executor = can_manage_execution(request, execution)
    is_customer = can_customer_act(request, execution)

    allowed_actions = {
        'start': (is_executor, WorkExecution.STATUS_WAITING, WorkExecution.STATUS_IN_PROGRESS, 'Начало работ'),
        'pause': (is_executor, WorkExecution.STATUS_IN_PROGRESS, WorkExecution.STATUS_PAUSED, 'Приостановка работ'),
        'resume': (is_executor, WorkExecution.STATUS_PAUSED, WorkExecution.STATUS_IN_PROGRESS, 'Возобновление работ'),
        'review': (is_executor, WorkExecution.STATUS_IN_PROGRESS, WorkExecution.STATUS_REVIEW, 'Работы переданы на внутреннюю проверку'),
        'send': (is_executor, WorkExecution.STATUS_REVIEW, WorkExecution.STATUS_SENT, 'Передача результата заказчику'),
        'return': (is_customer, WorkExecution.STATUS_SENT, WorkExecution.STATUS_IN_PROGRESS, 'Возврат заказчиком на доработку'),
        'accept': (is_customer, WorkExecution.STATUS_SENT, WorkExecution.STATUS_ACCEPTED, 'Результат принят заказчиком'),
        'complete': (is_manager(request), WorkExecution.STATUS_ACCEPTED, WorkExecution.STATUS_COMPLETED, 'Выполнение работ завершено'),
    }
    if action not in allowed_actions:
        raise PermissionDenied
    permission, old_allowed, new_status, action_label = allowed_actions[action]
    if not permission or execution.status != old_allowed:
        raise PermissionDenied
    if action == 'complete' and execution.progress != 100:
        raise PermissionDenied
    if action == 'complete' and (
        not hasattr(execution, 'act')
        or execution.act.status != WorkCompletionAct.STATUS_COMPLETED
    ):
        raise PermissionDenied
    if new_status not in execution.ALLOWED_TRANSITIONS.get(execution.status, set()):
        raise PermissionDenied

    execution.status = new_status
    if new_status == WorkExecution.STATUS_IN_PROGRESS and not execution.start_date:
        execution.start_date = timezone.localdate()
    if new_status == WorkExecution.STATUS_COMPLETED:
        execution.actual_end_date = timezone.localdate()
    execution.save(update_fields=[
        'status', 'start_date', 'actual_end_date', 'updated_at'
    ])
    log_execution_event(execution, request.user, action_label, f'Статус: {execution.get_status_display()}.')
    recipients = set()
    if execution.customer and execution.customer.user:
        recipients.add(execution.customer.user)
    if execution.executor and execution.executor.user:
        recipients.add(execution.executor.user)
    for recipient in recipients:
        if recipient.id != request.user.id:
            create_notification(
                recipient=recipient,
                title='Изменение выполнения работ',
                text=f'{execution.registration_number}: {execution.get_status_display()}',
                notification_type=Notification.TYPE_WORK,
                route_name='execution_detail',
                object_id=execution.pk,
                dedupe_key=f'work-status-{execution.pk}-{new_status}',
            )
    if action == 'send':
        application = execution.application
        application.status = Application.STATUS_ACCEPTANCE
        application.save(update_fields=['status', 'updated_at'])
    if action == 'return':
        application = execution.application
        if application.status == Application.STATUS_ACCEPTANCE:
            application.status = Application.STATUS_IN_PROGRESS
            application.save(update_fields=['status', 'updated_at'])
    if action == 'accept':
        log_execution_event(execution, request.user, 'Принятие результата', 'Заказчик принял результат.')
        if not hasattr(execution, 'act'):
            act = WorkCompletionAct.objects.create(
                execution=execution,
                application=execution.application,
                contract=execution.contract,
                customer=execution.customer,
                executor=execution.executor,
                work_date=execution.actual_end_date or timezone.localdate(),
                description=execution.description,
                amount=execution.contract.amount,
                status=WorkCompletionAct.STATUS_DRAFT,
            )
            try:
                from documents.services import DocumentTemplateError, generate_document
                generate_document(act, request.user, 'Автоматическое формирование АВР')
            except DocumentTemplateError as exc:
                messages.warning(request, f'Документ АВР не сформирован: {exc}')
    if action == 'complete':
        application = execution.application
        application.status = application.STATUS_COMPLETED
        application.save(update_fields=['status', 'updated_at'])
    messages.success(request, f'Действие выполнено: {action_label}.')
    return redirect('execution_detail', pk=execution.pk)


@login_required
def act_detail(request, pk):
    act = get_object_or_404(
        WorkCompletionAct.objects.select_related(
            'execution',
            'application',
            'contract',
            'customer',
            'customer__counterparty',
            'executor',
            'executor__counterparty',
        ),
        pk=pk,
    )
    customer = get_customer(request)
    executor = get_executor(request)
    if not is_manager(request):
        if customer and act.customer_id == customer.pk:
            pass
        elif executor and act.executor_id == executor.pk:
            pass
        elif observer_can_view_application(request, act.application):
            pass
        else:
            raise PermissionDenied

    can_customer = bool(customer and act.customer_id == customer.pk)
    can_executor = bool(executor and act.executor_id == executor.pk)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'create':
            if not is_manager(request) and not can_executor:
                raise PermissionDenied
            if act.status != WorkCompletionAct.STATUS_DRAFT:
                raise PermissionDenied
            act.status = WorkCompletionAct.STATUS_FORMED
            act.save(update_fields=['status', 'updated_at'])
            log_execution_event(
                act.execution,
                request.user,
                'Формирование АВР',
                f'АВР {act.registration_number} сформирован.',
            )
            messages.success(request, 'АВР сформирован.')
            return redirect('act_detail', pk=act.pk)
        if action == 'submit_review':
            if not (is_manager(request) or can_executor) or act.status != WorkCompletionAct.STATUS_FORMED:
                raise PermissionDenied
            act.status = WorkCompletionAct.STATUS_REVIEW
            act.save(update_fields=['status', 'updated_at'])
            log_execution_event(
                act.execution,
                request.user,
                'Передача АВР на проверку',
                f'АВР {act.registration_number} передан заказчику на проверку.',
            )
            messages.success(request, 'АВР передан на проверку заказчика.')
            return redirect('act_detail', pk=act.pk)
        if action == 'customer_accept':
            if not can_customer or act.status not in (
                WorkCompletionAct.STATUS_REVIEW,
                WorkCompletionAct.STATUS_FORMED,
            ):
                raise PermissionDenied
            act.status = WorkCompletionAct.STATUS_AWAITING_CUSTOMER
            act.save(update_fields=['status', 'updated_at'])
            log_execution_event(
                act.execution,
                request.user,
                'Согласование АВР',
                f'АВР {act.registration_number} принят заказчиком и ожидает подписания ЭЦП заказчика.',
            )
            if act.executor.user:
                create_notification(
                    recipient=act.executor.user,
                    title='АВР принят заказчиком',
                    text=f'{act.registration_number}: принят заказчиком, ожидает подписания ЭЦП сторонами.',
                    notification_type=Notification.TYPE_ACT,
                    route_name='act_detail',
                    object_id=act.pk,
                    dedupe_key=f'act-accepted-{act.pk}',
                )
            if act.customer.user and act.customer.user_id != request.user.id:
                create_notification(
                    recipient=act.customer.user,
                    title='АВР ожидает вашей подписи',
                    text=f'{act.registration_number}: подпишите АВР с помощью ЭЦП (NCALayer).',
                    notification_type=Notification.TYPE_ACT,
                    route_name='act_detail',
                    object_id=act.pk,
                    dedupe_key=f'act-awaiting-customer-sign-{act.pk}',
                )
            messages.success(request, 'АВР принят заказчиком. Подпишите АВР с помощью ЭЦП.')
            return redirect('act_detail', pk=act.pk)
        if action == 'customer_changes':
            if not can_customer or act.status not in (
                WorkCompletionAct.STATUS_REVIEW,
                WorkCompletionAct.STATUS_FORMED,
            ):
                raise PermissionDenied
            act.status = WorkCompletionAct.STATUS_CHANGES_REQUIRED
            act.save(update_fields=['status', 'updated_at'])
            log_execution_event(
                act.execution,
                request.user,
                'Возврат АВР на доработку',
                request.POST.get('comment', '').strip() or f'АВР {act.registration_number} возвращён.',
            )
            messages.success(request, 'АВР возвращён на доработку.')
            return redirect('act_detail', pk=act.pk)
        if action == 'complete':
            if not is_manager(request) or act.status != WorkCompletionAct.STATUS_SIGNED:
                raise PermissionDenied
            act.status = WorkCompletionAct.STATUS_COMPLETED
            act.save(update_fields=['status', 'updated_at'])
            execution = act.execution
            execution.status = WorkExecution.STATUS_COMPLETED
            execution.actual_end_date = timezone.localdate()
            execution.save(update_fields=['status', 'actual_end_date', 'updated_at'])
            application = execution.application
            application.status = Application.STATUS_COMPLETED
            application.save(update_fields=['status', 'updated_at'])
            log_execution_event(
                execution,
                request.user,
                'Завершение АВР',
                f'АВР {act.registration_number} завершён. Выполнение и заявка закрыты.',
            )
            messages.success(request, 'АВР, выполнение работ и заявка завершены.')
            return redirect('act_detail', pk=act.pk)
        if action == 'prepare_ecp':
            # Устаревшее действие формы: статус не меняется, подписание — через NCALayer.
            messages.info(
                request,
                'Подписание выполняется кнопкой «Подписать ЭЦП»: подготовка операции и проверка подписи происходят через NCALayer и официальный verifier.',
            )
            return redirect('act_detail', pk=act.pk)
        raise PermissionDenied

    from documents.eds import can_sign as can_sign_eds
    from documents.views import eds_attachment_context

    context = {
        'page_title': act.registration_number,
        'active_nav': 'acts',
        'act': act,
        'can_customer': can_customer,
        'can_executor': can_executor,
        'can_manage': is_manager(request),
        'can_sign_eds': can_sign_eds(request, act),
    }
    context.update(eds_attachment_context(request, 'act', act))
    return render(request, 'workflows/act_detail.html', context)


@login_required
def act_create(request, execution_pk):
    execution = get_object_or_404(
        WorkExecution.objects.select_related(
            'application',
            'contract',
            'customer',
            'executor',
        ),
        pk=execution_pk,
    )
    if not can_manage_execution(request, execution):
        raise PermissionDenied
    if execution.status not in (
        WorkExecution.STATUS_ACCEPTED,
        WorkExecution.STATUS_COMPLETED,
    ):
        messages.error(request, 'АВР можно формировать только после принятия работы заказчиком.')
        return redirect('execution_detail', pk=execution.pk)
    if hasattr(execution, 'act'):
        return redirect('act_detail', pk=execution.act.pk)

    if request.method == 'POST':
        form = WorkCompletionActForm(request.POST)
        if form.is_valid():
            act = form.save(commit=False)
            act.execution = execution
            act.application = execution.application
            act.contract = execution.contract
            act.customer = execution.customer
            act.executor = execution.executor
            act.status = WorkCompletionAct.STATUS_DRAFT
            try:
                act.full_clean()
                act.save()
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                log_execution_event(
                    execution,
                    request.user,
                    'Создание АВР',
                    f'АВР {act.registration_number} создан.',
                )
                messages.success(request, 'АВР создан.')
                return redirect('act_detail', pk=act.pk)
    else:
        form = WorkCompletionActForm(initial={
            'work_date': execution.actual_end_date or execution.planned_end_date,
            'description': execution.description,
            'amount': execution.contract.amount,
        })
    return render(request, 'workflows/act_form.html', {
        'page_title': 'Новый АВР',
        'active_nav': 'acts',
        'execution': execution,
        'form': form,
    })


@login_required
def act_list(request):
    acts = WorkCompletionAct.objects.select_related(
        'execution',
        'application',
        'contract',
        'customer',
        'customer__counterparty',
        'executor',
        'executor__counterparty',
    )
    customer = get_customer(request)
    executor = get_executor(request)
    if not is_manager(request):
        if customer:
            acts = acts.filter(customer=customer)
        elif executor:
            acts = acts.filter(executor=executor)
        elif is_observer(request):
            profile = get_profile(request)
            acts = acts.filter(
                application__organization_id__in=(None, profile.organization_id)
            )
        else:
            acts = acts.none()
    search = request.GET.get('q', '').strip()
    status = request.GET.get('status')
    if search:
        acts = acts.filter(
            Q(registration_number__icontains=search)
            | Q(description__icontains=search)
        )
    if status:
        acts = acts.filter(status=status)
    acts = Paginator(acts.order_by('-formed_at'), 20).get_page(
        request.GET.get('page')
    )
    return render(request, 'workflows/act_list.html', {
        'page_title': 'Акты выполненных работ',
        'active_nav': 'acts',
        'acts': acts,
        'status_choices': WorkCompletionAct.STATUS_CHOICES,
    })


@login_required
def act_preview(request, pk):
    from django.http import QueryDict
    request.GET = request.GET.copy()
    request.GET['preview'] = '1'
    return act_pdf(request, pk)


@login_required
def act_pdf(request, pk):
    act = get_object_or_404(
        WorkCompletionAct.objects.select_related(
            'execution',
            'application',
            'contract',
            'customer',
            'customer__counterparty',
            'executor',
            'executor__counterparty',
        ),
        pk=pk,
    )
    customer = get_customer(request)
    executor = get_executor(request)
    if not is_manager(request):
        if customer and act.customer_id == customer.pk:
            pass
        elif executor and act.executor_id == executor.pk:
            pass
        elif observer_can_view_application(request, act.application):
            pass
        else:
            raise PermissionDenied

    response = HttpResponse(content_type='application/pdf')
    if request.GET.get('preview') == '1':
        response['Content-Disposition'] = f'inline; filename="{act.registration_number}.pdf"'
    else:
        response['Content-Disposition'] = f'attachment; filename="{act.registration_number}.pdf"'
    document = SimpleDocTemplate(
        response,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    from documents.services import _get_font
    styles = getSampleStyleSheet()
    pdf_font = _get_font()
    for style in styles.byName.values():
        style.fontName = pdf_font

    def text(value):
        return escape(str(value or '')).replace('\n', '<br/>')

    story = [
        Paragraph('АКТ ВЫПОЛНЕННЫХ РАБОТ', styles['Title']),
        Paragraph(f'Регистрационный номер: {text(act.registration_number)}', styles['Normal']),
        Paragraph(
            f'Дата формирования: {act.formed_at.strftime("%d.%m.%Y")}',
            styles['Normal'],
        ),
        Spacer(1, 5 * mm),
        Table([
            ['Параметр', 'Заказчик', 'Исполнитель'],
            ['Наименование', act.customer.counterparty.display_name,
             act.executor.counterparty.display_name],
            ['Реквизит ИИН/БИН',
             act.customer.counterparty.iin_bin,
             act.executor.counterparty.iin_bin],
            ['Договор', act.contract.registration_number,
             act.contract.registration_number],
        ], colWidths=[35 * mm, 65 * mm, 65 * mm]).setStyle(TableStyle([
            ('FONTNAME', (0, 0), (-1, -1), pdf_font),
        ])),
        Spacer(1, 5 * mm),
        Paragraph('Описание выполненных работ', styles['Heading2']),
        Paragraph(text(act.description), styles['Normal']),
        Paragraph('Сумма акта', styles['Heading2']),
        Paragraph(f'{text(act.amount)} {text(act.contract.currency)}', styles['Normal']),
        Paragraph('Сведения о выполнении', styles['Heading2']),
        Paragraph(
            f'{text(act.execution.title)}. '
            f'Прогресс: {act.execution.progress}%. '
            f'Статус: {text(act.execution.get_status_display())}.',
            styles['Normal'],
        ),
        Spacer(1, 15 * mm),
        Table([
            ['Заказчик', 'Исполнитель'],
            ['Подпись: __________________', 'Подпись: __________________'],
            ['Дата: _____________________', 'Дата: _____________________'],
        ], colWidths=[82 * mm, 82 * mm]).setStyle(TableStyle([
            ('FONTNAME', (0, 0), (-1, -1), pdf_font),
        ])),
        Spacer(1, 5 * mm),
        Paragraph(
            f'Статус АВР: {text(act.get_status_display())}. '
            'Настоящий документ не подтверждает наличие юридически значимой ЭЦП.',
            styles['Normal'],
        ),
    ]
    document.build(story)
    if not request.GET.get('preview') == '1':
        act.created_document.save(
            f'{act.registration_number}.pdf',
            ContentFile(response.content),
            save=False,
        )
        act.save(update_fields=['created_document', 'updated_at'])
    return response


@login_required
def act_docx(request, pk):
    act = get_object_or_404(
        WorkCompletionAct.objects.select_related(
            'execution',
            'application',
            'contract',
            'customer',
            'customer__counterparty',
            'executor',
            'executor__counterparty',
        ),
        pk=pk,
    )
    customer = get_customer(request)
    executor = get_executor(request)
    if not is_manager(request):
        if customer and act.customer_id == customer.pk:
            pass
        elif executor and act.executor_id == executor.pk:
            pass
        elif observer_can_view_application(request, act.application):
            pass
        else:
            raise PermissionDenied

    from documents.services import render_docx

    table = [
        ['Параметр', 'Заказчик', 'Исполнитель'],
        [
            'Наименование',
            act.customer.counterparty.display_name,
            act.executor.counterparty.display_name,
        ],
        [
            'ИИН / БИН',
            act.customer.counterparty.iin_bin,
            act.executor.counterparty.iin_bin,
        ],
        ['Договор', act.contract.registration_number, act.contract.registration_number],
    ]
    metadata = [
        ('Регистрационный номер', act.registration_number),
        ('Дата формирования', act.formed_at.strftime('%d.%m.%Y')),
        (
            'Дата выполнения работ',
            act.work_date.strftime('%d.%m.%Y') if act.work_date else 'Не указана',
        ),
        ('Статус АВР', act.get_status_display()),
        ('Сумма акта', f'{act.amount} {act.contract.currency}'),
    ]
    sections = [
        ('Описание выполненных работ', act.description),
        (
            'Сведения о выполнении',
            f'{act.execution.title}. Прогресс: {act.execution.progress}%. '
            f'Статус: {act.execution.get_status_display()}.',
        ),
        (
            'Подписи сторон',
            'Заказчик: __________________   Дата: ______________\n'
            'Исполнитель: _______________   Дата: ______________',
        ),
    ]
    notes = [
        'Настоящий документ не подтверждает наличие юридически значимой ЭЦП.',
    ]
    content = render_docx('АКТ ВЫПОЛНЕННЫХ РАБОТ', metadata, sections, table, notes)
    response = HttpResponse(
        content,
        content_type=(
            'application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document'
        ),
    )
    response['Content-Disposition'] = (
        f'attachment; filename="act-{act.pk}.docx"'
    )
    return response
