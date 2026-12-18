import os
import uuid
import hashlib

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType

from expertise.models import ExpertiseCase
from projects.models import Project


MAX_DOCUMENT_SIZE = 10 * 1024 * 1024
ALLOWED_DOCUMENT_EXTENSIONS = {
    '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.jpg', '.jpeg', '.png',
}
ALLOWED_DOCUMENT_MIME_TYPES = {
    'application/pdf',
    'application/msword',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/vnd.ms-excel',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'image/jpeg',
    'image/png',
}


def document_upload_path(instance, filename):
    return f'documents/{instance.project_id}/{uuid.uuid4().hex}_{filename}'


class Document(models.Model):
    TYPE_CHOICES = [
        ('application', 'Заявки'),
        ('contract', 'Договоры'),
        ('completion_act', 'Акты выполненных работ'),
        ('expert_document', 'Экспертные документы'),
        ('conclusion', 'Заключения'),
        ('project', 'Проектная документация'),
        ('source', 'Исходные материалы'),
        ('remark_answer', 'Ответы на замечания'),
        ('intermediate', 'Промежуточные документы'),
        ('additional', 'Дополнительные материалы'),
    ]
    STATUS_DRAFT = 'draft'
    STATUS_FORMED = 'formed'
    STATUS_AWAITING_APPROVAL = 'awaiting_approval'
    STATUS_AWAITING_SIGNING = 'awaiting_signing'
    STATUS_SIGNED = 'signed'
    STATUS_REJECTED = 'rejected'
    STATUS_CHECK_ERROR = 'check_error'
    STATUS_CHOICES = [
        (STATUS_DRAFT, 'Черновик'),
        (STATUS_FORMED, 'Сформирован'),
        (STATUS_AWAITING_APPROVAL, 'Ожидает согласования'),
        (STATUS_AWAITING_SIGNING, 'Ожидает подписания'),
        (STATUS_SIGNED, 'Подписан'),
        (STATUS_REJECTED, 'Отклонён'),
        (STATUS_CHECK_ERROR, 'Ошибка проверки'),
    ]

    title = models.CharField(max_length=255, verbose_name='Название')
    document_number = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='Номер документа',
    )
    document_type = models.CharField(
        max_length=30,
        choices=TYPE_CHOICES,
        verbose_name='Тип документа',
    )
    description = models.TextField(blank=True, verbose_name='Описание')
    file = models.FileField(
        upload_to=document_upload_path,
        verbose_name='Файл',
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.PROTECT,
        related_name='documents',
        verbose_name='Проект',
        null=True,
        blank=True,
    )
    expertise_case = models.ForeignKey(
        ExpertiseCase,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='documents',
        verbose_name='Экспертное дело',
    )
    application = models.ForeignKey(
        'applications.Application',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='documents',
        verbose_name='Заявка',
    )
    contract = models.ForeignKey(
        'contracts.Contract',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='documents',
        verbose_name='Договор',
    )
    work_execution = models.ForeignKey(
        'workflows.WorkExecution',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='documents',
        verbose_name='Выполнение работ',
    )
    completion_act = models.ForeignKey(
        'workflows.WorkCompletionAct',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='documents',
        verbose_name='Акт выполненных работ',
    )
    conclusion = models.ForeignKey(
        'documents.Conclusion',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='documents',
        verbose_name='Экспертное заключение',
    )
    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    object_id = models.PositiveIntegerField(null=True, blank=True)
    linked_object = GenericForeignKey('content_type', 'object_id')
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
        verbose_name='Статус',
    )
    version = models.PositiveIntegerField(default=1, verbose_name='Версия')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Дата изменения')
    signature_verification = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='Результат проверки подписи',
    )
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='uploaded_documents',
        verbose_name='Автор загрузки',
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        if self.file:
            from core.upload_security import validate_uploaded_file

            validate_uploaded_file(
                self.file,
                allowed_extensions=ALLOWED_DOCUMENT_EXTENSIONS,
                allowed_mime_types=ALLOWED_DOCUMENT_MIME_TYPES,
                max_size=MAX_DOCUMENT_SIZE,
                size_message='Размер файла не должен превышать 10 МБ.',
                extension_message=(
                    'Разрешены PDF, DOC/DOCX, XLS/XLSX и изображения JPG/PNG.'
                ),
                signature_message=(
                    'Содержимое файла не соответствует его формату.'
                ),
            )
        if (
            self.expertise_case_id
            and self.project_id
            and self.expertise_case.project_id != self.project_id
        ):
            raise ValidationError(
                'Экспертное дело должно относиться к выбранному проекту.'
            )
        if (
            self.application_id
            and self.project_id
            and self.application.project_id
            and self.application.project_id != self.project_id
        ):
            raise ValidationError(
                'Документ должен относиться к проекту связанной заявки.'
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.document_number or self.title

    class Meta:
        ordering = ['-uploaded_at']
        verbose_name = 'Документ'
        verbose_name_plural = 'Документы'


class Conclusion(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Черновик'),
        ('review', 'На проверке'),
        ('awaiting_signature', 'Ожидает подписания'),
        ('signed', 'Подписано'),
        ('published', 'Опубликовано'),
        ('cancelled', 'Отменено'),
    ]
    RESULT_CHOICES = [
        ('positive', 'Положительное заключение'),
        ('negative', 'Отрицательное заключение'),
        ('revision', 'Требуется доработка'),
    ]

    registration_number = models.CharField(
        max_length=100,
        unique=True,
        verbose_name='Регистрационный номер',
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.PROTECT,
        related_name='conclusions',
        verbose_name='Проект',
    )
    expertise_case = models.OneToOneField(
        ExpertiseCase,
        on_delete=models.PROTECT,
        related_name='conclusion',
        verbose_name='Экспертное дело',
    )
    review_result = models.TextField(verbose_name='Результаты рассмотрения')
    final_result = models.CharField(
        max_length=20,
        choices=RESULT_CHOICES,
        verbose_name='Итоговый вывод',
    )
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default='draft',
        verbose_name='Статус',
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='created_conclusions',
        verbose_name='Автор формирования',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        if self.expertise_case_id and self.project_id:
            if self.expertise_case.project_id != self.project_id:
                raise ValidationError(
                    'Заключение должно относиться к проекту своего экспертного дела.'
                )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.registration_number} — {self.project.name}'

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Экспертное заключение'
        verbose_name_plural = 'Экспертные заключения'


