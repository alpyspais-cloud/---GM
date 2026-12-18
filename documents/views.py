import base64
import binascii
import os
import secrets
from xml.sax.saxutils import escape
from django.contrib.auth.models import User

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse
from django.http import JsonResponse
from django.contrib.auth import authenticate, login
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from core.views import is_operator, scoped_projects
from expertise.models import ExpertAssignment, ExpertiseCase, Remark
from .forms import ConclusionForm, ConclusionStatusForm, DocumentForm
from .models import (
    Conclusion,
    Document,
    DocumentSignature,
    DocumentStatusHistory,
    EDSAttachment,
    EDSAuthChallenge,
    SignatureAuditLog,
)
from .services import DocumentTemplateError, _get_font, generate_document
from core.notifications import create_notification
from core.models import Notification


def get_profile(request):
    return getattr(request.user, 'profile', None)


def can_manage_documents(request):
    if is_operator(request):
        return True
    profile = get_profile(request)
    return bool(profile and profile.role in ('org_admin', 'manager', 'expert', 'customer'))


def can_view_project(request, project):
    if is_operator(request):
        return True
    profile = get_profile(request)
    if not profile:
        return False
    if profile.role == 'customer':
        return project.created_by_id == request.user.id
    if profile.organization_id != project.organization_id:
        return False
    if profile.role == 'expert':
        return ExpertAssignment.objects.filter(
            case__project=project,
            expert=request.user,
        ).exists()
    return True


def can_view_document(request, document):
    if document.project_id is None:
        if is_operator(request):
            return True
        profile = get_profile(request)
        if profile and profile.role == 'customer':
            customer = getattr(request.user, 'customer_profile', None)
            if customer and document.application_id:
                return document.application.customer_id == customer.pk
        if profile and profile.role == 'executor':
            executor = getattr(request.user, 'executor_profile', None)
            if executor and document.application_id:
                return document.application.executor_id == executor.pk
        if profile and profile.role in ('org_admin', 'manager', 'operator', 'director', 'auditor'):
            application = document.application
            if application is not None:
                return application.organization_id in (None, profile.organization_id)
            if document.conclusion_id:
                return document.conclusion.project.organization_id == profile.organization_id
        return False
    return can_view_project(request, document.project)


def visible_documents(request):
    """Документы, доступные пользователю: с проектом или привязанные к заявке/договору/АВР."""
    documents = Document.objects.select_related(
        'project',
        'expertise_case',
        'application',
        'application__customer',
        'application__executor',
        'application__organization',
        'contract__application',
        'contract__application__organization',
        'conclusion__project',
        'uploaded_by',
    )
    if is_operator(request):
        return documents
    profile = get_profile(request)
    if not profile:
        return documents.none()
    if profile.role == 'customer':
        customer = getattr(request.user, 'customer_profile', None)
        if not customer:
            return documents.none()
        return documents.filter(
            Q(project__in=scoped_projects(request))
            | Q(project__isnull=True, application__customer=customer)
        ).distinct()
    if profile.role == 'executor':
        executor = getattr(request.user, 'executor_profile', None)
        if not executor:
            return documents.none()
        return documents.filter(
            Q(project__isnull=True, application__executor=executor)
        ).distinct()
    if profile.organization_id:
        if profile.role == 'expert':
            return documents.filter(project__in=scoped_projects(request)).distinct()
        if profile.role in ('org_admin', 'manager', 'director', 'auditor'):
            return documents.filter(
                Q(project__in=scoped_projects(request))
                | Q(
                    project__isnull=True,
                    application__organization_id__in=(None, profile.organization_id),
                )
            ).distinct()
    return documents.none()


@login_required
def document_list(request):
    base_documents = visible_documents(request)
    documents = base_documents

    search = request.GET.get('q', '').strip()
    document_type = request.GET.get('type')
    status = request.GET.get('status')
    author = request.GET.get('author')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    if search:
        documents = documents.filter(
            Q(title__icontains=search) | Q(document_number__icontains=search)
        )
    if document_type:
        documents = documents.filter(document_type=document_type)
    if status:
        documents = documents.filter(status=status)
    if author:
        documents = documents.filter(uploaded_by_id=author)
    if date_from:
        documents = documents.filter(uploaded_at__date__gte=date_from)
    if date_to:
        documents = documents.filter(uploaded_at__date__lte=date_to)
    documents = Paginator(documents, 20).get_page(request.GET.get('page'))

    return render(request, 'documents/document_list.html', {
        'page_title': 'Документы',
        'active_nav': 'documents',
        'documents': documents,
        'type_choices': Document.TYPE_CHOICES,
        'status_choices': Document.STATUS_CHOICES,
        'authors': User.objects.filter(
            uploaded_documents__in=base_documents.values('pk')
        ).distinct(),
    })


