from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase

from accounts.models import Organization, UserProfile
from projects.models import Project
from .models import ExpertAssignment, ExpertiseCase, Remark, RemarkResponse


class ExpertiseModuleTests(TestCase):
    def setUp(self):
        self.organization = Organization.objects.create(
            name='Тестовая организация',
            bin='123456789012',
        )
        self.manager = User.objects.create_user('manager', password='test')
        self.expert = User.objects.create_user('expert', password='test')
        self.other_expert = User.objects.create_user('other-expert', password='test')
        self.customer = User.objects.create_user('customer', password='test')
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
            user=self.other_expert,
            organization=self.organization,
            role='expert',
        )
        UserProfile.objects.create(
            user=self.customer,
            organization=self.organization,
            role='customer',
        )
        self.project = Project.objects.create(
            name='Тестовый проект',
            object_name='Тестовый объект',
            customer_name='Заказчик',
            designer_name='Проектировщик',
            location='Алматы',
            organization=self.organization,
            created_by=self.customer,
            status='review',
        )
        self.case = ExpertiseCase.objects.create(
            project=self.project,
            manager=self.manager,
            status='assignment',
        )

    def test_assignment_requires_expert_role_and_organization(self):
        assignment = ExpertAssignment(
            case=self.case,
            expert=self.expert,
            section='architecture',
        )
        assignment.save()

        assignment.conflict_of_interest = True
        with self.assertRaises(ValidationError):
            assignment.full_clean()

    def test_expert_can_only_open_own_assignment(self):
        assignment = ExpertAssignment.objects.create(
            case=self.case,
            expert=self.expert,
            section='architecture',
        )
        self.client.login(username='other-expert', password='test')
        response = self.client.get(f'/assignments/{assignment.pk}/')
        self.assertEqual(response.status_code, 403)

    def test_customer_can_open_owned_case_but_not_foreign_case(self):
        foreign_org = Organization.objects.create(
            name='Чужая организация',
            bin='987654321098',
        )
        foreign_project = Project.objects.create(
            name='Чужой проект',
            object_name='Чужой объект',
            customer_name='Другой заказчик',
            designer_name='Другой проектировщик',
            location='Астана',
            organization=foreign_org,
            created_by=self.manager,
        )
        foreign_case = ExpertiseCase.objects.create(
            project=foreign_project,
            manager=self.manager,
        )
        self.client.login(username='customer', password='test')
        own_response = self.client.get(f'/expertise/{self.case.pk}/')
        foreign_response = self.client.get(f'/expertise/{foreign_case.pk}/')
        self.assertEqual(own_response.status_code, 200)
        self.assertEqual(foreign_response.status_code, 403)

    def test_remark_and_response_workflow(self):
        assignment = ExpertAssignment.objects.create(
            case=self.case,
            expert=self.expert,
            section='construction',
        )
        self.client.login(username='expert', password='test')
        response = self.client.post(
            f'/assignments/{assignment.pk}/',
            {
                'remark_submit': '1',
                'title': 'Замечание',
                'description': 'Описание замечания',
                'normative_basis': 'Норматив',
                'category': 'major',
                'document_reference': 'Раздел 2',
            },
        )
        self.assertEqual(response.status_code, 302)
        remark = Remark.objects.get(title='Замечание')

        self.client.login(username='customer', password='test')
        response = self.client.post(
            f'/remarks/{remark.pk}/',
            {
                'response_submit': '1',
                'response_text': 'Ответ заказчика',
            },
        )
        self.assertEqual(response.status_code, 302)
        remark.refresh_from_db()
        self.assertEqual(remark.status, 'answered')
        self.assertTrue(RemarkResponse.objects.filter(
            remark=remark,
            response_text='Ответ заказчика',
        ).exists())
