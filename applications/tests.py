from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from accounts.models import Organization, UserProfile
from counterparties.models import (
    Counterparty,
    Customer,
    Executor,
    ExecutorSpecialization,
)
from .models import (
    Application,
    ApplicationStatusHistory,
    Conversation,
    Message,
    MessageAttachment,
)


class ApplicationWorkflowTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Организация заявок',
            bin='810810810810',
        )
        self.manager = User.objects.create_user('application_manager', password='test')
        self.customer_user = User.objects.create_user('application_customer', password='test')
        self.executor_user = User.objects.create_user('application_executor', password='test')
        self.foreign_customer_user = User.objects.create_user('application_foreign', password='test')

        UserProfile.objects.create(
            user=self.manager,
            organization=self.organization,
            role='manager',
        )
        UserProfile.objects.create(
            user=self.customer_user,
            organization=self.organization,
            role='customer',
        )
        UserProfile.objects.create(
            user=self.executor_user,
            organization=self.organization,
            role='executor',
        )
        UserProfile.objects.create(
            user=self.foreign_customer_user,
            organization=self.organization,
            role='customer',
        )

        customer_counterparty = Counterparty.objects.create(
            party_type=Counterparty.PARTY_LEGAL,
            organization_name='Демо Заказчик',
            iin_bin='820820820820',
        )
        self.customer = Customer.objects.create(
            counterparty=customer_counterparty,
            user=self.customer_user,
        )

        foreign_counterparty = Counterparty.objects.create(
            party_type=Counterparty.PARTY_PHYSICAL,
            full_name='Другой заказчик',
            iin_bin='830830830830',
        )
        self.foreign_customer = Customer.objects.create(
            counterparty=foreign_counterparty,
            user=self.foreign_customer_user,
        )

        executor_counterparty = Counterparty.objects.create(
            party_type=Counterparty.PARTY_LEGAL,
            organization_name='Демо Исполнитель',
            iin_bin='840840840840',
        )
        self.executor = Executor.objects.create(
            counterparty=executor_counterparty,
            user=self.executor_user,
            description='Исполнительные работы',
        )
        specialization = ExecutorSpecialization.objects.create(
            name='Архитектура',
        )
        self.executor.specializations.add(specialization)

    def create_application(self, customer=None, executor=None, status='draft'):
        return Application.objects.create(
            customer=customer or self.customer,
            executor=executor,
            title='Тестовая заявка',
            description='Описание тестовых работ',
            service_type='Архитектура',
            object_name='Демо объект',
            object_address='Демо адрес',
            status=status,
            created_by=self.manager,
            organization=self.organization,
        )

    def test_create_application_and_registration_number(self):
        application = self.create_application()
        self.assertTrue(application.registration_number.startswith('НЦИС-З-'))
        self.assertEqual(application.status, Application.STATUS_DRAFT)
        self.assertEqual(application.created_by, self.manager)

    def test_customer_create_application_is_forced_to_own_customer(self):
        self.client.login(username='application_customer', password='test')
        response = self.client.post('/applications/create/', {
            'customer': self.foreign_customer.pk,
            'title': 'Заявка заказчика',
            'description': 'Описание работ',
            'service_type': 'Архитектура',
            'object_name': 'Объект',
            'object_address': 'Адрес',
            'desired_deadline': '',
            'comment': '',
            'project': '',
            'expertise_case': '',
        })
        self.assertEqual(response.status_code, 302)
        application = Application.objects.get(title='Заявка заказчика')
        self.assertEqual(application.customer, self.customer)

    def test_invalid_status_transition_is_rejected(self):
        application = self.create_application(status=Application.STATUS_DRAFT)
        application.status = Application.STATUS_COMPLETED
        with self.assertRaises(ValidationError):
            application.save()

    def test_allowed_status_transition_creates_history(self):
        application = self.create_application(status=Application.STATUS_DRAFT)
        self.client.login(username='application_manager', password='test')
        response = self.client.post(
            f'/applications/{application.pk}/',
            {
                'status_submit': '1',
                'status': Application.STATUS_SUBMITTED,
                'description': 'Заявка отправлена',
            },
        )
        self.assertEqual(response.status_code, 302)
        application.refresh_from_db()
        self.assertEqual(application.status, Application.STATUS_SUBMITTED)
        self.assertTrue(ApplicationStatusHistory.objects.filter(
            application=application,
            new_status=Application.STATUS_SUBMITTED,
        ).exists())

    def test_assignment_requires_active_matching_executor(self):
        application = self.create_application(status=Application.STATUS_REVIEW)
        self.executor.counterparty.is_active = False
        self.executor.counterparty.save(update_fields=['is_active'])
        self.client.login(username='application_manager', password='test')
        response = self.client.post(
            f'/applications/{application.pk}/',
            {
                'assignment_submit': '1',
                'executor': self.executor.pk,
            },
        )
        self.assertEqual(response.status_code, 200)
        application.refresh_from_db()
        self.assertIsNone(application.executor)

    def test_customer_isolation(self):
        own = self.create_application(customer=self.customer)
        foreign = self.create_application(customer=self.foreign_customer)
        foreign.title = 'Чужая заявка'
        foreign.save(update_fields=['title'])
        self.client.login(username='application_customer', password='test')
        own_response = self.client.get(f'/applications/{own.pk}/')
        foreign_response = self.client.get(f'/applications/{foreign.pk}/')
        self.assertEqual(own_response.status_code, 200)
        self.assertEqual(foreign_response.status_code, 403)

    def test_executor_can_only_see_assigned_application(self):
        assigned = self.create_application(
            executor=self.executor,
            status=Application.STATUS_IN_PROGRESS,
        )
        foreign = self.create_application(
            customer=self.foreign_customer,
            status=Application.STATUS_IN_PROGRESS,
        )
        self.client.login(username='application_executor', password='test')
        own_response = self.client.get(f'/applications/{assigned.pk}/')
        foreign_response = self.client.get(f'/applications/{foreign.pk}/')
        self.assertEqual(own_response.status_code, 200)
        self.assertEqual(foreign_response.status_code, 403)

    def test_search_and_status_filter(self):
        application = self.create_application()
        application.title = 'Поисковая заявка'
        application.save(update_fields=['title'])
        self.client.login(username='application_manager', password='test')
        response = self.client.get('/applications/', {
            'q': 'Поисковая',
            'status': Application.STATUS_DRAFT,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Поисковая заявка')

    def test_comment_creates_application_event(self):
        application = self.create_application()
        self.client.login(username='application_manager', password='test')
        response = self.client.post(
            f'/applications/{application.pk}/',
            {
                'comment_submit': '1',
                'text': 'Тестовый комментарий',
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(application.events.filter(action='Комментарий').exists())

    def test_customer_can_send_message_in_own_chat(self):
        application = self.create_application(
            customer=self.customer,
            executor=self.executor,
            status=Application.STATUS_IN_PROGRESS,
        )
        self.client.login(username='application_customer', password='test')
        response = self.client.post(
            f'/applications/{application.pk}/chat/send/',
            {'text': 'Сообщение заказчика'},
        )
        self.assertEqual(response.status_code, 200)
        conversation = Conversation.objects.get(application=application)
        message = conversation.messages.get()
        self.assertEqual(message.author, self.customer_user)

    def test_customer_cannot_send_to_foreign_chat(self):
        application = self.create_application(
            customer=self.foreign_customer,
            executor=self.executor,
            status=Application.STATUS_IN_PROGRESS,
        )
        self.client.login(username='application_customer', password='test')
        response = self.client.post(
            f'/applications/{application.pk}/chat/send/',
            {'text': 'Чужое сообщение'},
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Conversation.objects.filter(application=application).exists())

    def test_executor_can_only_send_to_assigned_chat(self):
        assigned = self.create_application(
            customer=self.customer,
            executor=self.executor,
            status=Application.STATUS_IN_PROGRESS,
        )
        foreign = self.create_application(
            customer=self.foreign_customer,
            executor=None,
            status=Application.STATUS_IN_PROGRESS,
        )
        self.client.login(username='application_executor', password='test')
        own = self.client.post(
            f'/applications/{assigned.pk}/chat/send/',
            {'text': 'Ответ исполнителя'},
        )
        other = self.client.post(
            f'/applications/{foreign.pk}/chat/send/',
            {'text': 'Запрещённый ответ'},
        )
        self.assertEqual(own.status_code, 200)
        self.assertEqual(other.status_code, 403)

    def test_post_content_and_foreign_message_are_protected(self):
        application = self.create_application(
            customer=self.customer,
            executor=self.executor,
            status=Application.STATUS_IN_PROGRESS,
        )
        conversation = Conversation.objects.create(application=application)
        message = Message.objects.create(
            conversation=conversation,
            author=self.customer_user,
            text='Секретное сообщение',
        )
        foreign_application = self.create_application(
            customer=self.foreign_customer,
            executor=None,
            status=Application.STATUS_IN_PROGRESS,
        )
        foreign_conversation = Conversation.objects.create(application=foreign_application)
        foreign_message = Message.objects.create(
            conversation=foreign_conversation,
            author=self.foreign_customer_user,
            text='Чужое секретное сообщение',
        )
        self.client.login(username='application_customer', password='test')
        own_messages = self.client.get(
            f'/applications/{application.pk}/chat/messages/'
        )
        foreign_messages = self.client.get(
            f'/applications/{foreign_application.pk}/chat/messages/'
        )
        self.assertEqual(own_messages.status_code, 200)
        own_payload = own_messages.json()
        self.assertTrue(any(
            item['text'] == 'Секретное сообщение'
            for item in own_payload['messages']
        ))
        self.assertEqual(foreign_messages.status_code, 403)
        self.assertTrue(Message.objects.filter(pk=foreign_message.pk).exists())

    def test_empty_message_and_invalid_attachment_are_rejected(self):
        application = self.create_application(
            customer=self.customer,
            executor=self.executor,
            status=Application.STATUS_IN_PROGRESS,
        )
        self.client.login(username='application_customer', password='test')
        empty = self.client.post(
            f'/applications/{application.pk}/chat/send/',
            {'text': '   '},
        )
        invalid = self.client.post(
            f'/applications/{application.pk}/chat/send/',
            {
                'text': 'Файл',
                'attachments': SimpleUploadedFile(
                    'malware.exe',
                    b'MZ-test',
                    content_type='application/octet-stream',
                ),
            },
        )
        self.assertEqual(empty.status_code, 400)
        self.assertEqual(invalid.status_code, 400)
        conversation = Conversation.objects.filter(application=application).first()
        if conversation:
            self.assertFalse(conversation.messages.exists())

    def test_attachment_download_and_read_status(self):
        application = self.create_application(
            customer=self.customer,
            executor=self.executor,
            status=Application.STATUS_IN_PROGRESS,
        )
        conversation = Conversation.objects.create(application=application)
        message = Message.objects.create(
            conversation=conversation,
            author=self.customer_user,
            text='Сообщение с файлом',
        )
        attachment = MessageAttachment.objects.create(
            message=message,
            file=SimpleUploadedFile(
                'document.pdf',
                b'%PDF-1.4 test',
                content_type='application/pdf',
            ),
            original_name='document.pdf',
        )
        self.client.login(username='application_executor', password='test')
        poll = self.client.get(
            f'/applications/{application.pk}/chat/messages/'
        )
        message.refresh_from_db()
        download = self.client.get(
            f'/chat/attachments/{attachment.pk}/download/'
        )
        self.assertEqual(poll.status_code, 200)
        self.assertIsNotNone(message.read_at)
        self.assertEqual(download.status_code, 200)

        foreign_user = self.foreign_customer_user
        self.client.login(username=foreign_user.username, password='test')
        forbidden = self.client.get(
            f'/chat/attachments/{attachment.pk}/download/'
        )
        self.assertEqual(forbidden.status_code, 403)

    def test_customer_edits_own_draft_application(self):
        application = self.create_application(status=Application.STATUS_DRAFT)
        self.client.login(username='application_customer', password='test')
        page = self.client.get(f'/applications/{application.pk}/edit/')
        self.assertEqual(page.status_code, 200)
        response = self.client.post(f'/applications/{application.pk}/edit/', {
            'customer': self.foreign_customer.pk,
            'title': 'Изменённая заявка',
            'description': 'Новое описание работ',
            'service_type': 'Архитектура',
            'object_name': 'Объект',
            'object_address': 'Адрес',
            'desired_deadline': '',
            'comment': '',
            'project': '',
            'expertise_case': '',
        })
        self.assertEqual(response.status_code, 302)
        application.refresh_from_db()
        self.assertEqual(application.title, 'Изменённая заявка')
        self.assertEqual(application.customer, self.customer)
        self.assertTrue(
            application.events.filter(action='Редактирование заявки').exists()
        )

    def test_customer_cannot_edit_submitted_after_contract_or_foreign(self):
        own_in_progress = self.create_application(status=Application.STATUS_IN_PROGRESS)
        self.client.login(username='application_customer', password='test')
        self.assertEqual(
            self.client.get(f'/applications/{own_in_progress.pk}/edit/').status_code,
            403,
        )
        draft = self.create_application(status=Application.STATUS_DRAFT)
        self.client.login(username='application_foreign', password='test')
        self.assertEqual(
            self.client.get(f'/applications/{draft.pk}/edit/').status_code,
            403,
        )

    def test_manager_sees_edit_button_on_application_detail(self):
        application = self.create_application(status=Application.STATUS_DRAFT)
        self.client.login(username='application_manager', password='test')
        response = self.client.get(f'/applications/{application.pk}/')
        self.assertContains(response, f'/applications/{application.pk}/edit/')