@login_required
def document_detail(request, pk):
    document = get_object_or_404(
        Document.objects.select_related(
            'project',
            'expertise_case',
            'uploaded_by',
            'application',
            'application__organization',
            'contract',
            'contract__application',
            'contract__application__organization',
        ).prefetch_related('versions'),
        pk=pk,
    )
    if not can_view_document(request, document):
        raise PermissionDenied
    from .eds import can_sign as can_sign_eds
    context = {
        'page_title': document.title,
        'active_nav': 'documents',
        'document': document,
        'can_sign_eds': can_sign_eds(request, document),
    }
    context.update(eds_attachment_context(request, 'document', document))
    return render(request, 'documents/document_detail.html', context)


@login_required
def document_upload(request):
    if not can_manage_documents(request):
        raise PermissionDenied
    projects = scoped_projects(request)
    cases = ExpertiseCase.objects.filter(project__in=projects)
    if request.method == 'POST':
        form = DocumentForm(request.POST, request.FILES, projects=projects, cases=cases)
        if form.is_valid():
            document = form.save(commit=False)
            if not can_view_project(request, document.project):
                raise PermissionDenied
            document.uploaded_by = request.user
            document.save()
            DocumentStatusHistory.objects.create(
                document=document,
                status='Загружен',
                changed_by=request.user,
                comment='Документ загружен в реестр',
            )
            messages.success(request, 'Документ успешно загружен.')
            return redirect('document_detail', pk=document.pk)
    else:
        form = DocumentForm(projects=projects, cases=cases)
    return render(request, 'documents/document_form.html', {
        'page_title': 'Загрузка документа',
        'active_nav': 'documents',
        'form': form,
    })


@login_required
def document_download(request, pk):
    document = get_object_or_404(Document, pk=pk)
    if not can_view_document(request, document):
        raise PermissionDenied
    return FileResponse(
        document.file.open('rb'),
        as_attachment=True,
        filename=os.path.basename(document.file.name),
    )


@login_required
def document_version_download(request, pk, version_pk):
    document = get_object_or_404(Document, pk=pk)
    if not can_view_document(request, document):
        raise PermissionDenied
    version = get_object_or_404(document.versions, pk=version_pk)
    return FileResponse(
        version.file.open('rb'),
        as_attachment=True,
        filename=os.path.basename(version.file.name),
    )


@login_required
def document_regenerate(request, pk):
    document = get_object_or_404(Document, pk=pk)
    if not can_view_document(request, document) or not can_manage_documents(request):
        raise PermissionDenied
    source = document.linked_object
    if not source:
        messages.error(request, 'Для документа не задан связанный объект.')
        return redirect('document_detail', pk=document.pk)
    if request.method != 'POST':
        raise PermissionDenied
    try:
        generate_document(source, request.user, request.POST.get('reason', '').strip() or 'Повторная генерация')
    except DocumentTemplateError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, 'Документ обновлён новой версией или уже актуален.')
    return redirect('document_detail', pk=document.pk)


@login_required
def conclusion_list(request):
    conclusions = Conclusion.objects.filter(
        project__in=scoped_projects(request)
    ).select_related('project', 'expertise_case', 'created_by')
    status = request.GET.get('status')
    search = request.GET.get('q', '').strip()
    if status:
        conclusions = conclusions.filter(status=status)
    if search:
        conclusions = conclusions.filter(
            Q(registration_number__icontains=search)
            | Q(project__name__icontains=search)
        )
    return render(request, 'documents/conclusion_list.html', {
        'page_title': 'Заключения',
        'active_nav': 'conclusions',
        'conclusions': conclusions,
        'status_choices': Conclusion.STATUS_CHOICES,
    })


