"""Tests for BannerNotificationAdmin and AlertNotificationAdmin workflows."""

from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.messages.storage.fallback import FallbackStorage
from django.db import connection
from django.test import RequestFactory
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from core.websocket.admin import (
    expire_banners_now,
    extend_banners_1h,
    extend_banners_24h,
    resync_active_banners,
    send_unbroadcast_alerts_now,
)
from core.websocket.models import AlertNotification, BannerNotification, Notification

User = get_user_model()


def _admin_request(path: str):
    request = RequestFactory().get(path)
    request.user = User(username="admin", is_superuser=True, is_staff=True)
    request.session = {}
    request._messages = FallbackStorage(request)
    return request


def test_banner_admin_expiry_date_renders_date_and_time_pickers():
    request = _admin_request("/admin/websocket/bannernotification/add/")
    model_admin = admin.site._registry[BannerNotification]
    form_class = model_admin.get_form(request)
    form = form_class()
    rendered = str(form["expiry_date"])

    assert 'type="date"' in rendered
    assert 'type="time"' in rendered
    assert 'name="expiry_date_0"' in rendered
    assert 'name="expiry_date_1"' in rendered
    assert 'data-preset="hours:1"' in rendered
    assert 'data-preset="tomorrow:18:00"' in rendered
    assert 'data-timezone="Asia/Ho_Chi_Minh"' in rendered
    assert 'data-preset="clear"' not in rendered
    assert "data-lm-dtp-clock" in rendered
    media_html = str(form.media)
    assert "websocket/admin_datetime_picker.css" in media_html
    assert "websocket/admin_datetime_picker.js" in media_html


def test_alert_admin_expiry_date_includes_clear_button():
    request = _admin_request("/admin/websocket/alertnotification/add/")
    model_admin = admin.site._registry[AlertNotification]
    form_class = model_admin.get_form(request)
    rendered = str(form_class()["expiry_date"])
    assert 'data-preset="clear"' in rendered
    assert 'data-allow-clear="true"' in rendered


def test_banner_admin_expiry_date_parses_and_formats_iso_date_and_time():
    request = _admin_request("/admin/websocket/bannernotification/add/")
    model_admin = admin.site._registry[BannerNotification]
    form_class = model_admin.get_form(request)
    future = (timezone.localtime(timezone.now()) + timedelta(days=2)).replace(second=0, microsecond=0)
    date_str = future.strftime("%Y-%m-%d")
    time_str = future.strftime("%H:%M")

    form = form_class(
        data={
            "message": "Scheduled maintenance",
            "details": "Lab A offline",
            "message_type": Notification.WARNING,
            "expiry_date_0": date_str,
            "expiry_date_1": time_str,
            "is_dismissible": True,
        }
    )

    assert form.is_valid(), form.errors
    cleaned = form.cleaned_data["expiry_date"]
    assert timezone.is_aware(cleaned)
    local_cleaned = timezone.localtime(cleaned)
    assert local_cleaned.strftime("%Y-%m-%d %H:%M") == f"{date_str} {time_str}"

    # Existing instance renders ISO YYYY-MM-DD and HH:MM values compatible with HTML5 inputs.
    existing = BannerNotification(
        message="Existing",
        message_type=Notification.INFO,
        display_mode=Notification.BANNER,
        expiry_date=datetime(2027, 3, 15, 14, 30, tzinfo=ZoneInfo("Asia/Ho_Chi_Minh")),
    )
    edit_form = form_class(instance=existing)
    rendered_edit = str(edit_form["expiry_date"])
    assert 'value="2027-03-15"' in rendered_edit
    assert 'value="14:30"' in rendered_edit


def test_alert_admin_form_defaults_expiry_date_when_omitted():
    request = _admin_request("/admin/websocket/alertnotification/add/")
    model_admin = admin.site._registry[AlertNotification]
    form_class = model_admin.get_form(request)

    form = form_class(
        data={
            "message": "Lab A power restored",
            "details": "All benches back online",
            "message_type": Notification.SUCCESS,
        }
    )

    assert form.is_valid(), form.errors
    assert form.cleaned_data["expiry_date"] > timezone.now() + timedelta(days=6)


