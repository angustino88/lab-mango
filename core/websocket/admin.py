"""Admin: Expiring Banners and One-time Alerts backed by Notification.

Operational notes
-----------------
- **Expiring Banners** (`BannerNotification`) publish live automatically on save whenever
  ``expiry_date > now`` (pushing ``created``/``updated`` banner events, never toast popups).
  Setting expiry to the past or invoking ``Expire`` immediately removes them from active browsers.
- **One-time Alerts** (`AlertNotification`) broadcast strictly once on initial creation via
  ``transaction.on_commit``. Editing an existing alert updates bell history without re-sending.
  To notify users again, use **Send again** (clones into the Add form for review) or, for
  unbroadcast rows (``published_at is None``), **Send now**.
"""

import logging
from datetime import datetime, timedelta
from typing import Any

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import AdminSplitDateTime, BaseAdminDateWidget, BaseAdminTimeWidget
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q, QuerySet
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.urls import path, reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

from core.websocket.models import AlertNotification, BannerNotification, Notification, TeamsMessage
from core.websocket.publish_service import publish_notification_record, publish_notification_removed

logger = logging.getLogger(__name__)

DEFAULT_ALERT_RETENTION = timedelta(days=7)

_TONE_LABELS: dict[str, Any] = {
    Notification.INFO: _("Info"),
    Notification.WARNING: _("Warning"),
    Notification.ERROR: _("Error"),
    Notification.SUCCESS: _("Success"),
}

_TONE_CSS_CLASS: dict[str, str] = {
    Notification.INFO: "info",
    Notification.WARNING: "warning",
    Notification.ERROR: "error",
    Notification.SUCCESS: "success",
}


# ---------------------------------------------------------------------------
# Display & formatting helpers (presentation only; all HTML via format_html)
# ---------------------------------------------------------------------------


