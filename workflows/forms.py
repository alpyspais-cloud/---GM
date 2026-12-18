from django import forms

from applications.models import Application
from .models import WorkCompletionAct, WorkExecution


class WorkExecutionForm(forms.ModelForm):
    class Meta:
        model = WorkExecution
        fields = [
            'title',
            'description',
            'start_date',
            'planned_end_date',
            'actual_end_date',
            'progress',
        ]
        widgets = {
            'description': forms.Textarea(attrs={'rows': 5}),
            'start_date': forms.DateInput(attrs={'type': 'date'}),
            'planned_end_date': forms.DateInput(attrs={'type': 'date'}),
            'actual_end_date': forms.DateInput(attrs={'type': 'date'}),
        }

    def clean_progress(self):
        progress = self.cleaned_data['progress']
        if progress < 0 or progress > 100:
            raise forms.ValidationError('Процент выполнения должен быть от 0 до 100.')
        return progress


class WorkProgressForm(forms.Form):
    progress = forms.IntegerField(
        min_value=0,
        max_value=100,
        label='Процент выполнения',
    )
    description = forms.CharField(
        required=False,
        label='Комментарий',
        widget=forms.Textarea(attrs={'rows': 3}),
    )


class WorkExecutionCommentForm(forms.Form):
    text = forms.CharField(
        label='Комментарий',
        widget=forms.Textarea(attrs={'rows': 4}),
    )


class WorkExecutionAttachmentForm(forms.Form):
    file = forms.FileField(label='Файл результата')
    title = forms.CharField(max_length=255, label='Название')
    description = forms.CharField(
        required=False,
        label='Описание',
        widget=forms.Textarea(attrs={'rows': 3}),
    )

    def clean_file(self):
        uploaded = self.cleaned_data['file']
        from core.upload_security import validate_uploaded_file
        from .models import (
            MAX_WORK_ATTACHMENT_SIZE,
            WORK_ATTACHMENT_EXTENSIONS,
            WORK_ATTACHMENT_MIME_TYPES,
        )

        validate_uploaded_file(
            uploaded,
            allowed_extensions=WORK_ATTACHMENT_EXTENSIONS,
            allowed_mime_types=WORK_ATTACHMENT_MIME_TYPES,
            max_size=MAX_WORK_ATTACHMENT_SIZE,
            size_message='Размер файла не должен превышать 25 МБ.',
            extension_message=(
                'Разрешены PDF, DOC/DOCX, XLS/XLSX, TXT и изображения JPG/PNG.'
            ),
        )
        return uploaded


class WorkCompletionActForm(forms.ModelForm):
    class Meta:
        model = WorkCompletionAct
        fields = [
            'work_date',
            'description',
            'amount',
            'comment',
        ]
        widgets = {
            'work_date': forms.DateInput(attrs={'type': 'date'}),
            'description': forms.Textarea(attrs={'rows': 6}),
            'comment': forms.Textarea(attrs={'rows': 4}),
        }
