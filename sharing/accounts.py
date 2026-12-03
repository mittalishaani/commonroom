from functools import wraps

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import PermissionDenied
from django.db import transaction

from .models import Profile


def community_member_required(view):
    @login_required
    @wraps(view)
    def member_view(request, *args, **kwargs):
        if request.user.is_staff:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return member_view


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ["full_name", "neighborhood", "gender"]


class SignupForm(UserCreationForm):
    full_name = ProfileForm.base_fields["full_name"]
    neighborhood = ProfileForm.base_fields["neighborhood"]
    gender = ProfileForm.base_fields["gender"]

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ["username", "full_name", "neighborhood", "gender"]

    def clean_username(self):
        username = super().clean_username()
        if username.casefold() == settings.COMMONROOM_DEVELOPER_USERNAME.casefold():
            raise forms.ValidationError("That username is unavailable.")
        return username

    @transaction.atomic
    def save(self):
        user = super().save()
        Profile.objects.create(
            user=user, full_name=self.cleaned_data["full_name"],
            neighborhood=self.cleaned_data["neighborhood"], gender=self.cleaned_data["gender"],
        )
        return user
