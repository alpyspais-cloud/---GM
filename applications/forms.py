from django import forms

from counterparties.models import Customer, Executor
from .models import Application


class ApplicationForm(forms.ModelForm):
    class Meta:
        model = Application
        fields = [
            'customer',
            'title',
            'description',
            'service_type',
            'object_name',
            'object_address',
            'desired_deadline',
            'comment',
            'project',
            'expertise_case',
        ]
        widgets = {
            'description': forms.Textarea(attrs={'rows': 5}),
            'comment': forms.Textarea(attrs={'rows': 3}),
            'desired_deadline': forms.DateInput(attrs={'type': 'date'}),
        }


class ExecutorAssignmentForm(forms.Form):
    executor = forms.ModelChoiceField(
        queryset=Executor.objects.none(),
        label='Исполнитель',
    )

    def __init__(self, *args, application=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.application = application
        queryset = Executor.objects.filter(
            counterparty__is_active=True,
        ).select_related('counterparty')
        if application and application.service_type:
            matching = queryset.filter(
                specializations__name__iexact=application.service_type
            ).distinct()
            if matching.exists():
                queryset = matching
        self.fields['executor'].queryset = queryset


class ApplicationStatusForm(forms.Form):
    status = forms.ChoiceField(
        choices=Application.STATUS_CHOICES,
        label='Новый статус',
    )
    description = forms.CharField(
        required=False,
        label='Комментарий к изменению',
        widget=forms.Textarea(attrs={'rows': 3}),
    )


class ApplicationCommentForm(forms.Form):
    text = forms.CharField(
        label='Комментарий',
        widget=forms.Textarea(attrs={'rows': 4}),
    )