class DocumentStatusHistory(models.Model):
    document = models.ForeignKey(
        Document,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='status_history',
    )
    conclusion = models.ForeignKey(
        Conclusion,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name='status_history',
    )
    status = models.CharField(max_length=50)
    changed_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='document_status_changes',
    )
    changed_at = models.DateTimeField(auto_now_add=True)
    comment = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ['-changed_at']


class DocumentTemplate(models.Model):
    TEMPLATE_APPLICATION = 'application'
    TEMPLATE_CONTRACT = 'contract'
    TEMPLATE_ACT = 'completion_act'
    TEMPLATE_LETTER = 'letter'
    TEMPLATE_CONCLUSION = 'conclusion'
    TEMPLATE_CHOICES = [
        (TEMPLATE_APPLICATION, 'Заявка'),
        (TEMPLATE_CONTRACT, 'Договор'),
        (TEMPLATE_ACT, 'Акт выполненных работ'),
        (TEMPLATE_LETTER, 'Сопроводительное письмо'),
        (TEMPLATE_CONCLUSION, 'Экспертное заключение'),
    ]
    template_type = models.CharField(
        max_length=30,
        choices=TEMPLATE_CHOICES,
        unique=True,
    )
    name = models.CharField(max_length=255)
    content = models.TextField(
        help_text='Допустимые переменные: {{ document_number }}, {{ document_date }} и другие.',
    )
    variables = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = 'Шаблон документа'
        verbose_name_plural = 'Шаблоны документов'


class DocumentVersion(models.Model):
    document = models.ForeignKey(
        Document,
        on_delete=models.CASCADE,
        related_name='versions',
    )
    version_number = models.PositiveIntegerField()
    file = models.FileField(upload_to='document-versions/')
    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='document_versions',
    )
    reason = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sha256 = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ['-version_number']
        unique_together = ('document', 'version_number')
        verbose_name = 'Версия документа'
        verbose_name_plural = 'Версии документов'


