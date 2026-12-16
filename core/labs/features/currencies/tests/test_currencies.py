"""Admin-managed currencies: the seeded list, the lookup endpoint, the default, and the rule for new records."""

import itertools
from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from core.labs.features.currencies import public
from core.labs.features.currencies.feed import ExchangeRateFeedError, parse_feed
from core.labs.models import Currency, ExchangeRateSource, Expense, Room
from core.labs.models.finance.billing import default_currency
from core.users.models import URSGroup

pytestmark = pytest.mark.django_db

_URS_SEQUENCE = itertools.count(770000)
_ROOM_SEQUENCE = itertools.count(1)


def _client_with_role(api_client, user, role, *, finance=False):
    group, _ = Group.objects.get_or_create(name=f"currency-{role}")
    URSGroup.objects.get_or_create(group=group, defaults={"urs_group_id": next(_URS_SEQUENCE), "labs_role": role})
    user.groups.add(group)
    if finance:  # expenses and finance reports need the Lab Finance extra role
        user.extra_labs_roles = ["finance"]
        user.save(update_fields=["extra_labs_roles"])
    api_client.force_authenticate(user=user)
    return api_client


def _make_default(code):
    Currency.objects.filter(is_default=True).update(is_default=False, exchange_rate=None)
    Currency.objects.filter(code=code).update(is_default=True, is_active=True, exchange_rate=1)


def test_migration_seeds_the_former_options_plus_vnd_with_eur_default():
    codes = set(Currency.objects.values_list("code", flat=True))
    assert {"EUR", "USD", "GBP", "JPY", "CHF", "VND"} <= codes
    assert Currency.objects.get(is_default=True).code == "EUR"
    assert Currency.objects.get(code="VND").minor_units == 0
    assert Currency.objects.get(code="JPY").minor_units == 0


def test_only_one_default_and_it_must_be_active():
    with pytest.raises(IntegrityError), transaction.atomic():
        Currency.objects.filter(code="USD").update(is_default=True)
    with pytest.raises(IntegrityError), transaction.atomic():
        Currency.objects.filter(code="EUR").update(is_active=False)


def test_code_format_is_enforced_by_the_database():
    with pytest.raises(IntegrityError), transaction.atomic():
        Currency.objects.create(code="eur", name="lower")


def test_default_currency_follows_the_admin_choice():
    _make_default("VND")
    assert default_currency() == "VND"
    assert public.get_default_currency() == "VND"
    assert public.list_currencies()[0].code == "VND"


def test_inactive_currencies_are_hidden_unless_asked():
    Currency.objects.filter(code="CHF").update(is_active=False)
    assert "CHF" not in {c.code for c in public.list_currencies()}
    assert "CHF" in {c.code for c in public.list_currencies(include_inactive=True)}


def test_new_records_need_an_active_currency():
    Currency.objects.filter(code="CHF").update(is_active=False)
    assert public.resolve_new_record_currency("USD") == "USD"
    assert public.resolve_new_record_currency(None) == "EUR"
    with pytest.raises(ValidationError):
        public.resolve_new_record_currency("CHF")
    with pytest.raises(ValidationError):
        public.resolve_new_record_currency("XXX")


def test_endpoint_lists_currencies_for_every_labs_role(api_client, user):
    client = _client_with_role(api_client, user, "member")
    response = client.get("/api/labs/currencies")
    assert response.status_code == 200, response.content
    body = response.json()
    rows = body["data"] if isinstance(body, dict) and "data" in body else body
    first = dict(rows[0])
    assert first.pop("rate_updated_at")
    assert first == {
        "code": "EUR",
        "name": "Euro",
        "symbol": "€",
        "minor_units": 2,
        "exchange_rate": "1.00000000",
        "rate_source": {"value": "feed", "label": "Daily feed"},
        "is_active": True,
        "is_default": True,
    }
    assert "VND" in {row["code"] for row in rows}


def test_endpoint_needs_a_labs_role(api_client, user):
    api_client.force_authenticate(user=user)
    assert api_client.get("/api/labs/currencies").status_code == 403


def test_expense_without_listed_currency_is_rejected(api_client, user):
    client = _client_with_role(api_client, user, "admin", finance=True)
    number = next(_ROOM_SEQUENCE)
    room = Room.objects.create(sku=f"RM-CUR-{number:03d}", name=f"Currency Room {number}")
    payload = {
        "name": "Rent",
        "expense_type": "rent",
        "cost": {"amount": "1200000", "currency": "VND"},
        "billing_period": "monthly",
        "start_date": date(2026, 1, 1).isoformat(),
    }
    assert client.post(f"/api/labs/rooms/{room.pk}/expenses", payload, format="json").status_code == 201
    assert Expense.objects.get(resource_id=room.pk).currency == "VND"

    Currency.objects.filter(code="VND").update(is_active=False)
    payload["name"] = "Rent 2"
    response = client.post(f"/api/labs/rooms/{room.pk}/expenses", payload, format="json")
    assert response.status_code in (400, 422), response.content
    assert not Expense.objects.filter(name="Rent 2").exists()


def test_financial_report_defaults_to_the_admin_default_currency(api_client, user):
    _make_default("VND")
    client = _client_with_role(api_client, user, "admin", finance=True)
    response = client.get("/api/labs/expenses/report")
    assert response.status_code == 200, response.content
    body = response.json()
    report = body.get("data", body)
    assert report["currency"] == "VND"


REQUISITIONS_URL = "/api/labs/requisitions"


def _create_requisition(client, **extra):
    payload = {"supplier": "Currency supplier", "request_date": "2026-11-01", **extra}
    return client.post(REQUISITIONS_URL, payload, format="json")


