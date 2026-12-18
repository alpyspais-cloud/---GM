from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from applications.models import Application
from counterparties.models import Customer, Executor


class Contract(models.Model):
    STATUS_DRAFT = 'draft'
    STATUS_PREPARED = 'prepared'
    STATUS_REVIEW = 'review'
    STATUS_CHANGES_REQUIRED = 'changes_required'
    STATUS_AWAITING_CUSTOMER = 'awaiting_customer'
    STATUS_AWAITING_EXECUTOR = 'awaiting_executor'
    STATUS_SIGNED = 'signed'
    STATUS_ACTIVE = 'active'
    STATUS_COMPLETED = 'completed'
    STATUS_TERMINATED = 'terminated'
    STATUS_REJECTED = 'rejected'

    STATUS_CHOICES = [
        (STATUS_DRAFT, 'Черновик'),
        (STATUS_PREPARED, 'Подготовлен'),
        (STATUS_REVIEW, 'На согласовании'),
        (STATUS_CHANGES_REQUIRED, 'Требует изменений'),
        (STATUS_AWAITING_CUSTOMER, 'Ожидает подписи заказчика'),
        (STATUS_AWAITING_EXECUTOR, 'Ожидает подписи исполнителя'),
        (STATUS_SIGNED, 'Подписан сторонами'),
        (STATUS_ACTIVE, 'Действует'),
        (STATUS_COMPLETED, 'Завершён'),
        (STATUS_TERMINATED, 'Расторгнут'),
        (STATUS_REJECTED, 'Отклонён'),
    ]

    ALLOWED_TRANSITIONS = {
        STATUS_DRAFT: {STATUS_PREPARED, STATUS_REJECTED},
        STATUS_PREPARED: {STATUS_REVIEW, STATUS_CHANGES_REQUIRED, STATUS_REJECTED},
        STATUS_REVIEW: {
            STATUS_CHANGES_REQUIRED,
            STATUS_AWAITING_CUSTOMER,
            STATUS_REJECTED,
        },
        STATUS_CHANGES_REQUIRED: {STATUS_PREPARED, STATUS_REJECTED},
        STATUS_AWAITING_CUSTOMER: {STATUS_AWAITING_EXECUTOR, STATUS_CHANGES_REQUIRED, STATUS_REJECTED},
        STATUS_AWAITING_EXECUTOR: {STATUS_SIGNED, STATUS_CHANGES_REQUIRED, STATUS_REJECTED},
        STATUS_SIGNED: {STATUS_ACTIVE, STATUS_TERMINATED},
        STATUS_ACTIVE: {STATUS_COMPLETED, STATUS_TERMINATED},
        STATUS_COMPLETED: set(),
        STATUS_TERMINATED: set(),
        STATUS_REJECTED: set(),
    }

    registration_number = models.CharField(
        max_length=60,
        unique=True,
        editable=False,
        verbose_name='Регистрационный номер договора',
    )
    application = models.OneToOneField(
        Application,
        on_delete=models.PROTECT,
        related_name='contract',
        verbose_name='Связанная заявка',
    )
    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name='contracts',
        editable=False,
        verbose_name='Заказчик',
    )
    executor = models.ForeignKey(
        Executor,
        on_delete=models.PROTECT,
        related_name='contracts',
        editable=False,
        verbose_name='Исполнитель',
    )
    conclusion_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='Дата заключения',
    )
    start_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='Дата начала действия',
    )
    end_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='Дата окончания действия',
    )
    subject = models.CharField(
        max_length=255,
        verbose_name='Предмет договора',
    )
    work_description = models.TextField(
        verbose_name='Описание работ',
    )
    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
        verbose_name='Стоимость договора',
    )
    currency = models.CharField(
        max_length=10,
        default='KZT',
        verbose_name='Валюта',
    )
    execution_term = models.CharField(
        max_length=255,
        blank=True,
        verbose_name='Срок выполнения',
    )
    additional_terms = models.TextField(
        blank=True,
        verbose_name='Дополнительные условия',
    )
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
        verbose_name='Статус',
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='created_contracts',
        verbose_name='Создатель',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def generate_registration_number(self):
        year = timezone.localdate().year
        sequence = Contract.objects.filter(created_at__year=year).count() + 1
        while True:
            number = f'НЦИС-Д-{year}-{sequence:05d}'
            if not Contract.objects.filter(registration_number=number).exists():
                return number
            sequence += 1

    def clean(self):
        super().clean()
        if self.pk:
            old_status = Contract.objects.filter(pk=self.pk).values_list(
                'status', flat=True
            ).first()
            if old_status and old_status != self.status:
                allowed = self.ALLOWED_TRANSITIONS.get(old_status, set())
                if self.status not in allowed:
                    raise ValidationError(
                        f'Недопустимый переход статуса договора: '
                        f'{old_status} → {self.status}.'
                    )
        if not self.application_id:
            raise ValidationError({'application': 'Необходимо указать заявку.'})
        if not self.application.executor_id:
            raise ValidationError({'application': 'В заявке должен быть назначен исполнитель.'})
        if self.customer_id and self.customer_id != self.application.customer_id:
            raise ValidationError({
                'customer': 'Заказчик договора должен совпадать с заказчиком заявки.',
            })
        if self.executor_id and self.executor_id != self.application.executor_id:
            raise ValidationError({
                'executor': 'Исполнитель договора должен совпадать с исполнителем заявки.',
            })
        if not self.subject.strip():
            raise ValidationError({'subject': 'Предмет договора обязателен.'})
        if not self.work_description.strip():
            raise ValidationError({'work_description': 'Описание работ обязательно.'})
        if self.amount < 0:
            raise ValidationError({'amount': 'Стоимость не может быть отрицательной.'})
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({'end_date': 'Дата окончания не может быть раньше даты начала.'})

    def save(self, *args, **kwargs):
        if self.application_id:
            self.customer_id = self.application.customer_id
            self.executor_id = self.application.executor_id
        if not self.registration_number:
            self.registration_number = self.generate_registration_number()
        if self.pk:
            old_status = Contract.objects.filter(pk=self.pk).values_list(
                'status', flat=True
            ).first()
            if old_status and old_status != self.status:
                allowed = self.ALLOWED_TRANSITIONS.get(old_status, set())
                if self.status not in allowed:
                    raise ValidationError(
                        f'Недопустимый переход статуса договора: {old_status} → {self.status}.'
                    )
        self.full_clean()
        super().save(*args, **kwargs)

    def transition_allowed(self, new_status):
        return new_status in self.ALLOWED_TRANSITIONS.get(self.status, set())

    def __str__(self):
        return f'{self.registration_number} — {self.subject}'

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Договор'
        verbose_name_plural = 'Договоры'


