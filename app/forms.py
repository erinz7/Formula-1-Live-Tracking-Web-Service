from django import forms
from django.core import validators
from django.contrib.auth.models import User 
from django.core.exceptions import ValidationError

class JoinForm(forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}))
    email = forms.CharField(widget=forms.TextInput(attrs={'class': 'form-control', 'size': '30'}))
    class Meta():
        model = User
        fields = ['username', 'email', 'password']
        help_texts = {
            'username': None
        }

class LoginForm(forms.Form):
    username = forms.CharField()
    password = forms.CharField(widget=forms.PasswordInput())