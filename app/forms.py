from django import forms
from django.core import validators
from django.contrib.auth.models import User 
from django.core.exceptions import ValidationError

class JoinForm(forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}))
    email = forms.EmailField(widget=forms.EmailInput(attrs={'class': 'form-control', 'size': '30'}))

    class Meta:
        model = User
        fields = ['username', 'email', 'password']
        help_texts = {
            'username': None
        }

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password'])  # hashes the password
        if commit:
            user.save()
        return user

class LoginForm(forms.Form):
    username = forms.CharField()
    password = forms.CharField(widget=forms.PasswordInput())

class PreferencesForm(forms.Form):
    favorite_drivers = forms.MultipleChoiceField(
        required=False, widget=forms.CheckboxSelectMultiple)
    favorite_teams = forms.MultipleChoiceField(
        required=False, widget=forms.CheckboxSelectMultiple)
    email_notifications = forms.BooleanField(required=False)

    def __init__(self, *args, drivers=(), teams=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['favorite_drivers'].choices = drivers
        self.fields['favorite_teams'].choices = teams