class DocumentSignature(models.Model):
    STATUS_NOT_REQUIRED = 'not_required'
    STATUS_AWAITING = 'awaiting'
    STATUS_STARTED = 'started'
    STATUS_SIGNED = 'signed'
    STATUS_CHECK_ERROR = 'check_error'
    STATUS_REJECTED = 'rejected'
    STATUS_REPEAT_REQUIRED = 'repeat_required'
    STATUS_CHOICES = [
        (STATUS_NOT_REQUIRED, 'Не требует подписи'),
        (STATUS_AWAITING, 'Ожидает подписания'),
        (STATUS_STARTED, 'Подписание начато'),
        (STATUS_SIGNED, 'Подписан'),
        (STATUS_CHECK_ERROR, 'Ошибка проверки'),
        (STATUS_REJECTED, 'Отклонён'),
        (STATUS_REPEAT_REQUIRED, 'Требуется повторное подписание'),
    ]

    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.PROTECT,
        related_name='document_signatures',
    )
    object_id = models.PositiveIntegerField()
    target = GenericForeignKey('content_type', 'object_id')
    attachment = models.ForeignKey(
        'EDSAttachment',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='sign_operations',
        verbose_name='Вложенный файл',
    )
    signer = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='document_signatures',
        null=True,
        blank=True,
    )
    document_version = models.PositiveIntegerField(default=1)
    document_hash = models.CharField(max_length=64)
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_AWAITING,
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    signed_at = models.DateTimeField(null=True, blank=True)
    certificate_subject = models.TextField(blank=True)
    certificate_iin_bin = models.CharField(max_length=12, blank=True)
    certificate_serial = models.CharField(max_length=255, blank=True)
    certificate_valid_from = models.DateTimeField(null=True, blank=True)
    certificate_valid_to = models.DateTimeField(null=True, blank=True)
    signature_data = models.TextField(blank=True)
    verification_result = models.JSONField(default=dict, blank=True)
    failure_reason = models.TextField(blank=True)
    nonce = models.CharField(max_length=64, unique=True)
    consumed = models.BooleanField(default=False)

    class Meta:
        ordering = ['-requested_at']
        indexes = [
            models.Index(fields=['content_type', 'object_id', 'status']),
            models.Index(fields=['nonce', 'consumed']),
        ]


MAX_EDS_ATTACHMENT_SIZE = 25 * 1024 * 1024
ALLOWED_EDS_ATTACHMENT_EXTENSIONS = {
    '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.txt',
    '.jpg', '.jpeg', '.png',
}
ALLOWED_EDS_ATTACHMENT_MIME_TYPES = {
    'application/pdf',
    'application/msword',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/vnd.ms-excel',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'text/plain',
    'image/jpeg',
    'image/png',
}


def eds_attachment_upload_path(instance, filename):
    extension = os.path.splitext(filename or '')[1].lower()
    return f'eds_attachments/{uuid.uuid4().hex}{extension}'


class EDSAttachment(models.Model):
    """Файл стороны сделки (заказчика, исполнителя или владельца) в блоке ЭЦП."""

    SIDE_CUSTOMER = 'customer'
    SIDE_EXECUTOR = 'executor'
    SIDE_OWNER = 'owner'
    SIDE_CHOICES = [
        (SIDE_CUSTOMER, 'Заказчик'),
        (SIDE_EXECUTOR, 'Исполнитель'),
        (SIDE_OWNER, 'Владелец документа'),
    ]

    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.PROTECT,
        related_name='eds_attachments',
    )
    object_id = models.PositiveIntegerField()
    target = GenericForeignKey('content_type', 'object_id')
    signature = models.ForeignKey(
        'DocumentSignature',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='attachments',
    )
    side = models.CharField(max_length=20, choices=SIDE_CHOICES)
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='eds_attachments',
    )
    file = models.FileField(upload_to=eds_attachment_upload_path)
    original_name = models.CharField(max_length=255)
    comment = models.CharField(max_length=500, blank=True)
    size = models.PositiveIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['content_type', 'object_id']),
        ]

    def clean(self):
        super().clean()
        if self.file:
            from core.upload_security import validate_uploaded_file

            validate_uploaded_file(
                self.file,
                allowed_extensions=ALLOWED_EDS_ATTACHMENT_EXTENSIONS,
                allowed_mime_types=ALLOWED_EDS_ATTACHMENT_MIME_TYPES,
                max_size=MAX_EDS_ATTACHMENT_SIZE,
                size_message='Размер файла не должен превышать 25 МБ.',
                extension_message=(
                    'Разрешены PDF, DOC/DOCX, XLS/XLSX, TXT и изображения JPG/PNG.'
                ),
            )

    def __str__(self):
        return f'{self.get_side_display()}: {self.original_name}'


class SignatureAuditLog(models.Model):
    signature = models.ForeignKey(
        DocumentSignature,
        on_delete=models.CASCADE,
        related_name='audit_logs',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='signature_audit_logs',
    )
    action = models.CharField(max_length=100)
    result = models.CharField(max_length=30)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class EDSAuthChallenge(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='eds_auth_challenges',
    )
    nonce = models.CharField(max_length=64, unique=True)
    challenge_hash = models.CharField(max_length=64)
    certificate_iin_bin = models.CharField(max_length=12, blank=True)
    status = models.CharField(
        max_length=30,
        default='awaiting',
    )
    signature_data = models.TextField(blank=True)
    verification_result = models.JSONField(default=dict, blank=True)
    consumed = models.BooleanField(default=False)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
