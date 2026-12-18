from django.db import models
from django.utils import timezone

import uuid

from django.contrib.auth.models import User
from accounts.models import Organization


class Project(models.Model):

    STATUS_CHOICES = [
        ('draft', 'Черновик'),
        ('submitted', 'Подан'),
        ('review', 'На экспертизе'),
        ('revision', 'На доработке'),
        ('completed', 'Завершён'),
        ('rejected', 'Отклонён'),
    ]

    STAGE_CHOICES = [
        ('concept', 'Концепция'),
        ('design', 'Проектирование'),
        ('working', 'Рабочая документация'),
    ]

    NUMBER_PREFIX = 'П'

    uid = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
        unique=True
    )

    number = models.CharField(
        max_length=32,
        unique=True,
        blank=True,
        editable=False,
        verbose_name="Номер проекта",
        help_text="Присваивается автоматически: П-<год>-<порядковый номер>.",
    )

    name = models.CharField(
        max_length=255,
        verbose_name="Название проекта"
    )

    object_name = models.CharField(
        max_length=255,
        verbose_name="Объект строительства"
    )

    customer_name = models.CharField(
        max_length=255,
        verbose_name="Заказчик"
    )

    designer_name = models.CharField(
        max_length=255,
        verbose_name="Проектировщик"
    )

    location = models.CharField(
        max_length=255,
        verbose_name="Местоположение"
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name='projects'
    )

    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='created_projects'
    )

    stage = models.CharField(
        max_length=20,
        choices=STAGE_CHOICES,
        default='design'
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='draft'
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    description = models.TextField(blank=True)

    @classmethod
    def generate_number(cls, year=None):
        """Возвращает следующий свободный номер вида П-2026-0001."""
        year = year or timezone.localdate().year
        prefix = f'{cls.NUMBER_PREFIX}-{year}-'
        max_sequence = 0
        existing = cls.objects.filter(
            number__startswith=prefix,
        ).values_list('number', flat=True)
        for value in existing:
            try:
                sequence = int(value.rsplit('-', 1)[1])
            except (AttributeError, IndexError, ValueError):
                continue
            max_sequence = max(max_sequence, sequence)
        sequence = max_sequence + 1
        while True:
            candidate = f'{prefix}{sequence:04d}'
            if not cls.objects.filter(number=candidate).exists():
                return candidate
            sequence += 1

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = self.generate_number()
        super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.number} — {self.name}' if self.number else self.name

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Проект"
        verbose_name_plural = "Проекты"