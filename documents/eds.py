import hashlib
import json
import secrets
import urllib.error
import urllib.request

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from .models import (
    DocumentSignature,
    EDSAttachment,
    EDSAuthChallenge,
    SignatureAuditLog,
)


class VerificationUnavailable(Exception):
    pass


def get_contract_side(user, contract):
    if not user or not getattr(user, 'is_authenticated', False):
        return None
    customer = getattr(user, 'customer_profile', None)
    if customer and contract.customer_id == customer.pk:
        return 'customer'
    executor = getattr(user, 'executor_profile', None)
    if executor and contract.executor_id == executor.pk:
        return 'executor'
    return None


def get_act_side(user, act):
    if not user or not getattr(user, 'is_authenticated', False):
        return None
    customer = getattr(user, 'customer_profile', None)
    if customer and act.customer_id == customer.pk:
        return 'customer'
    executor = getattr(user, 'executor_profile', None)
    if executor and act.executor_id == executor.pk:
        return 'executor'
    return None


def get_target_payload(target):
    """Возвращает канонизированные байты документа, которые подписываются и хешируются."""
    data = {
        'target_type': target.__class__.__name__,
        'target_id': target.pk,
        'registration_number': getattr(
            target,
            'registration_number',
            getattr(target, 'uid', str(target.pk)),
        ),
    }
    if hasattr(target, 'updated_at'):
        data['updated_at'] = target.updated_at.isoformat()
    if hasattr(target, 'work_description'):
        data['work_description'] = target.work_description
    if hasattr(target, 'description'):
        data['description'] = target.description
    if hasattr(target, 'review_result'):
        data['review_result'] = target.review_result
    if hasattr(target, 'amount'):
        data['amount'] = str(target.amount)
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return raw.encode('utf-8')


def get_target_hash(target):
    return hashlib.sha256(get_target_payload(target)).hexdigest()


def get_target_version(target):
    if hasattr(target, 'version'):
        return target.version
    if hasattr(target, 'versions'):
        latest = target.versions.order_by('-version_number').first()
        if latest:
            return latest.version_number
    return 1


def can_sign(request, target):
    profile = getattr(request.user, 'profile', None)
    target_type = target.__class__.__name__

    if target_type == 'Contract':
        side = get_contract_side(request.user, target)
        if not side:
            return False
        if target.signatures.filter(side=side, status='signed').exists():
            return False
        if side == 'customer':
            return target.status in ('awaiting_customer', 'awaiting_executor')
        customer_signed = target.signatures.filter(
            side='customer', status='signed',
        ).exists()
        return target.status == 'awaiting_executor' and customer_signed

    if target_type == 'WorkCompletionAct':
        side = get_act_side(request.user, target)
        if not side:
            return False
        if side == 'customer':
            return (
                target.status in ('awaiting_customer', 'awaiting_executor')
                and target.customer_signed_at is None
            )
        return (
            target.status == 'awaiting_executor'
            and target.executor_signed_at is None
            and target.customer_signed_at is not None
        )

    if request.user.is_superuser:
        return True
    if not profile:
        return False
    if target_type == 'Conclusion':
        return profile.role in ('operator', 'org_admin', 'manager')
    if hasattr(target, 'uploaded_by'):
        return (
            target.uploaded_by_id == request.user.id
            or profile.role in ('operator', 'org_admin', 'manager')
        )
    return False


def create_signature_challenge(request, target):
    if not can_sign(request, target):
        raise PermissionDenied
    nonce = secrets.token_urlsafe(32)
    document_hash = get_target_hash(target)
    document_version = get_target_version(target)
    ct = ContentType.objects.get_for_model(target, for_concrete_model=False)
    existing = DocumentSignature.objects.filter(
        content_type=ct,
        object_id=target.pk,
        document_hash=document_hash,
        document_version=document_version,
        signer=request.user,
        status=DocumentSignature.STATUS_SIGNED,
    ).exists()
    if existing:
        raise ValidationError('Эта версия документа уже подписана этим пользователем.')

    operation = DocumentSignature.objects.create(
        content_type=ct,
        object_id=target.pk,
        signer=request.user,
        document_version=document_version,
        document_hash=document_hash,
        status=DocumentSignature.STATUS_AWAITING,
        nonce=nonce,
    )
    SignatureAuditLog.objects.create(
        signature=operation,
        user=request.user,
        action='Создана операция подписания',
        result='started',
        details={
            'document_hash': document_hash,
            'document_version': document_version,
        },
    )
    return operation


