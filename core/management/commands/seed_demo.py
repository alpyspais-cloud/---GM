from datetime import timedelta

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Organization, UserProfile
from applications.models import (
    Application,
    ApplicationEvent,
    ApplicationStatusHistory,
    Conversation,
    Message,
    MessageAttachment,
)
from contracts.models import (
    Contract,
    ContractSignature,
    ContractStatusHistory,
    ContractVersion,
)
from counterparties.models import (
    Counterparty,
    Customer,
    Executor,
    ExecutorSpecialization,
)
from documents.models import Conclusion, Document, DocumentStatusHistory
from documents.services import DocumentTemplateError, generate_document
from expertise.models import (
    ActionLog,
    ExpertAssignment,
    ExpertiseCase,
    Remark,
    RemarkResponse,
)
from projects.models import Project
from support.models import (
    SupportAttachment,
    SupportMessage,
    SupportTicket,
    SupportTicketEvent,
)
from workflows.models import (
    WorkCompletionAct,
    WorkExecution,
    WorkExecutionEvent,
)


DEMO_PASSWORD = 'Demo12345!'

DEMO_ACCOUNTS = (
    ('demo_operator', 'Администратор системы (operator)'),
    ('demo_org_admin', 'Администратор организации (org_admin)'),
    ('demo_manager', 'Руководитель группы (manager)'),
    ('demo_director', 'Директор (director)'),
    ('demo_expert_1', 'Эксперт №1 (expert)'),
    ('demo_expert_2', 'Эксперт №2 (expert)'),
    ('demo_auditor', 'Аудитор (auditor)'),
    ('demo_customer', 'Заказчик (юр. лицо)'),
    ('demo_customer_phys', 'Заказчик (физ. лицо)'),
    ('demo_executor', 'Исполнитель (юр. лицо)'),
    ('demo_executor_phys', 'Исполнитель (физ. лицо)'),
    ('demo_support', 'Сотрудник техподдержки (support)'),
)

DEMO_PNG = (
    b'\x89PNG\r\n\x1a\n'
    b'\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x06\x00\x00\x00\x1f\x15\xc4\x89'
    b'\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01'
    b'\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
)


