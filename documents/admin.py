from django.contrib import admin
from .models import (
    Conclusion,
    Document,
    DocumentStatusHistory,
    DocumentTemplate,
    DocumentVersion,
    DocumentSignature,
    SignatureAuditLog,
    EDSAttachment,
    EDSAuthChallenge,
)


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = (
        'title', 'document_number', 'document_type', 'project',
        'expertise_case', 'uploaded_by', 'uploaded_at',
    )
    list_filter = ('document_type', 'uploaded_at')
    search_fields = ('title', 'document_number', 'project__name')


@admin.register(Conclusion)
class ConclusionAdmin(admin.ModelAdmin):
    list_display = (
        'registration_number', 'project', 'expertise_case',
        'final_result', 'status', 'created_at',
    )
    list_filter = ('status', 'final_result', 'created_at')
    search_fields = ('registration_number', 'project__name')


@admin.register(DocumentStatusHistory)
class DocumentStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ('status', 'document', 'conclusion', 'changed_by', 'changed_at')


@admin.register(DocumentTemplate)
class DocumentTemplateAdmin(admin.ModelAdmin):
    list_display = ('name', 'template_type', 'is_active', 'updated_at')
    list_filter = ('template_type', 'is_active')


@admin.register(DocumentVersion)
class DocumentVersionAdmin(admin.ModelAdmin):
    list_display = ('document', 'version_number', 'created_by', 'created_at')
    readonly_fields = ('document', 'version_number', 'file', 'created_by', 'reason', 'created_at', 'sha256')


@admin.register(DocumentSignature)
class DocumentSignatureAdmin(admin.ModelAdmin):
    list_display = ('target', 'attachment', 'signer', 'document_version', 'document_hash', 'status', 'signed_at')
    list_filter = ('status', 'requested_at')
    readonly_fields = (
        'content_type', 'object_id', 'attachment', 'signer', 'document_version',
        'document_hash', 'requested_at', 'signed_at', 'certificate_subject',
        'certificate_iin_bin', 'certificate_serial', 'signature_data',
        'verification_result', 'failure_reason', 'nonce', 'consumed',
    )


@admin.register(SignatureAuditLog)
class SignatureAuditLogAdmin(admin.ModelAdmin):
    list_display = ('signature', 'user', 'action', 'result', 'created_at')
    readonly_fields = ('signature', 'user', 'action', 'result', 'details', 'created_at')


@admin.register(EDSAuthChallenge)
class EDSAuthChallengeAdmin(admin.ModelAdmin):
    list_display = ('user', 'status', 'consumed', 'expires_at', 'created_at')
    readonly_fields = ('user', 'nonce', 'challenge_hash', 'certificate_iin_bin', 'status', 'signature_data', 'verification_result', 'consumed', 'expires_at', 'created_at')


@admin.register(EDSAttachment)
class EDSAttachmentAdmin(admin.ModelAdmin):
    list_display = (
        'original_name', 'side', 'target', 'uploaded_by', 'size',
        'created_at',
    )
    list_filter = ('side', 'created_at')
    search_fields = ('original_name', 'comment', 'uploaded_by__username')
    readonly_fields = (
        'content_type', 'object_id', 'signature', 'side', 'uploaded_by',
        'file', 'original_name', 'comment', 'size', 'sha256', 'created_at',
    )
