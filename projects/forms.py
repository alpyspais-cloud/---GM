from django import forms

from .models import Project


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = [
            'name', 'object_name', 'customer_name', 'designer_name',
            'location', 'stage', 'status', 'description',
        ]
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
        }