@login_required
def conclusion_detail(request, pk):
    conclusion = get_object_or_404(
        Conclusion.objects.select_related(
            'project', 'expertise_case', 'expertise_case__manager', 'created_by'
        ).prefetch_related(
            'expertise_case__assignments__expert',
        ),
        pk=pk,
    )
    if not can_view_project(request, conclusion.project):
        raise PermissionDenied

    status_form = ConclusionStatusForm(initial={'status': conclusion.status})
    if request.method == 'POST' and 'status_submit' in request.POST:
        profile = get_profile(request)
        if not is_operator(request) and not (
            profile
            and profile.role in ('org_admin', 'manager')
            and profile.organization_id == conclusion.project.organization_id
        ):
            raise PermissionDenied
        status_form = ConclusionStatusForm(request.POST)
        if status_form.is_valid():
            new_status = status_form.cleaned_data['status']
            if conclusion.status != new_status:
                conclusion.status = new_status
                conclusion.save(update_fields=['status', 'updated_at'])
                DocumentStatusHistory.objects.create(
                    conclusion=conclusion,
                    status=conclusion.get_status_display(),
                    changed_by=request.user,
                )
            messages.success(request, 'Статус заключения изменён.')
            return redirect('conclusion_detail', pk=conclusion.pk)

    return render(request, 'documents/conclusion_detail.html', {
        'page_title': conclusion.registration_number,
        'active_nav': 'conclusions',
        'conclusion': conclusion,
        'status_form': status_form,
        'can_change_status': (
            is_operator(request)
            or bool(
                get_profile(request)
                and get_profile(request).role in ('org_admin', 'manager')
                and get_profile(request).organization_id == conclusion.project.organization_id
            )
        ),
    })


@login_required
def conclusion_create(request, case_pk):
    case = get_object_or_404(
        ExpertiseCase.objects.select_related('project', 'manager'),
        pk=case_pk,
    )
    if not can_view_project(request, case.project):
        raise PermissionDenied
    profile = get_profile(request)
    if not is_operator(request) and not (
        profile
        and profile.role in ('org_admin', 'manager')
        and profile.organization_id == case.project.organization_id
    ):
        raise PermissionDenied
    if hasattr(case, 'conclusion'):
        return redirect('conclusion_detail', pk=case.conclusion.pk)

    assignment_queryset = case.assignments.all()
    open_remarks = Remark.objects.filter(
        assignment__case=case
    ).exclude(status__in=['accepted', 'closed']).exists()
    incomplete_assignments = assignment_queryset.exclude(status='completed').exists()
    if case.status != 'completed' or incomplete_assignments or open_remarks:
        return render(request, 'documents/conclusion_blocked.html', {
            'page_title': 'Формирование заключения',
            'active_nav': 'conclusions',
            'case': case,
        }, status=409)

    if request.method == 'POST':
        form = ConclusionForm(request.POST)
        if form.is_valid():
            conclusion = form.save(commit=False)
            conclusion.project = case.project
            conclusion.expertise_case = case
            conclusion.created_by = request.user
            conclusion.save()
            try:
                from .services import DocumentTemplateError, generate_document
                generate_document(conclusion, request.user, 'Автоматическое формирование экспертного заключения')
            except DocumentTemplateError as exc:
                messages.warning(request, f'Документ заключения не сформирован: {exc}')
            DocumentStatusHistory.objects.create(
                conclusion=conclusion,
                status=conclusion.get_status_display(),
                changed_by=request.user,
                comment='Заключение создано',
            )
            messages.success(request, 'Экспертное заключение успешно создано.')
            return redirect('conclusion_detail', pk=conclusion.pk)
    else:
        form = ConclusionForm()
    return render(request, 'documents/conclusion_form.html', {
        'page_title': 'Новое экспертное заключение',
        'active_nav': 'conclusions',
        'case': case,
        'form': form,
    })


@login_required
def conclusion_preview(request, pk):
    conclusion = get_object_or_404(
        Conclusion.objects.select_related(
            'project', 'expertise_case', 'expertise_case__manager', 'created_by'
        ).prefetch_related('expertise_case__assignments__expert'),
        pk=pk,
    )
    if not can_view_project(request, conclusion.project):
        raise PermissionDenied
    from .eds import can_sign as can_sign_eds
    context = {
        'page_title': conclusion.registration_number,
        'active_nav': 'conclusions',
        'conclusion': conclusion,
        'can_sign_eds': can_sign_eds(request, conclusion),
    }
    context.update(eds_attachment_context(request, 'conclusion', conclusion))
    return render(request, 'documents/conclusion_preview.html', context)


