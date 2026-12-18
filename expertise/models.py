from django.db import models

# Create your models here.

from django.db import models
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from projects.models import Project


class ExpertiseCase(models.Model):
    """Экспертное дело по конкретному проекту."""

    STATUS_CHOICES = [
        ('new', 'Новое'),
        ('assignment', 'Назначение экспертов'),
        ('review', 'На рассмотрении'),
        ('revision', 'На доработке'),
        ('completed', 'Завершено'),
        ('cancelled', 'Отменено'),
    ]

    project = models.OneToOneField(
        Project,
        on_delete=models.PROTECT,
        related_name='expertise_case',
        verbose_name='Проект'
    )

    manager = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='managed_cases',
        verbose_name='Руководитель экспертной группы'
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='new',
        verbose_name='Статус дела'
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    deadline = models.DateField(
        null=True,
        blank=True,
        verbose_name='Срок завершения'
    )

    description = models.TextField(
        blank=True,
        verbose_name='Описание'
    )

    def __str__(self):
        return f"Экспертное дело №{self.id} — {self.project.name}"

    class Meta:
        verbose_name = 'Экспертное дело'
        verbose_name_plural = 'Экспертные дела'
        ordering = ['-created_at']


class ExpertAssignment(models.Model):
    """Назначение эксперта на раздел проекта."""

    SECTION_CHOICES = [
        ('architecture', 'Архитектурные решения'),
        ('construction', 'Конструктивные решения'),
        ('engineering', 'Инженерные системы'),
        ('fire_safety', 'Пожарная безопасность'),
        ('environment', 'Экология'),
        ('other', 'Другой раздел'),
    ]

    STATUS_CHOICES = [
        ('assigned', 'Назначен'),
        ('working', 'В работе'),
        ('submitted', 'Результат представлен'),
        ('completed', 'Проверка завершена'),
    ]

    case = models.ForeignKey(
        ExpertiseCase,
        on_delete=models.CASCADE,
        related_name='assignments',
        verbose_name='Экспертное дело'
    )

    expert = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='expert_assignments',
        verbose_name='Эксперт'
    )

    section = models.CharField(
        max_length=30,
        choices=SECTION_CHOICES,
        verbose_name='Раздел экспертизы'
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='assigned',
        verbose_name='Статус назначения'
    )

    assigned_at = models.DateTimeField(auto_now_add=True)

    deadline = models.DateField(
        null=True,
        blank=True,
        verbose_name='Срок проверки'
    )

    conflict_of_interest = models.BooleanField(
        default=False,
        verbose_name='Конфликт интересов'
    )

    def clean(self):
        if self.expert_id and hasattr(self.expert, 'profile') and self.case_id:
            profile = self.expert.profile
            if profile.role != 'expert':
                raise ValidationError(
                    'Назначать можно только пользователей с ролью эксперта.'
                )

            if profile.organization_id != self.case.project.organization_id:
                raise ValidationError(
                    'Эксперт должен принадлежать организации проекта.'
                )

        if self.conflict_of_interest:
            raise ValidationError(
                'Назначение запрещено: установлен конфликт интересов.'
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.expert.username} — {self.get_section_display()}"

    class Meta:
        verbose_name = 'Назначение эксперта'
        verbose_name_plural = 'Назначения экспертов'
        constraints = [
            models.UniqueConstraint(
                fields=['case', 'expert', 'section'],
                name='unique_expert_section_assignment'
            )
        ]


class Remark(models.Model):
    """Замечание эксперта к проектной документации."""

    STATUS_CHOICES = [
        ('prepared', 'Подготовлено'),
        ('sent', 'Направлено'),
        ('answered', 'Получен ответ'),
        ('accepted', 'Принято'),
        ('rejected', 'Не принято'),
        ('closed', 'Закрыто'),
    ]

    CATEGORY_CHOICES = [
        ('critical', 'Критическое'),
        ('major', 'Существенное'),
        ('minor', 'Незначительное'),
    ]

    assignment = models.ForeignKey(
        ExpertAssignment,
        on_delete=models.CASCADE,
        related_name='remarks',
        verbose_name='Назначение эксперта'
    )

    author = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='created_remarks',
        verbose_name='Автор замечания'
    )

    title = models.CharField(
        max_length=255,
        verbose_name='Название замечания'
    )

    description = models.TextField(
        verbose_name='Содержание замечания'
    )

    normative_basis = models.TextField(
        blank=True,
        verbose_name='Нормативное основание'
    )

    category = models.CharField(
        max_length=20,
        choices=CATEGORY_CHOICES,
        default='minor',
        verbose_name='Категория'
    )

    document_reference = models.CharField(
        max_length=255,
        blank=True,
        verbose_name='Файл / лист / узел'
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='prepared',
        verbose_name='Статус'
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title

    class Meta:
        verbose_name = 'Замечание'
        verbose_name_plural = 'Замечания'
        ordering = ['-created_at']


class RemarkResponse(models.Model):
    """Ответ проектировщика на замечание."""

    remark = models.ForeignKey(
        Remark,
        on_delete=models.CASCADE,
        related_name='responses',
        verbose_name='Замечание'
    )

    author = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='remark_responses',
        verbose_name='Автор ответа'
    )

    response_text = models.TextField(
        verbose_name='Текст ответа'
    )

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Ответ на замечание №{self.remark_id}"

    class Meta:
        verbose_name = 'Ответ на замечание'
        verbose_name_plural = 'Ответы на замечания'
        ordering = ['created_at']


class ActionLog(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='expertise_actions',
        verbose_name='Пользователь'
    )
    action = models.CharField(max_length=255, verbose_name='Действие')
    created_at = models.DateTimeField(auto_now_add=True)
    content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        verbose_name='Тип объекта'
    )
    object_id = models.PositiveIntegerField(verbose_name='ID объекта')
    content_object = GenericForeignKey('content_type', 'object_id')

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Журнал действия'
        verbose_name_plural = 'Журнал действий'
