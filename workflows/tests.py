import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Organization, UserProfile
from applications.models import Application
from contracts.models import Contract
from counterparties.models import Counterparty, Customer, Executor
from .models import (
    WorkCompletionAct,
    WorkExecution,
    WorkExecutionAttachment,
    WorkExecutionEvent,
)


class WorkExecutionWorkflowTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(name='Организация выполнения', bin='550550550550')
        self.manager = User.objects.create_user('work_manager', password='test')
        self.customer_user = User.objects.create_user('work_customer', password='test')
        self.executor_user = User.objects.create_user('work_executor', password='test')
        self.foreign_customer_user = User.objects.create_user('work_foreign', password='test')
        UserProfile.objects.create(user=self.manager, organization=self.organization, role='manager')
        UserProfile.objects.create(user=self.customer_user, organization=self.organization, role='customer')
        UserProfile.objects.create(user=self.executor_user, organization=self.organization, role='executor')
        UserProfile.objects.create(user=self.foreign_customer_user, organization=self.organization, role='customer')
        customer_cp = Counterparty.objects.create(party_type='legal', organization_name='Заказчик работ', iin_bin='560560560560')
        foreign_cp = Counterparty.objects.create(party_type='legal', organization_name='Чужой заказчик работ', iin_bin='570570570570')
        executor_cp = Counterparty.objects.create(party_type='legal', organization_name='Исполнитель работ', iin_bin='580580580580')
        self.customer = Customer.objects.create(counterparty=customer_cp, user=self.customer_user)
        self.foreign_customer = Customer.objects.create(counterparty=foreign_cp, user=self.foreign_customer_user)
        self.executor = Executor.objects.create(counterparty=executor_cp, user=self.executor_user)
        self.application = Application.objects.create(customer=self.customer, executor=self.executor, title='Заявка на выполнение', description='Описание работ', service_type='Архитектура', object_name='Демо объект', status=Application.STATUS_IN_PROGRESS, created_by=self.manager, organization=self.organization)
        self.contract = Contract.objects.create(application=self.application, customer=self.customer, executor=self.executor, subject='Договор выполнения', work_description='Описание работ по договору', amount='50000.00', currency='KZT', execution_term='30 дней', created_by=self.manager)

    def create_execution(self):
        return WorkExecution.objects.create(application=self.application, contract=self.contract, customer=self.customer, executor=self.executor, title='Выполнение работ №1', description='Демо описание выполнения', progress=0, responsible=self.executor_user)

    def test_create_execution_and_progress_validation(self):
        execution = self.create_execution()
        self.assertTrue(execution.registration_number.startswith('НЦИС-Р-'))
        execution.progress = 101
        with self.assertRaises(ValidationError):
            execution.full_clean()

    def test_allowed_status_transition_and_history(self):
        execution = self.create_execution()
        self.client.login(username='work_executor', password='test')
        response = self.client.post(f'/work-executions/{execution.pk}/', {'action': 'start'})
        self.assertEqual(response.status_code, 302)
        execution.refresh_from_db()
        self.assertEqual(execution.status, WorkExecution.STATUS_IN_PROGRESS)
        self.assertTrue(WorkExecutionEvent.objects.filter(execution=execution).exists())

    def test_invalid_status_transition_is_rejected(self):
        execution = self.create_execution()
        execution.status = WorkExecution.STATUS_COMPLETED
        with self.assertRaises(ValidationError):
            execution.full_clean()

    def test_executor_updates_progress(self):
        execution = self.create_execution()
        execution.status = WorkExecution.STATUS_IN_PROGRESS
        execution.save(update_fields=['status'])
        self.client.login(username='work_executor', password='test')
        response = self.client.post(f'/work-executions/{execution.pk}/', {'progress_submit': '1', 'progress': '45', 'description': 'Выполнена часть работ'})
        self.assertEqual(response.status_code, 302)
        execution.refresh_from_db()
        self.assertEqual(execution.progress, 45)

    def test_customer_accepts_and_returns_execution(self):
        execution = self.create_execution()
        execution.status = WorkExecution.STATUS_IN_PROGRESS
        execution.save(update_fields=['status'])
        execution.status = WorkExecution.STATUS_REVIEW
        execution.save(update_fields=['status'])
        execution.status = WorkExecution.STATUS_SENT
        execution.save(update_fields=['status'])
        self.client.login(username='work_customer', password='test')
        accepted = self.client.post(f'/work-executions/{execution.pk}/', {'action': 'accept'})
        self.assertEqual(accepted.status_code, 302)
        execution.refresh_from_db()
        self.assertEqual(execution.status, WorkExecution.STATUS_ACCEPTED)

        returned_execution = self.create_execution()
        returned_execution.status = WorkExecution.STATUS_IN_PROGRESS
        returned_execution.save(update_fields=['status'])
        returned_execution.status = WorkExecution.STATUS_REVIEW
        returned_execution.save(update_fields=['status'])
        returned_execution.status = WorkExecution.STATUS_SENT
        returned_execution.save(update_fields=['status'])
        returned = self.client.post(f'/work-executions/{returned_execution.pk}/', {'action': 'return'})
        self.assertEqual(returned.status_code, 302)
        returned_execution.refresh_from_db()
        self.assertEqual(returned_execution.status, WorkExecution.STATUS_IN_PROGRESS)

    def test_foreign_customer_cannot_view_execution(self):
        execution = self.create_execution()
        self.client.login(username='work_foreign', password='test')
        response = self.client.get(f'/work-executions/{execution.pk}/')
        self.assertEqual(response.status_code, 403)

    def test_create_act_and_amount_validation(self):
        execution = self.create_execution()
        execution.status = WorkExecution.STATUS_IN_PROGRESS
        execution.save(update_fields=['status'])
        execution.status = WorkExecution.STATUS_REVIEW
        execution.save(update_fields=['status'])
        execution.status = WorkExecution.STATUS_SENT
        execution.save(update_fields=['status'])
        execution.status = WorkExecution.STATUS_ACCEPTED
        execution.save(update_fields=['status'])
        act = WorkCompletionAct(execution=execution, application=self.application, contract=self.contract, customer=self.customer, executor=self.executor, work_date='2026-12-09', description='Выполненные работы', amount='40000.00')
        act.save()
        self.assertTrue(act.registration_number.startswith('НЦИС-АВР-'))
        act.amount = '60000.00'
        with self.assertRaises(ValidationError):
            act.full_clean()

    def test_act_pdf_and_fake_signed_status_is_rejected(self):
        execution = self.create_execution()
        act = WorkCompletionAct.objects.create(execution=execution, application=self.application, contract=self.contract, customer=self.customer, executor=self.executor, work_date='2026-12-09', description='Выполненные работы', amount='30000.00')
        act.status = WorkCompletionAct.STATUS_SIGNED
        with self.assertRaises(ValidationError):
            act.full_clean()
        self.client.login(username='work_manager', password='test')
        response = self.client.get(f'/acts/{act.pk}/pdf/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')

    def test_executor_attachment_and_history(self):
        execution = self.create_execution()
        self.client.login(username='work_executor', password='test')
        response = self.client.post(
            f'/work-executions/{execution.pk}/',
            {
                'attachment_submit': '1',
                'title': 'Отчёт',
                'description': 'Результат испытаний',
                'file': SimpleUploadedFile('result.txt', b'test result'),
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            WorkExecutionAttachment.objects.filter(execution=execution).exists()
        )
        self.assertTrue(
            WorkExecutionEvent.objects.filter(
                execution=execution,
                action='Прикрепление результата',
            ).exists()
        )

    def test_customer_accept_act_awaits_customer_signature(self):
        execution = self.create_execution()
        execution.status = WorkExecution.STATUS_IN_PROGRESS
        execution.save(update_fields=['status'])
        execution.status = WorkExecution.STATUS_REVIEW
        execution.save(update_fields=['status'])
        execution.status = WorkExecution.STATUS_SENT
        execution.save(update_fields=['status'])
        execution.status = WorkExecution.STATUS_ACCEPTED
        execution.save(update_fields=['status'])
        act = WorkCompletionAct.objects.create(
            execution=execution,
            application=self.application,
            contract=self.contract,
            customer=self.customer,
            executor=self.executor,
            work_date='2026-12-09',
            description='Выполненные работы',
            amount='30000.00',
        )
        act.status = WorkCompletionAct.STATUS_FORMED
        act.save(update_fields=['status'])
        self.client.login(username='work_customer', password='test')
        response = self.client.post(
            f'/acts/{act.pk}/',
            {'action': 'customer_accept'},
        )
        self.assertEqual(response.status_code, 302)
        act.refresh_from_db()
        self.assertEqual(act.status, WorkCompletionAct.STATUS_AWAITING_CUSTOMER)
        self.assertIsNone(act.customer_signed_at)
        self.assertIsNone(act.executor_signed_at)

    def test_signed_act_requires_both_real_timestamps(self):
        execution = self.create_execution()
        act = WorkCompletionAct.objects.create(
            execution=execution,
            application=self.application,
            contract=self.contract,
            customer=self.customer,
            executor=self.executor,
            work_date='2026-12-09',
            description='Выполненные работы',
            amount='30000.00',
        )
        act.status = WorkCompletionAct.STATUS_FORMED
        act.save(update_fields=['status'])
        act.status = WorkCompletionAct.STATUS_REVIEW
        act.save(update_fields=['status'])
        act.status = WorkCompletionAct.STATUS_AWAITING_CUSTOMER
        act.save(update_fields=['status'])
        act.status = WorkCompletionAct.STATUS_AWAITING_EXECUTOR
        act.save(update_fields=['status'])
        act.customer_signed_at = timezone.now()
        with self.assertRaises(ValidationError):
            act.status = WorkCompletionAct.STATUS_SIGNED
            act.full_clean()
        act.executor_signed_at = timezone.now()
        act.status = WorkCompletionAct.STATUS_SIGNED
        act.full_clean()

    def prepare_act_for_signature(self):
        execution = self.create_execution()
        execution.progress = 100
        execution.save(update_fields=['progress', 'updated_at'])
        for status in (
            WorkExecution.STATUS_IN_PROGRESS,
            WorkExecution.STATUS_REVIEW,
            WorkExecution.STATUS_SENT,
            WorkExecution.STATUS_ACCEPTED,
        ):
            execution.status = status
            execution.save(update_fields=['status', 'updated_at'])
        self.application.status = Application.STATUS_ACCEPTANCE
        self.application.save(update_fields=['status', 'updated_at'])
        act = WorkCompletionAct.objects.create(
            execution=execution,
            application=self.application,
            contract=self.contract,
            customer=self.customer,
            executor=self.executor,
            work_date='2026-12-09',
            description='Выполненные работы',
            amount='30000.00',
        )
        act.status = WorkCompletionAct.STATUS_FORMED
        act.save(update_fields=['status', 'updated_at'])
        self.client.login(username='work_customer', password='test')
        accepted = self.client.post(f'/acts/{act.pk}/', {'action': 'customer_accept'})
        self.assertEqual(accepted.status_code, 302)
        act.refresh_from_db()
        return execution, act

    def verify_act_signature(self, prepared, verified=True, reason=''):
        body = {
            'verified': verified,
            'nonce': prepared['nonce'],
            'document_hash': prepared['document_hash'],
            'certificate': {
                'subject': 'ACT TEST CERTIFICATE',
                'iin_bin': '560560560560',
                'serial': 'ACT-SERIAL-001',
            },
        }
        if not verified:
            body['reason'] = reason or 'Подпись не подтверждена.'

        class FakeResponse:
            def __init__(self, payload):
                self._payload = json.dumps(payload).encode('utf-8')

            def read(self):
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        with override_settings(
            NCU_SIGNATURE_VERIFIER_URL='https://verifier.example/verify'
        ), patch(
            'documents.eds.urllib.request.urlopen',
            return_value=FakeResponse(body),
        ):
            return self.client.post('/eds/verify/', {
                'operation_id': prepared['operation_id'],
                'signature': 'cms-act-signature-base64',
                'certificate': '{}',
            })

    def test_eds_act_signature_flow_and_completion(self):
        execution, act = self.prepare_act_for_signature()
        self.assertEqual(act.status, WorkCompletionAct.STATUS_AWAITING_CUSTOMER)

        prepared = self.client.post('/eds/prepare/', {
            'target_type': 'act',
            'target_id': act.pk,
        })
        self.assertEqual(prepared.status_code, 200)
        verified = self.verify_act_signature(prepared.json())
        self.assertEqual(verified.status_code, 200)
        self.assertTrue(verified.json()['verified'])

        act.refresh_from_db()
        self.assertEqual(act.status, WorkCompletionAct.STATUS_AWAITING_EXECUTOR)
        self.assertIsNotNone(act.customer_signed_at)
        self.assertIsNone(act.executor_signed_at)

        self.client.login(username='work_executor', password='test')
        prepared = self.client.post('/eds/prepare/', {
            'target_type': 'act',
            'target_id': act.pk,
        })
        self.assertEqual(prepared.status_code, 200)
        verified = self.verify_act_signature(prepared.json())
        self.assertTrue(verified.json()['verified'])

        act.refresh_from_db()
        self.assertEqual(act.status, WorkCompletionAct.STATUS_SIGNED)
        self.assertIsNotNone(act.customer_signed_at)
        self.assertIsNotNone(act.executor_signed_at)

        self.client.login(username='work_manager', password='test')
        completed = self.client.post(f'/acts/{act.pk}/', {'action': 'complete'})
        self.assertEqual(completed.status_code, 302)
        act.refresh_from_db()
        execution.refresh_from_db()
        self.application.refresh_from_db()
        self.assertEqual(act.status, WorkCompletionAct.STATUS_COMPLETED)
        self.assertEqual(execution.status, WorkExecution.STATUS_COMPLETED)
        self.assertEqual(self.application.status, Application.STATUS_COMPLETED)

    def test_eds_act_failed_verification_does_not_mark_signed(self):
        execution, act = self.prepare_act_for_signature()
        prepared = self.client.post('/eds/prepare/', {
            'target_type': 'act',
            'target_id': act.pk,
        }).json()
        failed = self.verify_act_signature(prepared, verified=False, reason='Ошибка проверки.')
        self.assertEqual(failed.status_code, 200)
        self.assertFalse(failed.json()['verified'])
        act.refresh_from_db()
        self.assertEqual(act.status, WorkCompletionAct.STATUS_AWAITING_CUSTOMER)
        self.assertIsNone(act.customer_signed_at)
        self.assertIsNone(act.executor_signed_at)
        self.assertTrue(
            WorkExecutionEvent.objects.filter(
                execution=execution,
                action='Ошибка проверки ЭЦП',
            ).exists()
        )

    def test_act_docx_export_and_access(self):
        execution = self.create_execution()
        act = WorkCompletionAct.objects.create(
            execution=execution,
            application=self.application,
            contract=self.contract,
            customer=self.customer,
            executor=self.executor,
            work_date='2026-12-09',
            description='Выполненные работы для DOCX',
            amount='30000.00',
        )
        self.client.login(username='work_manager', password='test')
        response = self.client.get(f'/acts/{act.pk}/docx/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        )
        self.assertTrue(response.content.startswith(b'PK'))

        self.client.login(username='work_foreign', password='test')
        forbidden = self.client.get(f'/acts/{act.pk}/docx/')
        self.assertEqual(forbidden.status_code, 403)

    def test_executor_invalid_attachment_is_rejected(self):
        execution = self.create_execution()
        self.client.login(username='work_executor', password='test')
        response = self.client.post(
            f'/work-executions/{execution.pk}/',
            {
                'attachment_submit': '1',
                'title': 'Подозрительный файл',
                'description': 'Неверная сигнатура',
                'file': SimpleUploadedFile('fake.pdf', b'MZ-not-pdf'),
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            WorkExecutionAttachment.objects.filter(execution=execution).exists()
        )
        self.assertContains(response, 'не соответствует')