@login_required
def eds_prepare(request):
    if request.method != 'POST':
        raise PermissionDenied
    target_type = request.POST.get('target_type')
    target_id = request.POST.get('target_id')
    from contracts.models import Contract
    from workflows.models import WorkCompletionAct

    target = None
    if target_type == 'contract':
        target = get_object_or_404(Contract, pk=target_id)
    elif target_type == 'act':
        target = get_object_or_404(WorkCompletionAct, pk=target_id)
    elif target_type == 'conclusion':
        target = get_object_or_404(Conclusion, pk=target_id)
        if not can_view_project(request, target.project):
            raise PermissionDenied
    elif target_type == 'document':
        target = get_object_or_404(Document, pk=target_id)
        if not can_view_document(request, target):
            raise PermissionDenied
    else:
        return JsonResponse({'error': 'Неподдерживаемый тип документа.'}, status=400)

    attachment = None
    attachment_id = request.POST.get('attachment_id')
    if attachment_id:
        if not str(attachment_id).isdigit():
            return JsonResponse({'error': 'Файл не найден.'}, status=404)
        attachment = get_object_or_404(EDSAttachment, pk=attachment_id)

    from .eds import (
        attachment_belongs_to_target,
        create_attachment_signature_challenge,
        create_signature_challenge,
        get_attachment_payload,
        get_target_payload,
    )
    if attachment is not None and not attachment_belongs_to_target(
        attachment, target,
    ):
        return JsonResponse(
            {'error': 'Файл не относится к выбранному документу.'},
            status=404,
        )
    try:
        if attachment is not None:
            operation = create_attachment_signature_challenge(
                request, target, attachment,
            )
        else:
            operation = create_signature_challenge(request, target)
    except (PermissionDenied, ValidationError) as exc:
        messages_text = getattr(exc, 'messages', None) or [str(exc)]
        return JsonResponse({'error': '; '.join(messages_text)}, status=403)
    if attachment is not None:
        try:
            payload = get_attachment_payload(attachment)
        except (FileNotFoundError, OSError):
            return JsonResponse(
                {'error': 'Файл вложения недоступен в хранилище.'},
                status=400,
            )
    else:
        payload = get_target_payload(target)
    response_data = {
        'operation_id': operation.pk,
        'nonce': operation.nonce,
        'document_hash': operation.document_hash,
        'document_version': operation.document_version,
        'status': operation.status,
        'ncalayer_required': True,
        'format': 'cms',
        'data_to_sign': base64.b64encode(payload).decode('ascii'),
        'signer_name': request.user.get_full_name() or request.user.username,
    }
    if attachment is not None:
        response_data['attachment_id'] = attachment.pk
        response_data['file_name'] = attachment.original_name
    return JsonResponse(response_data)


@login_required
def eds_verify(request):
    if request.method != 'POST':
        raise PermissionDenied
    operation = get_object_or_404(
        DocumentSignature,
        pk=request.POST.get('operation_id'),
    )
    if operation.signer_id != request.user.id:
        raise PermissionDenied
    if operation.consumed:
        return JsonResponse({
            'error': 'Операция подписания уже использована.',
            'status': operation.status,
        }, status=400)
    import json
    try:
        certificate = json.loads(request.POST.get('certificate', '{}'))
    except json.JSONDecodeError:
        certificate = {}
    signature_data = request.POST.get('signature', '').strip()
    if not signature_data:
        operation.status = DocumentSignature.STATUS_REJECTED
        operation.failure_reason = 'Операция была отменена пользователем.'
        operation.save(update_fields=['status', 'failure_reason'])
        SignatureAuditLog.objects.create(
            signature=operation,
            user=request.user,
            action='Отмена подписания',
            result='rejected',
            details={'reason': operation.failure_reason},
        )
        return JsonResponse({
            'error': 'Подпись не получена или операция была отменена.',
            'status': DocumentSignature.STATUS_REJECTED,
        }, status=400)
    from .eds import consume_signature
    try:
        verified, reason = consume_signature(
            request,
            operation,
            signature_data,
            certificate,
        )
    except ValidationError as exc:
        messages_text = getattr(exc, 'messages', None) or [str(exc)]
        return JsonResponse({
            'verified': False,
            'status': operation.status,
            'reason': '; '.join(messages_text),
        }, status=400)
    return JsonResponse({
        'verified': verified,
        'status': operation.status,
        'reason': reason,
    }, status=200)


def can_view_eds_target(request, target_type, target):
    if is_operator(request):
        return True
    profile = get_profile(request)
    if not profile:
        return False
    if target_type == 'document':
        return can_view_document(request, target)
    if target_type == 'conclusion':
        return can_view_project(request, target.project)
    customer = getattr(request.user, 'customer_profile', None)
    executor = getattr(request.user, 'executor_profile', None)
    if target_type == 'contract':
        if customer and target.customer_id == customer.pk:
            return True
        if executor and target.executor_id == executor.pk:
            return True
    if target_type == 'act':
        if customer and target.customer_id == customer.pk:
            return True
        if executor and target.executor_id == executor.pk:
            return True
    if profile.organization_id:
        application = target.application if target_type in ('contract', 'act') else None
        if application is not None:
            return application.organization_id in (None, profile.organization_id)
    return False


