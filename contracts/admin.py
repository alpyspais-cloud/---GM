from django.contrib import admin

from .models import Contract, ContractSignature, ContractStatusHistory, ContractVersion


@admin.register(Contract)
class ContractAdmin(admin.ModelAdmin):
    list_display = (
        'registration_number', 'application', 'customer',
        'executor', 'status', 'amount', 'updated_at',
    )
    list_filter = ('status', 'currency', 'created_at')
    search_fields = (
        'registration_number', 'subject',
        'application__registration_number',
    )


@admin.register(ContractStatusHistory)
class ContractStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ('contract', 'old_status', 'new_status', 'user', 'created_at')


@admin.register(ContractVersion)
class ContractVersionAdmin(admin.ModelAdmin):
    list_display = ('contract', 'version_number', 'changed_by', 'changed_at')


@admin.register(ContractSignature)
class ContractSignatureAdmin(admin.ModelAdmin):
    list_display = ('contract', 'side', 'status', 'signer', 'verified_at')
