from django.db import models
from django.contrib.auth.models import User


class Organization(models.Model):
    name = models.CharField(
        max_length=255,
        verbose_name="Название организации"
    )
    bin = models.CharField(
        max_length=12,
        unique=True,
        verbose_name="БИН"
    )
    address = models.TextField(
        blank=True,
        verbose_name="Адрес"
    )
    phone = models.CharField(
        max_length=30,
        blank=True,
        verbose_name="Телефон"
    )
    email = models.EmailField(
        blank=True,
        verbose_name="Электронная почта"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "Организация"
        verbose_name_plural = "Организации"


class UserProfile(models.Model):

    ROLE_CHOICES = [
        ('operator', 'Системный администратор'),
        ('org_admin', 'Администратор организации'),
        ('manager', 'Руководитель экспертной группы'),
        ('expert', 'Эксперт'),
        ('executor', 'Исполнитель'),
        ('director', 'Руководитель организации'),
        ('customer', 'Заказчик / проектировщик'),
        ('auditor', 'Аудитор'),
        ('support', 'Техническая поддержка'),
    ]

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='profile'
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='employees'
    )

    role = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES,
        default='expert'
    )

    phone = models.CharField(max_length=30, blank=True)

    iin = models.CharField(
        max_length=12,
        blank=True,
        default='',
        verbose_name='ИИН для входа через ЭЦП',
        help_text='12 цифр. Используется для сопоставления сертификата ЭЦП с учётной записью.',
    )

    def __str__(self):
        return f"{self.user.username} — {self.get_role_display()}"