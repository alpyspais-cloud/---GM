from django import forms

from django.contrib.auth.models import User
from .models import ExpertAssignment, ExpertiseCase, Remark, RemarkResponse


class ExpertiseCaseForm(forms.ModelForm):
    class Meta:
        model = ExpertiseCase
        fields = ['manager', 'status', 'deadline', 'description']
        widgets = {
            'deadline': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={'rows': 4}),
        }

    def clean_manager(self):
        manager = self.cleaned_data['manager']
        profile = getattr(manager, 'profile', None)
        if not profile or profile.role not in ('manager', 'operator'):
            raise forms.ValidationError(
                'Руководителем дела может быть руководитель группы или системный администратор.'
            )
        return manager


class ExpertiseCaseStatusForm(forms.Form):
    status = forms.ChoiceField(
        choices=ExpertiseCase.STATUS_CHOICES,
        label='Статус экспертного дела'
    )


class ExpertAssignmentForm(forms.ModelForm):
    class Meta:
        model = ExpertAssignment
        fields = ['expert', 'section', 'deadline', 'conflict_of_interest']
        widgets = {
            'deadline': forms.DateInput(attrs={'type': 'date'}),
        }

    def __init__(self, *args, case=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.case = case
        if case:
            self.fields['expert'].queryset = User.objects.filter(
                profile__role='expert',
                profile__organization_id=case.project.organization_id
            )

    def clean_expert(self):
        from django.contrib.auth.models import User

        expert = self.cleaned_data['expert']
        if hasattr(expert, 'profile') and expert.profile.role != 'expert':
            raise forms.ValidationError('Назначать можно только пользователя с ролью эксперта.')
        if not hasattr(expert, 'profile'):
            raise forms.ValidationError('У эксперта отсутствует профиль.')
        if expert.profile.organization_id != self.case.project.organization_id:
            raise forms.ValidationError('Эксперт должен принадлежать организации проекта.')
        return expert

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('conflict_of_interest'):
            raise forms.ValidationError('Назначение запрещено: установлен конфликт интересов.')
        return cleaned


class AssignmentStatusForm(forms.Form):
    status = forms.ChoiceField(
        choices=ExpertAssignment.STATUS_CHOICES,
        label='Статус задания'
    )


class RemarkForm(forms.ModelForm):
    class Meta:
        model = Remark
        fields = ['title', 'description', 'normative_basis', 'category', 'document_reference']
        widgets = {
            'description': forms.Textarea(attrs={'rows': 5}),
            'normative_basis': forms.Textarea(attrs={'rows': 3}),
        }


class RemarkResponseForm(forms.ModelForm):
    class Meta:
        model = RemarkResponse
        fields = ['response_text']
        widgets = {'response_text': forms.Textarea(attrs={'rows': 4})}


class RemarkStatusForm(forms.Form):
    status = forms.ChoiceField(choices=Remark.STATUS_CHOICES, label='Статус замечания')
