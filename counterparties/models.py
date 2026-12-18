import re

from django.core.exceptions import ValidationError
from django.db import models
from django.contrib.auth.models import User


class Counterparty(models.Model):
    PARTY_PHYSICAL = 'physical'
    PARTY_LEGAL = 'legal'
    PARTY_TYPE_CHOICES = [
        (PARTY_PHYSICAL, 'Физическое лицо'),
        (PARTY_LEGAL, 'Юридическое лицо'),
    ]

    party_type = models.CharField(
        max_length=10,
        choices=PARTY_TYPE_CHOICES,
        verbose_name='Тип лица',
    )
    full_name = models.CharField(
        max_length=255,
        verbose_name='ФИО',
        blank=True,
        help_text='Заполняется для физического лица.',
    )
    organization_name = models.CharField(
        max_length=255,
        verbose_name='Полное наименование',
        blank=True,
        help_text='Заполняется для юридического лица.',
    )
    iin_bin = models.CharField(
        max_length=12,
        unique=True,
        verbose_name='ИИН / БИН',
    )
    phone = models.CharField(
        max_length=30,
        blank=True,
        verbose_name='Контактный телефон',
    )
    email = models.EmailField(
        blank=True,
        verbose_name='Электронная почта',
    )
    address = models.TextField(
        blank=True,
        verbose_name='Адрес',
    )
    legal_address = models.TextField(
        blank=True,
        verbose_name='Юридический адрес',
    )
    representative = models.CharField(
        max_length=255,
        blank=True,
        verbose_name='Представитель',
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name='Активен',
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Дата регистрации',
    )
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        super().clean()
        if not re.fullmatch(r'\d{12}', self.iin_bin or ''):
            raise ValidationError({
                'iin_bin': 'ИИН или БИН должен содержать ровно 12 цифр.',
            })
        if self.party_type == self.PARTY_PHYSICAL:
            if not self.full_name.strip():
                raise ValidationError({
                    'full_name': 'Для физического лица необходимо указать ФИО.',
                })
            if self.organization_name:
                raise ValidationError({
                    'organization_name': 'Для физического лица наименование не используется.',
                })
            if self.representative:
                raise ValidationError({
                    'representative': 'Представитель указывается только для юридического лица.',
                })
        elif self.party_type == self.PARTY_LEGAL:
            if not self.organization_name.strip():
                raise ValidationError({
                    'organization_name': 'Для юридического лица необходимо указать наименование.',
                })
            if self.full_name:
                raise ValidationError({
                    'full_name': 'Для юридического лица ФИО не используется.',
                })
        else:
            raise ValidationError({
                'party_type': 'Выберите тип лица.',
            })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.full_name or self.organization_name

    @property
    def display_identifier(self):
        return self.iin_bin

    def __str__(self):
        return f'{self.display_name} ({self.iin_bin})'

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Контрагент'
        verbose_name_plural = 'Контрагенты'


class Customer(models.Model):
    counterparty = models.OneToOneField(
        Counterparty,
        on_delete=models.PROTECT,
        related_name='customer',
        verbose_name='Контрагент',
    )
    user = models.OneToOneField(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='customer_profile',
        verbose_name='Пользователь заказчика',
    )

    def __str__(self):
        return f'Заказчик: {self.counterparty.display_name}'

    class Meta:
        verbose_name = 'Заказчик'
        verbose_name_plural = 'Заказчики'


class ExecutorSpecialization(models.Model):
    name = models.CharField(
        max_length=255,
        unique=True,
        verbose_name='Специализация',
    )
    description = models.TextField(
        blank=True,
        verbose_name='Описание',
    )
    is_active = models.BooleanField(
        default=True,
        verbose_name='Активна',
    )

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['name']
        verbose_name = 'Специализация исполнителя'
        verbose_name_plural = 'Специализации исполнителей'


class Executor(models.Model):
    counterparty = models.OneToOneField(
        Counterparty,
        on_delete=models.PROTECT,
        related_name='executor',
        verbose_name='Контрагент',
    )
    user = models.OneToOneField(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='executor_profile',
        verbose_name='Пользователь исполнителя',
    )
    specializations = models.ManyToManyField(
        ExecutorSpecialization,
        blank=True,
        related_name='executors',
        verbose_name='Специализации',
    )
    description = models.TextField(
        blank=True,
        verbose_name='Описание деятельности',
    )

    def __str__(self):
        return f'Исполнитель: {self.counterparty.display_name}'

    class Meta:
        verbose_name = 'Исполнитель'
        verbose_name_plural = 'Исполнители'
