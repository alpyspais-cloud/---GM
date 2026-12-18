from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from accounts.models import Organization, UserProfile
from expertise.models import ExpertAssignment, ExpertiseCase, Remark
from projects.models import Project
from applications.models import Application
from contracts.models import Contract
from counterparties.models import Counterparty, Customer, Executor
from documents.models import Document
from workflows.models import WorkCompletionAct, WorkExecution
from django.core.files.uploadedfile import SimpleUploadedFile
from core.models import Notification
from core.notifications import create_notification

class HomePageTests(TestCase):
    def test_home_page_redirects_to_login(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response['Location'])


class AnalyticsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='analytics_admin',
            email='',
            password='test',
        )
        self.client.login(username='analytics_admin', password='test')

    def test_analytics_page_and_api(self):
        page = self.client.get('/analytics/')
        api = self.client.get('/analytics/api/')
        self.assertEqual(page.status_code, 200)
        self.assertEqual(api.status_code, 200)
        self.assertIn('total_projects', api.json())

    def test_pdf_export(self):
        response = self.client.get('/analytics/export/pdf/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))

    def test_excel_export(self):
        response = self.client.get('/analytics/export/xlsx/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openpyxl-officedocument.spreadsheetml.sheet',
        )
        self.assertTrue(response.content.startswith(b'PK'))


class AnalyticsDataTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='analytics_data_admin',
            email='',
            password='test',
        )
        self.organization = Organization.objects.create(
            name='Аналитическая организация',
            bin='555555555555',
        )
        self.foreign_org = Organization.objects.create(
            name='Другая организация',
            bin='666666666666',
        )
        self.expert = User.objects.create_user('analytics_expert', password='test')
        UserProfile.objects.create(
            user=self.expert,
            organization=self.organization,
            role='expert',
        )
        self.project = Project.objects.create(
            name='Аналитический проект',
            object_name='Объект',
            customer_name='Заказчик',
            designer_name='Проектировщик',
            location='Алматы',
            organization=self.organization,
            created_by=self.admin,
            status='completed',
        )
        self.case = ExpertiseCase.objects.create(
            project=self.project,
            manager=self.admin,
            status='completed',
        )
        self.assignment = ExpertAssignment.objects.create(
            case=self.case,
            expert=self.expert,
            section='architecture',
            status='completed',
        )
        Remark.objects.create(
            assignment=self.assignment,
            author=self.expert,
            title='Открытое замечание',
            description='Описание',
            category='critical',
            status='prepared',
        )
        Remark.objects.create(
            assignment=self.assignment,
            author=self.expert,
            title='Закрытое замечание',
            description='Описание',
            category='minor',
            status='closed',
        )
        self.client.login(username='analytics_data_admin', password='test')

    def test_analytics_counts_match_database(self):
        page = self.client.get('/analytics/')
        api = self.client.get('/analytics/api/')
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context['total_projects'], 1)
        self.assertEqual(page.context['total_cases'], 1)
        self.assertEqual(page.context['open_remarks'], 1)
        payload = api.json()
        self.assertEqual(payload['total_projects'], 1)
        self.assertEqual(payload['total_cases'], 1)
        self.assertEqual(payload['open_remarks'], 1)

    def test_organization_filter(self):
        foreign_project = Project.objects.create(
            name='Иностранный проект',
            object_name='Другой объект',
            customer_name='Другой заказчик',
            designer_name='Другой проектировщик',
            location='Астана',
            organization=self.foreign_org,
            created_by=self.admin,
            status='draft',
        )
        response = self.client.get('/analytics/', {
            'organization': self.organization.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Аналитическая организация')
        self.assertEqual(response.context['total_projects'], 1)

    def test_date_filter(self):
        today = timezone.localdate()
        response = self.client.get('/analytics/', {
            'date_from': today.strftime('%Y-%m-%d'),
            'date_to': today.strftime('%Y-%m-%d'),
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['total_projects'], 1)

    def test_filtered_exports_have_download_headers(self):
        query = f'?organization={self.organization.pk}'
        pdf = self.client.get('/analytics/export/pdf/' + query)
        xlsx = self.client.get('/analytics/export/xlsx/' + query)
        self.assertEqual(pdf.status_code, 200)
        self.assertIn('attachment', pdf['Content-Disposition'])
        self.assertEqual(xlsx.status_code, 200)
        self.assertIn('attachment', xlsx['Content-Disposition'])


class NotificationSystemTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('notification_owner', password='test')
        self.foreign = User.objects.create_user('notification_foreign', password='test')

    def test_personal_notifications_and_mark_read(self):
        item = create_notification(
            recipient=self.owner,
            title='Тестовое уведомление',
            text='Описание',
            notification_type=Notification.TYPE_SYSTEM,
            route_name='',
            dedupe_key='test-personal',
        )
        self.client.login(username='notification_owner', password='test')
        response = self.client.get('/notifications/')
        self.assertContains(response, 'Тестовое уведомление')
        read = self.client.post(f'/notifications/{item.pk}/read/')
        self.assertEqual(read.status_code, 302)
        item.refresh_from_db()
        self.assertTrue(item.is_read)
        self.assertIsNotNone(item.read_at)

    def test_foreign_notification_cannot_be_read(self):
        item = create_notification(
            recipient=self.owner,
            title='Чужое уведомление',
            text='Секрет',
            notification_type=Notification.TYPE_SYSTEM,
        )
        self.client.login(username='notification_foreign', password='test')
        response = self.client.post(f'/notifications/{item.pk}/read/')
        self.assertEqual(response.status_code, 403)
        item.refresh_from_db()
        self.assertFalse(item.is_read)

    def test_mark_all_and_deduplication(self):
        create_notification(
            recipient=self.owner,
            title='Первое',
            text='Первое',
            dedupe_key='same-event',
        )
        duplicate = create_notification(
            recipient=self.owner,
            title='Дубликат',
            text='Дубликат',
            dedupe_key='same-event',
        )
        self.assertEqual(
            Notification.objects.filter(recipient=self.owner, dedupe_key='same-event').count(),
            1,
        )
        self.client.login(username='notification_owner', password='test')
        response = self.client.post('/notifications/read-all/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Notification.objects.filter(recipient=self.owner, is_read=False).count(),
            0,
        )


class GlobalSearchTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Поисковая организация',
            bin='888888888888',
        )
        self.foreign_org = Organization.objects.create(
            name='Чужая организация',
            bin='999999999999',
        )
        self.manager = User.objects.create_user('search_manager', password='test')
        self.customer_user = User.objects.create_user('search_customer', password='test')
        self.foreign_customer_user = User.objects.create_user('search_foreign', password='test')
        self.executor_user = User.objects.create_user('search_executor', password='test')
        UserProfile.objects.create(user=self.manager, organization=self.organization, role='manager')
        UserProfile.objects.create(user=self.customer_user, organization=self.organization, role='customer')
        UserProfile.objects.create(user=self.foreign_customer_user, organization=self.foreign_org, role='customer')
        UserProfile.objects.create(user=self.executor_user, organization=self.organization, role='executor')

        customer_cp = Counterparty.objects.create(
            party_type='legal',
            organization_name='Поисковый заказчик',
            iin_bin='101010101010',
        )
        foreign_cp = Counterparty.objects.create(
            party_type='legal',
            organization_name='Чужой заказчик',
            iin_bin='202020202020',
        )
        executor_cp = Counterparty.objects.create(
            party_type='legal',
            organization_name='Поисковый исполнитель',
            iin_bin='303030303030',
        )
        self.customer = Customer.objects.create(counterparty=customer_cp, user=self.customer_user)
        self.foreign_customer = Customer.objects.create(counterparty=foreign_cp, user=self.foreign_customer_user)
        self.executor = Executor.objects.create(counterparty=executor_cp, user=self.executor_user)

        self.project = Project.objects.create(
            name='Поисковый проект Альфа',
            object_name='Объект Альфа',
            customer_name='Поисковый заказчик',
            designer_name='Проектировщик',
            location='Алматы',
            organization=self.organization,
            created_by=self.customer_user,
            status='review',
        )
        self.application = Application.objects.create(
            customer=self.customer,
            executor=self.executor,
            title='Заявка поиска Альфа',
            description='Описание частичного поиска',
            service_type='Архитектура',
            object_name='Объект Альфа',
            status=Application.STATUS_IN_PROGRESS,
            created_by=self.customer_user,
            organization=self.organization,
            project=self.project,
        )
        self.contract = Contract.objects.create(
            application=self.application,
            customer=self.customer,
            executor=self.executor,
            subject='Договор поиска Альфа',
            work_description='Работы по поисковому договору',
            amount='100000',
            created_by=self.manager,
        )
        self.execution = WorkExecution.objects.create(
            application=self.application,
            contract=self.contract,
            customer=self.customer,
            executor=self.executor,
            title='Выполнение поиска',
            progress=50,
            responsible=self.executor_user,
        )
        self.act = WorkCompletionAct.objects.create(
            execution=self.execution,
            application=self.application,
            contract=self.contract,
            customer=self.customer,
            executor=self.executor,
            description='АВР поиска',
            amount='100000',
        )
        self.document = Document.objects.create(
            title='Документ поиска Альфа',
            document_number='DOC-SEARCH-001',
            document_type='additional',
            file=SimpleUploadedFile('search.pdf', b'%PDF-1.4 search'),
            project=self.project,
            uploaded_by=self.manager,
        )

    def test_application_registration_and_partial_search(self):
        self.client.login(username='search_manager', password='test')
        response = self.client.get('/search/', {'q': 'Альфа'})
        self.assertEqual(response.status_code, 200)
        response = self.client.get('/search/', {'q': self.application.registration_number})
        self.assertContains(response, self.application.registration_number)
        response = self.client.get('/search/suggest/', {'q': 'Аль'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['results'])

    def test_search_contract_customer_executor_document_and_act(self):
        self.client.login(username='search_manager', password='test')
        for query in (
            'Договор поиска',
            'Поисковый заказчик',
            'Поисковый исполнитель',
            'DOC-SEARCH',
            'АВР поиска',
        ):
            response = self.client.get('/search/', {'q': query})
            self.assertEqual(response.status_code, 200)

    def test_empty_search_and_category_filter(self):
        self.client.login(username='search_manager', password='test')
        empty = self.client.get('/search/', {'q': ''})
        self.assertEqual(empty.status_code, 200)
        filtered = self.client.get('/search/', {'q': 'Поиск', 'type': 'contract'})
        self.assertEqual(filtered.status_code, 200)

    def test_customer_cannot_find_foreign_application(self):
        foreign_application = Application.objects.create(
            customer=self.foreign_customer,
            title='Чужая заявка поиска',
            description='Не для клиента',
            service_type='Архитектура',
            object_name='Чужой объект',
            status=Application.STATUS_IN_PROGRESS,
            created_by=self.foreign_customer_user,
            organization=self.foreign_org,
        )
        self.client.login(username='search_customer', password='test')
        response = self.client.get('/search/', {'q': 'Чужая заявка'})
        self.assertNotContains(response, foreign_application.registration_number)
        self.assertNotContains(response, 'Чужая заявка поиска')


class SeedDemoTests(TestCase):
    def test_seed_demo_is_idempotent(self):
        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                call_command('seed_demo', verbosity=0)
                first_counts = (
                    Organization.objects.count(),
                    User.objects.filter(username__startswith='demo_').count(),
                    Project.objects.filter(name__startswith='Демо-проект').count(),
                )
                call_command('seed_demo', verbosity=0)
                second_counts = (
                    Organization.objects.count(),
                    User.objects.filter(username__startswith='demo_').count(),
                    Project.objects.filter(name__startswith='Демо-проект').count(),
                )
                self.assertEqual(first_counts, second_counts)
                self.assertTrue(User.objects.filter(username='demo_manager').exists())


class BackupSystemTests(TransactionTestCase):
    def test_backup_contains_database_and_media_and_prunes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            media_root = tmp_path / 'media'
            (media_root / 'nested').mkdir(parents=True)
            (media_root / 'nested' / 'file.txt').write_text(
                'demo media', encoding='utf-8'
            )
            output = tmp_path / 'backups'
            User.objects.create_user('backup_user', password='test')

            with override_settings(MEDIA_ROOT=media_root):
                for _ in range(3):
                    call_command(
                        'backup_system',
                        output=str(output),
                        keep=2,
                        verbosity=0,
                    )

            archives = sorted(output.glob('ncis_kve_backup_*.zip'))
            self.assertEqual(len(archives), 2)
            with zipfile.ZipFile(archives[-1]) as archive:
                names = archive.namelist()
                self.assertIn('db.sqlite3', names)
                self.assertIn('media/nested/file.txt', names)
                self.assertIn('manifest.json', names)
                manifest = json.loads(archive.read('manifest.json'))
                self.assertEqual(manifest['media_files'], 1)
                archive.extract('db.sqlite3', tmp_path)
            connection = sqlite3.connect(tmp_path / 'db.sqlite3')
            try:
                count = connection.execute(
                    "SELECT COUNT(*) FROM auth_user WHERE username = 'backup_user'"
                ).fetchone()[0]
            finally:
                connection.close()
            self.assertEqual(count, 1)

    def test_backup_can_skip_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'backups'
            call_command(
                'backup_system',
                output=str(output),
                keep=1,
                no_media=True,
                verbosity=0,
            )
            archive_path = next(output.glob('ncis_kve_backup_*.zip'))
            with zipfile.ZipFile(archive_path) as archive:
                self.assertNotIn('media/', archive.namelist())
                manifest = json.loads(archive.read('manifest.json'))
                self.assertFalse(manifest['media_included'])


@override_settings(DEBUG=False)
class ErrorPageTests(TestCase):
    def test_custom_404_page(self):
        response = self.client.get('/this-page-does-not-exist/')
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, 'Страница не найдена', status_code=404)

    def test_custom_403_page(self):
        user = User.objects.create_user('forbidden_customer', password='test')
        UserProfile.objects.create(user=user, role='customer')
        self.client.login(username='forbidden_customer', password='test')
        response = self.client.get('/customers/')
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, 'Доступ запрещён', status_code=403)
