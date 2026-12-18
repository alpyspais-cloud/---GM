from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from .forms import SupportStatusForm, SupportTicketForm
from .models import (
    SupportAttachment,
    SupportMessage,
    SupportTicket,
    SupportTicketEvent,
)
from core.notifications import create_notification
from core.models import Notification


def get_profile(request):
    return getattr(request.user, 'profile', None)


def is_support(request):
    profile = get_profile(request)
    return bool(profile and profile.role == 'support')


def is_support_admin(request):
    if request.user.is_superuser:
        return True
    profile = get_profile(request)
    return bool(profile and profile.role in ('operator', 'org_admin'))


def can_access_ticket(request, ticket):
    if is_support_admin(request):
        return True
    if is_support(request):
        return ticket.assignee_id in (None, request.user.id)
    return ticket.author_id == request.user.id


def can_manage_ticket(request, ticket):
    if is_support_admin(request):
        return True
    if is_support(request):
        return ticket.assignee_id in (None, request.user.id)
    return False


def log_ticket_event(ticket, user, action, description=''):
    SupportTicketEvent.objects.create(
        ticket=ticket,
        user=user,
        action=action,
        description=description,
    )


def notify_user(user, ticket, text):
    create_notification(
        recipient=user,
        title='Техническая поддержка',
        text=text,
        notification_type=Notification.TYPE_SUPPORT,
        route_name='support_detail',
        object_id=ticket.pk,
        dedupe_key=f'support-{ticket.pk}-{text}-{timezone.localdate().isoformat()}',
    )


@login_required
def support_list(request):
    tickets = SupportTicket.objects.filter(author=request.user)
    status = request.GET.get('status')
    if status:
        tickets = tickets.filter(status=status)
    search = request.GET.get('q', '').strip()
    if search:
        tickets = tickets.filter(
            Q(registration_number__icontains=search)
            | Q(title__icontains=search)
        )
    tickets = Paginator(
        tickets.select_related('assignee').order_by('-created_at'),
        20,
    ).get_page(request.GET.get('page'))
    unread = Notification.objects.filter(
        recipient=request.user,
        is_read=False,
    ).count()
    return render(request, 'support/support_list.html', {
        'page_title': 'Техническая поддержка',
        'active_nav': 'support',
        'tickets': tickets,
        'status_choices': SupportTicket.STATUS_CHOICES,
        'unread_notifications': unread,
    })


@login_required
def support_create(request):
    if request.method == 'POST':
        form = SupportTicketForm(request.POST)
        if form.is_valid():
            ticket = form.save(commit=False)
            ticket.author = request.user
            try:
                ticket.save()
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                log_ticket_event(
                    ticket,
                    request.user,
                    'Обращение создано',
                    'Новое обращение технической поддержки.',
                )
                support_staff = User.objects.filter(profile__role='support')
                for staff in support_staff:
                    notify_user(staff, ticket, f'Новое обращение {ticket.registration_number}')
                messages.success(request, 'Обращение отправлено в техническую поддержку.')
                return redirect('support_detail', pk=ticket.pk)
    else:
        form = SupportTicketForm()
    return render(request, 'support/support_form.html', {
        'page_title': 'Новое обращение',
        'active_nav': 'support',
        'form': form,
    })


