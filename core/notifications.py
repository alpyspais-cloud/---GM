from django.utils import timezone

from .models import Notification


ALLOWED_RECIPIENTS = (Notification,)


def create_notification(
    recipient,
    title,
    text,
    notification_type=Notification.TYPE_SYSTEM,
    route_name='',
    object_id=None,
    dedupe_key='',
):
    if not recipient or not getattr(recipient, 'is_active', True):
        return None
    if dedupe_key:
        existing = Notification.objects.filter(
            recipient=recipient,
            dedupe_key=dedupe_key,
        ).first()
        if existing:
            return existing
    return Notification.objects.create(
        recipient=recipient,
        title=title,
        text=text,
        notification_type=notification_type,
        route_name=route_name,
        object_id=object_id,
        dedupe_key=dedupe_key,
    )


def unread_count(user):
    return Notification.objects.filter(
        recipient=user,
        is_read=False,
    ).count()


def mark_read(notification, user):
    if notification.recipient_id != user.id:
        return False
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=['is_read', 'read_at'])
    return True