def _format_local_dt(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    local_dt = timezone.localtime(dt)
    return local_dt.strftime("%b %d, %Y · %H:%M")


def _format_duration_compact(total_minutes: int) -> str:
    minutes = max(1, total_minutes)
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    rem_min = minutes % 60
    if hours < 24:
        return f"{hours}h {rem_min}m" if rem_min >= 5 else f"{hours}h"
    days = hours // 24
    rem_hours = hours % 24
    return f"{days}d {rem_hours}h" if rem_hours >= 1 else f"{days}d"


def _relative_time_label(dt: datetime | None, now: datetime) -> str:
    if dt is None:
        return ""
    delta_seconds = int((dt - now).total_seconds())
    if delta_seconds > 0:
        return f"in {_format_duration_compact(max(1, delta_seconds // 60))}"
    return f"{_format_duration_compact(max(1, abs(delta_seconds) // 60))} ago"


def _audience_text(obj: Notification) -> str:
    if obj.target_user_id and obj.target_user is not None:
        return obj.target_user.username or obj.target_user.email or f"User #{obj.target_user_id}"
    return str(_("all users"))


def _tone_pill(message_type: str) -> str:
    label = _TONE_LABELS.get(message_type, message_type)
    tone_cls = _TONE_CSS_CLASS.get(message_type, "muted")
    return format_html(
        '<span class="lm-pill lm-pill--{}"><span class="lm-pill__dot" aria-hidden="true"></span>{}</span>',
        tone_cls,
        label,
    )


def _audience_pill(obj: Notification) -> str:
    if obj.target_user_id and obj.target_user is not None:
        username = obj.target_user.username or obj.target_user.email or f"#{obj.target_user_id}"
        return format_html('<span class="lm-pill lm-pill--user">@{}</span>', username)
    return format_html('<span class="lm-pill lm-pill--broadcast">{}</span>', _("All users"))


def _message_preview_cell(obj: Notification) -> str:
    if obj.details:
        return format_html(
            '<div class="lm-cell-stack"><span class="lm-cell-title">{}</span><span class="lm-cell-sub">{}</span></div>',
            obj.message,
            obj.details,
        )
    return format_html('<div class="lm-cell-stack"><span class="lm-cell-title">{}</span></div>', obj.message)


def _safe_redirect_target(request: HttpRequest, fallback_url: str) -> str:
    referer = request.META.get("HTTP_REFERER", "")
    if referer and url_has_allowed_host_and_scheme(
        url=referer,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return referer
    return fallback_url


# ---------------------------------------------------------------------------
# Race-safe write helpers (atomic row locks + post-commit WebSocket publish)
# ---------------------------------------------------------------------------


def _expire_banners(queryset: QuerySet[Notification]) -> int:
    """Atomically expire active banners in ``queryset`` and notify connected browsers after commit.

    Race guard: locks matching active rows ordered by PK before updating ``expiry_date=now``.
    Safe to invoke repeatedly (already-expired rows are skipped).
    """
    now = timezone.now()
    with transaction.atomic():
        targets = list(
            Notification.objects.select_for_update()
            .filter(pk__in=queryset.values("pk"), display_mode=Notification.BANNER, expiry_date__gt=now)
            .order_by("pk")
            .values_list("pk", "target_user_id")
        )
        if not targets:
            return 0
        Notification.objects.filter(pk__in=[pk for pk, _ in targets]).update(expiry_date=now)

        def _notify_removed() -> None:
            for pk, target_user_id in targets:
                publish_notification_removed(pk, display_mode=Notification.BANNER, target_user_id=target_user_id)

        transaction.on_commit(_notify_removed)
    return len(targets)


def _extend_banners(queryset: QuerySet[Notification], delta: timedelta) -> int:
    """Atomically extend (or reactivate) selected banners by ``delta`` and push live updates.

    Race guard: locks matching banner rows ordered by PK inside a transaction before updating.
    """
    now = timezone.now()
    with transaction.atomic():
        rows = list(
            Notification.objects.select_for_update()
            .filter(pk__in=queryset.values("pk"), display_mode=Notification.BANNER)
            .order_by("pk")
        )
        if not rows:
            return 0
        for row in rows:
            base = row.expiry_date if row.expiry_date and row.expiry_date > now else now
            row.expiry_date = base + delta
            if row.published_at is None:
                row.published_at = now
        Notification.objects.bulk_update(rows, ["expiry_date", "published_at"])

        def _notify_updated() -> None:
            for row in rows:
                publish_notification_record(row, event="updated")

        transaction.on_commit(_notify_updated)
    return len(rows)


def _send_unbroadcast_alerts(queryset: QuerySet[Notification]) -> int:
    """Atomically claim and broadcast one-time alerts that have not been sent yet.

    Race guard: locks rows with ``published_at__isnull=True`` ordered by PK so concurrent
    invocations can never broadcast the same alert twice.
    """
    now = timezone.now()
    with transaction.atomic():
        rows = list(
            Notification.objects.select_for_update()
            .filter(
                pk__in=queryset.values("pk"),
                display_mode=Notification.ALERT,
                published_at__isnull=True,
                expiry_date__gt=now,
            )
            .order_by("pk")
        )
        if not rows:
            return 0
        for row in rows:
            row.published_at = now
        Notification.objects.bulk_update(rows, ["published_at"])

        def _notify_created() -> None:
            for row in rows:
                publish_notification_record(row, event="created")

        transaction.on_commit(_notify_created)
    return len(rows)


# ---------------------------------------------------------------------------
# Custom widgets & forms
# ---------------------------------------------------------------------------


class _DateTimePickerWidget(AdminSplitDateTime):
    """Inline Date + Time picker with one-click presets, server clock, and live expiry preview."""

    template_name = "websocket/admin/expiry_datetime_widget.html"

    class Media:
        css = {"all": ("websocket/admin_datetime_picker.css",)}
        js = ("websocket/admin_datetime_picker.js",)

    def __init__(self, attrs=None, *, allow_clear: bool = False):
        self.allow_clear = allow_clear
        widgets = [
            BaseAdminDateWidget(attrs={"type": "date"}, format="%Y-%m-%d"),
            BaseAdminTimeWidget(attrs={"type": "time"}, format="%H:%M"),
        ]
        forms.MultiWidget.__init__(self, widgets, attrs)

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        context["widget"]["timezone_name"] = timezone.get_current_timezone_name()
        context["widget"]["allow_clear"] = self.allow_clear
        return context


class _BannerNotificationForm(forms.ModelForm):
    expiry_date = forms.SplitDateTimeField(
        widget=_DateTimePickerWidget(allow_clear=False),
        help_text=_("Banner stays pinned at the top of Lab Mango until this time."),
    )

    class Meta:
        model = BannerNotification
        fields = ("message", "details", "message_type", "expiry_date", "is_dismissible", "target_user")
        labels = {
            "message": _("Headline"),
            "details": _("Details (optional)"),
            "message_type": _("Banner tone"),
            "is_dismissible": _("Allow users to dismiss"),
            "target_user": _("Target user"),
        }
        widgets = {
            "message": forms.TextInput(
                attrs={
                    "class": "lm-input-wide",
                    "placeholder": _("e.g. Scheduled lab maintenance this Saturday 09:00–12:00"),
                    "maxlength": 255,
                }
            ),
            "details": forms.Textarea(
                attrs={
                    "class": "lm-textarea-wide",
                    "rows": 3,
                    "placeholder": _("Optional extra details, affected rooms/benches, or contact info..."),
                    "maxlength": 255,
                }
            ),
        }
        help_texts = {
            "is_dismissible": _(
                "Uncheck to force the banner to stay sticky until expiry (for critical outages or mandatory notices)."
            ),
            "target_user": _("Leave blank to show the banner to all users."),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["message_type"]
        if isinstance(field, forms.ChoiceField):
            field.choices = list(Notification.TONE_CHOICES)


class _AlertNotificationForm(forms.ModelForm):
    expiry_date = forms.SplitDateTimeField(
        required=False,
        widget=_DateTimePickerWidget(allow_clear=True),
        label=_("Keep in bell history until"),
        help_text=_(
            "Optional. Controls how long the alert stays in the notification bell history (defaults to 7 days). "
            "The popup alert is delivered once on creation."
        ),
    )

    class Meta:
        model = AlertNotification
        fields = ("message", "details", "message_type", "target_user", "expiry_date")
        labels = {
            "message": _("Headline"),
            "details": _("Details (optional)"),
            "message_type": _("Alert tone"),
            "target_user": _("Target user"),
        }
        widgets = {
            "message": forms.TextInput(
                attrs={
                    "class": "lm-input-wide",
                    "placeholder": _("e.g. Lab A power restored — all benches are back online"),
                    "maxlength": 255,
                }
            ),
            "details": forms.Textarea(
                attrs={
                    "class": "lm-textarea-wide",
                    "rows": 3,
                    "placeholder": _("Optional extra context shown in the popup toast and notification bell..."),
                    "maxlength": 255,
                }
            ),
        }
        help_texts = {
            "target_user": _("Leave blank to send the one-time alert to all online users."),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["message_type"]
        if isinstance(field, forms.ChoiceField):
            field.choices = list(Notification.TONE_CHOICES)

    def clean_expiry_date(self):
        value = self.cleaned_data.get("expiry_date")
        if value is None:
            return timezone.now() + DEFAULT_ALERT_RETENTION
        if self.instance._state.adding and value <= timezone.now():
            raise ValidationError(_("Expiry date must be in the future."))
        return value


# ---------------------------------------------------------------------------
# Sidebar list filters
# ---------------------------------------------------------------------------


class _BannerStatusFilter(admin.SimpleListFilter):
    title = _("status")
    parameter_name = "status"

    def lookups(self, request, model_admin):
        return (("active", _("Active (live)")), ("expired", _("Expired")))

    def queryset(self, request, queryset):
        now = timezone.now()
        if self.value() == "active":
            return queryset.filter(expiry_date__gt=now)
        if self.value() == "expired":
            return queryset.filter(expiry_date__lte=now)
        return queryset


class _AlertDeliveryFilter(admin.SimpleListFilter):
    title = _("delivery")
    parameter_name = "delivery"

    def lookups(self, request, model_admin):
        return (("sent", _("Sent once")), ("pending", _("Not broadcast")))

    def queryset(self, request, queryset):
        if self.value() == "sent":
            return queryset.filter(published_at__isnull=False)
        if self.value() == "pending":
            return queryset.filter(published_at__isnull=True)
        return queryset


class _BellVisibilityFilter(admin.SimpleListFilter):
    title = _("bell history")
    parameter_name = "bell"

    def lookups(self, request, model_admin):
        return (("visible", _("Visible in bell")), ("archived", _("Expired from bell")))

    def queryset(self, request, queryset):
        now = timezone.now()
        if self.value() == "visible":
            return queryset.filter(expiry_date__gt=now)
        if self.value() == "archived":
            return queryset.filter(expiry_date__lte=now)
        return queryset


class _AudienceFilter(admin.SimpleListFilter):
    title = _("audience")
    parameter_name = "audience"

    def lookups(self, request, model_admin):
        return (("broadcast", _("All users (broadcast)")), ("targeted", _("Specific user")))

    def queryset(self, request, queryset):
        if self.value() == "broadcast":
            return queryset.filter(target_user__isnull=True)
        if self.value() == "targeted":
            return queryset.filter(target_user__isnull=False)
        return queryset


# ---------------------------------------------------------------------------
# Bulk admin actions
# ---------------------------------------------------------------------------


@admin.action(description=_("Expire selected banners now (remove from users)"))
def expire_banners_now(modeladmin, request, queryset) -> None:
    """Immediately expire selected banners and remove them from open browsers."""
    count = _expire_banners(queryset)
    if not count:
        modeladmin.message_user(request, _("Selected banners are already expired."), level=messages.INFO)
        return
    modeladmin.message_user(
        request,
        _("Expired %(count)d banner(s) and removed them from active sessions.") % {"count": count},
        level=messages.SUCCESS,
    )


@admin.action(description=_("Extend selected banners by +1 hour (and push live)"))
def extend_banners_1h(modeladmin, request, queryset) -> None:
    """Extend or reactivate selected banners by 1 hour and push live updates."""
    count = _extend_banners(queryset, timedelta(hours=1))
    if count:
        modeladmin.message_user(
            request,
            _("Extended %(count)d banner(s) by +1 hour and pushed live to online users.") % {"count": count},
            level=messages.SUCCESS,
        )


@admin.action(description=_("Extend selected banners by +24 hours (and push live)"))
def extend_banners_24h(modeladmin, request, queryset) -> None:
    """Extend or reactivate selected banners by 24 hours and push live updates."""
    count = _extend_banners(queryset, timedelta(hours=24))
    if count:
        modeladmin.message_user(
            request,
            _("Extended %(count)d banner(s) by +24 hours and pushed live to online users.") % {"count": count},
            level=messages.SUCCESS,
        )


@admin.action(description=_("Re-sync active selected banners to online users"))
def resync_active_banners(modeladmin, request, queryset) -> None:
    """Re-push active selected banners as idempotent upsert events (never triggers a toast)."""
    now = timezone.now()
    active_rows = list(queryset.filter(display_mode=Notification.BANNER, expiry_date__gt=now))
    if not active_rows:
        modeladmin.message_user(
            request,
            _("None of the selected banners are active. Edit expiry date or use Extend to re-publish."),
            level=messages.INFO,
        )
        return

    def _notify_resync() -> None:
        for row in active_rows:
            publish_notification_record(row, event="updated")

    transaction.on_commit(_notify_resync)
    modeladmin.message_user(
        request,
        _("Pushed %(count)d active banner(s) to connected users.") % {"count": len(active_rows)},
        level=messages.SUCCESS,
    )


@admin.action(description=_("Send selected unbroadcast alerts now"))
def send_unbroadcast_alerts_now(modeladmin, request, queryset) -> None:
    """Broadcast selected alerts that have never been sent yet (never re-sends already-sent alerts)."""
    count = _send_unbroadcast_alerts(queryset)
    if not count:
        modeladmin.message_user(
            request,
            _(
                "No unbroadcast active alerts in selection. Already-sent alerts are never re-sent; "
                "use 'Send again' on a row to compose a fresh copy."
            ),
            level=messages.INFO,
        )
        return
    modeladmin.message_user(
        request,
        _("Sent %(count)d one-time alert(s) to online users.") % {"count": count},
        level=messages.SUCCESS,
    )


# ---------------------------------------------------------------------------
# ModelAdmin registrations
# ---------------------------------------------------------------------------


@admin.register(BannerNotification)
class BannerNotificationAdmin(admin.ModelAdmin):
    form = _BannerNotificationForm
    change_list_template = "websocket/admin/notification_change_list.html"
    change_form_template = "websocket/admin/notification_change_form.html"
    list_select_related = ("target_user",)
    list_display = (
        "message_preview",
        "tone_badge",
        "banner_status",
        "expiry_display",
        "audience_badge",
        "row_actions",
    )
    list_display_links = ("message_preview",)
    list_filter = (_BannerStatusFilter, "message_type", "is_dismissible", _AudienceFilter)
    search_fields = ("message", "details", "target_user__username", "target_user__email")
    autocomplete_fields = ("target_user",)
    readonly_fields = ("published_at", "created", "modified")
    actions = [expire_banners_now, extend_banners_1h, extend_banners_24h, resync_active_banners]

    class Media:
        css = {"all": ("websocket/admin_notifications.css",)}
        js = ("websocket/admin_notifications.js",)

    def get_fieldsets(self, request, obj=None):
        fieldsets: list[tuple[Any, dict[str, Any]]] = [
            (
                _("Banner content"),
                {
                    "fields": ("message", "details", "message_type"),
                },
            ),
            (
                _("Schedule & display behavior"),
                {
                    "fields": ("expiry_date", "is_dismissible"),
                },
            ),
            (
                _("Audience"),
                {
                    "fields": ("target_user",),
                },
            ),
        ]
        if obj is not None:
            fieldsets.append(
                (
                    _("Delivery record"),
                    {
                        "fields": ("published_at", "created", "modified"),
                        "classes": ("collapse",),
                    },
                )
            )
        return fieldsets

    def get_queryset(self, request):
        return super().get_queryset(request).filter(display_mode=Notification.BANNER)

    def get_urls(self):
        custom = [
            path(
                "<path:object_id>/expire/",
                self.admin_site.admin_view(require_POST(self.expire_banner_view)),
                name="websocket_bannernotification_expire",
            ),
        ]
        return custom + super().get_urls()

    def expire_banner_view(self, request: HttpRequest, object_id: str) -> HttpResponse:
        obj = self.get_object(request, object_id)
        if obj is None:
            raise Http404("Expiring Banner not found.")
        if not self.has_change_permission(request, obj):
            raise PermissionDenied

        count = _expire_banners(BannerNotification.objects.filter(pk=obj.pk))
        if count:
            self.message_user(
                request,
                _('Expired banner "%(msg)s" and removed it from active sessions.') % {"msg": obj.message},
                level=messages.SUCCESS,
            )
        else:
            self.message_user(request, _("This banner is already expired."), level=messages.INFO)

        fallback = reverse("admin:websocket_bannernotification_changelist")
        return HttpResponseRedirect(_safe_redirect_target(request, fallback))

    def changelist_view(self, request, extra_context=None):
        now = timezone.now()
        counts = self.get_queryset(request).aggregate(
            active_count=Count("pk", filter=Q(expiry_date__gt=now)),
            expired_count=Count("pk", filter=Q(expiry_date__lte=now)),
        )
        add_url = reverse("admin:websocket_bannernotification_add") if self.has_add_permission(request) else ""
        extra = dict(extra_context or {})
        extra["lm_cl_strip"] = {
            "variant": "live" if counts["active_count"] else "",
            "title": _("Expiring Banners"),
            "description": _(
                "Banners stay pinned at the top of Lab Mango until expiry (never pop up as toasts). "
                "Saving an active banner publishes live automatically — click Expire to take it down early."
            ),
            "stats": [
                {
                    "tone": "active" if counts["active_count"] else "muted",
                    "dot": bool(counts["active_count"]),
                    "label": _("%(n)d Live") % {"n": counts["active_count"]},
                },
                {
                    "tone": "muted",
                    "dot": False,
                    "label": _("%(n)d Expired") % {"n": counts["expired_count"]},
                },
            ],
            "add_url": add_url,
            "add_label": _("New Expiring Banner"),
        }
        return super().changelist_view(request, extra_context=extra)

    def get_list_display(self, request):
        columns = list(super().get_list_display(request))
        if not self.has_change_permission(request) and "row_actions" in columns:
            columns.remove("row_actions")
        return tuple(columns)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        obj = self.get_object(request, object_id) if object_id is not None else None
        extra = dict(extra_context or {})
        extra["lm_preview_mode"] = "banner"

        if object_id is None:
            extra["lm_form_strip"] = {
                "variant": "",
                "badge": {"tone": "info", "dot": True, "label": _("Live on publish")},
                "title": _("Create an Expiring Banner"),
                "description": _(
                    "Pinned at the top of Lab Mango for connected users until its expiry time. "
                    "Click Publish banner below to push it live immediately."
                ),
            }
            extra["lm_submit_labels"] = {
                "save": _("Publish banner"),
                "addanother": _("Publish and add another"),
                "continue": _("Publish and continue editing"),
            }
        elif obj is not None:
            now = timezone.now()
            is_active = bool(obj.expiry_date and obj.expiry_date > now)
            can_change = self.has_change_permission(request, obj)
            if is_active:
                strip: dict[str, Any] = {
                    "variant": "live",
                    "badge": {"tone": "active", "dot": True, "label": _("Live now")},
                    "title": _("Visible to %(audience)s until %(expiry)s")
                    % {"audience": _audience_text(obj), "expiry": _format_local_dt(obj.expiry_date)},
                    "description": _(
                        "Saving edits updates active browsers in place. Click Expire banner now to remove it immediately."
                    ),
                }
                if can_change:
                    strip["post_action"] = {
                        "url": reverse("admin:websocket_bannernotification_expire", args=[obj.pk]),
                        "label": _("Expire banner now"),
                        "style": "danger",
                        "confirm": _("Expire this banner now and remove it from active user sessions?"),
                    }
                extra["lm_form_strip"] = strip
            else:
                extra["lm_form_strip"] = {
                    "variant": "",
                    "badge": {"tone": "muted", "dot": False, "label": _("Expired")},
                    "title": _("Expired %(rel)s (%(expiry)s)")
                    % {"rel": _relative_time_label(obj.expiry_date, now), "expiry": _format_local_dt(obj.expiry_date)},
                    "description": _(
                        "This banner is no longer shown to users. Pick a future expiry time below and save to publish it live again."
                    ),
                }
            extra["lm_submit_labels"] = {
                "save": _("Save & update banner"),
                "addanother": _("Save and add another"),
                "continue": _("Save and continue editing"),
            }

        return super().changeform_view(request, object_id=object_id, form_url=form_url, extra_context=extra)

    @admin.display(description=_("Banner"), ordering="message")
    def message_preview(self, obj: Notification) -> str:
        return _message_preview_cell(obj)

    @admin.display(description=_("Tone"), ordering="message_type")
    def tone_badge(self, obj: Notification) -> str:
        return _tone_pill(obj.message_type)

    @admin.display(description=_("Status"), ordering="expiry_date")
    def banner_status(self, obj: Notification) -> str:
        now = timezone.now()
        dismiss_label = _("Dismissible") if obj.is_dismissible else _("Sticky")
        if obj.expiry_date and obj.expiry_date > now:
            return format_html(
                '<div class="lm-cell-time">'
                '<span><span class="lm-pill lm-pill--active">'
                '<span class="lm-pill__dot" aria-hidden="true"></span>{}</span></span>'
                '<span class="lm-cell-time__rel">{}</span>'
                "</div>",
                _("Active"),
                dismiss_label,
            )
        return format_html(
            '<div class="lm-cell-time">'
            '<span><span class="lm-pill lm-pill--muted">{}</span></span>'
            '<span class="lm-cell-time__rel">{}</span>'
            "</div>",
            _("Expired"),
            dismiss_label,
        )

    @admin.display(description=_("Expires"), ordering="expiry_date")
    def expiry_display(self, obj: Notification) -> str:
        now = timezone.now()
        return format_html(
            '<div class="lm-cell-time"><span class="lm-cell-time__main">{}</span>'
            '<span class="lm-cell-time__rel">{}</span></div>',
            _format_local_dt(obj.expiry_date),
            _relative_time_label(obj.expiry_date, now),
        )

    @admin.display(description=_("Dismiss"), ordering="is_dismissible")
    def dismissible_badge(self, obj: Notification) -> str:
        if obj.is_dismissible:
            return format_html('<span class="lm-pill lm-pill--muted">{}</span>', _("Dismissible"))
        return format_html('<span class="lm-pill lm-pill--sticky">{}</span>', _("Sticky"))

    @admin.display(description=_("Audience"), ordering="target_user")
    def audience_badge(self, obj: Notification) -> str:
        return _audience_pill(obj)

    @admin.display(description=_("Quick action"))
    def row_actions(self, obj: Notification) -> str:
        now = timezone.now()
        if obj.expiry_date and obj.expiry_date > now:
            expire_url = reverse("admin:websocket_bannernotification_expire", args=[obj.pk])
            return format_html(
                '<div class="lm-row-actions">'
                '<button type="button" class="lm-btn lm-btn--danger lm-btn--sm" '
                'data-lm-post-url="{}" data-lm-confirm="{}">{}</button>'
                "</div>",
                expire_url,
                _("Expire this banner now and remove it from active user sessions?"),
                _("Expire now"),
            )
        edit_url = reverse("admin:websocket_bannernotification_change", args=[obj.pk])
        return format_html(
            '<div class="lm-row-actions"><a href="{}" class="lm-btn lm-btn--sm">{}</a></div>',
            edit_url,
            _("Re-publish"),
        )

    def save_model(self, request, obj: Notification, form, change: bool) -> None:
        """Save banner and push live upsert/removal after commit (never triggers a toast popup)."""
        obj.display_mode = Notification.BANNER
        now = timezone.now()
        is_active = bool(obj.expiry_date and obj.expiry_date > now)
        if is_active and obj.published_at is None:
            obj.published_at = now
        super().save_model(request, obj, form, change)

        notification_id = obj.pk
        target_user_id = obj.target_user_id
        if is_active:
            event = "updated" if change else "created"
            transaction.on_commit(lambda: publish_notification_record(obj, event=event))
            self.message_user(
                request,
                (
                    _("Banner updated live for %(audience)s (expires %(expiry)s).")
                    if change
                    else _("Banner published live to %(audience)s until %(expiry)s.")
                )
                % {"audience": _audience_text(obj), "expiry": _format_local_dt(obj.expiry_date)},
                level=messages.SUCCESS,
            )
        else:
            transaction.on_commit(
                lambda: publish_notification_removed(
                    notification_id,
                    display_mode=Notification.BANNER,
                    target_user_id=target_user_id,
                )
            )
            self.message_user(
                request,
                _("Banner saved as expired and removed from active sessions."),
                level=messages.INFO,
            )

    def delete_model(self, request, obj: Notification) -> None:
        notification_id = obj.pk
        target_user_id = obj.target_user_id
        super().delete_model(request, obj)
        transaction.on_commit(
            lambda: publish_notification_removed(
                notification_id,
                display_mode=Notification.BANNER,
                target_user_id=target_user_id,
            )
        )

    def delete_queryset(self, request, queryset) -> None:
        targets = list(queryset.values_list("pk", "target_user_id"))
        super().delete_queryset(request, queryset)

        def _notify_removed() -> None:
            for pk, target_user_id in targets:
                publish_notification_removed(pk, display_mode=Notification.BANNER, target_user_id=target_user_id)

        transaction.on_commit(_notify_removed)


@admin.register(AlertNotification)
class AlertNotificationAdmin(admin.ModelAdmin):
    form = _AlertNotificationForm
    change_list_template = "websocket/admin/notification_change_list.html"
    change_form_template = "websocket/admin/notification_change_form.html"
    list_select_related = ("target_user",)
    list_display = (
        "message_preview",
        "tone_badge",
        "delivery_status",
        "audience_badge",
        "bell_retention_display",
        "row_actions",
    )
    list_display_links = ("message_preview",)
    list_filter = (_AlertDeliveryFilter, _BellVisibilityFilter, "message_type", _AudienceFilter)
    search_fields = ("message", "details", "target_user__username", "target_user__email")
    autocomplete_fields = ("target_user",)
    readonly_fields = ("published_at", "created", "modified")
    actions = [send_unbroadcast_alerts_now]

    class Media:
        css = {"all": ("websocket/admin_notifications.css",)}
        js = ("websocket/admin_notifications.js",)

    def get_fieldsets(self, request, obj=None):
        fieldsets: list[tuple[Any, dict[str, Any]]] = [
            (
                _("Alert content"),
                {
                    "fields": ("message", "details", "message_type"),
                },
            ),
            (
                _("Audience & bell retention"),
                {
                    "fields": ("target_user", "expiry_date"),
                },
            ),
        ]
        if obj is not None:
            fieldsets.append(
                (
                    _("Delivery record"),
                    {
                        "fields": ("published_at", "created", "modified"),
                        "classes": ("collapse",),
                    },
                )
            )
        return fieldsets

    def get_queryset(self, request):
        return super().get_queryset(request).filter(display_mode=Notification.ALERT)

    def get_urls(self):
        custom = [
            path(
                "<path:object_id>/send-now/",
                self.admin_site.admin_view(require_POST(self.send_alert_now_view)),
                name="websocket_alertnotification_send_now",
            ),
        ]
        return custom + super().get_urls()

    def get_changeform_initial_data(self, request: HttpRequest) -> dict[str, Any]:
        initial = super().get_changeform_initial_data(request)
        clone_id = request.GET.get("clone")
        if clone_id and self.has_view_permission(request):
            try:
                pk = int(clone_id)
            except TypeError, ValueError:
                pk = 0
            if pk > 0:
                source = AlertNotification.objects.filter(pk=pk, display_mode=Notification.ALERT).first()
                if source is not None:
                    initial.setdefault("message", source.message)
                    initial.setdefault("details", source.details or "")
                    initial.setdefault("message_type", source.message_type)
                    if source.target_user_id is not None:
                        initial.setdefault("target_user", str(source.target_user_id))
        return initial

    def send_alert_now_view(self, request: HttpRequest, object_id: str) -> HttpResponse:
        obj = self.get_object(request, object_id)
        if obj is None:
            raise Http404("One-time Alert not found.")
        if not self.has_change_permission(request, obj):
            raise PermissionDenied

        now = timezone.now()
        if obj.published_at is not None:
            self.message_user(
                request,
                _("This alert was already sent once. Use 'Send again' to compose a fresh copy."),
                level=messages.INFO,
            )
        elif obj.expiry_date and obj.expiry_date <= now:
            self.message_user(
                request,
                _("Cannot send an expired alert. Update its bell retention date or use 'Send again'."),
                level=messages.WARNING,
            )
        else:
            count = _send_unbroadcast_alerts(AlertNotification.objects.filter(pk=obj.pk))
            if count:
                self.message_user(
                    request,
                    _('Sent one-time alert "%(msg)s" to %(audience)s.')
                    % {"msg": obj.message, "audience": _audience_text(obj)},
                    level=messages.SUCCESS,
                )
            else:
                self.message_user(request, _("This alert was already sent."), level=messages.INFO)

        fallback = reverse("admin:websocket_alertnotification_changelist")
        return HttpResponseRedirect(_safe_redirect_target(request, fallback))

    def changelist_view(self, request, extra_context=None):
        now = timezone.now()
        counts = self.get_queryset(request).aggregate(
            sent_count=Count("pk", filter=Q(published_at__isnull=False)),
            pending_count=Count("pk", filter=Q(published_at__isnull=True, expiry_date__gt=now)),
            in_bell_count=Count("pk", filter=Q(expiry_date__gt=now)),
        )
        add_url = reverse("admin:websocket_alertnotification_add") if self.has_add_permission(request) else ""
        stats: list[dict[str, Any]] = [
            {
                "tone": "success",
                "dot": False,
                "label": _("%(n)d Sent") % {"n": counts["sent_count"]},
            },
            {
                "tone": "info",
                "dot": False,
                "label": _("%(n)d In bell") % {"n": counts["in_bell_count"]},
            },
        ]
        if counts["pending_count"]:
            stats.insert(
                0,
                {
                    "tone": "warning",
                    "dot": True,
                    "label": _("%(n)d Not broadcast") % {"n": counts["pending_count"]},
                },
            )

        extra = dict(extra_context or {})
        extra["lm_cl_strip"] = {
            "variant": "pending" if counts["pending_count"] else "",
            "title": _("One-time Alerts"),
            "description": _(
                "One-time alerts pop up once as a toast for online users and remain in the header bell inbox. "
                "Click Send One-time Alert to compose and broadcast immediately; editing an existing alert never re-sends."
            ),
            "stats": stats,
            "add_url": add_url,
            "add_label": _("Send One-time Alert"),
        }
        return super().changelist_view(request, extra_context=extra)

    def get_list_display(self, request):
        columns = list(super().get_list_display(request))
        if not (self.has_add_permission(request) or self.has_change_permission(request)) and "row_actions" in columns:
            columns.remove("row_actions")
        return tuple(columns)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        obj = self.get_object(request, object_id) if object_id is not None else None
        extra = dict(extra_context or {})
        extra["lm_preview_mode"] = "alert"

        if object_id is None:
            is_clone = bool(request.GET.get("clone"))
            extra["lm_form_strip"] = {
                "variant": "",
                "badge": {"tone": "info", "dot": True, "label": _("Sends immediately on submit")},
                "title": _("Compose & Send a New Copy") if is_clone else _("Send a One-time Alert"),
                "description": _(
                    "Clicking Send one-time alert below immediately broadcasts a single popup toast to online users "
                    "and saves the alert in their notification bell history."
                ),
            }
            extra["lm_submit_labels"] = {
                "save": _("Send one-time alert"),
                "addanother": _("Send and compose another"),
                "continue": _("Send and view details"),
            }
        elif obj is not None:
            now = timezone.now()
            can_add = self.has_add_permission(request)
            can_change = self.has_change_permission(request, obj)
            if obj.published_at is not None:
                strip: dict[str, Any] = {
                    "variant": "live",
                    "badge": {"tone": "success", "dot": False, "label": _("Sent once")},
                    "title": _("Broadcast on %(at)s to %(audience)s")
                    % {"at": _format_local_dt(obj.published_at), "audience": _audience_text(obj)},
                    "description": _(
                        "Editing this record updates the bell history only and will never pop up again. "
                        "Use Send again as new alert to broadcast a fresh copy."
                    ),
                }
                if can_add:
                    clone_url = f"{reverse('admin:websocket_alertnotification_add')}?clone={obj.pk}"
                    strip["link_action"] = {
                        "url": clone_url,
                        "label": _("Send again as new alert"),
                        "style": "primary",
                    }
                extra["lm_form_strip"] = strip
            else:
                is_unexpired = bool(obj.expiry_date and obj.expiry_date > now)
                strip = {
                    "variant": "pending",
                    "badge": {"tone": "warning", "dot": True, "label": _("Not broadcast")},
                    "title": _("This alert has not been pushed to online users yet"),
                    "description": _(
                        "Click Send alert now to broadcast this one-time popup once, or edit its content first."
                    )
                    if is_unexpired
                    else _("This alert is expired. Click Send again to compose a fresh copy with a new expiry."),
                }
                if is_unexpired and can_change:
                    strip["post_action"] = {
                        "url": reverse("admin:websocket_alertnotification_send_now", args=[obj.pk]),
                        "label": _("Send alert now"),
                        "style": "primary",
                        "confirm": _("Broadcast this one-time alert to %(audience)s now?")
                        % {"audience": _audience_text(obj)},
                    }
                elif can_add:
                    strip["link_action"] = {
                        "url": f"{reverse('admin:websocket_alertnotification_add')}?clone={obj.pk}",
                        "label": _("Send again as new alert"),
                        "style": "primary",
                    }
                extra["lm_form_strip"] = strip

            extra["lm_submit_labels"] = {
                "save": _("Save bell history changes"),
                "addanother": _("Save and compose new alert"),
                "continue": _("Save and continue editing"),
            }

        return super().changeform_view(request, object_id=object_id, form_url=form_url, extra_context=extra)

    @admin.display(description=_("Alert"), ordering="message")
    def message_preview(self, obj: Notification) -> str:
        return _message_preview_cell(obj)

    @admin.display(description=_("Tone"), ordering="message_type")
    def tone_badge(self, obj: Notification) -> str:
        return _tone_pill(obj.message_type)

    @admin.display(description=_("Delivery"), ordering="published_at")
    def delivery_status(self, obj: Notification) -> str:
        if obj.published_at:
            return format_html(
                '<div class="lm-cell-time">'
                '<span><span class="lm-pill lm-pill--success">{}</span></span>'
                '<span class="lm-cell-time__rel">{}</span>'
                "</div>",
                _("Sent once"),
                _format_local_dt(obj.published_at),
            )
        return format_html(
            '<div class="lm-cell-time">'
            '<span><span class="lm-pill lm-pill--warning">'
            '<span class="lm-pill__dot" aria-hidden="true"></span>{}</span></span>'
            '<span class="lm-cell-time__rel">{}</span>'
            "</div>",
            _("Not broadcast"),
            _("Pending send"),
        )

    @admin.display(description=_("Audience"), ordering="target_user")
    def audience_badge(self, obj: Notification) -> str:
        return _audience_pill(obj)

    @admin.display(description=_("Sent at"), ordering="published_at")
    def published_display(self, obj: Notification) -> str:
        if not obj.published_at:
            return format_html('<span class="lm-cell-time__rel">{}</span>', _("Not sent"))
        now = timezone.now()
        return format_html(
            '<div class="lm-cell-time"><span class="lm-cell-time__main">{}</span>'
            '<span class="lm-cell-time__rel">{}</span></div>',
            _format_local_dt(obj.published_at),
            _relative_time_label(obj.published_at, now),
        )

    @admin.display(description=_("Bell retention"), ordering="expiry_date")
    def bell_retention_display(self, obj: Notification) -> str:
        now = timezone.now()
        is_visible = bool(obj.expiry_date and obj.expiry_date > now)
        rel = _relative_time_label(obj.expiry_date, now)
        status_label = _("In bell · %(rel)s") % {"rel": rel} if is_visible else _("Archived · %(rel)s") % {"rel": rel}
        return format_html(
            '<div class="lm-cell-time"><span class="lm-cell-time__main">{}</span>'
            '<span class="lm-cell-time__rel">{}</span></div>',
            _format_local_dt(obj.expiry_date),
            status_label,
        )

    @admin.display(description=_("Quick action"))
    def row_actions(self, obj: Notification) -> str:
        now = timezone.now()
        if obj.published_at is None and obj.expiry_date and obj.expiry_date > now:
            send_url = reverse("admin:websocket_alertnotification_send_now", args=[obj.pk])
            return format_html(
                '<div class="lm-row-actions">'
                '<button type="button" class="lm-btn lm-btn--primary lm-btn--sm" '
                'data-lm-post-url="{}" data-lm-confirm="{}">{}</button>'
                "</div>",
                send_url,
                _("Broadcast this one-time alert to %(audience)s now?") % {"audience": _audience_text(obj)},
                _("Send now"),
            )
        clone_url = f"{reverse('admin:websocket_alertnotification_add')}?clone={obj.pk}"
        return format_html(
            '<div class="lm-row-actions"><a href="{}" class="lm-btn lm-btn--sm">{}</a></div>',
            clone_url,
            _("Send again"),
        )

    def save_model(self, request, obj: Notification, form, change: bool) -> None:
        """Broadcast one-time alerts strictly once on initial creation; edits never re-spam."""
        obj.display_mode = Notification.ALERT
        obj.is_dismissible = True
        now = timezone.now()
        if not obj.expiry_date:
            obj.expiry_date = now + DEFAULT_ALERT_RETENTION

        should_publish = not change and obj.published_at is None and obj.expiry_date > now
        if should_publish:
            obj.published_at = now
        super().save_model(request, obj, form, change)

        if should_publish:
            transaction.on_commit(lambda: publish_notification_record(obj, event="created"))
            self.message_user(
                request,
                _("One-time alert sent to %(audience)s (kept in bell history until %(expiry)s).")
                % {"audience": _audience_text(obj), "expiry": _format_local_dt(obj.expiry_date)},
                level=messages.SUCCESS,
            )
        elif change:
            self.message_user(
                request,
                _("Alert updated in bell history without re-sending a popup."),
                level=messages.INFO,
            )


@admin.register(TeamsMessage)
class TeamsMessageAdmin(admin.ModelAdmin):
    """Read-only view of the shared Teams outbox, for checking delivery. Rows are written by features only."""

    list_display = ("created_at", "event_type", "audience", "channel", "recipient", "state", "attempts", "outcome")
    list_filter = ("state", "audience", "channel", "event_type")
    list_select_related = ("recipient",)
    search_fields = ("event_type", "event_id", "recipient__username")
    ordering = ("-created_at",)
    readonly_fields = [field.name for field in TeamsMessage._meta.fields]

    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False
