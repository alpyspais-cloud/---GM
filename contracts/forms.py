from django import forms

from .models import Contract


class ContractForm(forms.ModelForm):
    class Meta:
        model = Contract
        fields = [
            'subject',
            'work_description',
            'amount',
            'currency',
            'start_date',
            'end_date',
            'execution_term',
            'conclusion_date',
            'additional_terms',
        ]
        widgets = {
            'work_description': forms.Textarea(attrs={'rows': 6}),
            'additional_terms': forms.Textarea(attrs={'rows': 4}),
            'conclusion_date': forms.DateInput(attrs={'type': 'date'}),
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'end_date': forms.DateInput(attrs={'type': 'date'}),
        }