def verify_signature_external(operation, signature_data, certificate):
    verifier_url = getattr(settings, 'NCU_SIGNATURE_VERIFIER_URL', '')
    if not verifier_url:
        operation.status = DocumentSignature.STATUS_CHECK_ERROR
        operation.failure_reason = (
            'Проверка подписи недоступна: официальный SDK или HTTP-verifier НУЦ РК не настроен.'
        )
        operation.verification_result = {
            'verified': False,
            'available': False,
            'reason': operation.failure_reason,
        }
        operation.save(update_fields=[
            'status',
            'failure_reason',
            'verification_result',
        ])
        raise VerificationUnavailable(operation.failure_reason)

    payload = {
        'document_hash': operation.document_hash,
        'document_version': operation.document_version,
        'nonce': operation.nonce,
        'signature': signature_data,
        'certificate': certificate,
    }
    request = urllib.request.Request(
        verifier_url,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode('utf-8'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        operation.status = DocumentSignature.STATUS_CHECK_ERROR
        operation.failure_reason = f'Сервис проверки подписи недоступен: {exc}'
        operation.verification_result = {
            'verified': False,
            'available': False,
        }
        operation.save(update_fields=[
            'status',
            'failure_reason',
            'verification_result',
        ])
        raise VerificationUnavailable(operation.failure_reason)

    verified = (
        isinstance(result, dict)
        and result.get('verified') is True
        and result.get('nonce') == operation.nonce
        and result.get('document_hash') == operation.document_hash
    )
    operation.verification_result = result if isinstance(result, dict) else {
        'raw': result,
    }
    if verified:
        operation.status = DocumentSignature.STATUS_SIGNED
        operation.signed_at = timezone.now()
        operation.failure_reason = ''
        certificate_info = operation.verification_result.get('certificate')
        if isinstance(certificate_info, dict):
            operation.certificate_subject = str(
                certificate_info.get('subject') or operation.certificate_subject or ''
            )
            operation.certificate_iin_bin = str(
                certificate_info.get('iin_bin')
                or certificate_info.get('bin')
                or operation.certificate_iin_bin
                or ''
            )[:12]
            operation.certificate_serial = str(
                certificate_info.get('serial') or operation.certificate_serial or ''
            )
    else:
        operation.status = DocumentSignature.STATUS_CHECK_ERROR
        operation.failure_reason = str(
            (result.get('reason') if isinstance(result, dict) else '')
            or 'Официальная проверка не подтвердила подпись.'
        )
    operation.save(update_fields=[
        'status',
        'signed_at',
        'failure_reason',
        'verification_result',
        'certificate_subject',
        'certificate_iin_bin',
        'certificate_serial',
    ])
    return verified


def mark_verification_error(operation, reason):
    """Фиксирует ошибку проверки в связанной подписи стороны, не меняя статус на «Подписан»."""
    target = operation.target
    if not target:
        return
    target_type = target.__class__.__name__
    details = {
        'operation_id': operation.pk,
        'reason': reason,
        'document_hash': operation.document_hash,
        'document_version': operation.document_version,
    }
    if target_type == 'Contract':
        side = get_contract_side(operation.signer, target)
        if not side:
            return
        from contracts.models import ContractSignature

        signature, _ = ContractSignature.objects.get_or_create(
            contract=target,
            side=side,
        )
        if signature.status == ContractSignature.STATUS_SIGNED:
            return
        signature.signer = operation.signer
        signature.requested_at = signature.requested_at or operation.requested_at
        signature.status = ContractSignature.STATUS_VERIFICATION_ERROR
        signature.verification_error = str(reason or '')[:500]
        signature.save(update_fields=[
            'signer',
            'requested_at',
            'status',
            'verification_error',
        ])
    elif target_type == 'WorkCompletionAct':
        from workflows.models import WorkExecutionEvent

        if target.execution_id:
            WorkExecutionEvent.objects.create(
                execution=target.execution,
                user=operation.signer,
                action='Ошибка проверки ЭЦП',
                description=(
                    f'АВР {target.registration_number}: {reason}'
                )[:1000],
            )
    elif target_type == 'Document':
        target.signature_verification = details
        target.save(update_fields=['signature_verification', 'updated_at'])


def apply_verified_signature(operation):
    """Применяет успешно проверенную подпись к договору, АВР, документу или заключению.

    Вызывается только после того, как внешний официальный verifier подтвердил
    подпись. До этого момента статусы сторон и документов не меняются.
    """
    target = operation.target
    if not target:
        return None
    now = operation.signed_at or timezone.now()
    target_type = target.__class__.__name__

    if target_type == 'Contract':
        from contracts.models import (
            Contract,
            ContractSignature,
            ContractStatusHistory,
        )
        from core.models import Notification
        from core.notifications import create_notification

        side = get_contract_side(operation.signer, target)
        if not side:
            return target
        signature, _ = ContractSignature.objects.get_or_create(
            contract=target,
            side=side,
        )
        signature.signer = operation.signer
        signature.requested_at = signature.requested_at or operation.requested_at
        signature.status = ContractSignature.STATUS_SIGNED
        signature.verified_at = now
        signature.external_request_id = str(operation.pk)
        signature.certificate_subject = str(operation.certificate_subject or '')[:255]
        signature.verification_error = ''
        signature.save(update_fields=[
            'signer',
            'requested_at',
            'status',
            'verified_at',
            'external_request_id',
            'certificate_subject',
            'verification_error',
        ])

        target.refresh_from_db()
        old_status = target.status
        new_status = old_status
        if side == 'customer' and old_status == Contract.STATUS_AWAITING_CUSTOMER:
            new_status = Contract.STATUS_AWAITING_EXECUTOR
        elif side == 'executor' and old_status == Contract.STATUS_AWAITING_EXECUTOR:
            customer_signed = ContractSignature.objects.filter(
                contract=target,
                side=ContractSignature.SIDE_CUSTOMER,
                status=ContractSignature.STATUS_SIGNED,
            ).exists()
            if customer_signed:
                new_status = Contract.STATUS_SIGNED

        if new_status != old_status:
            target.status = new_status
            target.save(update_fields=['status', 'updated_at'])
            ContractStatusHistory.objects.create(
                contract=target,
                old_status=old_status,
                new_status=new_status,
                user=operation.signer,
                description=(
                    'Подпись заказчика подтверждена официальной проверкой ЭЦП.'
                    if side == 'customer'
                    else 'Подпись исполнителя подтверждена официальной проверкой ЭЦП.'
                ),
            )

        if new_status == Contract.STATUS_SIGNED:
            application = target.application
            if application.transition_allowed(
                application.STATUS_CONTRACT_SIGNED
            ):
                old_application_status = application.status
                application.status = application.STATUS_CONTRACT_SIGNED
                application.save(update_fields=['status', 'updated_at'])
                from applications.models import ApplicationStatusHistory, ApplicationEvent
                from applications.views import log_event

                ApplicationStatusHistory.objects.create(
                    application=application,
                    old_status=old_application_status,
                    new_status=application.STATUS_CONTRACT_SIGNED,
                    user=operation.signer,
                    description='Договор подписан сторонами (ЭЦП подтверждена).',
                )
                log_event(
                    application,
                    operation.signer,
                    'Договор подписан',
                    f'Договор {target.registration_number} подписан сторонами.',
                )
            recipients = set()
            if target.customer and target.customer.user_id:
                recipients.add(target.customer.user)
            if target.executor and target.executor.user_id:
                recipients.add(target.executor.user)
            for recipient in recipients:
                create_notification(
                    recipient=recipient,
                    title='Договор подписан сторонами',
                    text=f'{target.registration_number}: обе подписи ЭЦП подтверждены.',
                    notification_type=Notification.TYPE_CONTRACT,
                    route_name='contract_detail',
                    object_id=target.pk,
                    dedupe_key=f'contract-{target.pk}-signed',
                )
        elif new_status == Contract.STATUS_AWAITING_EXECUTOR:
            recipients = set()
            if target.executor and target.executor.user_id:
                recipients.add(target.executor.user)
            for recipient in recipients:
                create_notification(
                    recipient=recipient,
                    title='Договор ожидает вашей подписи',
                    text=f'{target.registration_number}: заказчик подписал договор.',
                    notification_type=Notification.TYPE_CONTRACT,
                    route_name='contract_detail',
                    object_id=target.pk,
                    dedupe_key=f'contract-{target.pk}-awaiting-executor',
                )
        return target

    if target_type == 'WorkCompletionAct':
        from core.models import Notification
        from core.notifications import create_notification
        from workflows.models import WorkExecutionEvent

        side = get_act_side(operation.signer, target)
        if not side:
            return target
        old_status = target.status
        update_fields = ['updated_at']
        if side == 'customer':
            target.customer_signed_at = now
            update_fields.append('customer_signed_at')
            if old_status == target.STATUS_AWAITING_CUSTOMER:
                target.status = target.STATUS_AWAITING_EXECUTOR
                update_fields.append('status')
        else:
            target.executor_signed_at = now
            update_fields.append('executor_signed_at')
            if (
                old_status == target.STATUS_AWAITING_EXECUTOR
                and target.customer_signed_at is not None
            ):
                target.status = target.STATUS_SIGNED
                update_fields.append('status')
        target.save(update_fields=list(dict.fromkeys(update_fields)))
        if target.execution_id:
            WorkExecutionEvent.objects.create(
                execution=target.execution,
                user=operation.signer,
                action='Подписание АВР',
                description=(
                    f'АВР {target.registration_number}: '
                    f'подпись стороны «{"Заказчик" if side == "customer" else "Исполнитель"}» '
                    f'подтверждена официальной проверкой ЭЦП. Статус: '
                    f'{target.get_status_display()}.'
                ),
            )
        recipients = set()
        if side == 'customer' and target.executor and target.executor.user_id:
            recipients.add(target.executor.user)
        elif side == 'executor' and target.customer and target.customer.user_id:
            recipients.add(target.customer.user)
        for recipient in recipients:
            message_text = (
                f'{target.registration_number}: заказчик подписал АВР, требуется подпись исполнителя.'
                if side == 'customer'
                else f'{target.registration_number}: исполнитель подписал АВР.'
            )
            create_notification(
                recipient=recipient,
                title='Подписание АВР',
                text=message_text,
                notification_type=Notification.TYPE_ACT,
                route_name='act_detail',
                object_id=target.pk,
                dedupe_key=f'act-{target.pk}-signed-{side}',
            )
        return target

    if target_type == 'Document':
        from .models import DocumentStatusHistory, Document

        target.status = Document.STATUS_SIGNED
        target.signature_verification = operation.verification_result
        target.save(update_fields=[
            'status',
            'signature_verification',
            'updated_at',
        ])
        DocumentStatusHistory.objects.create(
            document=target,
            status=target.get_status_display(),
            changed_by=operation.signer,
            comment='Подпись ЭЦП подтверждена официальной проверкой.',
        )
        return target

    if target_type == 'Conclusion':
        from .models import Conclusion, DocumentStatusHistory

        if target.status != 'published':
            target.status = 'signed'
            target.save(update_fields=['status', 'updated_at'])
        DocumentStatusHistory.objects.create(
            conclusion=target,
            status=target.get_status_display(),
            changed_by=operation.signer,
            comment='Подпись ЭЦП заключения подтверждена официальной проверкой.',
        )
        return target

    return target


def consume_signature(request, operation, signature_data, certificate):
    if operation.signer_id != request.user.id:
        raise PermissionDenied
    if operation.consumed:
        raise ValidationError('Операция подписания уже использована.')
    target = operation.target
    attachment = operation.attachment if operation.attachment_id else None
    if not target:
        raise ValidationError('Связанный документ не найден.')
    if attachment is not None:
        try:
            current_hash = hash_attachment_file(attachment)
        except (FileNotFoundError, OSError) as exc:
            raise ValidationError(f'Файл вложения недоступен: {exc}')
        current_version = 1
        attachment_changed = bool(
            attachment.sha256 and attachment.sha256 != current_hash
        )
        hash_changed = (
            operation.document_hash != current_hash
            or attachment_changed
            or operation.document_version != current_version
        )
    else:
        current_hash = get_target_hash(target)
        current_version = get_target_version(target)
        hash_changed = (
            operation.document_hash != current_hash
            or operation.document_version != current_version
        )
    if hash_changed:
        operation.status = DocumentSignature.STATUS_REPEAT_REQUIRED
        operation.failure_reason = (
            'Файл изменён после формирования операции подписания.'
            if attachment is not None
            else 'Документ изменён после формирования операции подписания.'
        )
        operation.verification_result = {
            'verified': False,
            'available': True,
            'reason': operation.failure_reason,
        }
        operation.save(update_fields=[
            'status',
            'failure_reason',
            'verification_result',
        ])
        SignatureAuditLog.objects.create(
            signature=operation,
            user=request.user,
            action=(
                'Проверка неизменности файла'
                if attachment is not None
                else 'Проверка неизменности документа'
            ),
            result='repeat_required',
            details={
                'expected_hash': operation.document_hash,
                'current_hash': current_hash,
                'expected_version': operation.document_version,
                'current_version': current_version,
            },
        )
        raise ValidationError(operation.failure_reason)
    operation.consumed = True
    operation.status = DocumentSignature.STATUS_STARTED
    operation.signature_data = signature_data
    if isinstance(certificate, dict):
        operation.certificate_subject = str(certificate.get('subject', '') or '')
        operation.certificate_iin_bin = str(
            certificate.get('iin_bin', '') or certificate.get('bin', '')
        )[:12]
        operation.certificate_serial = str(certificate.get('serial', '') or '')
    operation.save(update_fields=[
        'consumed',
        'status',
        'signature_data',
        'certificate_subject',
        'certificate_iin_bin',
        'certificate_serial',
    ])
    try:
        verified = verify_signature_external(
            operation,
            signature_data,
            certificate,
        )
    except VerificationUnavailable as exc:
        SignatureAuditLog.objects.create(
            signature=operation,
            user=request.user,
            action='Отправлена на проверку',
            result='check_unavailable',
            details={'reason': str(exc)},
        )
        if attachment is None:
            mark_verification_error(operation, str(exc))
        return False, str(exc)

    SignatureAuditLog.objects.create(
        signature=operation,
        user=request.user,
        action='Проверка подписи',
        result='signed' if verified else 'check_error',
        details=operation.verification_result,
    )
    if verified:
        if attachment is not None:
            apply_verified_file_signature(operation)
            return True, 'Подпись файла успешно проверена.'
        apply_verified_signature(operation)
        return True, 'Подпись успешно проверена.'
    reason = operation.failure_reason
    if attachment is not None:
        return False, reason
    mark_verification_error(operation, reason)
    return False, reason


AUTH_PURPOSE = 'ncis-kve-eds-auth'
AUTH_CHALLENGE_TTL_MINUTES = 5


def resolve_user_by_identifier(identifier):
    """Находит пользователя по логину, ИИН/БИН контрагента или ИИН профиля."""
    import re

    from django.contrib.auth.models import User

    from accounts.models import UserProfile
    from counterparties.models import Counterparty

    identifier = (identifier or '').strip()
    if not identifier:
        return None
    user = User.objects.filter(username__iexact=identifier).first()
    if user:
        return user
    if not re.fullmatch(r'\d{12}', identifier):
        return None
    counterparty = Counterparty.objects.filter(iin_bin=identifier).first()
    if counterparty:
        customer = getattr(counterparty, 'customer', None)
        if customer and customer.user_id:
            return customer.user
        executor = getattr(counterparty, 'executor', None)
        if executor and executor.user_id:
            return executor.user
    profile = (
        UserProfile.objects.filter(iin=identifier)
        .select_related('user')
        .first()
    )
    return profile.user if profile else None


def get_user_auth_identifiers(user):
    """Возвращает ИИН/БИН, которыми сертификат ЭЦП может подтвердить пользователя."""
    if not user:
        return set()
    identifiers = set()
    profile = getattr(user, 'profile', None)
    if profile:
        if profile.iin:
            identifiers.add(profile.iin.strip())
        if profile.organization_id and profile.role in ('director', 'org_admin'):
            identifiers.add(profile.organization.bin.strip())
    for relation in ('customer_profile', 'executor_profile'):
        side = getattr(user, relation, None)
        if side and side.counterparty_id:
            identifiers.add(side.counterparty.iin_bin.strip())
    return {value for value in identifiers if value}


def resolve_user_by_auth_identifier(identifier):
    """Находит пользователя по ИИН/БИН сертификата ЭЦП (без логина)."""
    import re

    from accounts.models import UserProfile
    from counterparties.models import Counterparty

    identifier = (identifier or '').strip()
    if not re.fullmatch(r'\d{12}', identifier):
        return None
    counterparty = Counterparty.objects.filter(iin_bin=identifier).first()
    if counterparty:
        customer = getattr(counterparty, 'customer', None)
        if customer and customer.user_id and customer.user.is_active:
            return customer.user
        executor = getattr(counterparty, 'executor', None)
        if executor and executor.user_id and executor.user.is_active:
            return executor.user
    profile = (
        UserProfile.objects.filter(iin=identifier)
        .select_related('user')
        .first()
    )
    if profile and profile.user.is_active:
        return profile.user
    organization_profiles = list(
        UserProfile.objects.filter(
            organization__bin=identifier,
            role__in=('director', 'org_admin'),
        )
        .select_related('user')[:2]
    )
    if (
        len(organization_profiles) == 1
        and organization_profiles[0].user.is_active
    ):
        return organization_profiles[0].user
    return None


def create_auth_challenge(user):
    """Создаёт одноразовый challenge для входа через ЭЦП.

    user может быть None — тогда пользователь будет определён по ИИН/БИН
    сертификата после успешной проверки подписи (прямой вход по ЭЦП).
    """
    nonce = secrets.token_urlsafe(32)
    expires_at = timezone.now() + timezone.timedelta(
        minutes=AUTH_CHALLENGE_TTL_MINUTES
    )
    user_id = user.pk if user is not None else 0
    material = f'{AUTH_PURPOSE}|{nonce}|{user_id}|{expires_at.isoformat()}'
    challenge_hash = hashlib.sha256(material.encode('utf-8')).hexdigest()
    challenge = EDSAuthChallenge.objects.create(
        user=user,
        nonce=nonce,
        challenge_hash=challenge_hash,
        expires_at=expires_at,
    )
    return challenge, material, challenge_hash


def _extract_certificate_identifier(result, certificate):
    sources = []
    if isinstance(result.get('certificate'), dict):
        sources.append(result['certificate'])
    if isinstance(certificate, dict):
        sources.append(certificate)
    sources.append(result)
    for source in sources:
        for key in ('iin_bin', 'bin', 'iin'):
            value = str(source.get(key) or '').strip()
            if value:
                return value[:12]
    return ''


def verify_auth_external(challenge, signature_data, certificate):
    """Проверяет подпись входа через официальный внешний verifier НУЦ РК.

    Возвращает (verified, reason). При отсутствии/недоступности verifier
    статус challenge переводится в check_unavailable/check_error и
    выбрасывается VerificationUnavailable — вход не выполняется.
    """
    verifier_url = getattr(settings, 'NCU_SIGNATURE_VERIFIER_URL', '')
    if not verifier_url:
        reason = (
            'Проверка входа через ЭЦП недоступна: официальный SDK или '
            'HTTP-verifier НУЦ РК не настроен.'
        )
        challenge.status = 'check_unavailable'
        challenge.verification_result = {
            'verified': False,
            'available': False,
            'reason': reason,
        }
        challenge.save(update_fields=['status', 'verification_result'])
        raise VerificationUnavailable(reason)

    payload = {
        'purpose': 'authentication',
        'document_hash': challenge.challenge_hash,
        'document_version': 1,
        'nonce': challenge.nonce,
        'signature': signature_data,
        'certificate': certificate,
    }
    request = urllib.request.Request(
        verifier_url,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode('utf-8'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        reason = f'Сервис проверки подписи недоступен: {exc}'
        challenge.status = 'check_error'
        challenge.verification_result = {
            'verified': False,
            'available': False,
            'reason': reason,
        }
        challenge.save(update_fields=['status', 'verification_result'])
        raise VerificationUnavailable(reason)

    if not isinstance(result, dict):
        result = {'raw': result, 'verified': False}

    verified = (
        result.get('verified') is True
        and result.get('nonce') == challenge.nonce
        and result.get('document_hash') == challenge.challenge_hash
    )
    reason = str(result.get('reason') or '')

    identifier = _extract_certificate_identifier(result, certificate)
    if identifier:
        challenge.certificate_iin_bin = identifier
    if verified:
        if not identifier:
            verified = False
            reason = (
                'Verifier не вернул ИИН/БИН владельца сертификата ЭЦП.'
            )
        elif challenge.user is None:
            resolved = resolve_user_by_auth_identifier(identifier)
            if resolved is None:
                verified = False
                reason = (
                    'Сертификат ЭЦП не привязан ни к одной активной '
                    'учётной записи. Обратитесь к администратору.'
                )
            else:
                challenge.user = resolved
                reason = 'Подпись подтверждена официальной проверкой.'
        if verified:
            expected = get_user_auth_identifiers(challenge.user)
            if not expected:
                verified = False
                reason = (
                    'Для учётной записи не настроен ИИН/БИН для входа '
                    'через ЭЦП. Обратитесь к администратору.'
                )
            elif identifier not in expected:
                verified = False
                reason = (
                    'Сертификат ЭЦП не принадлежит выбранной учётной записи.'
                )
            else:
                reason = 'Подпись подтверждена официальной проверкой.'

    if not verified and not reason:
        reason = 'Официальная проверка не подтвердила подпись.'

    verification_result = dict(result)
    verification_result['reason'] = reason
    challenge.verification_result = verification_result
    challenge.status = 'verified' if verified else 'rejected'
    challenge.save(update_fields=[
        'status',
        'user',
        'certificate_iin_bin',
        'verification_result',
    ])
    return verified, reason


TARGET_TYPE_BY_MODEL = {
    'Contract': 'contract',
    'WorkCompletionAct': 'act',
    'Document': 'document',
    'Conclusion': 'conclusion',
}

TARGET_URL_BY_TYPE = {
    'contract': 'contract_detail',
    'act': 'act_detail',
    'document': 'document_detail',
    'conclusion': 'conclusion_preview',
}


def get_eds_target_type_key(target):
    if target is None:
        return None
    return TARGET_TYPE_BY_MODEL.get(target.__class__.__name__)


def get_eds_attachment_side(user, target_type, target):
    """Определяет сторону, со стороны которой пользователь может добавить файл.

    Для договора/АВР это заказчик или исполнитель (стороны сделки), для
    документа/заключения — владелец документа (загрузивший/уполномоченная роль).
    Системный администратор может добавить файл как владелец.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return None
    profile = getattr(user, 'profile', None)
    role = profile.role if profile else ''
    is_operator_user = bool(user.is_superuser or role == 'operator')

    if target_type == 'contract':
        side = get_contract_side(user, target)
        if side:
            return side
        return EDSAttachment.SIDE_OWNER if is_operator_user else None
    if target_type == 'act':
        side = get_act_side(user, target)
        if side:
            return side
        return EDSAttachment.SIDE_OWNER if is_operator_user else None
    if target_type == 'document':
        if is_operator_user or role in ('org_admin', 'manager'):
            return EDSAttachment.SIDE_OWNER
        if getattr(target, 'uploaded_by_id', None) == user.id:
            return EDSAttachment.SIDE_OWNER
        return None
    if target_type == 'conclusion':
        if is_operator_user or role in ('org_admin', 'manager'):
            return EDSAttachment.SIDE_OWNER
        return None
    return None


def hash_attachment_file(attachment):
    """Считает SHA-256 фактического содержимого файла вложения."""
    hasher = hashlib.sha256()
    with attachment.file.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            hasher.update(chunk)
    return hasher.hexdigest()


def get_attachment_payload(attachment):
    """Возвращает байты файла вложения для подписания через NCALayer."""
    with attachment.file.open('rb') as handle:
        return handle.read()


def attachment_belongs_to_target(attachment, target):
    ct = ContentType.objects.get_for_model(target, for_concrete_model=False)
    return (
        attachment is not None
        and attachment.content_type_id == ct.pk
        and attachment.object_id == target.pk
    )


def can_sign_attachment(user, attachment):
    """Подписать файл может только его автор, и только один раз."""
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if attachment is None or attachment.uploaded_by_id != user.id:
        return False
    if DocumentSignature.objects.filter(
        attachment_id=attachment.pk,
        status=DocumentSignature.STATUS_SIGNED,
    ).exists():
        return False
    return True


def create_attachment_signature_challenge(request, target, attachment):
    """Создаёт операцию подписания вложенного файла (хеш = SHA-256 файла)."""
    if not attachment_belongs_to_target(attachment, target):
        raise PermissionDenied
    if attachment.uploaded_by_id != request.user.id:
        raise PermissionDenied
    if DocumentSignature.objects.filter(
        attachment_id=attachment.pk,
        status=DocumentSignature.STATUS_SIGNED,
    ).exists():
        raise ValidationError('Файл уже подписан ЭЦП.')
    try:
        current_hash = hash_attachment_file(attachment)
    except (FileNotFoundError, OSError) as exc:
        raise ValidationError(f'Файл вложения недоступен: {exc}')
    if attachment.sha256 and attachment.sha256 != current_hash:
        raise ValidationError('Файл изменён после загрузки. Загрузите файл заново.')
    attachment.sha256 = current_hash
    attachment.size = attachment.file.size
    attachment.save(update_fields=['sha256', 'size'])

    nonce = secrets.token_urlsafe(32)
    ct = ContentType.objects.get_for_model(target, for_concrete_model=False)
    operation = DocumentSignature.objects.create(
        content_type=ct,
        object_id=target.pk,
        attachment=attachment,
        signer=request.user,
        document_version=1,
        document_hash=current_hash,
        status=DocumentSignature.STATUS_AWAITING,
        nonce=nonce,
    )
    SignatureAuditLog.objects.create(
        signature=operation,
        user=request.user,
        action='Создана операция подписания файла',
        result='started',
        details={
            'attachment_id': attachment.pk,
            'original_name': attachment.original_name,
            'document_hash': current_hash,
            'document_version': 1,
        },
    )
    return operation


def apply_verified_file_signature(operation):
    """Фиксирует подтверждённую подпись файла, не меняя статус объекта."""
    attachment = operation.attachment
    if attachment is None:
        return None
    attachment.signature = operation
    attachment.save(update_fields=['signature'])
    return attachment


def get_eds_attachments(target, user=None):
    if target is None:
        return []
    ct = ContentType.objects.get_for_model(target, for_concrete_model=False)
    attachments = list(
        EDSAttachment.objects.filter(content_type=ct, object_id=target.pk)
        .select_related('uploaded_by', 'signature')
        .prefetch_related('sign_operations')
        .order_by('-created_at')
    )
    failure_statuses = (
        DocumentSignature.STATUS_CHECK_ERROR,
        DocumentSignature.STATUS_REJECTED,
        DocumentSignature.STATUS_REPEAT_REQUIRED,
    )
    for attachment in attachments:
        operations = list(attachment.sign_operations.all())
        attachment.signed_file_operation = next(
            (
                item for item in operations
                if item.status == DocumentSignature.STATUS_SIGNED
            ),
            None,
        )
        attachment.latest_file_operation = None
        if attachment.signed_file_operation is None:
            attachment.latest_file_operation = next(
                (item for item in operations if item.status in failure_statuses),
                None,
            )
        attachment.can_sign_file = bool(
            attachment.signed_file_operation is None
            and can_sign_attachment(user, attachment)
        )
    return attachments


def get_eds_target_url(target_type, target, fallback='/dashboard/'):
    from django.urls import reverse

    route = TARGET_URL_BY_TYPE.get(target_type)
    if route and target is not None and getattr(target, 'pk', None):
        return reverse(route, args=[target.pk])
    return fallback


def save_eds_attachment(user, target_type, target, side, uploaded_file, comment=''):
    """Проверяет и сохраняет файл стороны в блоке ЭЦП."""
    import os

    original_name = os.path.basename(
        getattr(uploaded_file, 'name', '') or 'file'
    )[:255]
    hasher = hashlib.sha256()
    try:
        uploaded_file.seek(0)
    except (AttributeError, OSError):
        pass
    for chunk in uploaded_file.chunks():
        hasher.update(chunk)
    try:
        uploaded_file.seek(0)
    except (AttributeError, OSError):
        pass
    size = getattr(uploaded_file, 'size', 0) or 0
    ct = ContentType.objects.get_for_model(target, for_concrete_model=False)
    signature = (
        DocumentSignature.objects.filter(
            content_type=ct,
            object_id=target.pk,
            signer=user,
            attachment__isnull=True,
        )
        .order_by('-requested_at')
        .first()
    )
    attachment = EDSAttachment(
        content_type=ct,
        object_id=target.pk,
        signature=signature,
        side=side,
        uploaded_by=user,
        file=uploaded_file,
        original_name=original_name,
        comment=(comment or '').strip()[:500],
        size=size,
        sha256=hasher.hexdigest(),
    )
    attachment.full_clean()
    attachment.save()
    return attachment
