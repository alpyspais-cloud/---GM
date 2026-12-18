from django.contrib.auth.models import User
from django.test import TestCase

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