@login_required
def support_detail(request, pk):
    ticket = get_object_or_404(
        SupportTicket.objects.select_related('author', 'assignee'),
        pk=pk,
    )
    if not can_access_ticket(request, ticket):
        raise PermissionDenied

    Notification.objects.filter(
        recipient=request.user,
        route_name='support_detail',
        object_id=ticket.pk,
        is_read=False,
    ).update(is_read=True)
    ticket.messages.filter(
        read_at__isnull=True,
    ).exclude(author=request.user).update(read_at=timezone.now())

    status_form = SupportStatusForm(initial={'status': ticket.status})
    if request.method == 'POST' and 'status_submit' in request.POST:
        if not can_manage_ticket(request, ticket):
            raise PermissionDenied
        status_form = SupportStatusForm(request.POST)
        if status_form.is_valid():
            new_status = status_form.cleaned_data['status']
            if not ticket.transition_allowed(new_status):
                status_form.add_error('status', 'Этот переход статуса запрещён.')
            else:
                old_status = ticket.status
                ticket.status = new_status
                try:
                    ticket.save(update_fields=['status', 'closed_at', 'updated_at'])
                except ValidationError as exc:
                    status_form.add_error(None, exc)
                else:
                    log_ticket_event(
                        ticket,
                        request.user,
                        'Изменение статуса',
                        f'{dict(SupportTicket.STATUS_CHOICES).get(old_status)} → '
                        f'{dict(SupportTicket.STATUS_CHOICES).get(new_status)}',
                    )
                    notify_user(
                        ticket.author,
                        ticket,
                        f'Статус обращения {ticket.registration_number}: '
                        f'{ticket.get_status_display()}',
                    )
                    messages.success(request, 'Статус обращения изменён.')
                    return redirect('support_detail', pk=ticket.pk)

    return render(request, 'support/support_detail.html', {
        'page_title': ticket.registration_number,
        'active_nav': 'support',
        'ticket': ticket,
        'status_form': status_form,
        'can_manage': can_manage_ticket(request, ticket),
        'is_support': is_support(request),
        'is_support_admin': is_support_admin(request),
        'unread_count': ticket.messages.filter(
            read_at__isnull=True,
        ).exclude(author=request.user).count(),
        'support_staff': (
            User.objects.filter(profile__role='support')
            if is_support_admin(request)
            else User.objects.none()
        ),
    })


@login_required
def support_staff(request):
    if not (is_support(request) or is_support_admin(request)):
        raise PermissionDenied
    tickets = SupportTicket.objects.select_related('author', 'assignee')
    if is_support(request):
        tickets = tickets.filter(Q(assignee=request.user) | Q(assignee__isnull=True))
    search = request.GET.get('q', '').strip()
    status = request.GET.get('status')
    priority = request.GET.get('priority')
    if search:
        tickets = tickets.filter(
            Q(registration_number__icontains=search)
            | Q(title__icontains=search)
        )
    if status:
        tickets = tickets.filter(status=status)
    if priority:
        tickets = tickets.filter(priority=priority)
    tickets = Paginator(tickets.order_by('-created_at'), 20).get_page(
        request.GET.get('page')
    )
    overdue = SupportTicket.objects.filter(
        due_at__lt=timezone.now(),
        status__in=[
            SupportTicket.STATUS_NEW,
            SupportTicket.STATUS_OPEN,
            SupportTicket.STATUS_IN_PROGRESS,
            SupportTicket.STATUS_WAITING,
        ],
    )
    if is_support(request):
        overdue = overdue.filter(Q(assignee=request.user) | Q(assignee__isnull=True))
    return render(request, 'support/support_staff.html', {
        'page_title': 'Панель технической поддержки',
        'active_nav': 'support_staff',
        'tickets': tickets,
        'overdue_count': overdue.count(),
        'status_choices': SupportTicket.STATUS_CHOICES,
        'priority_choices': SupportTicket.PRIORITY_CHOICES,
    })


@login_required
def support_assign(request, pk):
    ticket = get_object_or_404(SupportTicket, pk=pk)
    if not (is_support(request) or is_support_admin(request)):
        raise PermissionDenied
    if request.method != 'POST':
        raise PermissionDenied
    if is_support(request) and ticket.assignee_id not in (None, request.user.id):
        raise PermissionDenied
    assignee_id = request.POST.get('assignee')
    if assignee_id:
        if not is_support_admin(request):
            raise PermissionDenied
        assignee = get_object_or_404(
            User.objects.select_related('profile'),
            pk=assignee_id,
            profile__role='support',
        )
    else:
        if not is_support(request):
            raise PermissionDenied
        assignee = request.user
    ticket.assignee = assignee
    ticket.save(update_fields=['assignee', 'updated_at'])
    log_ticket_event(
        ticket,
        request.user,
        'Назначение сотрудника',
        f'Обращение назначено: {assignee.get_full_name() or assignee.username}.',
    )
    notify_user(
        assignee,
        ticket,
        f'Вам назначено обращение {ticket.registration_number}',
    )
    messages.success(request, 'Обращение назначено.')
    return redirect('support_detail', pk=ticket.pk)


