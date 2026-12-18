from django.contrib.auth.models import User
from django.test import TestCase

from .models import Organization, UserProfile


class AccountsSecurityTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Первая организация',
            bin='111111111111',
        )
        self.user = User.objects.create_user('org_admin', password='test')
        UserProfile.objects.create(
            user=self.user,
            organization=self.organization,
            role='org_admin',
        )

    def test_login_page_and_authenticated_redirect(self):
        response = self.client.get('/login/')
        self.assertEqual(response.status_code, 200)
        login = self.client.post(
            '/login/',
            {'username': 'org_admin', 'password': 'test'},
        )
        self.assertEqual(login.status_code, 302)

    def test_anonymous_internal_pages_redirect_to_login(self):
        for url in (
            '/dashboard/', '/projects/', '/organizations/', '/users/',
            '/expertise/', '/remarks/', '/documents/', '/conclusions/',
            '/analytics/',
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn('/login/', response['Location'])

    def test_org_admin_only_sees_own_organization_users(self):
        foreign_org = Organization.objects.create(
            name='Вторая организация',
            bin='222222222222',
        )
        foreign_user = User.objects.create_user('foreign_user', password='test')
        UserProfile.objects.create(
            user=foreign_user,
            organization=foreign_org,
            role='expert',
        )
        self.client.login(username='org_admin', password='test')
        response = self.client.get('/users/')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'foreign_user')


class RegistrationTests(TestCase):
    def _payload(self, **overrides):
        data = {
            'username': 'new_customer',
            'email': 'new.customer@example.kz',
            'phone': '+7 (701) 111-22-33',
            'password1': 'StrongPass123!',
            'password2': 'StrongPass123!',
            'role': 'customer',
            'party_type': 'legal',
            'full_name': '',
            'organization_name': 'ТОО «Новый заказчик»',
            'iin_bin': '990101000123',
            'address': 'г. Алматы, ул. Тестовая, 1',
        }
        data.update(overrides)
        return data

    def test_register_legal_customer_and_auto_login(self):
        response = self.client.post('/register/', self._payload())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/dashboard/')
        from counterparties.models import Counterparty, Customer
        user = User.objects.get(username='new_customer')
        self.assertEqual(user.profile.role, 'customer')
        counterparty = Counterparty.objects.get(iin_bin='990101000123')
        self.assertEqual(counterparty.party_type, 'legal')
        self.assertEqual(counterparty.organization_name, 'ТОО «Новый заказчик»')
        customer = Customer.objects.get(counterparty=counterparty)
        self.assertEqual(customer.user_id, user.id)
        dashboard = self.client.get('/dashboard/')
        self.assertEqual(dashboard.status_code, 200)

    def test_register_physical_executor(self):
        response = self.client.post('/register/', self._payload(
            username='new_executor',
            email='new.executor@example.kz',
            role='executor',
            party_type='physical',
            organization_name='',
            full_name='Иванов Иван Иванович',
            iin_bin='990202000456',
        ))
        self.assertEqual(response.status_code, 302)
        from counterparties.models import Counterparty, Executor
        user = User.objects.get(username='new_executor')
        self.assertEqual(user.profile.role, 'executor')
        counterparty = Counterparty.objects.get(iin_bin='990202000456')
        self.assertEqual(counterparty.full_name, 'Иванов Иван Иванович')
        self.assertEqual(counterparty.organization_name, '')
        executor = Executor.objects.get(counterparty=counterparty)
        self.assertEqual(executor.user_id, user.id)

    def test_register_rejects_admin_role_and_duplicates(self):
        bad_role = self.client.post('/register/', self._payload(role='operator'))
        self.assertEqual(bad_role.status_code, 200)
        self.assertFalse(User.objects.filter(username='new_customer').exists())

        from counterparties.models import Counterparty
        Counterparty.objects.create(
            party_type='legal',
            organization_name='Занятый БИН',
            iin_bin='990101000999',
        )
        duplicate_iin = self.client.post(
            '/register/', self._payload(iin_bin='990101000999')
        )
        self.assertEqual(duplicate_iin.status_code, 200)
        self.assertContains(duplicate_iin, 'уже зарегистрирован')

        User.objects.create_user(
            username='existing_user',
            email='existing@example.kz',
            password='StrongPass123!',
        )
        duplicate_login = self.client.post(
            '/register/', self._payload(username='existing_user')
        )
        self.assertContains(duplicate_login, 'уже существует')

    def test_register_requires_org_name_for_legal_and_matching_passwords(self):
        response = self.client.post('/register/', self._payload(
            organization_name='',
            password2='DifferentPass123!',
            full_name='',
        ))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'необходимо указать наименование')
        self.assertContains(response, 'Пароли не совпадают')
        self.assertFalse(User.objects.filter(username='new_customer').exists())

    def test_register_rejects_weak_password(self):
        response = self.client.post('/register/', self._payload(
            password1='12345678', password2='12345678',
        ))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username='new_customer').exists())
