import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from accounts.models import Organization, UserProfile
from expertise.models import ExpertAssignment, ExpertiseCase
from projects.models import Project
from applications.models import Application
from contracts.models import Contract
from counterparties.models import Counterparty, Customer, Executor
from workflows.models import WorkCompletionAct, WorkExecution
from .models import (
    Conclusion,
    Document,
    DocumentSignature,
    EDSAuthChallenge,
    DocumentTemplate,
    DocumentVersion,
)
from .services import DocumentTemplateError, generate_document


class DocumentConclusionTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Организация документов',
            bin='111111111111',
        )
        self.user = User.objects.create_user('document_manager', password='test')
        self.expert = User.objects.create_user('document_expert', password='test')
        UserProfile.objects.create(
            user=self.user,
            organization=self.organization,
            role='manager',
        )
        UserProfile.objects.create(
            user=self.expert,
            organization=self.organization,
            role='expert',
        )
        self.project = Project.objects.create(
            name='Документированный проект',
            object_name='Объект',
            customer_name='Заказчик',
            designer_name='Проектировщик',
            location='Алматы',
            organization=self.organization,
            created_by=self.user,
            status='review',
        )
        self.case = ExpertiseCase.objects.create(
            project=self.project,
            manager=self.user,
            status='completed',
        )
        ExpertAssignment.objects.create(
            case=self.case,
            expert=self.expert,
            section='architecture',
            status='completed',
        )

    def test_document_upload_download_and_access(self):
        self.client.login(username='document_manager', password='test')
        uploaded = SimpleUploadedFile(
            'protocol.pdf',
            b'%PDF-1.4 test',
            content_type='application/pdf',
        )
        response = self.client.post(
            '/documents/upload/',
            {
                'title': 'Протокол',
                'document_number': 'П-001',
                'document_type': 'intermediate',
                'description': 'Тестовый документ',
                'file': uploaded,
                'project': self.project.pk,
                'expertise_case': self.case.pk,
            },
        )
        self.assertEqual(response.status_code, 302)
        document = Document.objects.get(document_number='П-001')
        detail = self.client.get(f'/documents/{document.pk}/')
        download = self.client.get(f'/documents/{document.pk}/download/')
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(download.status_code, 200)

    def test_conclusion_creation_preview_and_pdf(self):
        self.client.login(username='document_manager', password='test')
        response = self.client.post(
            f'/conclusions/create/{self.case.pk}/',
            {
                'registration_number': 'КВЭ-2026-001',
                'review_result': 'Документация рассмотрена.',
                'final_result': 'positive',
            },
        )
        self.assertEqual(response.status_code, 302)
        conclusion = Conclusion.objects.get(registration_number='КВЭ-2026-001')
        preview = self.client.get(f'/conclusions/{conclusion.pk}/preview/')
        pdf = self.client.get(f'/conclusions/{conclusion.pk}/pdf/')
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf['Content-Type'], 'application/pdf')

    def test_foreign_user_cannot_download_document(self):
        foreign_org = Organization.objects.create(
            name='Чужая организация файлов',
            bin='777777777777',
        )
        foreign_user = User.objects.create_user('foreign_file_user', password='test')
        UserProfile.objects.create(
            user=foreign_user,
            organization=foreign_org,
            role='org_admin',
        )
        foreign_project = Project.objects.create(
            name='Чужой файл-проект',
            object_name='Объект',
            customer_name='Заказчик',
            designer_name='Проектировщик',
            location='Астана',
            organization=foreign_org,
            created_by=foreign_user,
        )
        document = Document.objects.create(
            title='Защищённый документ',
            document_number='S-001',
            document_type='source',
            file=SimpleUploadedFile(
                'private.pdf',
                b'%PDF-1.4 private',
                content_type='application/pdf',
            ),
            project=foreign_project,
            uploaded_by=foreign_user,
        )
        self.client.login(username='document_manager', password='test')
        detail = self.client.get(f'/documents/{document.pk}/')
        download = self.client.get(f'/documents/{document.pk}/download/')
        self.assertEqual(detail.status_code, 403)
        self.assertEqual(download.status_code, 403)

    def test_disallowed_document_extension_is_rejected(self):
        self.client.login(username='document_manager', password='test')
        response = self.client.post(
            '/documents/upload/',
            {
                'title': 'Исполняемый файл',
                'document_number': 'BAD-001',
                'document_type': 'additional',
                'description': 'Недопустимый файл',
                'file': SimpleUploadedFile(
                    'malware.exe',
                    b'MZ-test',
                    content_type='application/octet-stream',
                ),
                'project': self.project.pk,
                'expertise_case': self.case.pk,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Document.objects.filter(document_number='BAD-001').exists())

    def create_workflow_objects(self):
        customer_cp = Counterparty.objects.create(
            party_type='legal',
            organization_name='Тестовый заказчик',
            iin_bin='222222222222',
        )
        executor_cp = Counterparty.objects.create(
            party_type='legal',
            organization_name='Тестовый исполнитель',
            iin_bin='333333333333',
        )
        customer_user = User.objects.create_user('doc_customer', password='test')
        executor_user = User.objects.create_user('doc_executor', password='test')
        UserProfile.objects.create(
            user=customer_user,
            organization=self.organization,
            role='customer',
        )
        UserProfile.objects.create(
            user=executor_user,
            organization=self.organization,
            role='executor',
        )
        customer = Customer.objects.create(counterparty=customer_cp, user=customer_user)
        executor = Executor.objects.create(counterparty=executor_cp, user=executor_user)
        application = Application.objects.create(
            customer=customer,
            executor=executor,
            title='Автотест заявки',
            description='Описание тестовых работ',
            service_type='Архитектура',
            object_name='Объект автотеста',
            status=Application.STATUS_IN_PROGRESS,
            created_by=self.user,
            organization=self.organization,
        )
        contract = Contract.objects.create(
            application=application,
            customer=customer,
            executor=executor,
            subject='Тестовый договор',
            work_description='Описание договорных работ',
            amount='125000.00',
            currency='KZT',
            created_by=self.user,
        )
        execution = WorkExecution.objects.create(
            application=application,
            contract=contract,
            customer=customer,
            executor=executor,
            title='Тестовое выполнение',
            description='Выполненные тестовые работы',
            progress=100,
            responsible=executor_user,
        )
        act = WorkCompletionAct.objects.create(
            execution=execution,
            application=application,
            contract=contract,
            customer=customer,
            executor=executor,
            description='Выполненные тестовые работы',
            amount='125000.00',
        )
        return application, contract, act

    def move_contract_to_awaiting_customer(self, contract):
        for status in (
            Contract.STATUS_PREPARED,
            Contract.STATUS_REVIEW,
            Contract.STATUS_AWAITING_CUSTOMER,
        ):
            contract.status = status
            contract.save(update_fields=['status', 'updated_at'])
        return contract

    def test_template_generation_supported_types_and_deduplication(self):
        application, contract, act = self.create_workflow_objects()
        sources = [
            (application, 'application'),
            (contract, 'contract'),
            (act, 'completion_act'),
        ]
        conclusion = Conclusion.objects.create(
            registration_number='DOC-CONCLUSION-001',
            project=self.project,
            expertise_case=self.case,
            review_result='Документация рассмотрена.',
            final_result='positive',
            created_by=self.user,
        )
        sources.append((conclusion, 'conclusion'))

        for source, category in sources:
            document, created = generate_document(
                source,
                self.user,
                'Тестовая генерация',
            )
            self.assertTrue(created)
            self.assertEqual(document.document_type, category)
            self.assertTrue(document.file.name.lower().endswith('.pdf'))
            document_again, created_again = generate_document(
                source,
                self.user,
                'Повторная генерация',
            )
            self.assertFalse(created_again)
            self.assertEqual(document_again.pk, document.pk)

    def test_new_document_version_preserves_previous_file(self):
        application, _, _ = self.create_workflow_objects()
        document, _ = generate_document(application, self.user, 'Первая версия')
        application.title = 'Изменённое название заявки'
        application.save(update_fields=['title', 'updated_at'])
        document2, created = generate_document(
            application,
            self.user,
            'Изменение данных',
        )
        self.assertTrue(created)
        self.assertEqual(document2.version, 2)
        self.assertTrue(DocumentVersion.objects.filter(document=document2).count() >= 2)

    def test_eds_prepare_and_verify_without_official_verifier(self):
        _, contract, act = self.create_workflow_objects()
        self.move_contract_to_awaiting_customer(contract)
        customer_user = contract.customer.user
        self.client.login(username=customer_user.username, password='test')
        response = self.client.post('/eds/prepare/', {
            'target_type': 'contract',
            'target_id': contract.pk,
        })
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        operation = DocumentSignature.objects.get(pk=payload['operation_id'])
        verify = self.client.post('/eds/verify/', {
            'operation_id': operation.pk,
            'signature': 'client-returned-signature',
            'certificate': '{"iin_bin":"222222222222","subject":"Test"}',
        })
        self.assertEqual(verify.status_code, 200)
        operation.refresh_from_db()
        contract.refresh_from_db()
        self.assertEqual(operation.status, DocumentSignature.STATUS_CHECK_ERROR)
        self.assertNotEqual(operation.status, DocumentSignature.STATUS_SIGNED)
        self.assertFalse(verify.json()['verified'])

    def test_eds_foreign_user_cannot_prepare_contract(self):
        _, contract, _ = self.create_workflow_objects()
        self.move_contract_to_awaiting_customer(contract)
        foreign_org = Organization.objects.create(
            name='Foreign EDS org',
            bin='444444444444',
        )
        foreign = User.objects.create_user('foreign_eds', password='test')
        UserProfile.objects.create(
            user=foreign,
            organization=foreign_org,
            role='customer',
        )
        self.client.login(username='foreign_eds', password='test')
        response = self.client.post('/eds/prepare/', {
            'target_type': 'contract',
            'target_id': contract.pk,
        })
        self.assertEqual(response.status_code, 403)

    def test_eds_cancelled_or_empty_signature_is_rejected(self):
        _, contract, _ = self.create_workflow_objects()
        self.move_contract_to_awaiting_customer(contract)
        self.client.login(username=contract.customer.user.username, password='test')
        prepared = self.client.post('/eds/prepare/', {
            'target_type': 'contract',
            'target_id': contract.pk,
        }).json()
        operation = DocumentSignature.objects.get(pk=prepared['operation_id'])
        cancelled = self.client.post('/eds/verify/', {
            'operation_id': operation.pk,
            'signature': '',
            'certificate': '{}',
        })
        self.assertEqual(cancelled.status_code, 400)
        operation.refresh_from_db()
        self.assertNotEqual(operation.status, DocumentSignature.STATUS_SIGNED)

    def test_eds_operation_cannot_be_reused(self):
        _, contract, _ = self.create_workflow_objects()
        self.move_contract_to_awaiting_customer(contract)
        self.client.login(username=contract.customer.user.username, password='test')
        prepared = self.client.post('/eds/prepare/', {
            'target_type': 'contract',
            'target_id': contract.pk,
        }).json()
        operation = DocumentSignature.objects.get(pk=prepared['operation_id'])
        first = self.client.post('/eds/verify/', {
            'operation_id': operation.pk,
            'signature': 'first-signature',
            'certificate': '{}',
        })
        second = self.client.post('/eds/verify/', {
            'operation_id': operation.pk,
            'signature': 'second-signature',
            'certificate': '{}',
        })
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 400)

    def test_unknown_template_variable_is_rejected(self):
        template = DocumentTemplate.objects.get(template_type='application')
        template.content += '\n{{ unknown_python_variable }}'
        template.save(update_fields=['content', 'updated_at'])
        application, _, _ = self.create_workflow_objects()
        with self.assertRaises(DocumentTemplateError):
            generate_document(application, self.user, 'Ошибочный шаблон')

    def test_documents_without_project_are_visible_in_registry(self):
        application, contract, act = self.create_workflow_objects()
        contract_doc, _ = generate_document(contract, self.user, 'Договор')
        act_doc, _ = generate_document(act, self.user, 'АВР')
        self.assertIsNone(contract_doc.project)
        self.assertIsNone(act_doc.project)
        self.assertEqual(contract_doc.application, application)

        self.client.login(username='doc_customer', password='test')
        response = self.client.get('/documents/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, contract_doc.document_number)
        self.assertContains(response, act_doc.document_number)

        self.client.login(username='document_manager', password='test')
        manager_view = self.client.get('/documents/')
        self.assertContains(manager_view, contract_doc.document_number)

        foreign = User.objects.create_user('doc_foreign_viewer', password='test')
        foreign_org = Organization.objects.create(
            name='Чужая организация просмотра',
            bin='888888888888',
        )
        UserProfile.objects.create(
            user=foreign,
            organization=foreign_org,
            role='manager',
        )
        self.client.login(username='doc_foreign_viewer', password='test')
        foreign_view = self.client.get('/documents/')
        self.assertNotContains(foreign_view, contract_doc.document_number)

    def test_generated_documents_pdf_with_cyrillic(self):
        application, contract, act = self.create_workflow_objects()
        application.title = 'Заявка <тест> & проверка'
        application.save(update_fields=['title', 'updated_at'])
        document, _ = generate_document(application, self.user, 'Проверка')
        self.assertTrue(document.file.name.endswith('.pdf'))

    def test_eds_history_requires_target_access(self):
        _, contract, _ = self.create_workflow_objects()
        self.client.login(username='doc_customer', password='test')
        allowed = self.client.get(
            f'/eds/history/contract/{contract.pk}/'
        )
        self.assertEqual(allowed.status_code, 200)
        self.client.login(username='doc_executor', password='test')
        # Исполнитель тоже сторона договора и может видеть историю подписи.
        executor_view = self.client.get(
            f'/eds/history/contract/{contract.pk}/'
        )
        self.assertEqual(executor_view.status_code, 200)
        same_org_manager = User.objects.create_user('eds_history_manager', password='test')
        UserProfile.objects.create(
            user=same_org_manager,
            organization=self.organization,
            role='manager',
        )
        self.client.login(username='eds_history_manager', password='test')
        manager_view = self.client.get(
            f'/eds/history/contract/{contract.pk}/'
        )
        self.assertEqual(manager_view.status_code, 200)

        foreign_org = Organization.objects.create(
            name='Чужая организация истории ЭЦП',
            bin='999999999999',
        )
        foreign = User.objects.create_user('eds_history_foreign', password='test')
        UserProfile.objects.create(
            user=foreign,
            organization=foreign_org,
            role='manager',
        )
        self.client.login(username='eds_history_foreign', password='test')
        forbidden = self.client.get(
            f'/eds/history/contract/{contract.pk}/'
        )
        self.assertEqual(forbidden.status_code, 403)

    def test_conclusion_docx_export(self):
        conclusion = Conclusion.objects.create(
            registration_number='DOCX-ЗАКЛ-001',
            project=self.project,
            expertise_case=self.case,
            review_result='Результаты рассмотрения для DOCX',
            final_result='positive',
            status='draft',
            created_by=self.user,
        )
        self.client.login(username='document_manager', password='test')
        response = self.client.get(f'/conclusions/{conclusion.pk}/docx/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        )
        self.assertTrue(response.content.startswith(b'PK'))



class FakeAuthVerifierResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode('utf-8')

    def read(self):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


@override_settings(NCU_SIGNATURE_VERIFIER_URL='https://verifier.test/verify')
class EDSAuthLoginTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Организация ЭЦП-входа',
            bin='810810810810',
        )
        self.iin = '123456789012'
        self.user = User.objects.create_user(
            'eds_customer',
            password='test-password-123',
            email='eds@example.test',
        )
        UserProfile.objects.create(
            user=self.user,
            role='customer',
            organization=self.organization,
        )
        counterparty = Counterparty.objects.create(
            party_type='physical',
            full_name='Иванов Иван Иванович',
            iin_bin=self.iin,
        )
        Customer.objects.create(counterparty=counterparty, user=self.user)

        self.staff_iin = '987654321098'
        self.staff = User.objects.create_user(
            'eds_staff',
            password='test-password-123',
        )
        UserProfile.objects.create(
            user=self.staff,
            role='expert',
            organization=self.organization,
            iin=self.staff_iin,
        )

    def create_challenge(self, identifier=None):
        return self.client.post(
            '/eds/auth/challenge/',
            {'identifier': identifier or self.iin},
        )

    def verifier_payload(self, challenge, **overrides):
        payload = {
            'verified': True,
            'nonce': challenge['nonce'],
            'document_hash': challenge['document_hash'],
            'certificate': {
                'subject': 'CN=Иванов Иван Иванович',
                'iin_bin': self.iin,
                'serial': '0102030405',
            },
        }
        payload.update(overrides)
        return payload

    def test_login_page_has_eds_login_controls(self):
        response = self.client.get('/login/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Войти через ЭЦП (NCALayer)')
        self.assertContains(response, 'edsLoginIdentifier')

    def test_successful_eds_login_by_iin(self):
        response = self.create_challenge()
        self.assertEqual(response.status_code, 200)
        challenge = response.json()
        self.assertIn('challenge_id', challenge)
        self.assertIn('data_to_sign', challenge)
        self.assertEqual(challenge['format'], 'cms')

        with patch(
            'urllib.request.urlopen',
            return_value=FakeAuthVerifierResponse(
                self.verifier_payload(challenge)
            ),
        ) as mocked:
            verify = self.client.post('/eds/auth/verify/', {
                'challenge_id': challenge['challenge_id'],
                'signature': 'ZmFrZS1jbXM=',
                'certificate': '{}',
            })
        self.assertEqual(verify.status_code, 200)
        data = verify.json()
        self.assertTrue(data['authenticated'])
        self.assertEqual(data['redirect_url'], '/dashboard/')
        self.assertEqual(mocked.call_count, 1)
        sent = json.loads(
            mocked.call_args[0][0].data.decode('utf-8')
        )
        self.assertEqual(sent['purpose'], 'authentication')
        self.assertEqual(sent['document_hash'], challenge['document_hash'])
        self.assertEqual(sent['nonce'], challenge['nonce'])

        stored = EDSAuthChallenge.objects.get(pk=challenge['challenge_id'])
        self.assertEqual(stored.status, 'verified')
        self.assertTrue(stored.consumed)
        self.assertEqual(stored.certificate_iin_bin, self.iin)
        self.assertEqual(
            self.client.session.get('_auth_user_id'),
            str(self.user.pk),
        )

    def test_successful_eds_login_by_username_and_profile_iin(self):
        response = self.create_challenge('eds_staff')
        self.assertEqual(response.status_code, 200)
        challenge = response.json()
        payload = self.verifier_payload(
            challenge,
            certificate={
                'subject': 'CN=Сотрудник',
                'iin_bin': self.staff_iin,
                'serial': '999',
            },
        )
        with patch(
            'urllib.request.urlopen',
            return_value=FakeAuthVerifierResponse(payload),
        ):
            verify = self.client.post('/eds/auth/verify/', {
                'challenge_id': challenge['challenge_id'],
                'signature': 'ZmFrZS1jbXM=',
                'certificate': '{}',
                'next': '/documents/',
            })
        self.assertEqual(verify.status_code, 200)
        data = verify.json()
        self.assertTrue(data['authenticated'])
        self.assertEqual(data['redirect_url'], '/documents/')
        self.assertEqual(
            self.client.session.get('_auth_user_id'),
            str(self.staff.pk),
        )

    def test_wrong_nonce_rejects_login_without_session(self):
        challenge = self.create_challenge().json()
        payload = self.verifier_payload(challenge, nonce='other-nonce')
        with patch(
            'urllib.request.urlopen',
            return_value=FakeAuthVerifierResponse(payload),
        ):
            verify = self.client.post('/eds/auth/verify/', {
                'challenge_id': challenge['challenge_id'],
                'signature': 'ZmFrZS1jbXM=',
                'certificate': '{}',
            })
        self.assertEqual(verify.status_code, 200)
        data = verify.json()
        self.assertFalse(data['authenticated'])
        self.assertIsNone(self.client.session.get('_auth_user_id'))
        stored = EDSAuthChallenge.objects.get(pk=challenge['challenge_id'])
        self.assertEqual(stored.status, 'rejected')
        self.assertTrue(stored.consumed)

    def test_foreign_certificate_identity_rejects_login(self):
        challenge = self.create_challenge().json()
        payload = self.verifier_payload(
            challenge,
            certificate={
                'subject': 'CN=Другой владелец',
                'iin_bin': '111111111111',
                'serial': '777',
            },
        )
        with patch(
            'urllib.request.urlopen',
            return_value=FakeAuthVerifierResponse(payload),
        ):
            verify = self.client.post('/eds/auth/verify/', {
                'challenge_id': challenge['challenge_id'],
                'signature': 'ZmFrZS1jbXM=',
                'certificate': '{}',
            })
        data = verify.json()
        self.assertFalse(data['authenticated'])
        self.assertIn('не принадлежит', data['reason'])
        self.assertIsNone(self.client.session.get('_auth_user_id'))

    def test_verifier_without_certificate_identifier_rejects_login(self):
        challenge = self.create_challenge().json()
        payload = self.verifier_payload(challenge, certificate={})
        with patch(
            'urllib.request.urlopen',
            return_value=FakeAuthVerifierResponse(payload),
        ):
            verify = self.client.post('/eds/auth/verify/', {
                'challenge_id': challenge['challenge_id'],
                'signature': 'ZmFrZS1jbXM=',
                'certificate': '{}',
            })
        data = verify.json()
        self.assertFalse(data['authenticated'])
        self.assertIn('не вернул ИИН/БИН', data['reason'])
        self.assertIsNone(self.client.session.get('_auth_user_id'))

    @override_settings(NCU_SIGNATURE_VERIFIER_URL='')
    def test_login_unavailable_without_verifier(self):
        challenge = self.create_challenge().json()
        verify = self.client.post('/eds/auth/verify/', {
            'challenge_id': challenge['challenge_id'],
            'signature': 'ZmFrZS1jbXM=',
            'certificate': '{}',
        })
        self.assertEqual(verify.status_code, 200)
        data = verify.json()
        self.assertFalse(data['authenticated'])
        self.assertFalse(data['available'])
        self.assertIn('не настроен', data['reason'])
        self.assertIsNone(self.client.session.get('_auth_user_id'))
        stored = EDSAuthChallenge.objects.get(pk=challenge['challenge_id'])
        self.assertEqual(stored.status, 'check_unavailable')

    def test_cancelled_signature_is_rejected_and_challenge_is_single_use(self):
        challenge = self.create_challenge().json()
        cancelled = self.client.post('/eds/auth/verify/', {
            'challenge_id': challenge['challenge_id'],
            'signature': '',
            'certificate': '{}',
        })
        self.assertEqual(cancelled.status_code, 400)
        self.assertFalse(cancelled.json()['authenticated'])
        stored = EDSAuthChallenge.objects.get(pk=challenge['challenge_id'])
        self.assertEqual(stored.status, 'rejected')
        reuse = self.client.post('/eds/auth/verify/', {
            'challenge_id': challenge['challenge_id'],
            'signature': 'ZmFrZS1jbXM=',
            'certificate': '{}',
        })
        self.assertEqual(reuse.status_code, 400)
        self.assertIn('уже использован', reuse.json()['error'])

    def test_challenge_unknown_identifier_and_account_without_iin(self):
        unknown = self.create_challenge('no-such-user')
        self.assertEqual(unknown.status_code, 404)
        self.assertIn('не найдена', unknown.json()['error'])

        no_iin = self.create_challenge('eds_staff')
        self.assertEqual(no_iin.status_code, 200)

        self.staff.profile.iin = ''
        self.staff.profile.save(update_fields=['iin'])
        blocked = self.create_challenge('eds_staff')
        self.assertEqual(blocked.status_code, 400)
        self.assertIn('не настроен', blocked.json()['error'])

    def test_expired_challenge_is_rejected(self):
        from django.utils import timezone
        from datetime import timedelta

        challenge = self.create_challenge().json()
        stored = EDSAuthChallenge.objects.get(pk=challenge['challenge_id'])
        stored.expires_at = timezone.now() - timedelta(minutes=1)
        stored.save(update_fields=['expires_at'])
        verify = self.client.post('/eds/auth/verify/', {
            'challenge_id': challenge['challenge_id'],
            'signature': 'ZmFrZS1jbXM=',
            'certificate': '{}',
        })
        self.assertEqual(verify.status_code, 400)
        self.assertIn('истёк', verify.json()['error'])
        stored.refresh_from_db()
        self.assertEqual(stored.status, 'expired')
        self.assertIsNone(self.client.session.get('_auth_user_id'))

    def test_verifier_network_error_does_not_authenticate(self):
        challenge = self.create_challenge().json()
        with patch(
            'urllib.request.urlopen',
            side_effect=OSError('network down'),
        ):
            verify = self.client.post('/eds/auth/verify/', {
                'challenge_id': challenge['challenge_id'],
                'signature': 'ZmFrZS1jbXM=',
                'certificate': '{}',
            })
        self.assertEqual(verify.status_code, 200)
        data = verify.json()
        self.assertFalse(data['authenticated'])
        self.assertFalse(data['available'])
        self.assertIsNone(self.client.session.get('_auth_user_id'))
        stored = EDSAuthChallenge.objects.get(pk=challenge['challenge_id'])
        self.assertEqual(stored.status, 'check_error')

    def test_direct_eds_login_without_identifier_by_certificate(self):
        response = self.client.post('/eds/auth/challenge/', {})
        self.assertEqual(response.status_code, 200)
        challenge = response.json()
        stored = EDSAuthChallenge.objects.get(pk=challenge['challenge_id'])
        self.assertIsNone(stored.user_id)

        payload = self.verifier_payload(
            challenge,
            certificate={
                'subject': 'CN=Сотрудник',
                'iin_bin': self.staff_iin,
                'serial': '999',
            },
        )
        with patch(
            'urllib.request.urlopen',
            return_value=FakeAuthVerifierResponse(payload),
        ):
            verify = self.client.post('/eds/auth/verify/', {
                'challenge_id': challenge['challenge_id'],
                'signature': 'ZmFrZS1jbXM=',
                'certificate': '{}',
            })
        self.assertEqual(verify.status_code, 200)
        data = verify.json()
        self.assertTrue(data['authenticated'])
        self.assertEqual(data['username'], 'eds_staff')
        stored.refresh_from_db()
        self.assertEqual(stored.user_id, self.staff.pk)
        self.assertEqual(stored.status, 'verified')
        self.assertEqual(
            self.client.session.get('_auth_user_id'),
            str(self.staff.pk),
        )

    def test_direct_eds_login_unbound_certificate_rejected(self):
        challenge = self.client.post('/eds/auth/challenge/', {}).json()
        payload = self.verifier_payload(
            challenge,
            certificate={
                'subject': 'CN=Неизвестный',
                'iin_bin': '000000000000',
                'serial': '000',
            },
        )
        with patch(
            'urllib.request.urlopen',
            return_value=FakeAuthVerifierResponse(payload),
        ):
            verify = self.client.post('/eds/auth/verify/', {
                'challenge_id': challenge['challenge_id'],
                'signature': 'ZmFrZS1jbXM=',
                'certificate': '{}',
            })
        self.assertEqual(verify.status_code, 200)
        data = verify.json()
        self.assertFalse(data['authenticated'])
        self.assertIn('не привязан', data['reason'])
        self.assertIsNone(self.client.session.get('_auth_user_id'))
        stored = EDSAuthChallenge.objects.get(pk=challenge['challenge_id'])
        self.assertEqual(stored.status, 'rejected')
        self.assertIsNone(stored.user_id)
