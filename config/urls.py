"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path
from django.conf import settings

from accounts import views as account_views
from core.views import (
    analytics,
    analytics_export,
    analytics_json,
    dashboard,
    home,
)
from core import views as core_views
from core import search as search_views
from projects import views as project_views
from expertise import views as expertise_views
from documents import views as document_views
from counterparties import views as counterparty_views
from applications import views as application_views
from contracts import views as contract_views
from workflows import views as workflow_views
from support import views as support_views

urlpatterns = [
    path('', home, name='home'),
    path('login/', auth_views.LoginView.as_view(template_name='registration/login.html'), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('register/', account_views.register, name='register'),
    path('support/', support_views.support_list, name='support_list'),
    path('support/create/', support_views.support_create, name='support_create'),
    path('support/staff/', support_views.support_staff, name='support_staff'),
    path('support/<int:pk>/', support_views.support_detail, name='support_detail'),
    path('support/<int:pk>/send/', support_views.support_send, name='support_send'),
    path('support/<int:pk>/messages/', support_views.support_messages, name='support_messages'),
    path('support/<int:pk>/assign/', support_views.support_assign, name='support_assign'),
    path('support/attachments/<int:pk>/download/', support_views.support_attachment_download, name='support_attachment_download'),
    path('dashboard/', dashboard, name='dashboard'),
    path('search/', search_views.global_search, name='global_search'),
    path('search/suggest/', search_views.global_search_suggest, name='global_search_suggest'),
    path('notifications/', core_views.notification_list, name='notification_list'),
    path('notifications/data/', core_views.notification_data, name='notification_data'),
    path('notifications/read-all/', core_views.notification_read_all, name='notification_read_all'),
    path('notifications/<int:pk>/read/', core_views.notification_read, name='notification_read'),
    path('analytics/', analytics, name='analytics'),
    path('analytics/api/', analytics_json, name='analytics_json'),
    path('analytics/export/<str:export_format>/', analytics_export, name='analytics_export'),
    path('applications/', application_views.application_list, name='application_list'),
    path('applications/create/', application_views.application_create, name='application_create'),
    path('applications/<int:pk>/', application_views.application_detail, name='application_detail'),
    path('applications/<int:pk>/edit/', application_views.application_edit, name='application_edit'),
    path('applications/<int:application_pk>/chat/send/', application_views.chat_send, name='chat_send'),
    path('applications/<int:application_pk>/chat/messages/', application_views.chat_messages, name='chat_messages'),
    path('chat/attachments/<int:attachment_pk>/download/', application_views.chat_attachment_download, name='chat_attachment_download'),
    path('contracts/', contract_views.contract_list, name='contract_list'),
    path('contracts/create/<int:application_pk>/', contract_views.contract_create, name='contract_create'),
    path('contracts/<int:pk>/', contract_views.contract_detail, name='contract_detail'),
    path('contracts/<int:pk>/edit/', contract_views.contract_edit, name='contract_edit'),
    path('contracts/<int:pk>/pdf/', contract_views.contract_pdf, name='contract_pdf'),
    path('contracts/<int:pk>/docx/', contract_views.contract_docx, name='contract_docx'),
    path('work-executions/', workflow_views.execution_list, name='execution_list'),
    path('work-executions/create/<int:contract_pk>/', workflow_views.execution_create, name='execution_create'),
    path('work-executions/<int:pk>/', workflow_views.execution_detail, name='execution_detail'),
    path('work-executions/attachments/<int:pk>/download/', workflow_views.attachment_download, name='attachment_download'),
    path('acts/', workflow_views.act_list, name='act_list'),
    path('acts/create/<int:execution_pk>/', workflow_views.act_create, name='act_create'),
    path('acts/<int:pk>/', workflow_views.act_detail, name='act_detail'),
    path('acts/<int:pk>/pdf/', workflow_views.act_pdf, name='act_pdf'),
    path('acts/<int:pk>/docx/', workflow_views.act_docx, name='act_docx'),
    path('acts/<int:pk>/preview/', workflow_views.act_preview, name='act_preview'),
    path('customers/', counterparty_views.customer_list, name='customer_list'),
    path('customers/create/', counterparty_views.customer_create, name='customer_create'),
    path('customers/<int:pk>/', counterparty_views.customer_detail, name='customer_detail'),
    path('customers/<int:pk>/edit/', counterparty_views.customer_edit, name='customer_edit'),
    path('customers/<int:pk>/toggle/', counterparty_views.customer_toggle, name='customer_toggle'),
    path('executors/', counterparty_views.executor_list, name='executor_list'),
    path('executors/create/', counterparty_views.executor_create, name='executor_create'),
    path('executors/<int:pk>/', counterparty_views.executor_detail, name='executor_detail'),
    path('executors/<int:pk>/edit/', counterparty_views.executor_edit, name='executor_edit'),
    path('executors/<int:pk>/toggle/', counterparty_views.executor_toggle, name='executor_toggle'),
    path('projects/', project_views.project_list, name='project_list'),
    path('projects/create/', project_views.project_create, name='project_create'),
    path('projects/<int:pk>/', project_views.project_detail, name='project_detail'),
    path('projects/<int:pk>/edit/', project_views.project_edit, name='project_edit'),
    path('organizations/', account_views.organization_list, name='organization_list'),
    path('organizations/<int:pk>/', account_views.organization_detail, name='organization_detail'),
    path('users/', account_views.user_list, name='user_list'),
    path('experts/', account_views.expert_list, name='expert_list'),
    path('expertise/', expertise_views.expertise_list, name='expertise_list'),
    path('expertise/create/<int:project_pk>/', expertise_views.expertise_create, name='expertise_create'),
    path('expertise/<int:pk>/', expertise_views.expertise_detail, name='expertise_detail'),
    path('assignments/', expertise_views.my_assignments, name='my_assignments'),
    path('assignments/<int:pk>/', expertise_views.assignment_detail, name='assignment_detail'),
    path('remarks/', expertise_views.remark_list, name='remark_list'),
    path('remarks/<int:pk>/', expertise_views.remark_detail, name='remark_detail'),
    path('documents/', document_views.document_list, name='document_list'),
    path('documents/upload/', document_views.document_upload, name='document_upload'),
    path('documents/<int:pk>/', document_views.document_detail, name='document_detail'),
    path('documents/<int:pk>/download/', document_views.document_download, name='document_download'),
    path('documents/<int:pk>/versions/<int:version_pk>/download/', document_views.document_version_download, name='document_version_download'),
    path('documents/<int:pk>/regenerate/', document_views.document_regenerate, name='document_regenerate'),
    path('conclusions/', document_views.conclusion_list, name='conclusion_list'),
    path('conclusions/create/<int:case_pk>/', document_views.conclusion_create, name='conclusion_create'),
    path('conclusions/<int:pk>/', document_views.conclusion_detail, name='conclusion_detail'),
    path('conclusions/<int:pk>/preview/', document_views.conclusion_preview, name='conclusion_preview'),
    path('conclusions/<int:pk>/pdf/', document_views.conclusion_pdf, name='conclusion_pdf'),
    path('conclusions/<int:pk>/docx/', document_views.conclusion_docx, name='conclusion_docx'),
    path('eds/prepare/', document_views.eds_prepare, name='eds_prepare'),
    path('eds/verify/', document_views.eds_verify, name='eds_verify'),
    path('eds/attachments/upload/', document_views.eds_attachment_upload, name='eds_attachment_upload'),
    path('eds/attachments/<int:pk>/download/', document_views.eds_attachment_download, name='eds_attachment_download'),
    path('eds/attachments/<int:pk>/delete/', document_views.eds_attachment_delete, name='eds_attachment_delete'),
    path('eds/signature/<int:pk>/download/', document_views.eds_signature_download, name='eds_signature_download'),
    path('eds/history/<str:target_type>/<int:target_id>/', document_views.eds_history, name='eds_history'),
    path('eds/auth/challenge/', document_views.eds_auth_challenge, name='eds_auth_challenge'),
    path('eds/auth/verify/', document_views.eds_auth_verify, name='eds_auth_verify'),
    path('settings/', expertise_views.placeholder_list, {'page_title': 'Настройки', 'active_nav': 'settings'}, name='settings'),
    path('admin/', admin.site.urls),
]