def test_requisition_takes_any_active_currency_and_the_default_without_one(api_client, user):
    client = _client_with_role(api_client, user, "admin")
    response = _create_requisition(client, total={"amount": "25000000", "currency": "VND"})
    assert response.status_code == 201, response.content
    assert response.json()["data"]["total"]["currency"] == "VND"

    _make_default("USD")
    response = _create_requisition(client)
    assert response.status_code == 201, response.content
    assert response.json()["data"]["total"]["currency"] == "USD"


def test_requisition_rejects_an_inactive_currency(api_client, user):
    Currency.objects.filter(code="CHF").update(is_active=False)
    client = _client_with_role(api_client, user, "admin")
    response = _create_requisition(client, total={"amount": "10.00", "currency": "CHF"})
    assert response.status_code in (400, 422), response.content


def test_draft_currency_change_must_be_active_but_old_currency_stays_editable(api_client, user):
    client = _client_with_role(api_client, user, "admin")
    created = _create_requisition(client, total={"amount": "10.00", "currency": "CHF"})
    assert created.status_code == 201, created.content
    requisition_id = created.json()["data"]["id"]
    Currency.objects.filter(code="CHF").update(is_active=False)

    etag = client.get(f"{REQUISITIONS_URL}/{requisition_id}")["ETag"]
    kept = client.patch(
        f"{REQUISITIONS_URL}/{requisition_id}/draft", {"supplier": "Still CHF"}, format="json", HTTP_IF_MATCH=etag
    )
    assert kept.status_code == 200, kept.content

    Currency.objects.filter(code="GBP").update(is_active=False)
    etag = kept["ETag"]
    changed = client.patch(
        f"{REQUISITIONS_URL}/{requisition_id}/draft",
        {"total": {"amount": "10.00", "currency": "GBP"}},
        format="json",
        HTTP_IF_MATCH=etag,
    )
    assert changed.status_code in (400, 422), changed.content

    etag = client.get(f"{REQUISITIONS_URL}/{requisition_id}")["ETag"]
    changed = client.patch(
        f"{REQUISITIONS_URL}/{requisition_id}/draft",
        {"total": {"amount": "250000", "currency": "VND"}},
        format="json",
        HTTP_IF_MATCH=etag,
    )
    assert changed.status_code == 200, changed.content
    assert changed.json()["data"]["total"]["currency"] == "VND"


def _feed(rates, base="EUR"):
    def fetch(requested_base):
        assert requested_base == base
        return parse_feed(
            {"result": "success", "base_code": base, "time_last_update_unix": 1765843200, "rates": rates}, base=base
        )

    return fetch


def test_sync_fills_rates_from_the_feed_and_keeps_manual_ones():
    Currency.objects.filter(code="GBP").update(exchange_rate=Decimal("0.9"), rate_source=ExchangeRateSource.MANUAL)
    result = public.sync_exchange_rates(
        fetch=_feed({"EUR": 1, "USD": 1.0812, "GBP": 0.84, "JPY": 162.3, "VND": 27512.5, "CHF": "0.94"})
    )
    rates = dict(Currency.objects.values_list("code", "exchange_rate"))
    assert rates["USD"] == Decimal("1.0812")
    assert rates["VND"] == Decimal("27512.5")
    assert rates["GBP"] == Decimal("0.9")  # manual
    assert rates["EUR"] == Decimal("1")
    assert result.kept_manual == ("GBP",)
    # Idempotent.
    public.sync_exchange_rates(fetch=_feed({"USD": 1.0812, "VND": 27512.5, "JPY": 162.3, "CHF": 0.94}))
    assert Currency.objects.get(code="USD").exchange_rate == Decimal("1.0812")


def test_a_broken_feed_changes_nothing():
    Currency.objects.filter(code="USD").update(exchange_rate=Decimal("1.05"))
    with pytest.raises(ExchangeRateFeedError):
        public.sync_exchange_rates(fetch=lambda base: parse_feed({"result": "error"}, base=base))
    with pytest.raises(ExchangeRateFeedError):
        parse_feed({"result": "success", "base_code": "USD", "rates": {}}, base="EUR")
    assert Currency.objects.get(code="USD").exchange_rate == Decimal("1.05")


def test_changing_the_default_requotes_every_rate():
    public.sync_exchange_rates(fetch=_feed({"USD": 1.1, "VND": 27500, "JPY": 160, "GBP": 0.85, "CHF": 0.95}))
    public.make_default_currency("VND")
    vnd = Currency.objects.get(code="VND")
    assert vnd.is_default and vnd.exchange_rate == Decimal("1")
    eur = Currency.objects.get(code="EUR")
    assert not eur.is_default
    assert eur.exchange_rate == (Decimal(1) / Decimal(27500)).quantize(Decimal("0.00000001"))
    assert Currency.objects.get(code="USD").exchange_rate == (Decimal("1.1") / Decimal(27500)).quantize(
        Decimal("0.00000001")
    )
    public.make_default_currency("VND")  # twice: no-op
    assert Currency.objects.get(code="VND").exchange_rate == Decimal("1")


def test_new_default_needs_a_rate_when_others_have_one():
    Currency.objects.filter(code="USD").update(exchange_rate=Decimal("1.1"))
    with pytest.raises(ValidationError):
        public.make_default_currency("CHF")
    assert Currency.objects.get(is_default=True).code == "EUR"


def test_the_default_rate_must_be_one():
    with pytest.raises(IntegrityError), transaction.atomic():
        Currency.objects.filter(code="EUR").update(exchange_rate=2)