@login_required
def support_send(request, pk):
    ticket = get_object_or_404(SupportTicket, pk=pk)
    if not can_manage_ticket(request, ticket) and ticket.author_id != request.user.id:
        raise PermissionDenied
    if request.method != 'POST':
        raise PermissionDenied
    if ticket.status == SupportTicket.STATUS_CLOSED:
        return JsonResponse({'error': 'Закрытое обращение нельзя продолжить.'}, status=400)
    text = request.POST.get('text', '').strip()
    files = request.FILES.getlist('attachments')
    if not text and not files:
        return JsonResponse({'error': 'Введите сообщение или прикрепите файл.'}, status=400)
    if len(files) > 5:
        return JsonResponse({'error': 'Можно прикрепить не более 5 файлов.'}, status=400)
    sent_recently = SupportMessage.objects.filter(
        author=request.user,
        created_at__gte=timezone.now() - timedelta(minutes=1),
    ).count()
    if sent_recently >= 30:
        return JsonResponse(
            {'error': 'Слишком много сообщений. Повторите отправку позже.'},
            status=429,
        )

    message = SupportMessage.objects.create(
        ticket=ticket,
        author=request.user,
        text=text,
    )
    try:
        for uploaded in files:
            SupportAttachment.objects.create(
                message=message,
                file=uploaded,
                original_name=uploaded.name,
            )
    except ValidationError as exc:
        message.delete()
        return JsonResponse({'error': '; '.join(exc.messages)}, status=400)

    if is_support(request) or is_support_admin(request):
        recipient = ticket.author
        notify_user(
            recipient,
            ticket,
            f'Новый ответ по обращению {ticket.registration_number}',
        )
        if ticket.status in (
            SupportTicket.STATUS_NEW,
            SupportTicket.STATUS_OPEN,
        ):
            ticket.status = SupportTicket.STATUS_IN_PROGRESS
            ticket.save(update_fields=['status', 'updated_at'])
    else:
        recipients = []
        if ticket.assignee_id:
            recipients.append(ticket.assignee)
        recipients.extend(
            User.objects.filter(profile__role='support').exclude(
                pk__in=[user.pk for user in recipients]
            )
        )
        for recipient in recipients:
            notify_user(
                recipient,
                ticket,
                f'Новое сообщение пользователя в обращении {ticket.registration_number}',
            )

    log_ticket_event(
        ticket,
        request.user,
        'Сообщение в обращении',
        text[:500] if text else 'Отправлено вложение.',
    )
    ticket.save(update_fields=['updated_at'])
    return JsonResponse({'ok': True, 'message_id': message.pk})


@login_required
def support_messages(request, pk):
    ticket = get_object_or_404(SupportTicket, pk=pk)
    if not can_access_ticket(request, ticket):
        raise PermissionDenied
    ticket.messages.filter(
        read_at__isnull=True,
    ).exclude(author=request.user).update(read_at=timezone.now())
    data = []
    for message in ticket.messages.select_related('author').prefetch_related('attachments'):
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
                    'url': reverse('support_attachment_download', args=[attachment.pk]),
                }
                for attachment in message.attachments.all()
            ],
        })
    return JsonResponse({
        'messages': data,
        'unread': ticket.messages.filter(
            read_at__isnull=True,
        ).exclude(author=request.user).count(),
    })


@login_required
def support_attachment_download(request, pk):
    attachment = get_object_or_404(
        SupportAttachment.objects.select_related(
            'message',
            'message__ticket',
            'message__ticket__author',
        ),
        pk=pk,
    )
    if not can_access_ticket(request, attachment.message.ticket):
        raise PermissionDenied
    return FileResponse(
        attachment.file.open('rb'),
        as_attachment=True,
        filename=attachment.original_name,
    )
