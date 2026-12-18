from django import forms

from expertise.models import ExpertiseCase
from projects.models import Project
from .models import Conclusion, Document


class DocumentForm(forms.ModelForm):
    class Meta:
        model = Document
        fields = [
            'title', 'document_number', 'document_type', 'description',
            'file', 'project', 'expertise_case', 'application',
        ]
        widgets = {'description': forms.Textarea(attrs={'rows': 4})}

    def __init__(self, *args, projects=None, cases=None, **kwargs):
        super().__init__(*args, **kwargs)
        if projects is not None:
            self.fields['project'].queryset = projects
        if cases is not None:
            self.fields['expertise_case'].queryset = cases


class ConclusionForm(forms.ModelForm):
    class Meta:
        model = Conclusion
        fields = ['registration_number', 'review_result', 'final_result']
        widgets = {'review_result': forms.Textarea(attrs={'rows': 7})}


class ConclusionStatusForm(forms.Form):
    status = forms.ChoiceField(
        choices=Conclusion.STATUS_CHOICES,
        label='Статус заключения',
    )
