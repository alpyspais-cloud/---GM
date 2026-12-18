from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from accounts.models import Organization, UserProfile
from .models import Project


class ProjectAccessTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Организация проектов',
            bin='333333333333',
        )
        self.foreign_organization = Organization.objects.create(
            name='Чужая организация',
            bin='444444444444',
        )
        self.user = User.objects.create_user('project_admin', password='test')
        UserProfile.objects.create(
            user=self.user,
            organization=self.organization,
            role='org_admin',
        )
        self.project = Project.objects.create(
            name='Свой проект',
            object_name='Свой объект',
            customer_name='Заказчик',
            designer_name='Проектировщик',
            location='Алматы',
            organization=self.organization,
            created_by=self.user,
            status='draft',
        )
        foreign_user = User.objects.create_user('foreign_admin', password='test')
        UserProfile.objects.create(
            user=foreign_user,
            organization=self.foreign_organization,
            role='org_admin',
        )
        self.foreign_project = Project.objects.create(
            name='Чужой проект',
            object_name='Чужой объект',
            customer_name='Чужой заказчик',
            designer_name='Чужой проектировщик',
            location='Астана',
            organization=self.foreign_organization,
            created_by=foreign_user,
            status='submitted',
        )
        self.client.login(username='project_admin', password='test')

    def test_project_creation_uses_profile_organization(self):
        response = self.client.post('/projects/create/', {
            'name': 'Новый проект',
            'object_name': 'Новый объект',
            'customer_name': 'Новый заказчик',
            'designer_name': 'Новый проектировщик',
            'location': 'Шымкент',
            'stage': 'design',
            'status': 'draft',
            'description': 'Описание',
        })
        self.assertEqual(response.status_code, 302)
        project = Project.objects.get(name='Новый проект')
        self.assertEqual(project.organization, self.organization)
        self.assertEqual(project.created_by, self.user)

    def test_cross_organization_project_detail_is_forbidden(self):
        response = self.client.get(f'/projects/{self.foreign_project.pk}/')
        self.assertEqual(response.status_code, 404)

    def test_project_search_and_status_filter(self):
        response = self.client.get('/projects/', {
            'q': 'Свой',
            'status': 'draft',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Свой проект')
        self.assertNotContains(response, 'Чужой проект')


class ProjectNumberingTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Нумерация проектов',
            bin='555555555555',
        )
        self.user = User.objects.create_user('number_admin', password='test')
        UserProfile.objects.create(
            user=self.user,
            organization=self.organization,
            role='org_admin',
        )
        self.client.login(username='number_admin', password='test')

    def create_project(self, name):
        return Project.objects.create(
            name=name,
            object_name=f'Объект {name}',
            customer_name='Заказчик',
            designer_name='Проектировщик',
            location='Алматы',
            organization=self.organization,
            created_by=self.user,
        )

    def test_project_numbers_are_assigned_automatically_and_sequentially(self):
        current_year = timezone.localdate().year
        first = self.create_project('Первый нумерованный')
        second = self.create_project('Второй нумерованный')
        self.assertRegex(first.number, rf'^П-{current_year}-\d{{4}}$')
        self.assertEqual(first.number, f'П-{current_year}-0001')
        self.assertEqual(second.number, f'П-{current_year}-0002')
        self.assertEqual(Project.generate_number(), f'П-{current_year}-0003')

    def test_existing_project_number_is_preserved_on_edit(self):
        project = self.create_project('Проект с номером')
        original_number = project.number
        project.name = 'Проект с новым названием'
        project.save()
        project.refresh_from_db()
        self.assertEqual(project.number, original_number)

    def test_project_number_is_shown_and_searchable(self):
        project = self.create_project('Поиск по номеру')
        list_response = self.client.get('/projects/', {'q': project.number})
        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, project.number)
        self.assertContains(list_response, 'Поиск по номеру')

        detail_response = self.client.get(f'/projects/{project.pk}/')
        self.assertEqual(detail_response.status_code, 200)
        self.assertContains(detail_response, f'Номер проекта')
        self.assertContains(detail_response, project.number)

        global_response = self.client.get('/search/', {'q': project.number})
        self.assertEqual(global_response.status_code, 200)
        self.assertContains(global_response, 'Поиск по номеру')

    def test_created_through_form_project_gets_number(self):
        response = self.client.post('/projects/create/', {
            'name': 'Проект из формы',
            'object_name': 'Объект формы',
            'customer_name': 'Заказчик',
            'designer_name': 'Проектировщик',
            'location': 'Астана',
            'stage': 'design',
            'status': 'draft',
            'description': '',
        })
        self.assertEqual(response.status_code, 302)
        project = Project.objects.get(name='Проект из формы')
        self.assertTrue(project.number.startswith(f'П-{timezone.localdate().year}-'))
