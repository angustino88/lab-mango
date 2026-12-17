from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth import forms as admin_forms
from django.contrib.auth import get_user_model, password_validation
from django.utils.translation import gettext_lazy as _

from core.users.models import URSGroup
from core.users.roles import EXTRA_LABS_ROLES, EXTRA_ROLE_ELIGIBLE_ROLES, LabsRole

User = get_user_model()


class DjangoAdminSiteLoginForm(AdminAuthenticationForm):
    """Admin login form — only validates presence of username/password.
    Actual authentication is done by DjangoAdminSiteCustomLoginView via LDAP."""

    def clean(self):
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")
        if not username or not password:
            raise admin_forms.ValidationError("Username and password are required.")
        return self.cleaned_data


class UserAdminChangeForm(admin_forms.UserChangeForm):
    extra_labs_roles = forms.MultipleChoiceField(
        label=_("Extra Labs roles"),
        choices=[(role, LabsRole(role).label) for role in EXTRA_LABS_ROLES],
        widget=forms.CheckboxSelectMultiple,
        required=False,
        help_text=_(
            "Given directly, in addition to the roles of this person's URS groups; URS sync does not change them. "
            "Only Lab Coordinators and Lab Administrators may hold them."
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "is_urs_managed" in self.fields:
            self.fields["is_urs_managed"].help_text = (
                "Designates whether this user should be managed by the URS Group system."
            )

    def clean(self):
        cleaned = super().clean() or self.cleaned_data
        extras = cleaned.get("extra_labs_roles")
        if "extra_labs_roles" in self.fields and extras:
            cleaned["extra_labs_roles"] = sorted(extras)
            if not self._may_hold_extra_roles(cleaned):
                self.add_error(
                    "extra_labs_roles",
                    _(
                        "Only Lab Coordinators and Lab Administrators can hold extra roles. Give this person "
                        "Lab Coordinator or Lab Administrator through their URS group first."
                    ),
                )
        return cleaned

    def _may_hold_extra_roles(self, cleaned) -> bool:
        is_superuser = cleaned.get("is_superuser", self.instance.is_superuser)
        if is_superuser:
            return True
        if "groups" in cleaned:
            groups = cleaned["groups"]
        elif self.instance.pk is not None:
            groups = self.instance.groups.all()
        else:
            return False
        return URSGroup.objects.filter(group__in=groups, labs_role__in=EXTRA_ROLE_ELIGIBLE_ROLES).exists()

    class Meta(admin_forms.UserChangeForm.Meta):
        model = User


class UserAdminCreationForm(admin_forms.UserCreationForm):
    """User creation form for admin. Password is optional — LDAP users have no Django password."""

    password1 = forms.CharField(
        label="Password",
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text=password_validation.password_validators_help_text_html(),
    )
    password2 = forms.CharField(
        label="Password confirmation",
        required=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        strip=False,
        help_text=_("Enter the same password as before, for verification."),
    )

    class Meta(admin_forms.UserCreationForm.Meta):
        model = User
        error_messages = {
            "username": {"unique": _("This username has already been taken.")},
        }

    def save(self, commit=True):
        user = super().save(commit=False)
        password = self.cleaned_data.get("password1")
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()  # LDAP users don't have a Django password
        if commit:
            user.save()
        return user
