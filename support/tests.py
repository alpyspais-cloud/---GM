from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from accounts.models import Organization, UserProfile
from applications.models import Conversation, Message
from applications.models import Application
from counterparties.models import Counterparty, Customer, Executor

from .models import (
    SupportAttachment,
    SupportMessage,
    SupportTicket,
)


class SupportSystemTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Support organization',
            bin='900900900900',
        )
        self.user = User.objects.create_user('support_user', password='test')
        self.foreign_user = User.objects.create_user('support_foreign', password='test')
        self.staff = User.objects.create_user('support_staff', password='test')
        self.staff2 = User.objects.create_user('support_staff2', password='test')
        self.admin = User.objects.create_superuser(
            'support_admin',
            'admin@example.com',
            'test',
        )
        UserProfile.objects.create(
            user=self.user,
            organization=self.organization,
            role='customer',
        )
        UserProfile.objects.create(
            user=self.foreign_user,
            organization=self.organization,
            role='customer',
        )
        UserProfile.objects.create(
            user=self.staff,
            organization=self.organization,
            role='support',
        )
        UserProfile.objects.create(
            user=self.staff2,
            organization=self.organization,
            role='support',
        )

    def create_ticket(self, author=None):
        return SupportTicket.objects.create(
            title='Ошибка входа',
            description='Не удаётся войти в личный кабинет',
            author=author or self.user,
            category=SupportTicket.CATEGORY_ACCOUNT,
            priority=SupportTicket.PRIORITY_NORMAL,
        )

    def test_user_can_create_and_view_own_ticket(self):
        self.client.login(username='support_user', password='test')
        response = self.client.post('/support/create/', {
            'title': 'Не загружается документ',
            'description': 'Документ зависает при загрузке',
            'category': SupportTicket.CATEGORY_DOCUMENT,
            'priority': SupportTicket.PRIORITY_HIGH,
        })
        self.assertEqual(response.status_code, 302)
        ticket = SupportTicket.objects.get(title='Не загружается документ')
        self.assertTrue(ticket.registration_number.startswith('SUP-'))
        detail = self.client.get(f'/support/{ticket.pk}/')
        self.assertEqual(detail.status_code, 200)

    def test_user_cannot_view_foreign_ticket(self):
        own = self.create_ticket()
        foreign = self.create_ticket(author=self.foreign_user)
        foreign.title = 'Чужое обращение'
        foreign.save(update_fields=['title'])
        self.client.login(username='support_user', password='test')
        own_response = self.client.get(f'/support/{own.pk}/')
        foreign_response = self.client.get(f'/support/{foreign.pk}/')
        self.assertEqual(own_response.status_code, 200)
        self.assertEqual(foreign_response.status_code, 403)

    def test_user_can_message_own_ticket(self):
        ticket = self.create_ticket()
        self.client.login(username='support_user', password='test')
        response = self.client.post(
            f'/support/{ticket.pk}/send/',
            {'text': 'Добавляю подробности'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            SupportMessage.objects.filter(
                ticket=ticket,
                author=self.user,
                text='Добавляю подробности',
            ).exists()
        )

    def test_support_staff_can_reply_and_assign(self):
        ticket = self.create_ticket()
        self.client.login(username='support_staff', password='test')
        reply = self.client.post(
            f'/support/{ticket.pk}/send/',
            {'text': 'Ответ поддержки'},
        )
        assign = self.client.post(
            f'/support/{ticket.pk}/assign/',
            {},
        )
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(assign.status_code, 302)
        ticket.refresh_from_db()
        self.assertEqual(ticket.assignee, self.staff)

    def test_support_cannot_reassign_assigned_ticket_to_another_support(self):
        ticket = self.create_ticket()
        ticket.assignee = self.staff2
        ticket.save(update_fields=['assignee'])
        self.client.login(username='support_staff', password='test')
        response = self.client.post(
            f'/support/{ticket.pk}/assign/',
            {'assignee': self.staff.pk},
        )
        self.assertEqual(response.status_code, 403)

    def test_support_attachment_download_is_authorized(self):
        ticket = self.create_ticket()
        message = SupportMessage.objects.create(
            ticket=ticket,
            author=self.user,
            text='Скриншот',
        )
        attachment = SupportAttachment.objects.create(
            message=message,
            file=SimpleUploadedFile(
                'screen.pdf',
                b'%PDF-1.4 support',
                content_type='application/pdf',
            ),
            original_name='screen.pdf',
        )
        self.client.login(username='support_staff', password='test')
        allowed = self.client.get(
            f'/support/attachments/{attachment.pk}/download/'
        )
        self.assertEqual(allowed.status_code, 200)
        self.client.login(username='support_foreign', password='test')
        forbidden = self.client.get(
            f'/support/attachments/{attachment.pk}/download/'
        )
        self.assertEqual(forbidden.status_code, 403)

    def test_invalid_attachment_is_rejected(self):
        ticket = self.create_ticket()
        self.client.login(username='support_user', password='test')
        response = self.client.post(
            f'/support/{ticket.pk}/send/',
            {
                'text': 'Файл',
                'attachments': SimpleUploadedFile(
                    'danger.exe',
                    b'MZ-test',
                    content_type='application/octet-stream',
                ),
            },
        )
        self.assertEqual(response.status_code, 400)

    def test_status_transition_and_read_status(self):
        ticket = self.create_ticket()
        ticket.assignee = self.staff
        ticket.save(update_fields=['assignee'])
        message = SupportMessage.objects.create(
            ticket=ticket,
            author=self.user,
            text='Сообщение пользователя',
        )
        self.client.login(username='support_staff', password='test')
        self.client.post(
            f'/support/{ticket.pk}/',
            {
                'status_submit': '1',
                'status': SupportTicket.STATUS_IN_PROGRESS,
            },
        )
        self.client.get(f'/support/{ticket.pk}/messages/')
        ticket.refresh_from_db()
        message.refresh_from_db()
        self.assertEqual(ticket.status, SupportTicket.STATUS_IN_PROGRESS)
        self.assertIsNotNone(message.read_at)

    def test_ticket_number_is_unique(self):
        first = self.create_ticket()
        second = self.create_ticket(author=self.foreign_user)
        self.assertNotEqual(
            first.registration_number,
            second.registration_number,
        )
        self.assertEqual(SupportTicket.objects.count(), 2)

    def test_support_cannot_access_application_chat(self):
        customer_cp = Counterparty.objects.create(
            party_type='legal',
            organization_name='Customer',
            iin_bin='911911911911',
        )
        executor_cp = Counterparty.objects.create(
            party_type='legal',
            organization_name='Executor',
            iin_bin='922922922922',
        )
        customer = Customer.objects.create(
            counterparty=customer_cp,
            user=self.user,
        )
        executor = Executor.objects.create(
            counterparty=executor_cp,
            user=self.foreign_user,
        )
        application = Application.objects.create(
            customer=customer,
            executor=executor,
            title='Private application',
            description='Private',
            service_type='Architecture',
            object_name='Object',
            status=Application.STATUS_IN_PROGRESS,
            created_by=self.user,
            organization=self.organization,
        )
        conversation = Conversation.objects.create(application=application)
        Message.objects.create(
            conversation=conversation,
            author=self.user,
            text='Private application chat',
        )
        self.client.login(username='support_staff', password='test')
        chat_detail = self.client.get(f'/applications/{application.pk}/')
        chat_messages = self.client.get(
            f'/applications/{application.pk}/chat/messages/'
        )
        self.assertEqual(chat_detail.status_code, 403)
        self.assertEqual(chat_messages.status_code, 403)
