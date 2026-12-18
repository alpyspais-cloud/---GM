import mimetypes
import os
import uuid

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models, transaction, IntegrityError
from django.utils import timezone

from accounts.models import Organization
from counterparties.models import Customer, Executor
from expertise.models import ExpertiseCase
from projects.models import Project


class Application(models.Model):
    STATUS_DRAFT = 'draft'
    STATUS_SUBMITTED = 'submitted'
    STATUS_REVIEW = 'review'
    STATUS_WAITING_CONTRACT = 'waiting_contract'
    STATUS_CONTRACT_SIGNED = 'contract_signed'
    STATUS_IN_PROGRESS = 'in_progress'
    STATUS_ACCEPTANCE = 'acceptance'
    STATUS_COMPLETED = 'completed'
    STATUS_REJECTED = 'rejected'
    STATUS_CANCELLED = 'cancelled'

    STATUS_CHOICES = [
        (STATUS_DRAFT, 'Черновик'),
        (STATUS_SUBMITTED, 'Отправлена'),
        (STATUS_REVIEW, 'На рассмотрении'),
        (STATUS_WAITING_CONTRACT, 'Ожидает договора'),
        (STATUS_CONTRACT_SIGNED, 'Договор подписан'),
        (STATUS_IN_PROGRESS, 'В работе'),
        (STATUS_ACCEPTANCE, 'Ожидает приёмки'),
        (STATUS_COMPLETED, 'Завершена'),
        (STATUS_REJECTED, 'Отклонена'),
        (STATUS_CANCELLED, 'Отменена'),
    ]

    ALLOWED_TRANSITIONS = {
        STATUS_DRAFT: {STATUS_SUBMITTED, STATUS_CANCELLED},
        STATUS_SUBMITTED: {STATUS_REVIEW, STATUS_REJECTED, STATUS_CANCELLED},
        STATUS_REVIEW: {STATUS_WAITING_CONTRACT, STATUS_REJECTED, STATUS_CANCELLED},
        STATUS_WAITING_CONTRACT: {STATUS_CONTRACT_SIGNED, STATUS_CANCELLED},
        STATUS_CONTRACT_SIGNED: {STATUS_IN_PROGRESS, STATUS_CANCELLED},
        STATUS_IN_PROGRESS: {STATUS_ACCEPTANCE, STATUS_CANCELLED},
        STATUS_ACCEPTANCE: {STATUS_COMPLETED, STATUS_CANCELLED},
        STATUS_COMPLETED: set(),
        STATUS_REJECTED: set(),
        STATUS_CANCELLED: set(),
    }

    registration_number = models.CharField(
        max_length=40,
        unique=True,
        editable=False,
        verbose_name='Регистрационный номер',
    )
    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name='applications',
        verbose_name='Заказчик',
    )
    executor = models.ForeignKey(
        Executor,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='applications',
        verbose_name='Исполнитель',
    )
    title = models.CharField(max_length=255, verbose_name='Название заявки')
    description = models.TextField(verbose_name='Описание работ')
    service_type = models.CharField(max_length=255, verbose_name='Тип услуги')
    object_name = models.CharField(max_length=255, verbose_name='Объект экспертизы')
    object_address = models.CharField(
        max_length=255,
        blank=True,
        verbose_name='Адрес объекта',
    )
    desired_deadline = models.DateField(
        null=True,
        blank=True,
        verbose_name='Желаемый срок выполнения',
    )
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
        verbose_name='Текущий статус',
    )
    comment = models.TextField(blank=True, verbose_name='Комментарий')
    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='created_applications',
        verbose_name='Создатель заявки',
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='applications',
        verbose_name='Организация',
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='applications',
        verbose_name='Проект',
    )
    expertise_case = models.ForeignKey(
        ExpertiseCase,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='applications',
        verbose_name='Экспертное дело',
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Дата создания')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Дата изменения')

    def generate_registration_number(self):
        year = timezone.localdate().year
        existing = Application.objects.filter(
            registration_number__startswith=f'НЦИС-З-{year}-'
        ).values_list('registration_number', flat=True)
        sequence = 1
        sequences = []
        for number in existing:
            suffix = number.rsplit('-', 1)[-1]
            if suffix.isdigit():
                sequences.append(int(suffix))
        if sequences:
            sequence = max(sequences) + 1
        while True:
            number = f'НЦИС-З-{year}-{sequence:05d}'
            if not Application.objects.filter(registration_number=number).exists():
                return number
            sequence += 1

    def save(self, *args, **kwargs):
        if not self.registration_number:
            for _ in range(20):
                self.registration_number = self.generate_registration_number()
                try:
                    with transaction.atomic():
                        return self._save_application(*args, **kwargs)
                except IntegrityError:
                    self.registration_number = ''
            raise IntegrityError('Не удалось создать уникальный номер заявки.')
        return self._save_application(*args, **kwargs)

    def _save_application(self, *args, **kwargs):
        if self.pk:
            old_status = Application.objects.filter(pk=self.pk).values_list(
                'status', flat=True
            ).first()
            if old_status and old_status != self.status:
                allowed = self.ALLOWED_TRANSITIONS.get(old_status, set())
                if self.status not in allowed:
                    raise ValidationError(
                        f'Недопустимый переход статуса: {old_status} → {self.status}.'
                    )
        super().save(*args, **kwargs)

    def transition_allowed(self, new_status):
        return new_status in self.ALLOWED_TRANSITIONS.get(self.status, set())

    def clean(self):
        super().clean()
        if not self.title.strip():
            raise ValidationError({'title': 'Название заявки обязательно.'})
        if not self.description.strip():
            raise ValidationError({'description': 'Описание работ обязательно.'})
        if not self.service_type.strip():
            raise ValidationError({'service_type': 'Тип услуги обязателен.'})
        if not self.object_name.strip():
            raise ValidationError({'object_name': 'Объект экспертизы обязателен.'})
        if self.expertise_case_id and self.project_id:
            if self.expertise_case.project_id != self.project_id:
                raise ValidationError({
                    'expertise_case': 'Экспертное дело должно относиться к связанному проекту.',
                })

    def __str__(self):
        return f'{self.registration_number} — {self.title}'

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Заявка'
        verbose_name_plural = 'Заявки'


