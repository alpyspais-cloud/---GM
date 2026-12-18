import calendar
import json
from datetime import date, datetime, timedelta
from io import BytesIO

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from accounts.models import Organization, UserProfile
from expertise.models import ExpertAssignment, ExpertiseCase, Remark
from projects.models import Project
from .models import Notification
from django.core.paginator import Paginator
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.http import JsonResponse
from django.utils import timezone


def home(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    return redirect('login')


def get_user_profile(request):
    return getattr(request.user, 'profile', None)


@login_required
def notification_list(request):
    notifications = Notification.objects.filter(recipient=request.user)
    notification_type = request.GET.get('type')
    if notification_type:
        notifications = notifications.filter(notification_type=notification_type)
    notifications = Paginator(notifications, 20).get_page(request.GET.get('page'))
    return render(request, 'core/notifications.html', {
        'page_title': 'Уведомления',
        'active_nav': 'notifications',
        'notifications': notifications,
        'type_choices': Notification.TYPE_CHOICES,
    })


@login_required
def notification_read(request, pk):
    notification = get_object_or_404(Notification, pk=pk)
    if notification.recipient_id != request.user.id:
        raise PermissionDenied
    if request.method != 'POST':
        raise PermissionDenied
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=['is_read', 'read_at'])
    return redirect(notification.get_absolute_url())


@login_required
def notification_read_all(request):
    if request.method != 'POST':
        raise PermissionDenied
    Notification.objects.filter(
        recipient=request.user,
        is_read=False,
    ).update(is_read=True, read_at=timezone.now())
    return redirect('notification_list')


@login_required
def notification_data(request):
    notifications = Notification.objects.filter(
        recipient=request.user,
    ).select_related('recipient')[:8]
    unread = Notification.objects.filter(
        recipient=request.user,
        is_read=False,
    ).count()
    return JsonResponse({
        'unread': unread,
        'notifications': [
            {
                'id': item.pk,
                'title': item.title,
                'text': item.text,
                'type': item.notification_type,
                'is_read': item.is_read,
                'created_at': item.created_at.strftime('%d.%m.%Y %H:%M'),
                'url': item.get_absolute_url(),
            }
            for item in notifications
        ],
    })


def is_operator(request):
    profile = get_user_profile(request)
    return request.user.is_superuser or (profile and profile.role == 'operator')


def scoped_projects(request):
    qs = Project.objects.select_related('organization', 'created_by')
    if is_operator(request):
        return qs
    profile = get_user_profile(request)
    if profile and profile.organization_id:
        if profile.role == 'expert':
            return qs.filter(
                expertise_case__assignments__expert=request.user
            ).distinct()
        if profile.role == 'customer':
            return qs.filter(organization_id=profile.organization_id, created_by=request.user)
        return qs.filter(organization_id=profile.organization_id)
    return qs.none()


@login_required
def dashboard(request):
    projects = scoped_projects(request)
    organizations = Organization.objects.all()
    experts = UserProfile.objects.filter(role='expert')
    if not is_operator(request):
        profile = get_user_profile(request)
        if profile and profile.organization_id:
            organizations = organizations.filter(pk=profile.organization_id)
            experts = experts.filter(organization_id=profile.organization_id)
        else:
            organizations = organizations.none()
            experts = experts.none()

    status_counts = list(
        projects.values('status').annotate(count=Count('id')).order_by('status')
    )
    status_labels = dict(Project.STATUS_CHOICES)
    chart_data = [
        {'label': status_labels.get(row['status'], row['status']), 'value': row['count']}
        for row in status_counts
    ]

    context = {
        'page_title': 'Панель управления',
        'active_nav': 'dashboard',
        'total_projects': projects.count(),
        'review_projects': projects.filter(status='review').count(),
        'completed_projects': projects.filter(status='completed').count(),
        'revision_projects': projects.filter(status='revision').count(),
        'organization_count': organizations.count(),
        'expert_count': experts.count(),
        'open_remarks': Remark.objects.filter(
            assignment__case__project__in=projects
        ).exclude(status__in=['accepted', 'closed', 'rejected']).count(),
        'recent_projects': projects.select_related('organization')[:6],
        'recent_cases': ExpertiseCase.objects.filter(project__in=projects).select_related(
            'project', 'manager'
        )[:6],
        'chart_data': chart_data,
    }
    return render(request, 'core/dashboard.html', context)


def parse_filter_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except ValueError:
        return None


def get_report_queryset(request):
    projects = scoped_projects(request)
    date_from = parse_filter_date(request.GET.get('date_from'))
    date_to = parse_filter_date(request.GET.get('date_to'))
    organization = request.GET.get('organization')
    project_status = request.GET.get('project_status')
    case_status = request.GET.get('case_status')

    if date_from:
        projects = projects.filter(created_at__date__gte=date_from)
    if date_to:
        projects = projects.filter(created_at__date__lte=date_to)
    if organization:
        projects = projects.filter(organization_id=organization)
    if project_status:
        projects = projects.filter(status=project_status)

    cases = ExpertiseCase.objects.filter(project__in=projects).select_related(
        'project', 'manager'
    )
    if case_status:
        cases = cases.filter(status=case_status)

    remarks = Remark.objects.filter(
        assignment__case__project__in=projects
    ).select_related('assignment', 'assignment__case', 'assignment__case__project')
    remark_category = request.GET.get('remark_category')
    if remark_category:
        remarks = remarks.filter(category=remark_category)

    return projects, cases, remarks