@login_required
def eds_history(request, target_type, target_id):
    from contracts.models import Contract
    from workflows.models import WorkCompletionAct
    target = None
    if target_type == 'contract':
        target = get_object_or_404(Contract, pk=target_id)
    elif target_type == 'act':
        target = get_object_or_404(WorkCompletionAct, pk=target_id)
    elif target_type == 'conclusion':
        target = get_object_or_404(Conclusion, pk=target_id)
    elif target_type == 'document':
        target = get_object_or_404(Document, pk=target_id)
    else:
        return JsonResponse({'error': 'Неподдерживаемый тип документа.'}, status=400)
    if not can_view_eds_target(request, target_type, target):
        raise PermissionDenied
    ct = ContentType.objects.get_for_model(target, for_concrete_model=False)
    operations = DocumentSignature.objects.filter(
        content_type=ct,
        object_id=target.pk,
    ).select_related('signer').prefetch_related('audit_logs')
    return JsonResponse({'operations': [
        {
            'id': item.pk,
            'attachment_id': item.attachment_id,
            'status': item.status,
            'status_display': item.get_status_display(),
            'document_version': item.document_version,
            'document_hash': item.document_hash,
            'signed_at': item.signed_at.isoformat() if item.signed_at else None,
            'certificate_subject': item.certificate_subject,
            'failure_reason': item.failure_reason,
        }
        for item in operations
    ]})


def eds_attachment_context(request, target_type, target):
    """Контекст шаблона для блока «Файлы сторон (ЭЦП)»."""
    from .eds import get_eds_attachment_side, get_eds_attachments

    side = get_eds_attachment_side(request.user, target_type, target)
    labels = dict(EDSAttachment.SIDE_CHOICES)
    return {
        'eds_target_type': target_type,
        'eds_target_id': target.pk,
        'eds_attachments': get_eds_attachments(target, request.user),
        'eds_upload_side': side,
        'eds_upload_side_label': labels.get(side, ''),
        'can_upload_eds_attachment': bool(side),
    }


def resolve_eds_target(request, target_type, target_id):
    from contracts.models import Contract
    from workflows.models import WorkCompletionAct

    if target_type == 'contract':
        return get_object_or_404(Contract, pk=target_id)
    if target_type == 'act':
        return get_object_or_404(WorkCompletionAct, pk=target_id)
    if target_type == 'conclusion':
        target = get_object_or_404(Conclusion, pk=target_id)
        if not can_view_project(request, target.project):
            raise PermissionDenied
        return target
    if target_type == 'document':
        target = get_object_or_404(Document, pk=target_id)
        if not can_view_document(request, target):
            raise PermissionDenied
        return target
    raise Http404('Неизвестный тип документа.')