@pytest.mark.django_db
def test_alert_admin_publishes_strictly_once_and_never_on_edit(django_capture_on_commit_callbacks):
    request = _admin_request("/admin/websocket/alertnotification/add/")
    model_admin = admin.site._registry[AlertNotification]
    obj = AlertNotification(
        message="Quick heads-up",
        details="Check bench cables",
        message_type=Notification.INFO,
        expiry_date=timezone.now() + timedelta(days=1),
    )

    with (
        patch("core.websocket.admin.publish_notification_record") as publish_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        model_admin.save_model(request, obj, form=None, change=False)

    assert obj.display_mode == Notification.ALERT
    assert obj.is_dismissible is True
    assert obj.published_at is not None
    publish_mock.assert_called_once_with(obj, event="created")

    # Editing the existing alert must NEVER re-broadcast a popup.
    obj.message = "Quick heads-up (typo fixed)"
    with (
        patch("core.websocket.admin.publish_notification_record") as publish_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        model_admin.save_model(request, obj, form=None, change=True)

    publish_mock.assert_not_called()


@pytest.mark.django_db
def test_banner_admin_publishes_upsert_and_removal_events(django_capture_on_commit_callbacks):
    request = _admin_request("/admin/websocket/bannernotification/add/")
    model_admin = admin.site._registry[BannerNotification]
    obj = BannerNotification(
        message="Planned maintenance",
        details="Saturday 09:00-12:00",
        message_type=Notification.WARNING,
        expiry_date=timezone.now() + timedelta(hours=6),
        is_dismissible=False,
    )

    with (
        patch("core.websocket.admin.publish_notification_record") as publish_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        model_admin.save_model(request, obj, form=None, change=False)

    assert obj.display_mode == Notification.BANNER
    assert obj.is_dismissible is False
    publish_mock.assert_called_once_with(obj, event="created")

    # Editing an active banner sends an in-place update event.
    obj.details = "Saturday 09:00-13:00"
    with (
        patch("core.websocket.admin.publish_notification_record") as publish_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        model_admin.save_model(request, obj, form=None, change=True)

    publish_mock.assert_called_once_with(obj, event="updated")

    # Expiring via bulk action sets expiry_date <= now and broadcasts removal.
    with (
        patch("core.websocket.admin.publish_notification_removed") as remove_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        expire_banners_now(model_admin, request, BannerNotification.objects.filter(pk=obj.pk))

    obj.refresh_from_db()
    assert obj.expiry_date <= timezone.now()
    remove_mock.assert_called_once_with(obj.pk, display_mode=Notification.BANNER, target_user_id=None)


@pytest.mark.django_db
def test_banner_changelist_renders_badges_filters_and_avoids_n_plus_one(client):
    superuser = User.objects.create_superuser(username="notif_su", email="su@example.com", password="pass")
    alice = User.objects.create_user(username="alice_lab", email="alice@example.com", password="pass")
    bob = User.objects.create_user(username="bob_lab", email="bob@example.com", password="pass")
    carol = User.objects.create_user(username="carol_lab", email="carol@example.com", password="pass")
    client.force_login(superuser)

    now = timezone.now()
    Notification.objects.create(
        message="Power outage",
        details="Building B",
        message_type=Notification.ERROR,
        display_mode=Notification.BANNER,
        is_dismissible=False,
        expiry_date=now + timedelta(hours=3),
        target_user=alice,
    )
    Notification.objects.create(
        message="Old banner",
        message_type=Notification.INFO,
        display_mode=Notification.BANNER,
        is_dismissible=True,
        expiry_date=now - timedelta(hours=1),
    )

    changelist_url = reverse("admin:websocket_bannernotification_changelist")
    with CaptureQueriesContext(connection) as ctx_small:
        resp = client.get(changelist_url)
    assert resp.status_code == 200
    body = resp.content.decode()
    assert "New Expiring Banner" in body
    assert "1 Live" in body
    assert "1 Expired" in body
    assert "Sticky" in body
    assert "@alice_lab" in body
    assert "All users" in body
    assert "Expire now" in body
    assert "Re-publish" in body
    assert 'id="lm-row-action-form"' in body

    # Adding more targeted rows must not increase query count (list_select_related prevents N+1).
    for target in (bob, carol):
        Notification.objects.create(
            message=f"Banner for {target.username}",
            message_type=Notification.WARNING,
            display_mode=Notification.BANNER,
            expiry_date=now + timedelta(hours=2),
            target_user=target,
        )
    with CaptureQueriesContext(connection) as ctx_large:
        resp_large = client.get(changelist_url)
    assert resp_large.status_code == 200
    assert len(ctx_large) == len(ctx_small)

    # Custom status and audience filters work.
    resp_active = client.get(f"{changelist_url}?status=active")
    assert "Power outage" in resp_active.content.decode()
    assert "Old banner" not in resp_active.content.decode()

    resp_expired = client.get(f"{changelist_url}?status=expired")
    assert "Old banner" in resp_expired.content.decode()
    assert "Power outage" not in resp_expired.content.decode()

    resp_broadcast = client.get(f"{changelist_url}?audience=broadcast")
    assert "Old banner" in resp_broadcast.content.decode()
    assert "Power outage" not in resp_broadcast.content.decode()


@pytest.mark.django_db
def test_banner_add_and_change_forms_render_preview_and_clear_labels(client):
    superuser = User.objects.create_superuser(username="banner_su", email="bsu@example.com", password="pass")
    client.force_login(superuser)

    add_resp = client.get(reverse("admin:websocket_bannernotification_add"))
    assert add_resp.status_code == 200
    add_html = add_resp.content.decode()
    assert 'data-lm-notif-preview data-mode="banner"' in add_html
    assert 'value="Publish banner"' in add_html
    assert "lm-textarea-wide" in add_html
    assert "websocket/admin_notifications.css" in add_html
    assert "websocket/admin_notifications.js" in add_html

    now = timezone.now()
    active_banner = Notification.objects.create(
        message="Active notice",
        details="Stay clear",
        message_type=Notification.WARNING,
        display_mode=Notification.BANNER,
        expiry_date=now + timedelta(hours=4),
    )
    change_resp = client.get(reverse("admin:websocket_bannernotification_change", args=[active_banner.pk]))
    assert change_resp.status_code == 200
    change_html = change_resp.content.decode()
    assert "Live now" in change_html
    assert "Expire banner now" in change_html
    assert 'value="Save &amp; update banner"' in change_html

    expired_banner = Notification.objects.create(
        message="Past notice",
        message_type=Notification.INFO,
        display_mode=Notification.BANNER,
        expiry_date=now - timedelta(hours=2),
    )
    expired_resp = client.get(reverse("admin:websocket_bannernotification_change", args=[expired_banner.pk]))
    assert expired_resp.status_code == 200
    expired_html = expired_resp.content.decode()
    assert "Expired" in expired_html
    assert "Expire banner now" not in expired_html


@pytest.mark.django_db
def test_banner_expire_endpoint_enforces_post_permissions_mode_and_idempotency(
    client, django_capture_on_commit_callbacks
):
    superuser = User.objects.create_superuser(username="exp_su", email="esu@example.com", password="pass")
    viewer = User.objects.create_user(username="exp_viewer", email="ev@example.com", password="pass", is_staff=True)
    view_perm = Permission.objects.get(codename="view_bannernotification")
    viewer.user_permissions.add(view_perm)

    now = timezone.now()
    banner = Notification.objects.create(
        message="Live outage",
        message_type=Notification.ERROR,
        display_mode=Notification.BANNER,
        expiry_date=now + timedelta(hours=2),
    )
    alert = Notification.objects.create(
        message="Just an alert",
        message_type=Notification.INFO,
        display_mode=Notification.ALERT,
        expiry_date=now + timedelta(days=1),
    )
    expire_url = reverse("admin:websocket_bannernotification_expire", args=[banner.pk])

    # View-only staff cannot expire (server-side deny-by-default).
    client.force_login(viewer)
    assert client.post(expire_url).status_code == 403
    banner.refresh_from_db()
    assert banner.expiry_date > now

    # GET is rejected (POST only).
    client.force_login(superuser)
    assert client.get(expire_url).status_code == 405

    # Cross-mode isolation: banner expire endpoint refuses an alert ID.
    alert_expire_url = reverse("admin:websocket_bannernotification_expire", args=[alert.pk])
    assert client.post(alert_expire_url).status_code == 404

    # Valid POST expires banner and notifies removal once.
    with (
        patch("core.websocket.admin.publish_notification_removed") as remove_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        resp = client.post(expire_url)
    assert resp.status_code == 302
    banner.refresh_from_db()
    assert banner.expiry_date <= timezone.now()
    remove_mock.assert_called_once_with(banner.pk, display_mode=Notification.BANNER, target_user_id=None)

    # Repeating POST is an idempotent no-op.
    with (
        patch("core.websocket.admin.publish_notification_removed") as remove_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        resp_repeat = client.post(expire_url)
    assert resp_repeat.status_code == 302
    remove_mock.assert_not_called()


@pytest.mark.django_db
def test_banner_extend_and_resync_bulk_actions(django_capture_on_commit_callbacks):
    request = _admin_request("/admin/websocket/bannernotification/")
    model_admin = admin.site._registry[BannerNotification]
    now = timezone.now()

    active = Notification.objects.create(
        message="Active banner",
        message_type=Notification.INFO,
        display_mode=Notification.BANNER,
        expiry_date=now + timedelta(hours=1),
        published_at=now - timedelta(minutes=10),
    )
    expired = Notification.objects.create(
        message="Expired banner",
        message_type=Notification.WARNING,
        display_mode=Notification.BANNER,
        expiry_date=now - timedelta(hours=2),
        published_at=None,
    )

    # Re-sync only pushes active banners and never expires them.
    with (
        patch("core.websocket.admin.publish_notification_record") as publish_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        resync_active_banners(model_admin, request, BannerNotification.objects.filter(pk__in=[active.pk, expired.pk]))
    publish_mock.assert_called_once()
    assert publish_mock.call_args.args[0].pk == active.pk
    assert publish_mock.call_args.kwargs == {"event": "updated"}

    # Extend +1h adds 1h to active banner and reactivates expired banner from now.
    old_active_expiry = active.expiry_date
    with (
        patch("core.websocket.admin.publish_notification_record") as publish_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        extend_banners_1h(model_admin, request, BannerNotification.objects.filter(pk__in=[active.pk, expired.pk]))
    active.refresh_from_db()
    expired.refresh_from_db()
    assert active.expiry_date == old_active_expiry + timedelta(hours=1)
    assert expired.expiry_date > now + timedelta(minutes=55)
    assert expired.published_at is not None
    assert publish_mock.call_count == 2

    # Extend +24h pushes another 24h update.
    prev_expiry = active.expiry_date
    with (
        patch("core.websocket.admin.publish_notification_record") as publish_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        extend_banners_24h(model_admin, request, BannerNotification.objects.filter(pk=active.pk))
    active.refresh_from_db()
    assert active.expiry_date == prev_expiry + timedelta(hours=24)
    publish_mock.assert_called_once()


@pytest.mark.django_db
def test_alert_changelist_add_change_clone_and_send_now_workflows(client, django_capture_on_commit_callbacks):
    superuser = User.objects.create_superuser(username="alert_su", email="asu@example.com", password="pass")
    viewer = User.objects.create_user(username="alert_viewer", email="av@example.com", password="pass", is_staff=True)
    target = User.objects.create_user(username="target_user", email="t@example.com", password="pass")
    viewer.user_permissions.add(Permission.objects.get(codename="view_alertnotification"))

    now = timezone.now()
    sent_alert = Notification.objects.create(
        message="Bench 04 ready",
        details="Calibration finished",
        message_type=Notification.SUCCESS,
        display_mode=Notification.ALERT,
        published_at=now - timedelta(hours=1),
        expiry_date=now + timedelta(days=5),
        target_user=target,
    )
    pending_alert = Notification.objects.create(
        message="Unsent notice",
        details="Queued",
        message_type=Notification.WARNING,
        display_mode=Notification.ALERT,
        published_at=None,
        expiry_date=now + timedelta(days=2),
    )
    banner = Notification.objects.create(
        message="Not an alert",
        message_type=Notification.INFO,
        display_mode=Notification.BANNER,
        expiry_date=now + timedelta(hours=2),
    )

    client.force_login(superuser)
    changelist_url = reverse("admin:websocket_alertnotification_changelist")
    cl_resp = client.get(changelist_url)
    assert cl_resp.status_code == 200
    cl_html = cl_resp.content.decode()
    assert "Send One-time Alert" in cl_html
    assert "Sent once" in cl_html
    assert "Not broadcast" in cl_html
    assert "Send now" in cl_html
    assert "Send again" in cl_html

    # Delivery filter separates sent vs pending alerts.
    assert "Unsent notice" in client.get(f"{changelist_url}?delivery=pending").content.decode()
    assert "Bench 04 ready" not in client.get(f"{changelist_url}?delivery=pending").content.decode()

    # Add form renders explicit "Send one-time alert" CTA and alert preview.
    add_url = reverse("admin:websocket_alertnotification_add")
    add_html = client.get(add_url).content.decode()
    assert 'data-lm-notif-preview data-mode="alert"' in add_html
    assert 'value="Send one-time alert"' in add_html

    # ?clone=<sent_alert.pk> pre-fills content & target user cleanly.
    clone_resp = client.get(f"{add_url}?clone={sent_alert.pk}")
    assert clone_resp.status_code == 200
    clone_html = clone_resp.content.decode()
    assert "Compose &amp; Send a New Copy" in clone_html
    assert 'value="Bench 04 ready"' in clone_html
    assert "Calibration finished" in clone_html

    # Invalid or cross-mode clone IDs are safely ignored.
    assert client.get(f"{add_url}?clone=invalid").status_code == 200
    banner_clone_html = client.get(f"{add_url}?clone={banner.pk}").content.decode()
    assert "Not an alert" not in banner_clone_html

    # Change form for already-sent alert clarifies edits don't re-send and offers "Send again as new alert".
    change_html = client.get(
        reverse("admin:websocket_alertnotification_change", args=[sent_alert.pk])
    ).content.decode()
    assert "Sent once" in change_html
    assert "Send again as new alert" in change_html
    assert 'value="Save bell history changes"' in change_html

    # Send-now endpoint enforces POST, permissions, and at-most-once delivery.
    send_now_url = reverse("admin:websocket_alertnotification_send_now", args=[pending_alert.pk])
    assert client.get(send_now_url).status_code == 405

    client.force_login(viewer)
    assert client.post(send_now_url).status_code == 403
    pending_alert.refresh_from_db()
    assert pending_alert.published_at is None

    client.force_login(superuser)
    with (
        patch("core.websocket.admin.publish_notification_record") as publish_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        resp = client.post(send_now_url)
    assert resp.status_code == 302
    pending_alert.refresh_from_db()
    assert pending_alert.published_at is not None
    publish_mock.assert_called_once()
    assert publish_mock.call_args.args[0].pk == pending_alert.pk
    assert publish_mock.call_args.kwargs == {"event": "created"}

    # Second POST never double-sends.
    with (
        patch("core.websocket.admin.publish_notification_record") as publish_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        resp_again = client.post(send_now_url)
    assert resp_again.status_code == 302
    publish_mock.assert_not_called()


@pytest.mark.django_db
def test_send_unbroadcast_alerts_now_bulk_action_is_at_most_once(django_capture_on_commit_callbacks):
    request = _admin_request("/admin/websocket/alertnotification/")
    model_admin = admin.site._registry[AlertNotification]
    now = timezone.now()

    pending = Notification.objects.create(
        message="Pending alert",
        message_type=Notification.INFO,
        display_mode=Notification.ALERT,
        published_at=None,
        expiry_date=now + timedelta(days=1),
    )
    already_sent = Notification.objects.create(
        message="Already sent",
        message_type=Notification.INFO,
        display_mode=Notification.ALERT,
        published_at=now - timedelta(hours=1),
        expiry_date=now + timedelta(days=1),
    )
    expired_pending = Notification.objects.create(
        message="Expired unsent",
        message_type=Notification.INFO,
        display_mode=Notification.ALERT,
        published_at=None,
        expiry_date=now - timedelta(minutes=5),
    )
    qs = AlertNotification.objects.filter(pk__in=[pending.pk, already_sent.pk, expired_pending.pk])

    with (
        patch("core.websocket.admin.publish_notification_record") as publish_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        send_unbroadcast_alerts_now(model_admin, request, qs)

    pending.refresh_from_db()
    expired_pending.refresh_from_db()
    assert pending.published_at is not None
    assert expired_pending.published_at is None
    publish_mock.assert_called_once()
    assert publish_mock.call_args.args[0].pk == pending.pk

    # Running a second time sends nothing.
    with (
        patch("core.websocket.admin.publish_notification_record") as publish_mock,
        django_capture_on_commit_callbacks(execute=True),
    ):
        send_unbroadcast_alerts_now(model_admin, request, qs)
    publish_mock.assert_not_called()
