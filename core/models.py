from django.contrib.auth.models import User
from django.db import models
from django.urls import NoReverseMatch, reverse


class Notification(models.Model):
    TYPE_APPLICATION = 'application'
    TYPE_CONTRACT = 'contract'
    TYPE_WORK = 'work'
    TYPE_ACT = 'act'
    TYPE_MESSAGE = 'message'
    TYPE_SUPPORT = 'support'
    TYPE_EXPERTISE = 'expertise'
    TYPE_DOCUMENT = 'document'
    TYPE_SYSTEM = 'system'
    TYPE_CHOICES = [
        (TYPE_APPLICATION, 'Заявки'),
        (TYPE_CONTRACT, 'Договоры'),
        (TYPE_WORK, 'Выполнение работ'),
        (TYPE_ACT, 'Акты выполненных работ'),
        (TYPE_MESSAGE, 'Сообщения'),
        (TYPE_SUPPORT, 'Техническая поддержка'),
        (TYPE_EXPERTISE, 'Экспертные дела'),
        (TYPE_DOCUMENT, 'Документы'),
        (TYPE_SYSTEM, 'Системные'),
    ]

    recipient = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    title = models.CharField(max_length=255)
    text = models.TextField()
    notification_type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        default=TYPE_SYSTEM,
    )
    route_name = models.CharField(max_length=100, blank=True)
    object_id = models.PositiveIntegerField(null=True, blank=True)
    dedupe_key = models.CharField(max_length=200, blank=True)
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def get_absolute_url(self):
        if not self.route_name:
            return '/notifications/'
        if self.route_name not in {
            'application_detail',
            'contract_detail',
            'execution_detail',
            'act_detail',
            'expertise_detail',
            'assignment_detail',
            'remark_detail',
            'document_detail',
            'support_detail',
            'chat_messages',
        }:
            return '/notifications/'
        try:
            if self.object_id is not None:
                if self.route_name == 'chat_messages':
                    return reverse(self.route_name, args=[self.object_id])
                return reverse(self.route_name, args=[self.object_id])
        except NoReverseMatch:
            return '/notifications/'
        return '/notifications/'

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['recipient', 'is_read', '-created_at']),
            models.Index(fields=['notification_type', '-created_at']),
        ]
