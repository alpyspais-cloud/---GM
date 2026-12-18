import mimetypes
import os
import uuid

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from applications.models import (
    CHAT_ALLOWED_EXTENSIONS,
    CHAT_ALLOWED_MIME_TYPES,
    MAX_CHAT_ATTACHMENT_SIZE,
)


class SupportTicket(models.Model):
    CATEGORY_ACCOUNT = 'account'
    CATEGORY_APPLICATION = 'application'
    CATEGORY_DOCUMENT = 'document'
    CATEGORY_TECHNICAL = 'technical'
    CATEGORY_OTHER = 'other'
    CATEGORY_CHOICES = [
        (CATEGORY_ACCOUNT, 'Учётная запись'),
        (CATEGORY_APPLICATION, 'Заявки и договоры'),
        (CATEGORY_DOCUMENT, 'Документы'),
        (CATEGORY_TECHNICAL, 'Техническая проблема'),
        (CATEGORY_OTHER, 'Другое'),
    ]

    PRIORITY_LOW = 'low'
    PRIORITY_NORMAL = 'normal'
    PRIORITY_HIGH = 'high'
    PRIORITY_CRITICAL = 'critical'
    PRIORITY_CHOICES = [
        (PRIORITY_LOW, 'Низкий'),
        (PRIORITY_NORMAL, 'Обычный'),
        (PRIORITY_HIGH, 'Высокий'),
        (PRIORITY_CRITICAL, 'Критический'),
    ]

    STATUS_NEW = 'new'
    STATUS_OPEN = 'open'
    STATUS_IN_PROGRESS = 'in_progress'
    STATUS_WAITING = 'waiting'
    STATUS_RESOLVED = 'resolved'
    STATUS_CLOSED = 'closed'
    STATUS_CHOICES = [
        (STATUS_NEW, 'Новое'),
        (STATUS_OPEN, 'Открыто'),
        (STATUS_IN_PROGRESS, 'В работе'),
        (STATUS_WAITING, 'Ожидает ответа пользователя'),
        (STATUS_RESOLVED, 'Решено'),
        (STATUS_CLOSED, 'Закрыто'),
    ]
    ALLOWED_TRANSITIONS = {
        STATUS_NEW: {STATUS_OPEN, STATUS_IN_PROGRESS, STATUS_CLOSED},
        STATUS_OPEN: {STATUS_IN_PROGRESS, STATUS_WAITING, STATUS_RESOLVED, STATUS_CLOSED},
        STATUS_IN_PROGRESS: {STATUS_WAITING, STATUS_RESOLVED, STATUS_CLOSED},
        STATUS_WAITING: {STATUS_OPEN, STATUS_IN_PROGRESS, STATUS_RESOLVED, STATUS_CLOSED},
        STATUS_RESOLVED: {STATUS_CLOSED, STATUS_OPEN, STATUS_IN_PROGRESS},
        STATUS_CLOSED: set(),
    }

    registration_number = models.CharField(max_length=50, unique=True, editable=False)
    title = models.CharField(max_length=255)
    description = models.TextField()
    author = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='support_tickets',
    )
    assignee = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='assigned_support_tickets',
    )
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES)
    priority = models.CharField(
        max_length=20,
        choices=PRIORITY_CHOICES,
        default=PRIORITY_NORMAL,
    )
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_NEW,
    )
    due_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    def generate_registration_number(self):
        year = timezone.localdate().year
        count = SupportTicket.objects.filter(created_at__year=year).count() + 1
        while True:
            number = f'SUP-{year}-{count:06d}'
            if not SupportTicket.objects.filter(registration_number=number).exists():
                return number
            count += 1

    def clean(self):
        super().clean()
        if not self.title.strip():
            raise ValidationError({'title': 'Заголовок обращения обязателен.'})
        if not self.description.strip():
            raise ValidationError({'description': 'Описание проблемы обязательно.'})
        if self.pk:
            old_status = SupportTicket.objects.filter(pk=self.pk).values_list(
                'status', flat=True
            ).first()
            if old_status and old_status != self.status:
                if self.status not in self.ALLOWED_TRANSITIONS.get(old_status, set()):
                    raise ValidationError(
                        f'Недопустимый переход статуса обращения: '
                        f'{old_status} → {self.status}.'
                    )

    def save(self, *args, **kwargs):
        if not self.registration_number:
            self.registration_number = self.generate_registration_number()
        if self.status == self.STATUS_CLOSED and not self.closed_at:
            self.closed_at = timezone.now()
        if self.pk:
            old_status = SupportTicket.objects.filter(pk=self.pk).values_list(
                'status', flat=True
            ).first()
            if old_status and old_status != self.status:
                if self.status not in self.ALLOWED_TRANSITIONS.get(old_status, set()):
                    raise ValidationError(
                        f'Недопустимый переход статуса обращения: '
                        f'{old_status} → {self.status}.'
                    )
        self.full_clean()
        super().save(*args, **kwargs)

    def transition_allowed(self, new_status):
        return new_status in self.ALLOWED_TRANSITIONS.get(self.status, set())

    def __str__(self):
        return f'{self.registration_number} — {self.title}'

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Обращение поддержки'
        verbose_name_plural = 'Обращения поддержки'


