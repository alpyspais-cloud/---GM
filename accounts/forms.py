import re

from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import transaction

from counterparties.models import Counterparty, Customer, Executor
from .models import UserProfile


class RegistrationForm(forms.Form):
    ROLE_CHOICES = [
        ('customer', 'Заказчик'),
        ('executor', 'Исполнитель'),
    ]

    username = forms.CharField(
        max_length=150,
        label='Логин',
        widget=forms.TextInput(attrs={'autocomplete': 'username'}),
    )
    email = forms.EmailField(
        label='Электронная почта',
        widget=forms.EmailInput(attrs={'autocomplete': 'email'}),
    )
    phone = forms.CharField(
        max_length=30,
        required=False,
        label='Телефон',
    )
    password1 = forms.CharField(
        label='Пароль',
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
        help_text='Не менее 8 символов, не только цифры и не слишком простой.',
    )
    password2 = forms.CharField(
        label='Повтор пароля',
        widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
    )
    role = forms.ChoiceField(
        choices=ROLE_CHOICES,
        label='Роль в системе',
    )
    party_type = forms.ChoiceField(
        choices=Counterparty.PARTY_TYPE_CHOICES,
        label='Тип лица',
    )
    full_name = forms.CharField(
        max_length=255,
        required=False,
        label='ФИО (для физического лица)',
    )
    organization_name = forms.CharField(
        max_length=255,
        required=False,
        label='Наименование организации (для юридического лица)',
    )
    iin_bin = forms.CharField(
        max_length=12,
        label='ИИН / БИН',
        help_text='Ровно 12 цифр.',
    )
    address = forms.CharField(
        max_length=255,
        required=False,
        label='Адрес',
    )

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        if not re.fullmatch(r'[\w.@+-]+', username, flags=re.UNICODE):
            raise ValidationError(
                'Логин может содержать только буквы, цифры и символы @ . + - _.'
            )
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError('Пользователь с таким логином уже существует.')
        return username

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError('Пользователь с такой электронной почтой уже зарегистрирован.')
        return email

    def clean_iin_bin(self):
        iin_bin = self.cleaned_data['iin_bin'].strip()
        if not re.fullmatch(r'\d{12}', iin_bin):
            raise ValidationError('ИИН или БИН должен содержать ровно 12 цифр.')
        if Counterparty.objects.filter(iin_bin=iin_bin).exists():
            raise ValidationError('Контрагент с таким ИИН/БИН уже зарегистрирован.')
        return iin_bin

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get('password1')
        password2 = cleaned.get('password2')
        username = cleaned.get('username') or ''
        email = cleaned.get('email') or ''
        if password1 and password2 and password1 != password2:
            self.add_error('password2', 'Пароли не совпадают.')
        if password1 and self.fields['password2'] not in self.errors:
            candidate = User(username=username, email=email)
            try:
                validate_password(password1, user=candidate)
            except ValidationError as exc:
                for message in exc.messages:
                    self.add_error('password1', message)

        party_type = cleaned.get('party_type')
        if party_type == Counterparty.PARTY_PHYSICAL:
            if not (cleaned.get('full_name') or '').strip():
                self.add_error('full_name', 'Для физического лица необходимо указать ФИО.')
            cleaned['organization_name'] = ''
        elif party_type == Counterparty.PARTY_LEGAL:
            if not (cleaned.get('organization_name') or '').strip():
                self.add_error(
                    'organization_name',
                    'Для юридического лица необходимо указать наименование.',
                )
            cleaned['full_name'] = ''
        return cleaned

    @transaction.atomic
    def save(self):
        data = self.cleaned_data
        full_name = (data.get('full_name') or '').strip()
        parts = full_name.split()
        first_name = parts[0] if parts else ''
        last_name = ' '.join(parts[1:]) if len(parts) > 1 else ''
        user = User.objects.create_user(
            username=data['username'],
            email=data['email'],
            password=data['password1'],
            first_name=first_name,
            last_name=last_name,
        )
        UserProfile.objects.create(
            user=user,
            role=data['role'],
            phone=data.get('phone', '').strip(),
            iin=(
                data['iin_bin']
                if data['party_type'] == Counterparty.PARTY_PHYSICAL
                else ''
            ),
        )
        counterparty = Counterparty.objects.create(
            party_type=data['party_type'],
            full_name=full_name if data['party_type'] == Counterparty.PARTY_PHYSICAL else '',
            organization_name=(
                data['organization_name'].strip()
                if data['party_type'] == Counterparty.PARTY_LEGAL else ''
            ),
            iin_bin=data['iin_bin'],
            phone=data.get('phone', '').strip(),
            email=data['email'],
            address=data.get('address', '').strip(),
        )
        if data['role'] == 'customer':
            Customer.objects.create(counterparty=counterparty, user=user)
        else:
            Executor.objects.create(counterparty=counterparty, user=user)
        return user