def can_view_analytics(request):
    if request.user.is_superuser:
        return True
    profile = get_user_profile(request)
    return bool(profile and profile.role in (
        'operator', 'org_admin', 'manager', 'director', 'auditor',
    ))


@login_required
def analytics(request):
    if not can_view_analytics(request):
        raise PermissionDenied
    projects, cases, remarks = get_report_queryset(request)

    today = timezone.localdate()
    organizations = Organization.objects.all()
    if not is_operator(request):
        profile = get_user_profile(request)
        if profile and profile.organization_id:
            organizations = organizations.filter(pk=profile.organization_id)
        else:
            organizations = organizations.none()

    profile = get_user_profile(request)
    experts = UserProfile.objects.filter(role='expert')
    if not is_operator(request) and profile and profile.organization_id:
        experts = experts.filter(organization_id=profile.organization_id)
    elif not is_operator(request):
        experts = experts.none()

    active_statuses = ['submitted', 'review', 'revision']
    open_statuses = ['prepared', 'sent', 'answered']

    project_status_data = list(
        projects.values('status').annotate(count=Count('id')).order_by('status')
    )
    project_status_labels = dict(Project.STATUS_CHOICES)
    project_status_chart = [
        {
            'label': project_status_labels.get(row['status'], row['status']),
            'value': row['count'],
        }
        for row in project_status_data
    ]

    case_status_labels = dict(ExpertiseCase.STATUS_CHOICES)
    case_status_chart = [
        {
            'label': case_status_labels.get(row['status'], row['status']),
            'value': row['count'],
        }
        for row in cases.values('status').annotate(count=Count('id')).order_by('status')
    ]

    remark_category_labels = dict(Remark.CATEGORY_CHOICES)
    remark_category_chart = [
        {
            'label': remark_category_labels.get(row['category'], row['category']),
            'value': row['count'],
        }
        for row in remarks.values('category').annotate(count=Count('id')).order_by('category')
    ]

    date_from = parse_filter_date(request.GET.get('date_from'))
    date_to = parse_filter_date(request.GET.get('date_to'))
    if date_from and date_to:
        start_month = date(date_from.year, date_from.month, 1)
        end_month = date(date_to.year, date_to.month, 1)
    else:
        end_month = date(today.year, today.month, 1)
        first_year = end_month.year
        first_month = end_month.month - 11
        if first_month <= 0:
            first_year -= 1
            first_month += 12
        start_month = date(first_year, first_month, 1)

    month_chart_labels = []
    month_project_counts = []
    month_completed_counts = []
    cursor = start_month
    while cursor <= end_month:
        month_project_counts.append(projects.filter(
            created_at__year=cursor.year,
            created_at__month=cursor.month,
        ).count())
        month_completed_counts.append(cases.filter(
            status='completed',
            updated_at__year=cursor.year,
            updated_at__month=cursor.month,
        ).count())
        month_chart_labels.append(calendar.month_abbr[cursor.month])
        if cursor.month == 12:
            cursor = date(cursor.year + 1, 1, 1)
        else:
            cursor = date(cursor.year, cursor.month + 1, 1)

    context = {
        'page_title': 'Аналитика и отчёты',
        'active_nav': 'analytics',
        'organizations': organizations,
        'project_status_choices': Project.STATUS_CHOICES,
        'case_status_choices': ExpertiseCase.STATUS_CHOICES,
        'remark_category_choices': Remark.CATEGORY_CHOICES,
        'total_projects': projects.count(),
        'active_projects': projects.filter(status__in=active_statuses).count(),
        'completed_projects': projects.filter(status='completed').count(),
        'total_cases': cases.count(),
        'organization_count': organizations.count(),
        'expert_count': experts.count(),
        'open_remarks': remarks.filter(status__in=open_statuses).count(),
        'overdue_cases': cases.filter(
            deadline__lt=today
        ).exclude(status__in=['completed', 'cancelled']).count(),
        'project_status_chart': project_status_chart,
        'case_status_chart': case_status_chart,
        'remark_category_chart': remark_category_chart,
        'month_chart_labels': month_chart_labels,
        'month_project_counts': month_project_counts,
        'month_completed_counts': month_completed_counts,
        'organization_reports': organizations.annotate(
            project_count=Count('projects', distinct=True),
            case_count=Count('projects__expertise_case', distinct=True),
        ).order_by('name'),
        'expert_reports': ExpertAssignment.objects.filter(
            case__project__in=projects
        ).values(
            'expert__id', 'expert__username',
            'expert__first_name', 'expert__last_name',
        ).annotate(
            assignment_count=Count('id'),
            completed_count=Count('id', filter=Q(status='completed')),
        ).order_by('expert__last_name', 'expert__first_name'),
    }
    return render(request, 'core/analytics.html', context)


