import json
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from accounts.models import Organization, UserProfile
from applications.models import Application
from counterparties.models import Counterparty, Customer, Executor
from .models import (
    Contract,
    ContractSignature,
    ContractStatusHistory,
    ContractVersion,
)


class FakeVerifierResponse:
    def __init__(self, payload):
        self._payload = json.dumps(payload).encode('utf-8')

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class ContractWorkflowTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Организация договоров',
            bin='710710710710',
        )
        self.manager = User.objects.create_user('contract_manager', password='test')
        self.customer_user = User.objects.create_user('contract_customer', password='test')
        self.executor_user = User.objects.create_user('contract_executor', password='test')
        self.foreign_customer_user = User.objects.create_user('contract_foreign', password='test')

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
            organization_name='Демо заказчик договора',
            iin_bin='720720720720',
        )
        self.customer = Customer.objects.create(
            counterparty=customer_counterparty,
            user=self.customer_user,
        )

        foreign_counterparty = Counterparty.objects.create(
            party_type=Counterparty.PARTY_LEGAL,
            organization_name='Чужой заказчик',
            iin_bin='730730730730',
        )
        self.foreign_customer = Customer.objects.create(
            counterparty=foreign_counterparty,
            user=self.foreign_customer_user,
        )

        executor_counterparty = Counterparty.objects.create(
            party_type=Counterparty.PARTY_LEGAL,
            organization_name='Демо исполнитель договора',
            iin_bin='740740740740',
        )
        self.executor = Executor.objects.create(
            counterparty=executor_counterparty,
            user=self.executor_user,
        )

        self.application = Application.objects.create(
            customer=self.customer,
            executor=self.executor,
            title='Заявка для договора',
            description='Описание работ',
            service_type='Архитектура',
            object_name='Демо объект',
            status=Application.STATUS_WAITING_CONTRACT,
            created_by=self.manager,
            organization=self.organization,
        )

    def create_contract(self):
        return Contract.objects.create(
            application=self.application,
            customer=self.customer,
            executor=self.executor,
            subject='Демо предмет договора',
            work_description='Демо описание работ',
            amount='100000.00',
            currency='KZT',
            execution_term='30 дней',
            created_by=self.manager,
        )

    def test_contract_creation_and_registration_number(self):
        contract = self.create_contract()
        self.assertTrue(contract.registration_number.startswith('НЦИС-Д-'))
        self.assertEqual(contract.customer, self.customer)
        self.assertEqual(contract.executor, self.executor)

    def test_contract_sides_cannot_be_changed(self):
        contract = self.create_contract()
        contract.customer = self.foreign_customer
        with self.assertRaises(ValidationError):
            contract.full_clean()

    def test_contract_version_created(self):
        contract = self.create_contract()
        version = ContractVersion.objects.create(
            contract=contract,
            version_number=1,
            changed_by=self.manager,
            reason='Первая версия',
        )
        self.assertEqual(version.version_number, 1)

    def test_preparation_and_review_history(self):
        contract = self.create_contract()
        self.client.login(username='contract_manager', password='test')
        response = self.client.post(
            f'/contracts/{contract.pk}/',
            {'action': 'prepared'},
        )
        self.assertEqual(response.status_code, 302)
        contract.refresh_from_db()
        self.assertEqual(contract.status, Contract.STATUS_PREPARED)
        response = self.client.post(
            f'/contracts/{contract.pk}/',
            {'action': 'submit_review'},
        )
        self.assertEqual(response.status_code, 302)
        contract.refresh_from_db()
        self.assertEqual(contract.status, Contract.STATUS_REVIEW)
        self.assertTrue(ContractStatusHistory.objects.filter(contract=contract).exists())

    def test_customer_can_approve_or_request_changes(self):
        contract = self.create_contract()
        contract.status = Contract.STATUS_PREPARED
        contract.save(update_fields=['status'])
        contract.status = Contract.STATUS_REVIEW
        contract.save(update_fields=['status'])
        self.client.login(username='contract_customer', password='test')
        response = self.client.post(
            f'/contracts/{contract.pk}/',
            {'action': 'customer_approve'},
        )
        self.assertEqual(response.status_code, 302)
        contract.refresh_from_db()
        self.assertEqual(contract.status, Contract.STATUS_AWAITING_CUSTOMER)

    def test_customer_can_request_changes(self):
        contract = self.create_contract()
        contract.status = Contract.STATUS_PREPARED
        contract.save(update_fields=['status'])
        contract.status = Contract.STATUS_REVIEW
        contract.save(update_fields=['status'])
        self.client.login(username='contract_customer', password='test')
        response = self.client.post(
            f'/contracts/{contract.pk}/',
            {'action': 'customer_changes'},
        )
        self.assertEqual(response.status_code, 302)
        contract.refresh_from_db()
        self.assertEqual(contract.status, Contract.STATUS_CHANGES_REQUIRED)

    def test_direct_signed_status_is_rejected(self):
        contract = self.create_contract()
        contract.status = Contract.STATUS_SIGNED
        with self.assertRaises(ValidationError):
            contract.full_clean()

    def test_foreign_customer_cannot_view_contract(self):
        contract = self.create_contract()
        self.client.login(username='contract_foreign', password='test')
        response = self.client.get(f'/contracts/{contract.pk}/')
        self.assertEqual(response.status_code, 403)

    def test_pdf_requires_existing_contract_and_returns_pdf(self):
        contract = self.create_contract()
        self.client.login(username='contract_manager', password='test')
        response = self.client.get(f'/contracts/{contract.pk}/pdf/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')

    def test_prepare_ecp_does_not_fake_signature_or_change_status(self):
        contract = self.create_contract()
        contract.status = Contract.STATUS_PREPARED
        contract.save(update_fields=['status'])
        contract.status = Contract.STATUS_REVIEW
        contract.save(update_fields=['status'])
        contract.status = Contract.STATUS_AWAITING_CUSTOMER
        contract.save(update_fields=['status'])
        self.client.login(username='contract_customer', password='test')
        response = self.client.post(
            f'/contracts/{contract.pk}/',
            {'action': 'prepare_ecp'},
        )
        self.assertEqual(response.status_code, 302)
        contract.refresh_from_db()
        self.assertEqual(contract.status, Contract.STATUS_AWAITING_CUSTOMER)
        self.assertFalse(
            contract.signatures.filter(status='awaiting_ecp').exists()
        )

    def test_send_to_sign_only_reminds_customer(self):
        contract = self.create_contract()
        contract.status = Contract.STATUS_PREPARED
        contract.save(update_fields=['status'])
        contract.status = Contract.STATUS_REVIEW
        contract.save(update_fields=['status'])
        contract.status = Contract.STATUS_AWAITING_CUSTOMER
        contract.save(update_fields=['status'])
        self.client.login(username='contract_manager', password='test')
        response = self.client.post(
            f'/contracts/{contract.pk}/',
            {'action': 'send_to_sign'},
        )
        self.assertEqual(response.status_code, 302)
        contract.refresh_from_db()
        self.assertEqual(contract.status, Contract.STATUS_AWAITING_CUSTOMER)

    def move_contract_to_awaiting_customer(self, contract):
        for status in (
            Contract.STATUS_PREPARED,
            Contract.STATUS_REVIEW,
            Contract.STATUS_AWAITING_CUSTOMER,
        ):
            contract.status = status
            contract.save(update_fields=['status', 'updated_at'])

    def verify_signature(self, prepared, verified=True, reason=''):
        body = {
            'verified': verified,
            'nonce': prepared['nonce'],
            'document_hash': prepared['document_hash'],
            'certificate': {
                'subject': 'TEST CERTIFICATE',
                'iin_bin': '222222222222',
                'serial': 'SERIAL-001',
            },
        }
        if not verified:
            body['reason'] = reason or 'Подпись не подтверждена официальной проверкой.'
        with override_settings(
            NCU_SIGNATURE_VERIFIER_URL='https://verifier.example/verify'
        ), patch(
            'documents.eds.urllib.request.urlopen',
            return_value=FakeVerifierResponse(body),
        ):
            return self.client.post('/eds/verify/', {
                'operation_id': prepared['operation_id'],
                'signature': 'cms-signature-base64',
                'certificate': '{"iin_bin": "222222222222"}',
            })

    def test_eds_contract_two_side_signing_flow(self):
        contract = self.create_contract()
        self.move_contract_to_awaiting_customer(contract)

        # Исполнитель не может подписать договор до подписи заказчика.
        self.client.login(username='contract_executor', password='test')
        forbidden = self.client.post('/eds/prepare/', {
            'target_type': 'contract',
            'target_id': contract.pk,
        })
        self.assertEqual(forbidden.status_code, 403)

        self.client.login(username='contract_customer', password='test')
        prepared = self.client.post('/eds/prepare/', {
            'target_type': 'contract',
            'target_id': contract.pk,
        })
        self.assertEqual(prepared.status_code, 200)
        customer_payload = prepared.json()
        self.assertIn('data_to_sign', customer_payload)
        self.assertEqual(customer_payload['format'], 'cms')
        verified = self.verify_signature(customer_payload)
        self.assertEqual(verified.status_code, 200)
        self.assertTrue(verified.json()['verified'])

        contract.refresh_from_db()
        self.assertEqual(contract.status, Contract.STATUS_AWAITING_EXECUTOR)
        customer_signature = contract.signatures.get(side=ContractSignature.SIDE_CUSTOMER)
        self.assertEqual(customer_signature.status, ContractSignature.STATUS_SIGNED)
        self.assertIsNotNone(customer_signature.verified_at)
        self.application.refresh_from_db()
        self.assertEqual(self.application.status, Application.STATUS_WAITING_CONTRACT)

        # Повторная подпись той же стороной не требуется и запрещена.
        repeat = self.client.post('/eds/prepare/', {
            'target_type': 'contract',
            'target_id': contract.pk,
        })
        self.assertEqual(repeat.status_code, 403)

        self.client.login(username='contract_executor', password='test')
        prepared = self.client.post('/eds/prepare/', {
            'target_type': 'contract',
            'target_id': contract.pk,
        })
        self.assertEqual(prepared.status_code, 200)
        verified = self.verify_signature(prepared.json())
        self.assertTrue(verified.json()['verified'])

        contract.refresh_from_db()
        self.application.refresh_from_db()
        self.assertEqual(contract.status, Contract.STATUS_SIGNED)
        self.assertEqual(
            contract.signatures.get(side=ContractSignature.SIDE_EXECUTOR).status,
            ContractSignature.STATUS_SIGNED,
        )
        self.assertEqual(self.application.status, Application.STATUS_CONTRACT_SIGNED)

    def test_eds_failed_verification_keeps_contract_unfinished(self):
        contract = self.create_contract()
        self.move_contract_to_awaiting_customer(contract)
        self.client.login(username='contract_customer', password='test')
        prepared = self.client.post('/eds/prepare/', {
            'target_type': 'contract',
            'target_id': contract.pk,
        }).json()
        failed = self.verify_signature(prepared, verified=False, reason='Сертификат отозван.')
        self.assertEqual(failed.status_code, 200)
        self.assertFalse(failed.json()['verified'])

        contract.refresh_from_db()
        self.assertEqual(contract.status, Contract.STATUS_AWAITING_CUSTOMER)
        signature = contract.signatures.get(side=ContractSignature.SIDE_CUSTOMER)
        self.assertEqual(signature.status, ContractSignature.STATUS_VERIFICATION_ERROR)
        self.assertIn('Сертификат отозван.', signature.verification_error)
        self.assertIsNone(signature.verified_at)

        # После ошибки проверки можно сформировать новую операцию подписания.
        prepared_again = self.client.post('/eds/prepare/', {
            'target_type': 'contract',
            'target_id': contract.pk,
        })
        self.assertEqual(prepared_again.status_code, 200)

    def test_eds_rejects_mismatched_verifier_nonce(self):
        contract = self.create_contract()
        self.move_contract_to_awaiting_customer(contract)
        self.client.login(username='contract_customer', password='test')
        prepared = self.client.post('/eds/prepare/', {
            'target_type': 'contract',
            'target_id': contract.pk,
        }).json()
        forged = dict(prepared)
        forged['nonce'] = 'forged-nonce'
        result = self.verify_signature(forged, verified=True)
        self.assertFalse(result.json()['verified'])
        contract.refresh_from_db()
        self.assertEqual(contract.status, Contract.STATUS_AWAITING_CUSTOMER)

    def test_manager_edits_contract_and_new_version_is_created(self):
        contract = self.create_contract()
        self.client.login(username='contract_manager', password='test')
        page = self.client.get(f'/contracts/{contract.pk}/edit/')
        self.assertEqual(page.status_code, 200)
        response = self.client.post(f'/contracts/{contract.pk}/edit/', {
            'subject': 'Обновлённый предмет договора',
            'work_description': 'Обновлённое описание работ',
            'amount': '120000.00',
            'currency': 'KZT',
            'start_date': '',
            'end_date': '',
            'execution_term': '45 дней',
            'conclusion_date': '',
            'additional_terms': '',
            'change_reason': 'Уточнение сроков',
        })
        self.assertEqual(response.status_code, 302)
        contract.refresh_from_db()
        self.assertEqual(contract.subject, 'Обновлённый предмет договора')
        self.assertEqual(contract.status, Contract.STATUS_DRAFT)
        version = contract.versions.order_by('-version_number').first()
        self.assertEqual(version.version_number, 1)
        self.assertIn('Уточнение сроков', version.reason)

        # После перехода к подписанию редактирование недоступно.
        self.move_contract_to_awaiting_customer(contract)
        blocked = self.client.get(f'/contracts/{contract.pk}/edit/')
        self.assertEqual(blocked.status_code, 403)

    def test_contract_pdf_handles_cyrillic_and_special_characters(self):
        contract = self.create_contract()
        contract.subject = 'Договор <на проведение> работ & услуг'
        contract.save(update_fields=['subject', 'updated_at'])
        self.client.login(username='contract_manager', password='test')
        response = self.client.get(f'/contracts/{contract.pk}/pdf/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))

    def test_contract_docx_export_and_access(self):
        contract = self.create_contract()
        self.client.login(username='contract_manager', password='test')
        response = self.client.get(f'/contracts/{contract.pk}/docx/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        )
        self.assertTrue(response.content.startswith(b'PK'))
        self.assertIn('attachment', response['Content-Disposition'])

        self.client.login(username='contract_foreign', password='test')
        forbidden = self.client.get(f'/contracts/{contract.pk}/docx/')
        self.assertEqual(forbidden.status_code, 403)