class Command(BaseCommand):
    help = 'Создаёт явно помеченные демонстрационные данные НЦИС-КВЭ без удаления существующих записей.'

    @transaction.atomic
    def handle(self, *args, **options):
        operator = self._user(
            'demo_operator', 'Operator', 'Demo',
            'operator', None, is_staff=True, is_superuser=True,
        )

        org_alpha = self._organization(
            'Демо Экспертная Организация А',
            '770101000001',
            'Демонстрационный адрес А',
        )
        org_beta = self._organization(
            'Демо Экспертная Организация Б',
            '770202000002',
            'Демонстрационный адрес Б',
        )

        org_admin = self._user(
            'demo_org_admin', 'Администратор', 'Организации',
            'org_admin', org_alpha,
        )
        manager = self._user(
            'demo_manager', 'Руководитель', 'Группы',
            'manager', org_alpha,
        )
        director = self._user(
            'demo_director', 'Директор', 'Демо',
            'director', org_alpha,
        )
        expert_one = self._user(
            'demo_expert_1', 'Эксперт', 'Первый',
            'expert', org_alpha,
        )
        expert_two = self._user(
            'demo_expert_2', 'Эксперт', 'Второй',
            'expert', org_beta,
        )
        customer_user = self._user(
            'demo_customer', 'Заказчик', 'Демо',
            'customer', org_alpha,
        )
        customer_phys_user = self._user(
            'demo_customer_phys', 'Заказчик', 'Физическое лицо',
            'customer', org_alpha,
        )
        executor_user = self._user(
            'demo_executor', 'Исполнитель', 'Демо',
            'executor', org_alpha,
        )
        executor_phys_user = self._user(
            'demo_executor_phys', 'Исполнитель', 'Физическое лицо',
            'executor', org_alpha,
        )
        support_user = self._user(
            'demo_support', 'Сотрудник', 'Поддержки',
            'support', org_alpha,
        )
        auditor = self._user(
            'demo_auditor', 'Аудитор', 'Демо',
            'auditor', org_beta,
        )

        # --- Реестры контрагентов: заказчики и исполнители (юр. и физ. лица) ---
        customer_cp_legal = self._counterparty(
            '880101000001',
            Counterparty.PARTY_LEGAL,
            organization_name='ТОО «Демо Заказчик»',
            phone='+7 (727) 000-00-01',
            email='customer@demo.example.kz',
            legal_address='г. Алматы, ул. Демонстрационная, 1',
            address='г. Алматы, ул. Демонстрационная, 1',
            representative='Директор Демо Заказчика',
        )
        customer_cp_physical = self._counterparty(
            '880101000002',
            Counterparty.PARTY_PHYSICAL,
            full_name='Демо Заказчик Физическое Лицо',
            phone='+7 (701) 000-00-02',
            email='customer.phys@demo.example.kz',
            address='г. Астана, ул. Демонстрационная, 2',
        )
        executor_cp_legal = self._counterparty(
            '880101000003',
            Counterparty.PARTY_LEGAL,
            organization_name='ТОО «Демо Исполнитель»',
            phone='+7 (727) 000-00-03',
            email='executor@demo.example.kz',
            legal_address='г. Алматы, пр. Демонстрационный, 3',
            address='г. Алматы, пр. Демонстрационный, 3',
            representative='Директор Демо Исполнителя',
        )
        executor_cp_physical = self._counterparty(
            '880101000004',
            Counterparty.PARTY_PHYSICAL,
            full_name='Демо Исполнитель Физическое Лицо',
            phone='+7 (701) 000-00-04',
            email='executor.phys@demo.example.kz',
            address='г. Шымкент, ул. Демонстрационная, 4',
        )

        customer_legal, _ = Customer.objects.get_or_create(
            counterparty=customer_cp_legal,
            defaults={'user': customer_user},
        )
        customer_physical, _ = Customer.objects.get_or_create(
            counterparty=customer_cp_physical,
            defaults={'user': customer_phys_user},
        )

        spec_architecture = self._specialization(
            'Архитектура',
            'Архитектурные решения и объёмно-планировочные решения.',
        )
        spec_construction = self._specialization(
            'Строительные решения',
            'Конструктивные и строительные решения.',
        )
        spec_engineering = self._specialization(
            'Инженерные системы',
            'Инженерное оборудование и сети.',
        )
        spec_expertise = self._specialization(
            'Строительная экспертиза',
            'Комплексная строительная экспертиза.',
        )

        executor_legal, _ = Executor.objects.get_or_create(
            counterparty=executor_cp_legal,
            defaults={
                'user': executor_user,
                'description': 'Демонстрационный исполнитель — юридическое лицо.',
            },
        )
        executor_legal.specializations.add(spec_architecture, spec_construction)

        executor_physical, _ = Executor.objects.get_or_create(
            counterparty=executor_cp_physical,
            defaults={
                'user': executor_phys_user,
                'description': 'Демонстрационный исполнитель — физическое лицо.',
            },
        )
        executor_physical.specializations.add(spec_engineering, spec_expertise)

        # --- Проекты, экспертные дела, замечания, заключение ---
        project_review = self._project(
            'Демо-проект: жилой комплекс А',
            org_alpha,
            customer_user,
            'review',
            'Алматы, демонстрационный объект',
        )
        project_completed = self._project(
            'Демо-проект: административный корпус Б',
            org_beta,
            customer_user,
            'completed',
            'Астана, демонстрационный объект',
        )
        project_revision = self._project(
            'Демо-проект: инженерная инфраструктура В',
            org_alpha,
            customer_user,
            'revision',
            'Шымкент, демонстрационный объект',
        )

        case_review = self._expertise_case(
            project_review,
            manager,
            'review',
            'Дело находится на рассмотрении.',
        )
        case_completed = self._expertise_case(
            project_completed,
            manager,
            'completed',
            'Дело завершено для демонстрации заключения.',
        )
        case_revision = self._expertise_case(
            project_revision,
            manager,
            'revision',
            'Дело отправлено на доработку.',
        )

        assignment_review = self._assignment(
            case_review,
            expert_one,
            'architecture',
            'working',
        )
        assignment_completed = self._assignment(
            case_completed,
            expert_two,
            'construction',
            'completed',
        )
        assignment_revision = self._assignment(
            case_revision,
            expert_one,
            'engineering',
            'submitted',
        )

        remark = self._remark(
            assignment_review,
            expert_one,
            'Демо-замечание по архитектурному разделу',
            'Для демонстрации предусмотрена текстовая формулировка замечания.',
            'critical',
            'sent',
        )
        if not RemarkResponse.objects.filter(
            remark=remark,
            author=customer_user,
        ).exists():
            RemarkResponse.objects.create(
                remark=remark,
                author=customer_user,
                response_text='Демо-ответ заказчика на замечание.',
            )
            remark.status = 'answered'
            remark.save(update_fields=['status', 'updated_at'])

        self._remark(
            assignment_completed,
            expert_two,
            'Закрытое демо-замечание',
            'Демонстрационное замечание закрыто.',
            'minor',
            'closed',
        )

        conclusion = None
        if not hasattr(case_completed, 'conclusion'):
            conclusion = Conclusion.objects.create(
                registration_number='DEMO-КВЭ-2026-001',
                project=project_completed,
                expertise_case=case_completed,
                review_result='Демонстрационный результат комплексного рассмотрения проектной документации.',
                final_result='positive',
                status='draft',
                created_by=manager,
            )
            DocumentStatusHistory.objects.create(
                conclusion=conclusion,
                status=conclusion.get_status_display(),
                changed_by=manager,
                comment='Демонстрационное заключение создано seed_demo.',
            )
        else:
            conclusion = case_completed.conclusion

        self._document(
            title='Демо исходная документация',
            number='DEMO-DOC-001',
            document_type='source',
            project=project_review,
            case=case_review,
            uploader=customer_user,
        )

        # --- Демо-заявки, договоры, выполнения работ и АВР ---
        today = timezone.localdate()

        app_draft = self._application(
            title='Демо-заявка: черновик для редактирования',
            customer=customer_legal,
            executor=None,
            status=Application.STATUS_DRAFT,
            created_by=customer_user,
            organization=org_alpha,
            service_type='Архитектура',
            object_name='Жилой комплекс «Демо-А»',
            object_address='г. Алматы, мкр. Демонстрационный, 10',
            description='Черновик заявки заказчика: можно открыть и отредактировать.',
        )
        self._generate_document(app_draft, customer_user, 'Демонстрационное формирование заявки')

        app_waiting = self._application(
            title='Демо-заявка: договор ожидает подписи заказчика',
            customer=customer_legal,
            executor=executor_legal,
            status=Application.STATUS_WAITING_CONTRACT,
            created_by=manager,
            organization=org_alpha,
            service_type='Архитектура',
            object_name='Жилой комплекс «Демо-Б»',
            object_address='г. Алматы, пр. Демонстрационный, 20',
            description='Заявка с договором в статусе «Ожидает подписи заказчика» для демонстрации ЭЦП.',
            project=project_review,
            expertise_case=case_review,
        )
        contract_waiting = self._contract(
            app_waiting,
            subject='Договор на экспертизу архитектурных решений',
            work_description='Проведение экспертизы архитектурных решений жилого комплекса «Демо-Б».',
            amount='250000.00',
            status=Contract.STATUS_AWAITING_CUSTOMER,
            created_by=manager,
            execution_term='30 календарных дней',
        )
        self._signature_records(contract_waiting, signed=False)
        self._contract_history(contract_waiting, manager, 'Создан демонстрационный договор, ожидает подписи заказчика.')
        self._generate_document(contract_waiting, manager, 'Демонстрационное формирование договора')
        self._generate_document(app_waiting, manager, 'Демонстрационное формирование заявки')

        app_progress = self._application(
            title='Демо-заявка: работы в процессе',
            customer=customer_physical,
            executor=executor_physical,
            status=Application.STATUS_IN_PROGRESS,
            created_by=customer_phys_user,
            organization=org_alpha,
            service_type='Инженерные системы',
            object_name='Инженерная инфраструктура «Демо-В»',
            object_address='г. Шымкент, ул. Демонстрационная, 30',
            description='Заявка с подписанным договором, выполняемыми работами и чатом сторон.',
        )
        contract_progress = self._contract(
            app_progress,
            subject='Договор на проектирование инженерных систем',
            work_description='Разработка разделов инженерных систем для объекта «Демо-В».',
            amount='120000.00',
            status=Contract.STATUS_SIGNED,
            created_by=manager,
            execution_term='20 календарных дней',
        )
        self._signature_records(contract_progress, signed=True)
        self._contract_history(contract_progress, manager, 'Договор подписан сторонами (демо-данные).')
        self._generate_document(contract_progress, manager, 'Демонстрационное формирование договора')
        self._generate_document(app_progress, manager, 'Демонстрационное формирование заявки')

        execution_progress = self._execution(
            application=app_progress,
            contract=contract_progress,
            title='Выполнение работ по инженерным системам',
            description='Ведётся разработка разделов инженерных систем.',
            status=WorkExecution.STATUS_IN_PROGRESS,
            progress=60,
            responsible=executor_phys_user,
            start_date=today - timedelta(days=5),
        )
        self._execution_event(
            execution_progress,
            executor_phys_user,
            'Начало работ',
            'Демонстрационное выполнение работ переведено в статус «В работе».',
        )
        self._chat_demo(app_progress, customer_phys_user, executor_phys_user)

        app_done = self._application(
            title='Демо-заявка: завершённые работы',
            customer=customer_legal,
            executor=executor_legal,
            status=Application.STATUS_COMPLETED,
            created_by=manager,
            organization=org_alpha,
            service_type='Архитектура',
            object_name='Административный корпус «Демо-Г»',
            object_address='г. Астана, ул. Демонстрационная, 40',
            description='Заявка с подписанным и завершённым АВР для демонстрации истории.',
        )
        contract_done = self._contract(
            app_done,
            subject='Договор на экспертизу административного корпуса',
            work_description='Комплексная экспертиза проектной документации административного корпуса «Демо-Г».',
            amount='180000.00',
            status=Contract.STATUS_COMPLETED,
            created_by=manager,
            execution_term='45 календарных дней',
        )
        self._signature_records(contract_done, signed=True)
        self._contract_history(contract_done, manager, 'Договор подписан и завершён (демо-данные).')
        self._generate_document(contract_done, manager, 'Демонстрационное формирование договора')
        self._generate_document(app_done, manager, 'Демонстрационное формирование заявки')

        execution_done = self._execution(
            application=app_done,
            contract=contract_done,
            title='Выполнение работ по административному корпусу',
            description='Работы выполнены в полном объёме.',
            status=WorkExecution.STATUS_COMPLETED,
            progress=100,
            responsible=executor_user,
            start_date=today - timedelta(days=40),
            actual_end_date=today - timedelta(days=5),
        )
        completed_act = self._act(
            execution_done,
            description='Экспертиза выполнена в полном объёме, замечания устранены.',
            amount='180000.00',
            status=WorkCompletionAct.STATUS_COMPLETED,
            work_date=today - timedelta(days=5),
        )
        self._generate_document(completed_act, manager, 'Демонстрационное формирование АВР')
        self._execution_event(
            execution_done,
            manager,
            'Завершение АВР',
            'Демонстрационный АВР завершён, выполнение и заявка закрыты.',
        )

        self._support_demo(customer_user, support_user)

        if conclusion:
            self._generate_document(conclusion, manager, 'Демонстрационное формирование заключения')

        self.stdout.write(self.style.SUCCESS(
            'Демонстрационные данные НЦИС-КВЭ подготовлены.'
        ))
        self.stdout.write(
            'Демо-аккаунты: ' + ', '.join(username for username, _ in DEMO_ACCOUNTS)
        )
        for username, description in DEMO_ACCOUNTS:
            self.stdout.write(f'  {username} — {description}')
        self.stdout.write(f'Пароль всех демонстрационных аккаунтов: {DEMO_PASSWORD}')

    # ------------------------------------------------------------------
    # Существующие вспомогательные методы (сохранены для совместимости)
    # ------------------------------------------------------------------

    def _organization(self, name, bin_value, address):
        organization, _ = Organization.objects.get_or_create(
            bin=bin_value,
            defaults={
                'name': name,
                'address': address,
                'phone': '+7 (700) 000-00-00',
                'email': 'demo@example.kz',
            },
        )
        return organization

    def _user(
        self,
        username,
        first_name,
        last_name,
        role,
        organization,
        is_staff=False,
        is_superuser=False,
    ):
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                'first_name': first_name,
                'last_name': last_name,
                'email': f'{username}@example.kz',
                'is_staff': is_staff,
                'is_superuser': is_superuser,
                'is_active': True,
            },
        )
        if not created:
            user.first_name = first_name
            user.last_name = last_name
            user.is_staff = is_staff or user.is_staff
            user.is_superuser = is_superuser or user.is_superuser
            user.is_active = True
            user.save()
        user.set_password(DEMO_PASSWORD)
        user.save(update_fields=['password'])

        UserProfile.objects.update_or_create(
            user=user,
            defaults={
                'organization': organization,
                'role': role,
                'phone': '+7 (700) 000-00-00',
            },
        )
        return user

    def _project(self, name, organization, customer, status, location):
        project, _ = Project.objects.get_or_create(
            name=name,
            organization=organization,
            defaults={
                'object_name': 'Демонстрационный объект',
                'customer_name': 'Демонстрационный заказчик',
                'designer_name': 'Демонстрационный проектировщик',
                'location': location,
                'created_by': customer,
                'stage': 'design',
                'status': status,
                'description': 'Демонстрационные данные создано командой seed_demo.',
            },
        )
        return project

    def _expertise_case(self, project, manager, status, description):
        case, _ = ExpertiseCase.objects.get_or_create(
            project=project,
            defaults={
                'manager': manager,
                'status': status,
                'description': description,
                'deadline': timezone.localdate(),
            },
        )
        return case

    def _assignment(self, case, expert, section, status):
        assignment, _ = ExpertAssignment.objects.get_or_create(
            case=case,
            expert=expert,
            section=section,
            defaults={
                'status': status,
                'deadline': timezone.localdate(),
                'conflict_of_interest': False,
            },
        )
        return assignment

    def _remark(self, assignment, author, title, description, category, status):
        remark, _ = Remark.objects.get_or_create(
            assignment=assignment,
            title=title,
            defaults={
                'author': author,
                'description': description,
                'normative_basis': 'Демонстрационная ссылка на нормативный документ.',
                'category': category,
                'document_reference': 'Демо-раздел документации',
                'status': status,
            },
        )
        return remark

    def _document(self, title, number, document_type, project, case, uploader):
        document = Document.objects.filter(document_number=number).first()
        if document:
            return document, False
        document = Document(
            title=title,
            document_number=number,
            document_type=document_type,
            description='Демонстрационный PDF-файл для защиты проекта.',
            project=project,
            expertise_case=case,
            uploaded_by=uploader,
        )
        document.file.save(
            'demo-document.pdf',
            ContentFile(
                b'%PDF-1.4\n'
                b'1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n'
                b'2 0 obj<</Type/Pages/Count 0/Kids[]>>endobj\n'
                b'trailer<</Root 1 0 R>>\n'
                b'%%EOF\n'
            ),
            save=True,
        )
        return document, True

    # ------------------------------------------------------------------
    # Новые вспомогательные методы для сквозного демо-сценария
    # ------------------------------------------------------------------

    def _counterparty(self, iin_bin, party_type, **defaults):
        counterparty, _ = Counterparty.objects.get_or_create(
            iin_bin=iin_bin,
            defaults={'party_type': party_type, **defaults},
        )
        return counterparty

    def _specialization(self, name, description=''):
        specialization, _ = ExecutorSpecialization.objects.get_or_create(
            name=name,
            defaults={'description': description},
        )
        return specialization

    def _application(
        self,
        title,
        customer,
        executor,
        status,
        created_by,
        organization,
        service_type,
        object_name,
        object_address='',
        description='',
        project=None,
        expertise_case=None,
    ):
        application, created = Application.objects.get_or_create(
            title=title,
            defaults={
                'customer': customer,
                'executor': executor,
                'status': status,
                'created_by': created_by,
                'organization': organization,
                'service_type': service_type,
                'object_name': object_name,
                'object_address': object_address,
                'description': description,
                'project': project,
                'expertise_case': expertise_case,
                'desired_deadline': timezone.localdate() + timedelta(days=30),
            },
        )
        if created:
            ApplicationStatusHistory.objects.create(
                application=application,
                old_status=status,
                new_status=status,
                user=created_by,
                description='Демонстрационная заявка создана seed_demo.',
            )
            ApplicationEvent.objects.create(
                application=application,
                user=created_by,
                action='Создание заявки',
                description='Демонстрационная заявка создана командой seed_demo.',
            )
        return application

    def _contract(
        self,
        application,
        subject,
        work_description,
        amount,
        status,
        created_by,
        execution_term='',
    ):
        contract, created = Contract.objects.get_or_create(
            application=application,
            defaults={
                'subject': subject,
                'work_description': work_description,
                'amount': amount,
                'currency': 'KZT',
                'status': status,
                'created_by': created_by,
                'execution_term': execution_term,
            },
        )
        if created:
            ContractVersion.objects.create(
                contract=contract,
                version_number=1,
                changed_by=created_by,
                reason='Первичная версия договора (демо-данные).',
                snapshot_text=(
                    f'Номер: {contract.registration_number}\n'
                    f'Предмет: {contract.subject}\n'
                    f'Стоимость: {contract.amount} {contract.currency}'
                ),
            )
        return contract

    def _signature_records(self, contract, signed):
        now = timezone.now()
        for side in (
            ContractSignature.SIDE_CUSTOMER,
            ContractSignature.SIDE_EXECUTOR,
        ):
            defaults = {
                'status': (
                    ContractSignature.STATUS_SIGNED
                    if signed
                    else ContractSignature.STATUS_NOT_SIGNED
                ),
            }
            if signed:
                defaults.update({
                    'verified_at': now,
                    'requested_at': now,
                    'external_request_id': f'DEMO-{contract.pk}-{side}',
                    'certificate_subject': 'Демо-сертификат НУЦ РК (демонстрационные данные)',
                })
            ContractSignature.objects.get_or_create(
                contract=contract,
                side=side,
                defaults=defaults,
            )

    def _contract_history(self, contract, user, description):
        ContractStatusHistory.objects.get_or_create(
            contract=contract,
            user=user,
            description=description,
            defaults={
                'old_status': contract.status,
                'new_status': contract.status,
            },
        )

    def _execution(
        self,
        application,
        contract,
        title,
        description,
        status,
        progress,
        responsible,
        start_date=None,
        actual_end_date=None,
    ):
        execution, created = WorkExecution.objects.get_or_create(
            contract=contract,
            title=title,
            defaults={
                'application': application,
                'description': description,
                'status': status,
                'progress': progress,
                'responsible': responsible,
                'start_date': start_date,
                'actual_end_date': actual_end_date,
            },
        )
        return execution

    def _execution_event(self, execution, user, action, description):
        WorkExecutionEvent.objects.get_or_create(
            execution=execution,
            action=action,
            defaults={'user': user, 'description': description},
        )

    def _act(self, execution, description, amount, status, work_date):
        act, created = WorkCompletionAct.objects.get_or_create(
            execution=execution,
            defaults={
                'application': execution.application,
                'contract': execution.contract,
                'customer': execution.customer,
                'executor': execution.executor,
                'description': description,
                'amount': amount,
                'status': status,
                'work_date': work_date,
                'customer_signed_at': timezone.now(),
                'executor_signed_at': timezone.now(),
            },
        )
        return act

    def _send_chat_message(self, conversation, author, text):
        message, _ = Message.objects.get_or_create(
            conversation=conversation,
            author=author,
            text=text,
        )
        return message

    def _attach_file(self, model, parent_field, parent, original_name, content):
        existing = model.objects.filter(
            **{parent_field: parent},
            original_name=original_name,
        ).first()
        if existing:
            return existing
        attachment = model(**{parent_field: parent}, original_name=original_name)
        attachment.file.save(original_name, ContentFile(content), save=False)
        attachment.save()
        return attachment

    def _chat_demo(self, application, customer_user, executor_user):
        conversation, _ = Conversation.objects.get_or_create(application=application)
        first = self._send_chat_message(
            conversation,
            customer_user,
            'Здравствуйте! Направляю исходные данные по объекту для выполнения работ.',
        )
        self._attach_file(
            MessageAttachment,
            'message',
            first,
            'demo-scheme.png',
            DEMO_PNG,
        )
        self._attach_file(
            MessageAttachment,
            'message',
            first,
            'demo-requirements.txt',
            'Демонстрационные требования к инженерным системам.'.encode('utf-8'),
        )
        second = self._send_chat_message(
            conversation,
            executor_user,
            'Добрый день! Материалы получены, приступаем к работе. Отчёт направим в чат.',
        )
        self._attach_file(
            MessageAttachment,
            'message',
            second,
            'demo-report.txt',
            'Промежуточный отчёт о выполнении работ (демо).'.encode('utf-8'),
        )

    def _support_demo(self, customer_user, support_user):
        ticket, created = SupportTicket.objects.get_or_create(
            registration_number='SUP-DEMO-000001',
            defaults={
                'title': 'Демо-обращение: вопрос по подписанию договора ЭЦП',
                'description': 'Не отображается кнопка подписания договора в демонстрационном сценарии.',
                'author': customer_user,
                'assignee': support_user,
                'category': SupportTicket.CATEGORY_APPLICATION,
                'priority': SupportTicket.PRIORITY_NORMAL,
                'status': SupportTicket.STATUS_IN_PROGRESS,
            },
        )
        if created:
            SupportTicketEvent.objects.create(
                ticket=ticket,
                user=customer_user,
                action='Обращение создано',
                description='Новое обращение технической поддержки (демо).',
            )
        first = SupportMessage.objects.get_or_create(
            ticket=ticket,
            author=customer_user,
            text='Здравствуйте! Подскажите, пожалуйста, как подписать договор с помощью NCALayer?',
        )[0]
        self._attach_file(
            SupportAttachment,
            'message',
            first,
            'demo-screenshot.png',
            DEMO_PNG,
        )
        SupportMessage.objects.get_or_create(
            ticket=ticket,
            author=support_user,
            text=(
                'Здравствуйте! Установите и запустите NCALayer, откройте карточку договора '
                'и нажмите «Подписать ЭЦП». Подпись будет проверена официальным сервисом.'
            ),
        )

    def _generate_document(self, source, author, reason):
        try:
            generate_document(source, author, reason)
        except DocumentTemplateError as exc:
            self.stderr.write(f'Документ не сформирован: {exc}')
