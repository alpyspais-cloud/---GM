from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from applications.models import Application
from .forms import ContractForm
from .models import (
    Contract,
    ContractSignature,
    ContractStatusHistory,
    ContractVersion,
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
    if request.user.is_superuser:
        return None
    if profile and profile.role == 'customer':
        return getattr(request.user, 'customer_profile', None)
    return None


def get_executor(request):
    profile = get_profile(request)
    if request.user.is_superuser:
        return None
    if profile and profile.role == 'executor':
        return getattr(request.user, 'executor_profile', None)
    return None


def is_observer(request):
    profile = get_profile(request)
    return bool(
        profile
        and profile.role in ('director', 'auditor')
        and profile.organization_id
    )


def can_view_contract(request, contract):
    if is_manager(request):
        profile = get_profile(request)
        if request.user.is_superuser:
            return True
        if profile and profile.organization_id:
            return (
                contract.application.organization_id in (None, profile.organization_id)
            )
        return True
    customer = get_customer(request)
    if customer and contract.customer_id == customer.pk:
        return True
    executor = get_executor(request)
    if executor and contract.executor_id == executor.pk:
        return True
    if is_observer(request):
        profile = get_profile(request)
        return contract.application.organization_id in (None, profile.organization_id)
    return False


def can_manage_contract(request, contract):
    return is_manager(request)


def can_edit_contract(request, contract):
    return is_manager(request) and contract.status in (
        Contract.STATUS_DRAFT,
        Contract.STATUS_PREPARED,
        Contract.STATUS_CHANGES_REQUIRED,
    )


def can_customer_act(request, contract):
    customer = get_customer(request)
    return bool(customer and contract.customer_id == customer.pk)


def can_executor_act(request, contract):
    executor = get_executor(request)
    return bool(executor and contract.executor_id == executor.pk)


def log_status_change(contract, user, old_status, new_status, description=''):
    ContractStatusHistory.objects.create(
        contract=contract,
        old_status=old_status,
        new_status=new_status,
        user=user,
        description=description,
    )


def notify_contract_parties(contract, title, text, event_key):
    recipients = set()
    if contract.customer and contract.customer.user:
        recipients.add(contract.customer.user)
    if contract.executor and contract.executor.user:
        recipients.add(contract.executor.user)
    for recipient in recipients:
        create_notification(
            recipient=recipient,
            title=title,
            text=text,
            notification_type=Notification.TYPE_CONTRACT,
            route_name='contract_detail',
            object_id=contract.pk,
            dedupe_key=f'contract-{contract.pk}-{event_key}',
        )


def create_contract_version(contract, user, reason):
    next_number = ContractVersion.objects.filter(contract=contract).count() + 1
    snapshot_text = '\n'.join([
        f'Номер: {contract.registration_number}',
        f'Предмет: {contract.subject}',
        f'Описание: {contract.work_description}',
        f'Стоимость: {contract.amount} {contract.currency}',
        f'Срок выполнения: {contract.execution_term}',
        f'Дополнительные условия: {contract.additional_terms}',
        f'Статус: {contract.get_status_display()}',
    ])
    return ContractVersion.objects.create(
        contract=contract,
        version_number=next_number,
        changed_by=user,
        reason=reason,
        snapshot_text=snapshot_text,
    )


@login_required
def contract_list(request):
    contracts = Contract.objects.select_related(
        'application',
        'application__customer',
        'application__executor',
        'customer',
        'customer__counterparty',
        'executor',
        'executor__counterparty',
    )

    customer = get_customer(request)
    executor = get_executor(request)
    if not is_manager(request):
        if customer:
            contracts = contracts.filter(customer=customer)
        elif executor:
            contracts = contracts.filter(executor=executor)
        elif is_observer(request):
            profile = get_profile(request)
            contracts = contracts.filter(
                application__organization_id__in=(None, profile.organization_id)
            )
        else:
            contracts = contracts.none()

    search = request.GET.get('q', '').strip()
    status = request.GET.get('status')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    sort = request.GET.get('sort', '-created_at')

    if search:
        contracts = contracts.filter(
            Q(registration_number__icontains=search)
            | Q(subject__icontains=search)
        )
    if status:
        contracts = contracts.filter(status=status)
    if date_from:
        contracts = contracts.filter(created_at__date__gte=date_from)
    if date_to:
        contracts = contracts.filter(created_at__date__lte=date_to)
    if sort not in ('created_at', '-created_at', 'subject', '-subject'):
        sort = '-created_at'
    contracts = contracts.order_by(sort)
    contracts = Paginator(contracts, 20).get_page(request.GET.get('page'))

    return render(request, 'contracts/contract_list.html', {
        'page_title': 'Договоры',
        'active_nav': 'contracts',
        'contracts': contracts,
        'status_choices': Contract.STATUS_CHOICES,
    })


@login_required
def contract_create(request, application_pk):
    application = get_object_or_404(
        Application.objects.select_related(
            'customer',
            'customer__counterparty',
            'executor',
            'executor__counterparty',
            'organization',
        ),
        pk=application_pk,
    )
    if not is_manager(request):
        raise PermissionDenied
    if not application.executor_id:
        messages.error(request, 'Для создания договора назначьте исполнителя.')
        return redirect('application_detail', pk=application.pk)
    if hasattr(application, 'contract'):
        return redirect('contract_detail', pk=application.contract.pk)

    if request.method == 'POST':
        form = ContractForm(request.POST)
        if form.is_valid():
            contract = form.save(commit=False)
            contract.application = application
            contract.customer = application.customer
            contract.executor = application.executor
            contract.created_by = request.user
            contract.status = Contract.STATUS_DRAFT
            contract.save()
            create_contract_version(
                contract,
                request.user,
                'Первичная версия договора',
            )
            log_status_change(
                contract,
                request.user,
                Contract.STATUS_DRAFT,
                Contract.STATUS_DRAFT,
                'Договор создан',
            )
            notify_contract_parties(
                contract,
                'Договор создан',
                f'Создан договор {contract.registration_number}',
                'created',
            )
            try:
                from documents.services import DocumentTemplateError, generate_document
                generate_document(contract, request.user, 'Автоматическое формирование документа договора')
            except DocumentTemplateError as exc:
                messages.warning(request, f'Документ договора не сформирован: {exc}')
            messages.success(request, 'Договор создан.')
            return redirect('contract_detail', pk=contract.pk)
    else:
        form = ContractForm(initial={
            'subject': application.title,
            'work_description': application.description,
            'execution_term': (
                application.desired_deadline.strftime('%d.%m.%Y')
                if application.desired_deadline
                else ''
            ),
            'start_date': application.created_at.date(),
        })

    return render(request, 'contracts/contract_form.html', {
        'page_title': 'Новый договор',
        'active_nav': 'contracts',
        'application': application,
        'form': form,
    })


@login_required
def contract_edit(request, pk):
    contract = get_object_or_404(
        Contract.objects.select_related(
            'application',
            'customer',
            'customer__counterparty',
            'executor',
            'executor__counterparty',
        ),
        pk=pk,
    )
    if not can_edit_contract(request, contract):
        raise PermissionDenied

    if request.method == 'POST':
        form = ContractForm(request.POST, instance=contract)
        if form.is_valid():
            contract = form.save(commit=False)
            contract.customer_id = contract.application.customer_id
            contract.executor_id = contract.application.executor_id
            reason = request.POST.get('change_reason', '').strip() or 'Редактирование договора'
            contract.save()
            create_contract_version(contract, request.user, reason)
            log_status_change(
                contract,
                request.user,
                contract.status,
                contract.status,
                f'Договор отредактирован: {reason}',
            )
            try:
                from documents.services import DocumentTemplateError, generate_document
                generate_document(
                    contract,
                    request.user,
                    f'Изменение договора: {reason}',
                )
            except DocumentTemplateError as exc:
                messages.warning(request, f'Документ договора не обновлён: {exc}')
            notify_contract_parties(
                contract,
                'Договор изменён',
                f'{contract.registration_number}: {reason}',
                f'edited-{ContractVersion.objects.filter(contract=contract).count()}',
            )
            messages.success(request, 'Договор сохранён. Создана новая версия.')
            return redirect('contract_detail', pk=contract.pk)
    else:
        form = ContractForm(instance=contract)

    return render(request, 'contracts/contract_form.html', {
        'page_title': f'Редактирование {contract.registration_number}',
        'active_nav': 'contracts',
        'application': contract.application,
        'contract': contract,
        'form': form,
    })


@login_required
def contract_detail(request, pk):
    contract = get_object_or_404(
        Contract.objects.select_related(
            'application',
            'application__organization',
            'customer',
            'customer__counterparty',
            'executor',
            'executor__counterparty',
            'created_by',
        ).prefetch_related(
            'status_history',
            'versions',
            'signatures',
        ),
        pk=pk,
    )
    if not can_view_contract(request, contract):
        raise PermissionDenied

    if request.method == 'POST':
        action = request.POST.get('action')
        if action:
            return handle_contract_action(request, contract, action)

    from documents.eds import can_sign as can_sign_eds
    from documents.views import eds_attachment_context

    context = {
        'page_title': contract.registration_number,
        'active_nav': 'contracts',
        'contract': contract,
        'can_manage': can_manage_contract(request, contract),
        'can_edit': can_edit_contract(request, contract),
        'can_customer_act': can_customer_act(request, contract),
        'can_executor_act': can_executor_act(request, contract),
        'can_sign_eds': can_sign_eds(request, contract),
    }
    context.update(eds_attachment_context(request, 'contract', contract))
    return render(request, 'contracts/contract_detail.html', context)


def handle_contract_action(request, contract, action):
    old_status = contract.status

    if action == 'prepared':
        if not can_manage_contract(request, contract):
            raise PermissionDenied
        if contract.status != Contract.STATUS_DRAFT:
            raise PermissionDenied
        contract.status = Contract.STATUS_PREPARED
        contract.save(update_fields=['status', 'updated_at'])
        create_contract_version(contract, request.user, 'Договор подготовлен')
        log_status_change(contract, request.user, old_status, contract.status, 'Договор подготовлен.')
        messages.success(request, 'Договор подготовлен.')
        return redirect('contract_detail', pk=contract.pk)

    if action == 'submit_review':
        if not can_manage_contract(request, contract):
            raise PermissionDenied
        if contract.status not in (
            Contract.STATUS_PREPARED,
            Contract.STATUS_CHANGES_REQUIRED,
        ):
            raise PermissionDenied
        contract.status = Contract.STATUS_REVIEW
        contract.save(update_fields=['status', 'updated_at'])
        create_contract_version(contract, request.user, 'Передан на согласование')
        log_status_change(contract, request.user, old_status, contract.status, 'Передан на согласование.')
        notify_contract_parties(
            contract,
            'Договор отправлен на согласование',
            f'{contract.registration_number}: требуется согласование',
            f'status-{contract.status}',
        )
        messages.success(request, 'Договор передан на согласование.')
        return redirect('contract_detail', pk=contract.pk)

    if action == 'customer_approve':
        if not can_customer_act(request, contract):
            raise PermissionDenied
        if contract.status != Contract.STATUS_REVIEW:
            raise PermissionDenied
        contract.status = Contract.STATUS_AWAITING_CUSTOMER
        contract.save(update_fields=['status', 'updated_at'])
        log_status_change(
            contract,
            request.user,
            old_status,
            contract.status,
            'Заказчик согласовал договор.',
        )
        ensure_signature_records(contract)
        messages.success(request, 'Договор согласован заказчиком.')
        return redirect('contract_detail', pk=contract.pk)

    if action == 'customer_changes':
        if not can_customer_act(request, contract):
            raise PermissionDenied
        if contract.status != Contract.STATUS_REVIEW:
            raise PermissionDenied
        contract.status = Contract.STATUS_CHANGES_REQUIRED
        contract.save(update_fields=['status', 'updated_at'])
        log_status_change(
            contract,
            request.user,
            old_status,
            contract.status,
            'Заказчик запросил доработку договора.',
        )
        notify_contract_parties(
            contract,
            'Запрос изменений по договору',
            f'{contract.registration_number}: договор возвращён на доработку',
            f'status-{contract.status}',
        )
        messages.success(request, 'Договор возвращён на доработку.')
        return redirect('contract_detail', pk=contract.pk)

    if action == 'send_to_sign':
        # Напоминание заказчику о подписании. Статус не меняется: договор
        # переходит к исполнителю только после подтверждённой подписи заказчика.
        if not can_manage_contract(request, contract):
            raise PermissionDenied
        if contract.status != Contract.STATUS_AWAITING_CUSTOMER:
            raise PermissionDenied
        if contract.customer and contract.customer.user:
            create_notification(
                recipient=contract.customer.user,
                title='Договор ожидает вашей подписи',
                text=f'{contract.registration_number}: подпишите договор с помощью ЭЦП (NCALayer).',
                notification_type=Notification.TYPE_CONTRACT,
                route_name='contract_detail',
                object_id=contract.pk,
                dedupe_key=f'contract-{contract.pk}-remind-customer',
            )
        messages.success(request, 'Заказчику отправлено напоминание о подписании договора.')
        return redirect('contract_detail', pk=contract.pk)

    if action == 'prepare_ecp':
        # Устаревшее действие формы: больше не переводит договор в тупиковый
        # статус. Подписание выполняется кнопкой «Подписать ЭЦП» через NCALayer.
        if not can_view_contract(request, contract):
            raise PermissionDenied
        messages.info(
            request,
            'Подписание выполняется кнопкой «Подписать ЭЦП»: подготовка операции и проверка подписи происходят через NCALayer и официальный verifier.',
        )
        return redirect('contract_detail', pk=contract.pk)

    raise PermissionDenied


def ensure_signature_records(contract):
    ContractSignature.objects.get_or_create(
        contract=contract,
        side=ContractSignature.SIDE_CUSTOMER,
        defaults={'status': ContractSignature.STATUS_NOT_SIGNED},
    )
    ContractSignature.objects.get_or_create(
        contract=contract,
        side=ContractSignature.SIDE_EXECUTOR,
        defaults={'status': ContractSignature.STATUS_NOT_SIGNED},
    )


@login_required
def contract_pdf(request, pk):
    contract = get_object_or_404(
        Contract.objects.select_related(
            'application',
            'customer',
            'customer__counterparty',
            'executor',
            'executor__counterparty',
            'created_by',
        ),
        pk=pk,
    )
    if not can_view_contract(request, contract):
        raise PermissionDenied

    from documents.services import _get_font

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = (
        f'attachment; filename="{contract.registration_number}.pdf"'
    )

    document = SimpleDocTemplate(
        response,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    styles = getSampleStyleSheet()
    pdf_font = _get_font()
    for style in styles.byName.values():
        style.fontName = pdf_font
    styles.add(ParagraphStyle(
        name='ContractTitle',
        parent=styles['Title'],
        alignment=1,
        fontName=pdf_font,
        fontSize=15,
        leading=20,
    ))

    customer = contract.customer.counterparty
    executor = contract.executor.counterparty
    can_view_identifiers = is_manager(request)

    customer_identifier = (
        customer.iin_bin if can_view_identifiers else 'Скрыто по правам доступа'
    )
    executor_identifier = (
        executor.iin_bin if can_view_identifiers else 'Скрыто по правам доступа'
    )

    def text(value):
        return escape(str(value or '')).replace('\n', '<br/>')

    story = [
        Paragraph('ДОГОВОР', styles['ContractTitle']),
        Paragraph(
            f'<b>Регистрационный номер:</b> {text(contract.registration_number)}',
            styles['Normal'],
        ),
        Paragraph(
            f'<b>Дата заключения:</b> '
            f'{contract.conclusion_date.strftime("%d.%m.%Y") if contract.conclusion_date else "Не указана"}',
            styles['Normal'],
        ),
        Spacer(1, 5 * mm),
        Table([
            ['Параметр', 'Заказчик', 'Исполнитель'],
            ['Наименование', customer.display_name, executor.display_name],
            ['ИИН / БИН', customer_identifier, executor_identifier],
            ['Адрес', customer.address or customer.legal_address or 'Не указан',
             executor.address or executor.legal_address or 'Не указан'],
            ['Контакты', customer.phone or customer.email or 'Не указаны',
             executor.phone or executor.email or 'Не указаны'],
        ], colWidths=[35 * mm, 65 * mm, 65 * mm]).setStyle(TableStyle([
            ('FONTNAME', (0, 0), (-1, -1), pdf_font),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#BBBBBB')),
            ('FONTSIZE', (0, 0), (-1, -1), 8),
        ])),
        Spacer(1, 5 * mm),
        Paragraph('1. Предмет договора', styles['Heading2']),
        Paragraph(text(contract.subject), styles['Normal']),
        Paragraph('2. Описание работ', styles['Heading2']),
        Paragraph(text(contract.work_description), styles['Normal']),
        Paragraph('3. Стоимость и срок', styles['Heading2']),
        Paragraph(
            f'Стоимость договора: {text(contract.amount)} {text(contract.currency)}. '
            f'Срок выполнения: {text(contract.execution_term) or "Не указан"}.',
            styles['Normal'],
        ),
        Paragraph(
            f'Срок действия: '
            f'{contract.start_date.strftime("%d.%m.%Y") if contract.start_date else "не указан"} — '
            f'{contract.end_date.strftime("%d.%m.%Y") if contract.end_date else "не указан"}.',
            styles['Normal'],
        ),
        Paragraph('4. Дополнительные условия', styles['Heading2']),
        Paragraph(text(contract.additional_terms) or 'Не указаны.', styles['Normal']),
        Spacer(1, 8 * mm),
        Paragraph(
            f'Статус документа: {text(contract.get_status_display())}',
            styles['Normal'],
        ),
        Paragraph(
            'Настоящий документ не подтверждает наличие юридически значимой ЭЦП.',
            styles['Normal'],
        ),
    ]

    document.build(story)
    return response


@login_required
def contract_docx(request, pk):
    contract = get_object_or_404(
        Contract.objects.select_related(
            'application',
            'customer',
            'customer__counterparty',
            'executor',
            'executor__counterparty',
            'created_by',
        ),
        pk=pk,
    )
    if not can_view_contract(request, contract):
        raise PermissionDenied

    from documents.services import render_docx

    customer = contract.customer.counterparty
    executor = contract.executor.counterparty
    can_view_identifiers = is_manager(request)
    customer_identifier = (
        customer.iin_bin if can_view_identifiers else 'Скрыто по правам доступа'
    )
    executor_identifier = (
        executor.iin_bin if can_view_identifiers else 'Скрыто по правам доступа'
    )
    table = [
        ['Параметр', 'Заказчик', 'Исполнитель'],
        ['Наименование', customer.display_name, executor.display_name],
        ['ИИН / БИН', customer_identifier, executor_identifier],
        [
            'Адрес',
            customer.address or customer.legal_address or 'Не указан',
            executor.address or executor.legal_address or 'Не указан',
        ],
        [
            'Контакты',
            customer.phone or customer.email or 'Не указаны',
            executor.phone or executor.email or 'Не указаны',
        ],
    ]
    metadata = [
        ('Регистрационный номер', contract.registration_number),
        (
            'Дата заключения',
            contract.conclusion_date.strftime('%d.%m.%Y')
            if contract.conclusion_date else 'Не указана',
        ),
        ('Статус документа', contract.get_status_display()),
    ]
    sections = [
        ('1. Предмет договора', contract.subject),
        ('2. Описание работ', contract.work_description),
        (
            '3. Стоимость и срок',
            f'Стоимость договора: {contract.amount} {contract.currency}.\n'
            f'Срок выполнения: {contract.execution_term or "Не указан"}.\n'
            'Срок действия: '
            f'{contract.start_date.strftime("%d.%m.%Y") if contract.start_date else "не указан"} — '
            f'{contract.end_date.strftime("%d.%m.%Y") if contract.end_date else "не указан"}.',
        ),
        ('4. Дополнительные условия', contract.additional_terms or 'Не указаны.'),
    ]
    notes = [
        'Настоящий документ не подтверждает наличие юридически значимой ЭЦП.',
    ]
    content = render_docx('ДОГОВОР', metadata, sections, table, notes)
    response = HttpResponse(
        content,
        content_type=(
            'application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document'
        ),
    )
    response['Content-Disposition'] = (
        f'attachment; filename="contract-{contract.pk}.docx"'
    )
    return response
