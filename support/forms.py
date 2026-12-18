from django import forms

from .models import SupportTicket


class SupportTicketForm(forms.ModelForm):
    class Meta:
        model = SupportTicket
        fields = ['title', 'description', 'category', 'priority']
        widgets = {
            'title': forms.TextInput(attrs={'placeholder': 'Кратко опишите проблему'}),
            'description': forms.Textarea(attrs={'rows': 6}),
        }


class SupportStatusForm(forms.Form):
    status = forms.ChoiceField(
        choices=SupportTicket.STATUS_CHOICES,
        label='Статус обращения',
    )
