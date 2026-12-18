from django.db import models

# Create your models here.
import uuid

from django.db import models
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

    uid = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
        unique=True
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

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Проект"
        verbose_name_plural = "Проекты"