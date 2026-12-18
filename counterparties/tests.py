from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase

from accounts.models import Organization, UserProfile
from .models import Counterparty, Customer, Executor, ExecutorSpecialization


class CounterpartyRegistryTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Организация реестров',
            bin='900900900900',
        )
        self.manager = User.objects.create_user('registry_manager', password='test')
        self.expert = User.objects.create_user('registry_expert', password='test')
        self.auditor = User.objects.create_user('registry_auditor', password='test')
        UserProfile.objects.create(
            user=self.manager,
            organization=self.organization,
            role='manager',
        )
        UserProfile.objects.create(
            user=self.expert,
            organization=self.organization,
            role='expert',
        )
        UserProfile.objects.create(
            user=self.auditor,
            organization=self.organization,
            role='auditor',
        )

    def test_create_physical_customer(self):
        counterparty = Counterparty(
            party_type=Counterparty.PARTY_PHYSICAL,
            full_name='Демо Физическое Лицо',
            iin_bin='920101123456',
            phone='+7 (700) 000-00-01',
            address='Демо адрес',
        )
        counterparty.save()
        customer = Customer.objects.create(counterparty=counterparty)
        self.assertEqual(customer.counterparty.full_name, 'Демо Физическое Лицо')
        self.assertTrue(customer.counterparty.is_active)

    def test_create_legal_executor(self):
        counterparty = Counterparty(
            party_type=Counterparty.PARTY_LEGAL,
            organization_name='Демо Исполнитель ТОО',
            iin_bin='000000000003',
            phone='+7 (700) 000-00-03',
            legal_address='Демо юридический адрес',
            representative='Демо Представитель',
        )
        counterparty.save()
        executor = Executor.objects.create(
            counterparty=counterparty,
            description='Демо описание',
        )
        specialization = ExecutorSpecialization.objects.create(name='Архитектура')
        executor.specializations.add(specialization)
        self.assertTrue(executor.specializations.filter(name='Архитектура').exists())

    def test_iin_bin_format_validation(self):
        counterparty = Counterparty(
            party_type=Counterparty.PARTY_PHYSICAL,
            full_name='Неверный ИИН',
            iin_bin='123',
        )
        with self.assertRaises(ValidationError):
            counterparty.full_clean()

    def test_iin_bin_unique(self):
        Counterparty.objects.create(
            party_type=Counterparty.PARTY_PHYSICAL,
            full_name='Первый участник',
            iin_bin='990101123456',
        )
        duplicate = Counterparty(
            party_type=Counterparty.PARTY_LEGAL,
            organization_name='Дубликат БИН',
            iin_bin='990101123456',
        )
        with self.assertRaises(ValidationError):
            duplicate.full_clean()

    def test_search_filter_and_detail(self):
        counterparty = Counterparty.objects.create(
            party_type=Counterparty.PARTY_PHYSICAL,
            full_name='Поиск Заказчика',
            iin_bin='930202123456',
        )
        Customer.objects.create(counterparty=counterparty)
        self.client.login(username='registry_manager', password='test')
        response = self.client.get('/customers/', {'q': 'Поиск', 'status': 'active'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Поиск Заказчика')
        detail = self.client.get(f'/customers/{counterparty.pk}/')
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, 'Последние заявки')
        self.assertNotContains(detail, 'История ещё не подключена')

    def test_expert_cannot_manage_or_view_registry(self):
        counterparty = Counterparty.objects.create(
            party_type=Counterparty.PARTY_LEGAL,
            organization_name='Скрытый реестр',
            iin_bin='940303123456',
        )
        Customer.objects.create(counterparty=counterparty)
        self.client.login(username='registry_expert', password='test')
        list_response = self.client.get('/customers/')
        create_response = self.client.get('/customers/create/')
        self.assertEqual(list_response.status_code, 403)
        self.assertEqual(create_response.status_code, 403)

    def test_edit_and_deactivate_customer(self):
        counterparty = Counterparty.objects.create(
            party_type=Counterparty.PARTY_PHYSICAL,
            full_name='Редактируемый заказчик',
            iin_bin='950404123456',
        )
        Customer.objects.create(counterparty=counterparty)
        self.client.login(username='registry_manager', password='test')
        response = self.client.post(
            f'/customers/{counterparty.pk}/edit/',
            {
                'party_type': 'physical',
                'full_name': 'Новое ФИО заказчика',
                'organization_name': '',
                'iin_bin': '950404123456',
                'phone': '+7 (700) 111-11-11',
                'email': 'demo@example.kz',
                'address': 'Новый адрес',
                'legal_address': '',
                'representative': '',
                'is_active': 'on',
            },
        )
        self.assertEqual(response.status_code, 302)
        counterparty.refresh_from_db()
        self.assertEqual(counterparty.full_name, 'Новое ФИО заказчика')
        toggle = self.client.post(f'/customers/{counterparty.pk}/toggle/')
        self.assertEqual(toggle.status_code, 302)
        counterparty.refresh_from_db()
        self.assertFalse(counterparty.is_active)

    def test_auditor_can_view_but_not_create(self):
        counterparty = Counterparty.objects.create(
            party_type=Counterparty.PARTY_LEGAL,
            organization_name='Доступный аудитору',
            iin_bin='960505123456',
        )
        Executor.objects.create(counterparty=counterparty)
        self.client.login(username='registry_auditor', password='test')
        response = self.client.get('/executors/')
        create_response = self.client.get('/executors/create/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(create_response.status_code, 403)