class SupportTicketEvent(models.Model):
    ticket = models.ForeignKey(
        SupportTicket,
        on_delete=models.CASCADE,
        related_name='events',
    )
    user = models.ForeignKey(User, on_delete=models.PROTECT)
    action = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']


class SupportMessage(models.Model):
    ticket = models.ForeignKey(
        SupportTicket,
        on_delete=models.CASCADE,
        related_name='messages',
    )
    author = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='support_messages',
    )
    text = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['ticket', 'created_at']),
            models.Index(fields=['ticket', 'author', 'read_at']),
        ]

    def clean(self):
        super().clean()
        if self.pk and not self.text.strip() and not self.attachments.exists():
            raise ValidationError({'text': 'Сообщение не может быть пустым.'})


def support_attachment_upload_path(instance, filename):
    safe_name = os.path.basename(filename).strip()
    return f'support/{instance.message.ticket_id}/{uuid.uuid4().hex}_{safe_name}'


class SupportAttachment(models.Model):
    message = models.ForeignKey(
        SupportMessage,
        on_delete=models.CASCADE,
        related_name='attachments',
    )
    file = models.FileField(upload_to=support_attachment_upload_path)
    original_name = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=100, blank=True)
    size = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        if not self.file:
            raise ValidationError({'file': 'Файл вложения обязателен.'})
        if self.file.size > MAX_CHAT_ATTACHMENT_SIZE:
            raise ValidationError({'file': 'Размер вложения не должен превышать 25 МБ.'})
        extension = os.path.splitext(self.original_name)[1].lower()
        if extension not in CHAT_ALLOWED_EXTENSIONS:
            raise ValidationError({'file': 'Недопустимый формат вложения.'})
        guessed = mimetypes.guess_type(self.original_name)[0]
        browser = getattr(self.file, 'content_type', '') or ''
        mime_type = guessed or browser
        if mime_type not in CHAT_ALLOWED_MIME_TYPES:
            raise ValidationError({'file': 'Недопустимый MIME-тип вложения.'})

        signature = b''
        try:
            self.file.open('rb')
            signature = self.file.read(16)
            self.file.seek(0)
        except Exception:
            raise ValidationError({'file': 'Не удалось проверить файл.'})
        valid_signatures = {
            '.jpg': signature.startswith(b'\xff\xd8\xff'),
            '.jpeg': signature.startswith(b'\xff\xd8\xff'),
            '.png': signature.startswith(b'\x89PNG\r\n\x1a\n'),
            '.gif': signature.startswith((b'GIF87a', b'GIF89a')),
            '.pdf': signature.startswith(b'%PDF-'),
            '.webp': signature.startswith(b'RIFF') and b'WEBP' in signature,
            '.mp4': b'ftyp' in signature,
            '.webm': signature.startswith(b'\x1a\x45\xdf\xa3'),
            '.doc': signature.startswith(b'\xd0\xcf\x11\xe0'),
            '.docx': signature.startswith(b'PK'),
            '.xls': signature.startswith(b'\xd0\xcf\x11\xe0'),
            '.xlsx': signature.startswith(b'PK'),
            '.txt': True,
        }
        if not valid_signatures.get(extension, False):
            raise ValidationError({'file': 'Содержимое файла не соответствует формату.'})

    def save(self, *args, **kwargs):
        self.original_name = os.path.basename(
            self.original_name or getattr(self.file, 'name', '')
        )
        self.size = self.file.size
        guessed = mimetypes.guess_type(self.original_name)[0]
        self.mime_type = guessed or getattr(self.file, 'content_type', '')
        self.full_clean()
        super().save(*args, **kwargs)


