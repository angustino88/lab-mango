from django.conf import settings
from django.contrib.auth import authenticate, login
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.views.generic.edit import FormView

from core.users.features.auth.login.ldap_service import ldap_auth
from core.users.features.auth.throttles import AuthIPThrottle, PasswordLoginUsernameThrottle
from core.users.forms import DjangoAdminSiteLoginForm


class AdminPasswordUsernameThrottle(PasswordLoginUsernameThrottle):
    """The ``auth_login`` budget per submitted username, read from the admin form."""

    def get_identity(self, request, view):
        username = request.POST.get("username")
        if isinstance(username, str) and username.strip():
            return f"username:{username.strip().casefold()}"
        return super().get_identity(request, view)


class DjangoAdminSiteCustomLoginView(FormView):
    """Non-production checks LDAP. Production redirects to Entra unless ``ADMIN_PASSWORD_LOGIN`` is on;
    then staff sign in with the password saved in the database (ModelBackend), throttled per IP and username.
    """

    template_name = "admin/login.html"
    form_class = DjangoAdminSiteLoginForm

    def dispatch(self, request, *args, **kwargs):
        if settings.ENTRA_SSO_ONLY and not settings.ADMIN_PASSWORD_LOGIN:
            return HttpResponseRedirect(settings.ENTRA_FRONTEND_LOGIN_URL)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        username = form.cleaned_data.get("username")
        password = form.cleaned_data.get("password")

        if settings.ENTRA_SSO_ONLY:
            # Fails closed: a cache outage raises before any password is checked.
            if not all(throttle.allow_request(self.request, self) for throttle in self._throttles()):
                form.add_error(None, "Too many sign-in attempts. Try again later.")
                response = self.form_invalid(form)
                response.status_code = 429
                return response
            user = authenticate(self.request, username=username, password=password)
        else:
            user = ldap_auth(username=username.lower(), password=password)

        if user is None or not user.is_active or not user.is_staff:
            form.add_error(None, "Incorrect username or password.")  # Bug B2 fix: two args
            return self.form_invalid(form)

        login(self.request, user, backend="django.contrib.auth.backends.ModelBackend")
        return HttpResponseRedirect(reverse("admin:index"))

    @staticmethod
    def _throttles():
        return (AuthIPThrottle(), AdminPasswordUsernameThrottle())
