from django.contrib import messages
from datetime import timedelta
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from counterparties.models import Customer, Executor
from documents.models import Document
from .forms import (
    ApplicationCommentForm,
    ApplicationForm,
    ApplicationStatusForm,
    ExecutorAssignmentForm,
)
from .models import (
    Application,
    ApplicationEvent,
    ApplicationStatusHistory,
    Conversation,
    Message,
    MessageAttachment,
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
    if profile and profile.role not in ('executor',):
        return None
    return getattr(request.user, 'executor_profile', None)


def is_observer(request):
    profile = get_profile(request)
    return bool(
        profile
        and profile.role in ('director', 'auditor')
        and profile.organization_id
    )


def can_view_application(request, application):
    if is_manager(request):
        profile = get_profile(request)
        if request.user.is_superuser:
            return True
        if profile and profile.organization_id:
            return application.organization_id in (None, profile.organization_id)
        return True
    customer = get_customer(request)
    if customer and application.customer_id == customer.pk:
        return True
    executor = get_executor(request)
    if executor and application.executor_id == executor.pk:
        return True
    if is_observer(request):
        profile = get_profile(request)
        return application.organization_id in (None, profile.organization_id)
    return False


def can_edit_application(request, application):
    if is_manager(request):
        return True
    customer = get_customer(request)
    if customer and application.customer_id == customer.pk:
        return application.status in (
            Application.STATUS_DRAFT,
            Application.STATUS_SUBMITTED,
        )
    return False


def can_comment(request, application):
    return can_view_application(request, application)


def can_chat(request, application):
    if not can_view_application(request, application):
        return False
    if is_manager(request):
        return True
    customer = get_customer(request)
    if customer and application.customer_id == customer.pk:
        return True
    executor = get_executor(request)
    if executor and application.executor_id == executor.pk:
        return True
    return False


def unread_message_count(request, conversation):
    if not conversation:
        return 0
    return conversation.messages.filter(
        read_at__isnull=True,
    ).exclude(author=request.user).count()


def log_event(application, user, action, description=''):
    ApplicationEvent.objects.create(
        application=application,
        user=user,
        action=action,
        description=description,
    )


@login_required
def application_list(request):
    queryset = Application.objects.select_related(
        'customer', 'customer__counterparty',
        'executor', 'executor__counterparty',
        'created_by', 'organization',
    )
    customer = get_customer(request)
    executor = get_executor(request)
    if not is_manager(request):
        if customer:
            queryset = queryset.filter(customer=customer)
        elif executor:
            queryset = queryset.filter(executor=executor)
        elif is_observer(request):
            profile = get_profile(request)
            queryset = queryset.filter(
                organization_id__in=(None, profile.organization_id)
            )
        else:
            queryset = queryset.none()

    search = request.GET.get('q', '').strip()
    status = request.GET.get('status')
    customer_id = request.GET.get('customer')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    sort = request.GET.get('sort', '-created_at')

    if search:
        queryset = queryset.filter(
            Q(registration_number__icontains=search)
            | Q(title__icontains=search)
            | Q(customer__counterparty__full_name__icontains=search)
            | Q(customer__counterparty__organization_name__icontains=search)
        )
    if status:
        queryset = queryset.filter(status=status)
    if customer_id:
        queryset = queryset.filter(customer_id=customer_id)
    if date_from:
        queryset = queryset.filter(created_at__date__gte=date_from)
    if date_to:
        queryset = queryset.filter(created_at__date__lte=date_to)
    if sort not in ('created_at', '-created_at', 'title', '-title'):
        sort = '-created_at'
    queryset = queryset.order_by(sort)
    queryset = Paginator(queryset, 20).get_page(request.GET.get('page'))

    customers = Customer.objects.select_related('counterparty').filter(
        counterparty__is_active=True
    )
    if customer:
        customers = customers.filter(pk=customer.pk)

    return render(request, 'applications/application_list.html', {
        'page_title': 'Заявки',
        'active_nav': 'applications',
        'applications': queryset,
        'status_choices': Application.STATUS_CHOICES,
        'customers': customers,
    })


@login_required
def application_create(request):
    customer = get_customer(request)
    if not is_manager(request) and not customer:
        raise PermissionDenied

    if customer:
        customer_queryset = Customer.objects.filter(
            pk=customer.pk,
            counterparty__is_active=True,
        )
    else:
        customer_queryset = Customer.objects.filter(
            counterparty__is_active=True,
        )

    if request.method == 'POST':
        form_data = request.POST
        if customer:
            form_data = request.POST.copy()
            form_data['customer'] = str(customer.pk)
        form = ApplicationForm(form_data)
        form.fields['customer'].queryset = customer_queryset
        if form.is_valid():
            application = form.save(commit=False)
            if customer:
                application.customer = customer
            application.created_by = request.user
            profile = get_profile(request)
            application.organization = (
                profile.organization if profile and profile.organization_id else None
            )
            application.status = Application.STATUS_DRAFT
            application.save()
            create_notification(
                recipient=request.user,
                title='Заявка создана',
                text=f'Создана заявка {application.registration_number}',
                notification_type=Notification.TYPE_APPLICATION,
                route_name='application_detail',
                object_id=application.pk,
                dedupe_key=f'application-created-{application.pk}',
            )
            try:
                from documents.services import DocumentTemplateError, generate_document
                generate_document(application, request.user, 'Автоматическое формирование документа заявки')
            except DocumentTemplateError as exc:
                messages.warning(request, f'Документ заявки не сформирован: {exc}')
            log_event(application, request.user, 'Создание заявки', 'Заявка сохранена как черновик.')
            messages.success(request, 'Заявка успешно создана.')
            return redirect('application_detail', pk=application.pk)
    else:
        form = ApplicationForm()
        form.fields['customer'].queryset = customer_queryset
        if customer:
            form.fields['customer'].initial = customer

    return render(request, 'applications/application_form.html', {
        'page_title': 'Новая заявка',
        'active_nav': 'applications',
        'form': form,
        'customer': customer,
    })


@login_required
def application_edit(request, pk):
    application = get_object_or_404(
        Application.objects.select_related(
            'customer',
            'customer__counterparty',
            'executor',
            'project',
            'expertise_case',
        ),
        pk=pk,
    )
    if not can_edit_application(request, application):
        raise PermissionDenied

    customer = get_customer(request)
    if customer:
        customer_queryset = Customer.objects.filter(pk=customer.pk)
    elif hasattr(application, 'contract'):
        # После создания договора заказчика изменить нельзя.
        customer_queryset = Customer.objects.filter(pk=application.customer_id)
    else:
        customer_queryset = Customer.objects.filter(counterparty__is_active=True)

    if request.method == 'POST':
        form_data = request.POST
        if customer:
            form_data = request.POST.copy()
            form_data['customer'] = str(customer.pk)
        elif hasattr(application, 'contract'):
            form_data = request.POST.copy()
            form_data['customer'] = str(application.customer_id)
        form = ApplicationForm(form_data, instance=application)
        form.fields['customer'].queryset = customer_queryset
        if form.is_valid():
            application = form.save(commit=False)
            if customer:
                application.customer = customer
            application.save()
            log_event(
                application,
                request.user,
                'Редактирование заявки',
                'Данные заявки изменены.',
            )
            try:
                from documents.services import DocumentTemplateError, generate_document
                generate_document(
                    application,
                    request.user,
                    'Изменение данных заявки',
                )
            except DocumentTemplateError as exc:
                messages.warning(request, f'Документ заявки не обновлён: {exc}')
            messages.success(request, 'Заявка сохранена.')
            return redirect('application_detail', pk=application.pk)
    else:
        form = ApplicationForm(instance=application)
        form.fields['customer'].queryset = customer_queryset
        if customer:
            form.fields['customer'].initial = customer

    return render(request, 'applications/application_form.html', {
        'page_title': f'Редактирование {application.registration_number}',
        'active_nav': 'applications',
        'form': form,
        'customer': customer,
        'application': application,
    })


@login_required
def application_detail(request, pk):
    application = get_object_or_404(
        Application.objects.select_related(
            'customer',
            'customer__counterparty',
            'executor',
            'executor__counterparty',
            'created_by',
            'organization',
            'project',
            'expertise_case',
        ).prefetch_related(
            'status_history',
            'events',
            'comments',
        ),
        pk=pk,
    )
    if not can_view_application(request, application):
        raise PermissionDenied

    status_form = ApplicationStatusForm(initial={'status': application.status})
    available_statuses = [
        (value, label)
        for value, label in Application.STATUS_CHOICES
        if application.transition_allowed(value)
    ]
    if not is_manager(request):
        available_statuses = [
            (value, label)
            for value, label in available_statuses
            if role_can_transition(request, application, value)
        ]
    status_form.fields['status'].choices = available_statuses
    assignment_form = ExecutorAssignmentForm(application=application)
    comment_form = ApplicationCommentForm()

    if request.method == 'POST' and 'comment_submit' in request.POST:
        if not can_comment(request, application):
            raise PermissionDenied
        comment_form = ApplicationCommentForm(request.POST)
        if comment_form.is_valid():
            application.comments.create(
                author=request.user,
                text=comment_form.cleaned_data['text'],
            )
            log_event(application, request.user, 'Комментарий', comment_form.cleaned_data['text'])
            messages.success(request, 'Комментарий добавлен.')
            return redirect('application_detail', pk=application.pk)

    if request.method == 'POST' and 'assignment_submit' in request.POST:
        if not is_manager(request):
            raise PermissionDenied
        assignment_form = ExecutorAssignmentForm(request.POST, application=application)
        if assignment_form.is_valid():
            executor = assignment_form.cleaned_data['executor']
            if not executor.counterparty.is_active:
                assignment_form.add_error('executor', 'Исполнитель не активен.')
            else:
                specializations = executor.specializations.values_list('name', flat=True)
                if specializations and application.service_type not in specializations:
                    assignment_form.add_error(
                        'executor',
                        'Исполнитель не соответствует указанному типу услуги.',
                    )
                else:
                    old_executor = application.executor
                    application.executor = executor
                    application.save(update_fields=['executor', 'updated_at'])
                    description = (
                        f'Исполнитель назначен: {executor.counterparty.display_name}'
                        if not old_executor
                        else f'Исполнитель изменён: {executor.counterparty.display_name}'
                    )
                    log_event(application, request.user, 'Назначение исполнителя', description)
                    if executor.user:
                        create_notification(
                            recipient=executor.user,
                            title='Назначена заявка',
                            text=f'Вам назначена заявка {application.registration_number}',
                            notification_type=Notification.TYPE_APPLICATION,
                            route_name='application_detail',
                            object_id=application.pk,
                            dedupe_key=f'application-assigned-{application.pk}-{executor.pk}',
                        )
                    messages.success(request, 'Исполнитель назначен.')
                    return redirect('application_detail', pk=application.pk)

    if request.method == 'POST' and 'status_submit' in request.POST:
        status_form = ApplicationStatusForm(request.POST)
        if status_form.is_valid():
            new_status = status_form.cleaned_data['status']
            old_status = application.status
            if not application.transition_allowed(new_status):
                status_form.add_error('status', 'Этот переход статуса запрещён.')
            elif not role_can_transition(request, application, new_status):
                raise PermissionDenied
            elif new_status in (
                Application.STATUS_IN_PROGRESS,
                Application.STATUS_ACCEPTANCE,
                Application.STATUS_COMPLETED,
            ) and not application.executor:
                status_form.add_error('status', 'Для этого перехода назначьте исполнителя.')
            else:
                application.status = new_status
                application.save(update_fields=['status', 'updated_at'])
                ApplicationStatusHistory.objects.create(
                    application=application,
                    old_status=old_status,
                    new_status=new_status,
                    user=request.user,
                    description=status_form.cleaned_data['description'],
                )
                log_event(
                    application,
                    request.user,
                    'Изменение статуса',
                    f'{dict(Application.STATUS_CHOICES).get(old_status)} → '
                    f'{dict(Application.STATUS_CHOICES).get(new_status)}',
                )
                recipients = set()
                if application.customer and application.customer.user:
                    recipients.add(application.customer.user)
                if application.executor and application.executor.user:
                    recipients.add(application.executor.user)
                for recipient in recipients:
                    if recipient.id != request.user.id:
                        create_notification(
                            recipient=recipient,
                            title='Статус заявки изменён',
                            text=f'{application.registration_number}: {application.get_status_display()}',
                            notification_type=Notification.TYPE_APPLICATION,
                            route_name='application_detail',
                            object_id=application.pk,
                            dedupe_key=f'application-status-{application.pk}-{new_status}',
                        )
                messages.success(request, 'Статус заявки изменён.')
                return redirect('application_detail', pk=application.pk)

    documents = Document.objects.filter(application=application).select_related(
        'uploaded_by'
    )

    conversation = None
    chat_messages = []
    unread_count = 0
    can_chat_application = can_chat(request, application)
    if can_chat_application:
        conversation, _ = Conversation.objects.get_or_create(application=application)
        conversation.messages.filter(
            read_at__isnull=True,
        ).exclude(author=request.user).update(read_at=timezone.now())
        chat_messages = conversation.messages.select_related(
            'author',
            'author__profile',
        ).prefetch_related('attachments').all()
        unread_count = unread_message_count(request, conversation)

    return render(request, 'applications/application_detail.html', {
        'page_title': application.registration_number,
        'active_nav': 'applications',
        'application': application,
        'status_form': status_form,
        'assignment_form': assignment_form,
        'comment_form': comment_form,
        'documents': documents,
        'can_manage': is_manager(request),
        'can_edit': can_edit_application(request, application),
        'can_comment': can_comment(request, application),
        'can_change_status': bool(available_statuses),
        'conversation': conversation,
        'chat_messages': chat_messages,
        'unread_chat_count': unread_count,
        'can_chat_application': can_chat_application,
    })


@login_required
def chat_send(request, application_pk):
    application = get_object_or_404(Application, pk=application_pk)
    if not can_chat(request, application):
        raise PermissionDenied
    if request.method != 'POST':
        raise PermissionDenied

    text = request.POST.get('text', '').strip()
    files = request.FILES.getlist('attachments')
    if not text and not files:
        return JsonResponse(
            {'error': 'Введите сообщение или прикрепите файл.'},
            status=400,
        )
    if len(files) > 5:
        return JsonResponse(
            {'error': 'Можно прикрепить не более 5 файлов.'},
            status=400,
        )

    recent = timezone.now() - timedelta(minutes=1)
    sent_recently = Message.objects.filter(
        author=request.user,
        created_at__gte=recent,
    ).count()
    if sent_recently >= 30:
        return JsonResponse(
            {'error': 'Слишком много сообщений. Повторите отправку позже.'},
            status=429,
        )

    conversation, _ = Conversation.objects.get_or_create(application=application)
    message = Message(
        conversation=conversation,
        author=request.user,
        text=text,
    )
    message.save()
    try:
        for uploaded in files:
            attachment = MessageAttachment(
                message=message,
                file=uploaded,
                original_name=uploaded.name,
            )
            attachment.save()
    except ValidationError as exc:
        message.delete()
        return JsonResponse(
            {'error': '; '.join(exc.messages)},
            status=400,
        )

    conversation.updated_at = timezone.now()
    conversation.save(update_fields=['updated_at'])
    recipients = []
    if application.customer and application.customer.user:
        recipients.append(application.customer.user)
    if application.executor and application.executor.user:
        recipients.append(application.executor.user)
    for recipient in recipients:
        if recipient.id == request.user.id:
            continue
        create_notification(
            recipient=recipient,
            title='Новое сообщение в заявке',
            text=f'{application.registration_number}: новое сообщение',
            notification_type=Notification.TYPE_MESSAGE,
            route_name='application_detail',
            object_id=application.pk,
            dedupe_key=f'message-{message.pk}-{recipient.pk}',
        )
    return JsonResponse({
        'ok': True,
        'message': {
            'id': message.pk,
            'author': request.user.get_full_name() or request.user.username,
            'text': message.text,
            'created_at': message.created_at.strftime('%d.%m.%Y %H:%M'),
            'is_mine': True,
            'attachments': [
                {
                    'id': attachment.pk,
                    'name': attachment.original_name,
                    'mime': attachment.mime_type,
                    'url': attachment_download_url(attachment),
                }
                for attachment in message.attachments.all()
            ],
        },
    })


def attachment_download_url(attachment):
    from django.urls import reverse
    return reverse('chat_attachment_download', args=[attachment.pk])


@login_required
def chat_messages(request, application_pk):
    application = get_object_or_404(Application, pk=application_pk)
    if not can_chat(request, application):
        raise PermissionDenied
    conversation = getattr(application, 'conversation', None)
    if not conversation:
        return JsonResponse({'messages': [], 'unread': 0})

    conversation.messages.filter(
        read_at__isnull=True,
    ).exclude(author=request.user).update(read_at=timezone.now())

    queryset = conversation.messages.select_related(
        'author',
    ).prefetch_related('attachments').order_by('created_at')
    since = request.GET.get('since')
    if since:
        from django.utils.dateparse import parse_datetime
        parsed = parse_datetime(since)
        if parsed:
            queryset = queryset.filter(created_at__gt=parsed)

    data = []
    for message in queryset:
        data.append({
            'id': message.pk,
            'author': message.author.get_full_name() or message.author.username,
            'text': message.text,
            'created_at': message.created_at.strftime('%d.%m.%Y %H:%M'),
            'is_mine': message.author_id == request.user.id,
            'read_at': message.read_at.isoformat() if message.read_at else None,
            'attachments': [
                {
                    'id': attachment.pk,
                    'name': attachment.original_name,
                    'mime': attachment.mime_type,
                    'url': attachment_download_url(attachment),
                }
                for attachment in message.attachments.all()
            ],
        })
    return JsonResponse({
        'messages': data,
        'unread': unread_message_count(request, conversation),
    })


@login_required
def chat_attachment_download(request, attachment_pk):
    attachment = get_object_or_404(
        MessageAttachment.objects.select_related(
            'message',
            'message__conversation',
            'message__conversation__application',
        ),
        pk=attachment_pk,
    )
    application = attachment.message.conversation.application
    if not can_chat(request, application):
        raise PermissionDenied
    return FileResponse(
        attachment.file.open('rb'),
        as_attachment=True,
        filename=attachment.original_name,
    )


def role_can_transition(request, application, new_status):
    if is_manager(request):
        return True
    customer = get_customer(request)
    if customer and application.customer_id == customer.pk:
        if application.status == Application.STATUS_DRAFT:
            return new_status in (
                Application.STATUS_SUBMITTED,
                Application.STATUS_CANCELLED,
            )
        if application.status in (
            Application.STATUS_SUBMITTED,
            Application.STATUS_REVIEW,
        ):
            return new_status == Application.STATUS_CANCELLED
    executor = get_executor(request)
    if executor and application.executor_id == executor.pk:
        if application.status == Application.STATUS_IN_PROGRESS:
            return new_status == Application.STATUS_ACCEPTANCE
    return False
