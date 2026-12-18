from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from applications.models import Application
from contracts.models import Contract
from counterparties.models import Customer, Executor


class WorkExecution(models.Model):
    STATUS_WAITING = 'waiting'
    STATUS_IN_PROGRESS = 'in_progress'
    STATUS_PAUSED = 'paused'
    STATUS_REVIEW = 'review'
    STATUS_SENT = 'sent'
    STATUS_ACCEPTED = 'accepted'
    STATUS_COMPLETED = 'completed'

    STATUS_CHOICES = [
        (STATUS_WAITING, 'Ожидает начала'),
        (STATUS_IN_PROGRESS, 'В работе'),
        (STATUS_PAUSED, 'Приостановлено'),
        (STATUS_REVIEW, 'На проверке'),
        (STATUS_SENT, 'Передано заказчику'),
        (STATUS_ACCEPTED, 'Принято'),
        (STATUS_COMPLETED, 'Завершено'),
    ]

    ALLOWED_TRANSITIONS = {
        STATUS_WAITING: {STATUS_IN_PROGRESS},
        STATUS_IN_PROGRESS: {STATUS_PAUSED, STATUS_REVIEW, STATUS_SENT},
        STATUS_PAUSED: {STATUS_IN_PROGRESS, STATUS_REVIEW},
        STATUS_REVIEW: {STATUS_IN_PROGRESS, STATUS_SENT},
        STATUS_SENT: {STATUS_ACCEPTED, STATUS_IN_PROGRESS},
        STATUS_ACCEPTED: {STATUS_COMPLETED},
        STATUS_COMPLETED: set(),
    }

    application = models.ForeignKey(
        Application,
        on_delete=models.PROTECT,
        related_name='work_executions',
    )
    contract = models.ForeignKey(
        Contract,
        on_delete=models.PROTECT,
        related_name='work_executions',
    )
    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name='work_executions',
        editable=False,
    )
    executor = models.ForeignKey(
        Executor,
        on_delete=models.PROTECT,
        related_name='work_executions',
        editable=False,
    )
    registration_number = models.CharField(
        max_length=50,
        unique=True,
        editable=False,
    )
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    start_date = models.DateField(null=True, blank=True)
    planned_end_date = models.DateField(null=True, blank=True)
    actual_end_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_WAITING,
    )
    progress = models.PositiveSmallIntegerField(default=0)
    responsible = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='responsible_work_executions',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def generate_registration_number(self):
        year = timezone.localdate().year
        sequence = WorkExecution.objects.filter(created_at__year=year).count() + 1
        while True:
            number = f'НЦИС-Р-{year}-{sequence:05d}'
            if not WorkExecution.objects.filter(registration_number=number).exists():
                return number
            sequence += 1

    def clean(self):
        super().clean()
        if self.pk:
            old_status = WorkExecution.objects.filter(pk=self.pk).values_list(
                'status', flat=True
            ).first()
            if old_status and old_status != self.status:
                allowed = self.ALLOWED_TRANSITIONS.get(old_status, set())
                if self.status not in allowed:
                    raise ValidationError(
                        f'Недопустимый переход выполнения работ: '
                        f'{old_status} → {self.status}.'
                    )
        if self.status == self.STATUS_COMPLETED:
            if self.progress != 100:
                raise ValidationError({
                    'status': 'Завершить выполнение можно только при прогрессе 100%.',
                })
            if not self.actual_end_date:
                raise ValidationError({
                    'actual_end_date': 'Для завершения требуется фактическая дата завершения.',
                })
        if not self.title.strip():
            raise ValidationError({'title': 'Название обязательно.'})
        if self.progress < 0 or self.progress > 100:
            raise ValidationError({'progress': 'Процент выполнения должен быть от 0 до 100.'})
        if self.contract_id and self.application_id:
            if self.contract.application_id != self.application_id:
                raise ValidationError({
                    'contract': 'Договор должен относиться к той же заявке.',
                })
        if self.application_id:
            if self.application.customer_id != self.contract.customer_id:
                raise ValidationError({
                    'application': 'Заказчик выполнения не совпадает с договором.',
                })
            if self.application.executor_id != self.contract.executor_id:
                raise ValidationError({
                    'application': 'Исполнитель выполнения не совпадает с договором.',
                })

    def save(self, *args, **kwargs):
        if self.application_id:
            self.customer_id = self.application.customer_id
        if self.contract_id:
            self.executor_id = self.contract.executor_id
            if not self.customer_id:
                self.customer_id = self.contract.customer_id
        if not self.registration_number:
            self.registration_number = self.generate_registration_number()
        if self.pk:
            old_status = WorkExecution.objects.filter(pk=self.pk).values_list(
                'status', flat=True
            ).first()
            if old_status and old_status != self.status:
                if self.status not in self.ALLOWED_TRANSITIONS.get(old_status, set()):
                    raise ValidationError(
                        f'Недопустимый переход выполнения работ: '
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
        verbose_name = 'Выполнение работ'
        verbose_name_plural = 'Выполнение работ'


class WorkExecutionEvent(models.Model):
    execution = models.ForeignKey(
        WorkExecution,
        on_delete=models.CASCADE,
        related_name='events',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='work_execution_events',
    )
    action = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


WORK_ATTACHMENT_EXTENSIONS = {
    '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.jpg', '.jpeg', '.png', '.txt',
}
WORK_ATTACHMENT_MIME_TYPES = {
    'application/pdf',
    'application/msword',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'application/vnd.ms-excel',
    'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'image/jpeg',
    'image/png',
    'text/plain',
}
MAX_WORK_ATTACHMENT_SIZE = 25 * 1024 * 1024


class WorkExecutionAttachment(models.Model):
    execution = models.ForeignKey(
        WorkExecution,
        on_delete=models.CASCADE,
        related_name='attachments',
    )
    file = models.FileField(upload_to='work-results/')
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='work_execution_attachments',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        from core.upload_security import validate_uploaded_file

        if self.file:
            validate_uploaded_file(
                self.file,
                allowed_extensions=WORK_ATTACHMENT_EXTENSIONS,
                allowed_mime_types=WORK_ATTACHMENT_MIME_TYPES,
                max_size=MAX_WORK_ATTACHMENT_SIZE,
                size_message='Размер файла не должен превышать 25 МБ.',
                extension_message=(
                    'Разрешены PDF, DOC/DOCX, XLS/XLSX, TXT и изображения JPG/PNG.'
                ),
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Результат выполнения работ'
        verbose_name_plural = 'Результаты выполнения работ'


class WorkCompletionAct(models.Model):
    STATUS_DRAFT = 'draft'
    STATUS_FORMED = 'formed'
    STATUS_REVIEW = 'review'
    STATUS_CHANGES_REQUIRED = 'changes_required'
    STATUS_AWAITING_CUSTOMER = 'awaiting_customer'
    STATUS_AWAITING_EXECUTOR = 'awaiting_executor'
    STATUS_AWAITING_ECP = 'awaiting_ecp'
    STATUS_SIGNED = 'signed'
    STATUS_COMPLETED = 'completed'
    STATUS_REJECTED = 'rejected'

    STATUS_CHOICES = [
        (STATUS_DRAFT, 'Черновик'),
        (STATUS_FORMED, 'Сформирован'),
        (STATUS_REVIEW, 'На проверке заказчика'),
        (STATUS_CHANGES_REQUIRED, 'Возвращён на доработку'),
        (STATUS_AWAITING_CUSTOMER, 'Ожидает подписи заказчика'),
        (STATUS_AWAITING_EXECUTOR, 'Ожидает подписи исполнителя'),
        (STATUS_AWAITING_ECP, 'Ожидает интеграции ЭЦП'),
        (STATUS_SIGNED, 'Подписан сторонами'),
        (STATUS_COMPLETED, 'Завершён'),
        (STATUS_REJECTED, 'Отклонён'),
    ]

    ALLOWED_TRANSITIONS = {
        STATUS_DRAFT: {STATUS_FORMED, STATUS_REJECTED},
        STATUS_FORMED: {STATUS_REVIEW, STATUS_CHANGES_REQUIRED, STATUS_AWAITING_CUSTOMER, STATUS_AWAITING_ECP, STATUS_REJECTED},
        STATUS_REVIEW: {STATUS_CHANGES_REQUIRED, STATUS_AWAITING_CUSTOMER, STATUS_AWAITING_ECP, STATUS_REJECTED},
        STATUS_CHANGES_REQUIRED: {STATUS_DRAFT, STATUS_REJECTED},
        STATUS_AWAITING_CUSTOMER: {STATUS_AWAITING_EXECUTOR, STATUS_AWAITING_ECP, STATUS_CHANGES_REQUIRED, STATUS_REJECTED},
        STATUS_AWAITING_EXECUTOR: {STATUS_SIGNED, STATUS_AWAITING_ECP, STATUS_CHANGES_REQUIRED, STATUS_REJECTED},
        STATUS_AWAITING_ECP: {STATUS_REJECTED},
        STATUS_SIGNED: {STATUS_COMPLETED},
        STATUS_COMPLETED: set(),
        STATUS_REJECTED: set(),
    }

    execution = models.OneToOneField(
        WorkExecution,
        on_delete=models.PROTECT,
        related_name='act',
    )
    application = models.ForeignKey(
        Application,
        on_delete=models.PROTECT,
        related_name='completion_acts',
    )
    contract = models.ForeignKey(
        Contract,
        on_delete=models.PROTECT,
        related_name='completion_acts',
    )
    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name='completion_acts',
        editable=False,
    )
    executor = models.ForeignKey(
        Executor,
        on_delete=models.PROTECT,
        related_name='completion_acts',
        editable=False,
    )
    registration_number = models.CharField(
        max_length=60,
        unique=True,
        editable=False,
    )
    formed_at = models.DateTimeField(auto_now_add=True)
    work_date = models.DateField(null=True, blank=True)
    description = models.TextField()
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    comment = models.TextField(blank=True)
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
    )
    created_document = models.FileField(
        upload_to='acts/',
        null=True,
        blank=True,
    )
    customer_signed_at = models.DateTimeField(null=True, blank=True)
    executor_signed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def generate_registration_number(self):
        year = timezone.localdate().year
        sequence = WorkCompletionAct.objects.filter(formed_at__year=year).count() + 1
        while True:
            number = f'НЦИС-АВР-{year}-{sequence:05d}'
            if not WorkCompletionAct.objects.filter(registration_number=number).exists():
                return number
            sequence += 1

    def clean(self):
        super().clean()
        if self.pk:
            old_status = WorkCompletionAct.objects.filter(pk=self.pk).values_list(
                'status', flat=True
            ).first()
            if old_status and old_status != self.status:
                allowed = self.ALLOWED_TRANSITIONS.get(old_status, set())
                if self.status not in allowed:
                    raise ValidationError(
                        f'Недопустимый переход АВР: {old_status} → {self.status}.'
                    )
        if self.status == self.STATUS_SIGNED:
            if not self.customer_signed_at or not self.executor_signed_at:
                raise ValidationError({
                    'status': 'Статус «Подписан сторонами» требует подтверждённых подписей обеих сторон.',
                })
        if not self.description.strip():
            raise ValidationError({'description': 'Описание выполненных работ обязательно.'})
        if self.amount < 0:
            raise ValidationError({'amount': 'Сумма акта не может быть отрицательной.'})
        if self.contract_id and self.amount > self.contract.amount:
            raise ValidationError({
                'amount': 'Сумма акта не может превышать стоимость договора.',
            })
        if self.execution_id:
            if self.application_id != self.execution.application_id:
                raise ValidationError({
                    'application': 'Заявка акта должна совпадать с выполнением работ.',
                })
            if self.contract_id != self.execution.contract_id:
                raise ValidationError({
                    'contract': 'Договор акта должен совпадать с выполнением работ.',
                })

    def save(self, *args, **kwargs):
        if self.execution_id:
            self.application_id = self.execution.application_id
            self.contract_id = self.execution.contract_id
            self.customer_id = self.execution.customer_id
            self.executor_id = self.execution.executor_id
        if not self.registration_number:
            self.registration_number = self.generate_registration_number()
        if self.pk:
            old_status = WorkCompletionAct.objects.filter(pk=self.pk).values_list(
                'status', flat=True
            ).first()
            if old_status and old_status != self.status:
                if self.status not in self.ALLOWED_TRANSITIONS.get(old_status, set()):
                    raise ValidationError(
                        f'Недопустимый переход АВР: {old_status} → {self.status}.'
                    )
        self.full_clean()
        super().save(*args, **kwargs)

    def transition_allowed(self, new_status):
        return new_status in self.ALLOWED_TRANSITIONS.get(self.status, set())

    def __str__(self):
        return f'{self.registration_number}'

    class Meta:
        ordering = ['-formed_at']
        verbose_name = 'Акт выполненных работ'
        verbose_name_plural = 'Акты выполненных работ'