@login_required
def analytics_json(request):
    if not can_view_analytics(request):
        raise PermissionDenied
    projects, cases, remarks = get_report_queryset(request)
    return JsonResponse({
        'total_projects': projects.count(),
        'total_cases': cases.count(),
        'open_remarks': remarks.exclude(
            status__in=['accepted', 'closed', 'rejected']
        ).count(),
        'project_statuses': list(
            projects.values('status').annotate(count=Count('id'))
        ),
        'case_statuses': list(
            cases.values('status').annotate(count=Count('id'))
        ),
        'remark_categories': list(
            remarks.values('category').annotate(count=Count('id'))
        ),
    })


def build_report_rows(request):
    projects, cases, remarks = get_report_queryset(request)
    organization_rows = Organization.objects.filter(
        projects__in=projects
    ).annotate(
        project_count=Count('projects', distinct=True),
        case_count=Count('projects__expertise_case', distinct=True),
    ).order_by('name')
    expert_rows = ExpertAssignment.objects.filter(
        case__project__in=projects
    ).values(
        'expert__username', 'expert__first_name', 'expert__last_name'
    ).annotate(
        assignment_count=Count('id'),
        completed_count=Count('id', filter=Q(status='completed')),
    ).order_by('expert__last_name', 'expert__first_name')
    return list(organization_rows), list(expert_rows), projects, cases, remarks


@login_required
def analytics_export(request, export_format):
    if not can_view_analytics(request):
        raise PermissionDenied
    organization_rows, expert_rows, projects, cases, remarks = build_report_rows(request)

    if export_format == 'xlsx':
        wb = Workbook()
        ws = wb.active
        ws.title = 'Сводка'
        ws.append(['Показатель', 'Значение'])
        ws.append(['Всего проектов', projects.count()])
        ws.append(['Экспертных дел', cases.count()])
        ws.append(['Открытых замечаний', remarks.exclude(
            status__in=['accepted', 'closed', 'rejected']
        ).count()])

        org_sheet = wb.create_sheet('Организации')
        org_sheet.append(['Организация', 'Проектов', 'Экспертных дел'])
        for row in organization_rows:
            org_sheet.append([row.name, row.project_count, row.case_count])

        expert_sheet = wb.create_sheet('Эксперты')
        expert_sheet.append(['Эксперт', 'Заданий', 'Выполнено'])
        for row in expert_rows:
            name = ' '.join(filter(None, [
                row['expert__last_name'], row['expert__first_name']
            ])) or row['expert__username']
            expert_sheet.append([name, row['assignment_count'], row['completed_count']])

        for sheet in wb:
            for cell in sheet[1]:
                cell.font = Font(bold=True, color='FFFFFF')
                cell.fill = PatternFill('solid', fgColor='761C29')

        output = BytesIO()
        wb.save(output)
        response = HttpResponse(
            output.getvalue(),
            content_type='application/vnd.openpyxl-officedocument.spreadsheetml.sheet',
        )
        response['Content-Disposition'] = 'attachment; filename="ncis-kve-analytics.xlsx"'
        return response

    if export_format != 'pdf':
        return HttpResponse(status=404)

    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    styles = getSampleStyleSheet()
    from documents.services import _get_font
    pdf_font = _get_font()
    for style in styles.byName.values():
        style.fontName = pdf_font
    story = [
        Paragraph('НЦИС-КВЭ', styles['Title']),
        Paragraph('Аналитический отчёт', styles['Heading1']),
        Spacer(1, 5 * mm),
        Table([
            ['Показатель', 'Значение'],
            ['Всего проектов', projects.count()],
            ['Экспертных дел', cases.count()],
            ['Открытых замечаний', remarks.exclude(
                status__in=['accepted', 'closed', 'rejected']
            ).count()],
        ], colWidths=[120 * mm, 40 * mm]),
        Spacer(1, 8 * mm),
        Paragraph('Активность организаций', styles['Heading2']),
    ]
    org_table = Table(
        [['Организация', 'Проектов', 'Экспертных дел']] + [
            [row.name, row.project_count, row.case_count]
            for row in organization_rows
        ],
        colWidths=[110 * mm, 25 * mm, 25 * mm],
    )
    org_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#761C29')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, -1), pdf_font),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#888888')),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
    ]))
    story.append(org_table)
    story.append(Spacer(1, 8 * mm))
    story.append(Paragraph('Активность экспертов', styles['Heading2']))
    expert_table = Table(
        [['Эксперт', 'Заданий', 'Выполнено']] + [
            [
                ' '.join(filter(None, [
                    row['expert__last_name'], row['expert__first_name']
                ])) or row['expert__username'],
                row['assignment_count'],
                row['completed_count'],
            ]
            for row in expert_rows
        ],
        colWidths=[110 * mm, 25 * mm, 25 * mm],
    )
    expert_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#761C29')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, -1), pdf_font),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#888888')),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
    ]))
    story.append(expert_table)
    doc.build(story)

    response = HttpResponse(output.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = 'attachment; filename="ncis-kve-analytics.pdf"'
    return response