@login_required
def eds_signature_download(request, pk):
    operation = get_object_or_404(DocumentSignature, pk=pk)
    if not operation.signature_data:
        raise Http404('Файл подписи отсутствует.')
    from .eds import get_eds_target_type_key

    allowed = is_operator(request) or operation.signer_id == request.user.id
    if not allowed:
        target = operation.target
        target_type = get_eds_target_type_key(target)
        if target is not None and target_type:
            allowed = can_view_eds_target(request, target_type, target)
    if not allowed:
        raise PermissionDenied
    raw_data = ''.join(str(operation.signature_data).split())
    try:
        content = base64.b64decode(raw_data, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise Http404('Файл подписи повреждён.')
    if not content:
        raise Http404('Файл подписи пуст.')
    response = HttpResponse(content, content_type='application/pkcs7-signature')
    response['Content-Disposition'] = (
        f'attachment; filename="signature-{operation.pk}.sig"'
    )
    return response


@login_required
def eds_attachment_upload(request):
    if request.method != 'POST':
        raise PermissionDenied
    target_type = request.POST.get('target_type', '')
    target_id = request.POST.get('target_id', '')
    if not str(target_id).isdigit():
        raise Http404('Документ не найден.')
    target = resolve_eds_target(request, target_type, target_id)
    from .eds import (
        get_eds_attachment_side,
        get_eds_target_url,
        save_eds_attachment,
    )

    side = get_eds_attachment_side(request.user, target_type, target)
    if not side:
        raise PermissionDenied
    redirect_url = get_eds_target_url(target_type, target)
    uploaded_file = request.FILES.get('file')
    if not uploaded_file:
        messages.error(request, 'Выберите файл для загрузки.')
        return redirect(redirect_url)
    comment = request.POST.get('comment', '')
    try:
        attachment = save_eds_attachment(
            request.user,
            target_type,
            target,
            side,
            uploaded_file,
            comment,
        )
    except ValidationError as exc:
        text = '; '.join(getattr(exc, 'messages', None) or [str(exc)])
        messages.error(request, f'Файл не добавлен: {text}')
        return redirect(redirect_url)
    messages.success(
        request,
        f'Файл «{attachment.original_name}» добавлен со стороны: '
        f'{attachment.get_side_display()}.',
    )
    return redirect(redirect_url)


@login_required
def eds_attachment_download(request, pk):
    attachment = get_object_or_404(
        EDSAttachment.objects.select_related('uploaded_by'),
        pk=pk,
    )
    from .eds import get_eds_target_type_key

    target = attachment.target
    target_type = get_eds_target_type_key(target)
    allowed = (
        is_operator(request)
        or attachment.uploaded_by_id == request.user.id
    )
    if not allowed and target is not None and target_type:
        allowed = can_view_eds_target(request, target_type, target)
    if not allowed:
        raise PermissionDenied
    try:
        file_handle = attachment.file.open('rb')
    except (FileNotFoundError, OSError):
        raise Http404('Файл не найден в хранилище.')
    filename = (
        attachment.original_name
        or os.path.basename(attachment.file.name)
        or 'attachment'
    )
    return FileResponse(file_handle, as_attachment=True, filename=filename)


@login_required
def eds_attachment_delete(request, pk):
    if request.method != 'POST':
        raise PermissionDenied
    attachment = get_object_or_404(EDSAttachment, pk=pk)
    if not (
        is_operator(request)
        or attachment.uploaded_by_id == request.user.id
    ):
        raise PermissionDenied
    from .eds import get_eds_target_type_key, get_eds_target_url

    target = attachment.target
    target_type = get_eds_target_type_key(target)
    redirect_url = get_eds_target_url(target_type, target)
    name = attachment.original_name
    try:
        attachment.file.delete(save=False)
    except OSError:
        pass
    attachment.delete()
    messages.success(request, f'Файл «{name}» удалён.')
    return redirect(redirect_url)


def eds_auth_challenge(request):
    if request.method != 'POST':
        raise PermissionDenied
    identifier = (
        request.POST.get('identifier')
        or request.POST.get('username')
        or ''
    ).strip()
    from .eds import (
        create_auth_challenge,
        get_user_auth_identifiers,
        resolve_user_by_identifier,
    )

    user = None
    if identifier:
        user = resolve_user_by_identifier(identifier)
        if not user or not user.is_active:
            return JsonResponse({
                'error': 'Учётная запись не найдена. Проверьте логин или ИИН/БИН.',
            }, status=404)
        if not get_user_auth_identifiers(user):
            return JsonResponse({
                'error': (
                    'Для данной учётной записи вход через ЭЦП не настроен: '
                    'администратор должен указать ИИН/БИН в профиле или карточке '
                    'контрагента.'
                ),
            }, status=400)

    # Пустой identifier — прямой вход по сертификату: пользователь будет
    # определён по ИИН/БИН сертификата после проверки подписи.
    challenge, material, challenge_hash = create_auth_challenge(user)
    return JsonResponse({
        'challenge_id': challenge.pk,
        'nonce': challenge.nonce,
        'document_hash': challenge_hash,
        'data_to_sign': base64.b64encode(material.encode('utf-8')).decode('ascii'),
        'format': 'cms',
        'expires_at': challenge.expires_at.isoformat(),
        'ncalayer_required': True,
    })


def eds_auth_verify(request):
    if request.method != 'POST':
        raise PermissionDenied
    challenge_id = request.POST.get('challenge_id', '')
    if not str(challenge_id).isdigit():
        return JsonResponse({
            'authenticated': False,
            'error': 'Challenge не найден.',
        }, status=404)
    challenge = (
        EDSAuthChallenge.objects.select_related('user')
        .filter(pk=challenge_id)
        .first()
    )
    if challenge is None:
        return JsonResponse({
            'authenticated': False,
            'error': 'Challenge не найден.',
        }, status=404)
    if challenge.consumed:
        return JsonResponse({
            'authenticated': False,
            'error': 'Challenge уже использован.',
        }, status=400)
    if challenge.expires_at < timezone.now():
        challenge.status = 'expired'
        challenge.save(update_fields=['status'])
        return JsonResponse({
            'authenticated': False,
            'error': 'Срок действия challenge истёк.',
        }, status=400)

    signature_data = request.POST.get('signature', '').strip()
    challenge.consumed = True
    challenge.signature_data = signature_data
    challenge.save(update_fields=['consumed', 'signature_data'])

    if not signature_data:
        reason = 'Подписание отменено пользователем или подпись не получена.'
        challenge.status = 'rejected'
        challenge.verification_result = {
            'verified': False,
            'available': True,
            'reason': reason,
        }
        challenge.save(update_fields=['status', 'verification_result'])
        return JsonResponse({
            'authenticated': False,
            'available': True,
            'reason': reason,
        }, status=400)

    import json
    try:
        certificate = json.loads(request.POST.get('certificate', '{}'))
        if not isinstance(certificate, dict):
            certificate = {}
    except (json.JSONDecodeError, TypeError):
        certificate = {}

    from .eds import VerificationUnavailable, verify_auth_external
    try:
        verified, reason = verify_auth_external(
            challenge,
            signature_data,
            certificate,
        )
    except VerificationUnavailable as exc:
        return JsonResponse({
            'authenticated': False,
            'available': False,
            'reason': str(exc),
        }, status=200)

    if not verified:
        return JsonResponse({
            'authenticated': False,
            'available': True,
            'reason': reason,
        }, status=200)

    user = challenge.user
    if not user or not user.is_active:
        reason = 'Учётная запись заблокирована или удалена.'
        challenge.status = 'rejected'
        challenge.verification_result = {
            'verified': False,
            'available': True,
            'reason': reason,
        }
        challenge.save(update_fields=['status', 'verification_result'])
        return JsonResponse({
            'authenticated': False,
            'available': True,
            'reason': reason,
        }, status=200)

    login(request, user, backend='django.contrib.auth.backends.ModelBackend')

    from django.urls import reverse
    from django.utils.http import url_has_allowed_host_and_scheme

    redirect_url = request.POST.get('next', '').strip()
    if (
        not redirect_url
        or not url_has_allowed_host_and_scheme(
            redirect_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        )
    ):
        redirect_url = reverse('dashboard')
    return JsonResponse({
        'authenticated': True,
        'redirect_url': redirect_url,
        'username': user.username,
    })


@login_required
def conclusion_pdf(request, pk):
    conclusion = get_object_or_404(
        Conclusion.objects.select_related(
            'project', 'expertise_case', 'expertise_case__manager', 'created_by'
        ).prefetch_related('expertise_case__assignments__expert'),
        pk=pk,
    )
    if not can_view_project(request, conclusion.project):
        raise PermissionDenied

    response = HttpResponse(content_type='application/pdf')
    filename = f"conclusion-{conclusion.registration_number}.pdf"
    response['Content-Disposition'] = f'attachment; filename="{filename}"'

    doc = SimpleDocTemplate(
        response,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    styles = getSampleStyleSheet()
    pdf_font = _get_font()
    for style in styles.byName.values():
        style.fontName = pdf_font
    styles.add(ParagraphStyle(
        name='OfficialTitle',
        parent=styles['Title'],
        alignment=TA_CENTER,
        fontName=pdf_font,
        fontSize=15,
        leading=20,
    ))
    styles.add(ParagraphStyle(
        name='SmallMuted',
        parent=styles['Normal'],
        fontName=pdf_font,
        fontSize=9,
        textColor=colors.HexColor('#555555'),
    ))

    story = [
        Paragraph('НЦИС-КВЭ', styles['OfficialTitle']),
        Paragraph('Экспертное заключение', styles['OfficialTitle']),
        Spacer(1, 4 * mm),
        Paragraph(
            f'<b>Регистрационный номер:</b> {escape(conclusion.registration_number)}',
            styles['SmallMuted'],
        ),
        Paragraph(
            f'<b>Дата формирования:</b> {conclusion.created_at.strftime("%d.%m.%Y")}',
            styles['SmallMuted'],
        ),
        Spacer(1, 5 * mm),
    ]

    table_data = [
        ['Раздел', 'Сведения'],
        ['Проект', f'{conclusion.project.number} — {conclusion.project.name}'],
        ['Объект строительства', conclusion.project.object_name],
        ['Заказчик', conclusion.project.customer_name],
        ['Проектировщик', conclusion.project.designer_name],
        ['Местоположение', conclusion.project.location],
        ['Экспертное дело', f'№{conclusion.expertise_case_id}'],
        ['Руководитель ГЭ', conclusion.expertise_case.manager.get_full_name() or conclusion.expertise_case.manager.username],
    ]
    table = Table(table_data, colWidths=[48 * mm, 118 * mm])
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#761C29')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, -1), pdf_font),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#AAAAAA')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.extend([
        table,
        Spacer(1, 5 * mm),
        Paragraph('Состав экспертной группы', styles['Heading2']),
    ])

    assignments = conclusion.expertise_case.assignments.select_related('expert')
    group_data = [['Эксперт', 'Направление', 'Статус']]
    for assignment in assignments:
        group_data.append([
            assignment.expert.get_full_name() or assignment.expert.username,
            assignment.get_section_display(),
            assignment.get_status_display(),
        ])
    if len(group_data) == 1:
        group_data.append(['Не назначено', '—', '—'])
    group_table = Table(group_data, colWidths=[70 * mm, 58 * mm, 38 * mm])
    group_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#761C29')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, -1), pdf_font),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#AAAAAA')),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    story.extend([
        group_table,
        Spacer(1, 5 * mm),
        Paragraph('Результаты рассмотрения', styles['Heading2']),
        Paragraph(escape(conclusion.review_result).replace('\n', '<br/>'), styles['Normal']),
        Spacer(1, 4 * mm),
        Paragraph('Итоговый вывод', styles['Heading2']),
        Paragraph(escape(conclusion.get_final_result_display()), styles['Normal']),
        Spacer(1, 8 * mm),
        Paragraph(
            f'Статус документа: {escape(conclusion.get_status_display())}',
            styles['SmallMuted'],
        ),
        Paragraph(
            'Настоящий документ является предварительным PDF-представлением и не подтверждает наличие ЭЦП.',
            styles['SmallMuted'],
        ),
    ])
    doc.build(story)
    return response


