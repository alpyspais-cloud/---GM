from django import forms

from .models import Counterparty, Customer, Executor, ExecutorSpecialization


class CounterpartyForm(forms.ModelForm):
    class Meta:
        model = Counterparty
        fields = [
            'party_type',
            'full_name',
            'organization_name',
            'iin_bin',
            'phone',
            'email',
            'address',
            'legal_address',
            'representative',
            'is_active',
        ]
        widgets = {
            'address': forms.Textarea(attrs={'rows': 3}),
            'legal_address': forms.Textarea(attrs={'rows': 3}),
        }

    def clean(self):
        cleaned = super().clean()
        party_type = cleaned.get('party_type')
        iin_bin = (cleaned.get('iin_bin') or '').strip()
        if iin_bin and (not iin_bin.isdigit() or len(iin_bin) != 12):
            self.add_error('iin_bin', 'ИИН или БИН должен содержать ровно 12 цифр.')
        if party_type == Counterparty.PARTY_PHYSICAL:
            if not (cleaned.get('full_name') or '').strip():
                self.add_error('full_name', 'Для физического лица необходимо указать ФИО.')
            if cleaned.get('organization_name'):
                self.add_error('organization_name', 'Для физического лица поле наименование не используется.')
        elif party_type == Counterparty.PARTY_LEGAL:
            if not (cleaned.get('organization_name') or '').strip():
                self.add_error(
                    'organization_name',
                    'Для юридического лица необходимо указать полное наименование.',
                )
        return cleaned


class CustomerForm(CounterpartyForm):
    class Meta(CounterpartyForm.Meta):
        pass


class ExecutorForm(CounterpartyForm):
    description = forms.CharField(
        required=False,
        label='Описание деятельности',
        widget=forms.Textarea(attrs={'rows': 4}),
    )
    specializations = forms.ModelMultipleChoiceField(
        queryset=ExecutorSpecialization.objects.filter(is_active=True),
        required=False,
        label='Специализации',
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta(CounterpartyForm.Meta):
        pass