class ContractStatusHistory(models.Model):
    contract = models.ForeignKey(
        Contract,
        on_delete=models.CASCADE,
        related_name='status_history',
    )
    old_status = models.CharField(max_length=30, choices=Contract.STATUS_CHOICES)
    new_status = models.CharField(max_length=30, choices=Contract.STATUS_CHOICES)
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='contract_status_changes',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    description = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ['-created_at']


class ContractVersion(models.Model):
    contract = models.ForeignKey(
        Contract,
        on_delete=models.CASCADE,
        related_name='versions',
    )
    version_number = models.PositiveIntegerField(verbose_name='Номер версии')
    changed_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='contract_versions',
    )
    changed_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=500, verbose_name='Причина изменения')
    snapshot = models.FileField(
        upload_to='contracts/versions/',
        blank=True,
        null=True,
        verbose_name='Снимок документа',
    )
    snapshot_text = models.TextField(
        blank=True,
        verbose_name='Текстовое состояние версии',
    )

    class Meta:
        ordering = ['-version_number']
        constraints = [
            models.UniqueConstraint(
                fields=['contract', 'version_number'],
                name='unique_contract_version',
            )
        ]


class ContractSignature(models.Model):
    STATUS_NOT_SIGNED = 'not_signed'
    STATUS_AWAITING_ECP = 'awaiting_ecp'
    STATUS_SIGNED = 'signed'
    STATUS_VERIFICATION_ERROR = 'verification_error'

    STATUS_CHOICES = [
        (STATUS_NOT_SIGNED, 'Не подписан'),
        (STATUS_AWAITING_ECP, 'Ожидает интеграции ЭЦП'),
        (STATUS_SIGNED, 'Подписан'),
        (STATUS_VERIFICATION_ERROR, 'Ошибка проверки'),
    ]

    SIDE_CUSTOMER = 'customer'
    SIDE_EXECUTOR = 'executor'
    SIDE_CHOICES = [
        (SIDE_CUSTOMER, 'Заказчик'),
        (SIDE_EXECUTOR, 'Исполнитель'),
    ]

    contract = models.ForeignKey(
        Contract,
        on_delete=models.CASCADE,
        related_name='signatures',
    )
    side = models.CharField(max_length=20, choices=SIDE_CHOICES)
    signer = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='contract_signatures',
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_NOT_SIGNED,
    )
    requested_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    external_request_id = models.CharField(max_length=255, blank=True)
    certificate_subject = models.CharField(max_length=255, blank=True)
    verification_error = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['contract', 'side'],
                name='unique_contract_signature_side',
            )
        ]