@login_required
def conclusion_docx(request, pk):
    conclusion = get_object_or_404(
        Conclusion.objects.select_related(
            'project',
            'expertise_case',
            'expertise_case__manager',
            'created_by',
        ).prefetch_related('expertise_case__assignments__expert'),
        pk=pk,
    )
    if not can_view_project(request, conclusion.project):
        raise PermissionDenied

    from .services import render_docx

    metadata = [
        ('Регистрационный номер', conclusion.registration_number),
        ('Дата формирования', conclusion.created_at.strftime('%d.%m.%Y')),
        ('Статус документа', conclusion.get_status_display()),
    ]
    table = [
        ['Раздел', 'Сведения'],
        ['Проект', f'{conclusion.project.number} — {conclusion.project.name}'],
        ['Объект строительства', conclusion.project.object_name],
        ['Заказчик', conclusion.project.customer_name],
        ['Проектировщик', conclusion.project.designer_name],
        ['Местоположение', conclusion.project.location],
        ['Экспертное дело', f'№{conclusion.expertise_case_id}'],
        [
            'Руководитель ГЭ',
            conclusion.expertise_case.manager.get_full_name()
            or conclusion.expertise_case.manager.username,
        ],
    ]
    group_table = [['Эксперт', 'Направление', 'Статус']]
    for assignment in conclusion.expertise_case.assignments.select_related('expert'):
        group_table.append([
            assignment.expert.get_full_name() or assignment.expert.username,
            assignment.get_section_display(),
            assignment.get_status_display(),
        ])
    if len(group_table) == 1:
        group_table.append(['Не назначено', '—', '—'])
    sections = [
        ('Результаты рассмотрения', conclusion.review_result),
        ('Итоговый вывод', conclusion.get_final_result_display()),
    ]
    notes = [
        'Настоящий документ является предварительным представлением '
        'и не подтверждает наличие ЭЦП.',
    ]
    content = render_docx(
        'ЭКСПЕРТНОЕ ЗАКЛЮЧЕНИЕ',
        metadata,
        sections,
        table,
        notes,
    )
    # Добавляем состав экспертной группы вторым блоком перед примечаниями.
    from docx import Document as DocxDocument
    from io import BytesIO

    document = DocxDocument(BytesIO(content))
    heading = document.add_paragraph()
    heading_run = heading.add_run('Состав экспертной группы')
    heading_run.bold = True
    group = document.add_table(rows=0, cols=len(group_table[0]))
    group.style = 'Table Grid'
    for row_index, row in enumerate(group_table):
        cells = group.add_row().cells
        for index, value in enumerate(row):
            cells[index].text = str(value)
            if row_index == 0:
                for paragraph in cells[index].paragraphs:
                    for run in paragraph.runs:
                        run.bold = True
    buffer = BytesIO()
    document.save(buffer)
    response = HttpResponse(
        buffer.getvalue(),
        content_type=(
            'application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document'
        ),
    )
    response['Content-Disposition'] = (
        f'attachment; filename="conclusion-{conclusion.pk}.docx"'
    )
    return response