class ApplicationStatusHistory(models.Model):
    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name='status_history',
    )
    old_status = models.CharField(
        max_length=30,
        choices=Application.STATUS_CHOICES,
    )
    new_status = models.CharField(
        max_length=30,
        choices=Application.STATUS_CHOICES,
    )
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='application_status_changes',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    description = models.CharField(max_length=500, blank=True)


class ApplicationEvent(models.Model):
    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name='events',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='application_events',
    )
    action = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class ApplicationComment(models.Model):
    application = models.ForeignKey(
        Application,
        on_delete=models.CASCADE,
        related_name='comments',
    )
    author = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='application_comments',
    )
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']


def chat_attachment_upload_path(instance, filename):
    safe_name = os.path.basename(filename).strip()
    return f'chat/{instance.message.conversation.application_id}/{uuid.uuid4().hex}_{safe_name}'


class Conversation(models.Model):
    application = models.OneToOneField(
        Application,
        on_delete=models.PROTECT,
        related_name='conversation',
        verbose_name='Заявка',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        verbose_name = 'Переписка заявки'
        verbose_name_plural = 'Переписки заявок'

    def __str__(self):
        return f'Чат заявки {self.application.registration_number}'


class Message(models.Model):
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name='messages',
    )
    author = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='chat_messages',
    )
    text = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['conversation', 'created_at']),
            models.Index(fields=['conversation', 'author', 'read_at']),
        ]

    def clean(self):
        super().clean()
        if self.pk and not self.text.strip() and not self.attachments.exists():
            raise ValidationError({'text': 'Сообщение не может быть пустым.'})


MAX_CHAT_ATTACHMENT_SIZE = 25 * 1024 * 1024
CHAT_ALLOWED_EXTENSIONS = {
    '.jpg', '.jpeg', '.png', '.gif', '.webp',
    '.mp4', '.webm',
    '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.txt',
}
CHAT_ALLOWED_MIME_TYPES = {
    'image/jpeg', 'image/png', 'image/gif', 'image/webp',
    'video/mp4', 'video/webm',
    'application/pdf',
    'application/msword',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/vnd.ms-excel',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'text/plain',
}


class MessageAttachment(models.Model):
    message = models.ForeignKey(
        Message,
        on_delete=models.CASCADE,
        related_name='attachments',
    )
    file = models.FileField(upload_to=chat_attachment_upload_path)
    original_name = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=100, blank=True)
    size = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        if not self.file:
            raise ValidationError({'file': 'Файл вложения обязателен.'})
        if self.file.size > MAX_CHAT_ATTACHMENT_SIZE:
            raise ValidationError({
                'file': 'Размер вложения не должен превышать 25 МБ.',
            })
        extension = os.path.splitext(self.original_name)[1].lower()
        if extension not in CHAT_ALLOWED_EXTENSIONS:
            raise ValidationError({
                'file': 'Недопустимый формат вложения.',
            })
        guessed_mime = mimetypes.guess_type(self.original_name)[0]
        browser_mime = getattr(self.file, 'content_type', '') or ''
        mime_type = guessed_mime or browser_mime
        if mime_type not in CHAT_ALLOWED_MIME_TYPES:
            raise ValidationError({
                'file': 'Недопустимый MIME-тип вложения.',
            })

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
            raise ValidationError({
                'file': 'Содержимое файла не соответствует его формату.',
            })

    def save(self, *args, **kwargs):
        if self.file:
            self.original_name = os.path.basename(
                self.original_name or getattr(self.file, 'name', '')
            )
            self.size = self.file.size
            guessed = mimetypes.guess_type(self.original_name)[0]
            self.mime_type = guessed or getattr(self.file, 'content_type', '')
        self.full_clean()
        super().save(*args, **kwargs)
