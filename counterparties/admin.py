from django.contrib import admin
from .models import Counterparty, Customer, Executor, ExecutorSpecialization


@admin.register(Counterparty)
class CounterpartyAdmin(admin.ModelAdmin):
    list_display = ('display_name', 'iin_bin', 'party_type', 'is_active', 'created_at')
    list_filter = ('party_type', 'is_active', 'created_at')
    search_fields = ('full_name', 'organization_name', 'iin_bin', 'phone', 'email')


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ('counterparty',)
    search_fields = (
        'counterparty__full_name',
        'counterparty__organization_name',
        'counterparty__iin_bin',
    )


@admin.register(Executor)
class ExecutorAdmin(admin.ModelAdmin):
    list_display = ('counterparty', 'description')
    filter_horizontal = ('specializations',)
    search_fields = (
        'counterparty__full_name',
        'counterparty__organization_name',
        'counterparty__iin_bin',
    )


@admin.register(ExecutorSpecialization)
class ExecutorSpecializationAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active')
