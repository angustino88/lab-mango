# Currencies

## Purpose
Requisitions and expenses used to start in EUR, and the client offered a fixed list of five codes. Currency is now
an admin-managed list (`labs.Currency`), with one default, that every finance and procurement screen reads.

## Model
`core/labs/models/finance/currency.py`: `code` (ISO 4217, unique, never renamed), `name`, `symbol`, `minor_units`
(0–2, decimal places to show), `is_active`, `is_default`.

Database guards:
- `currency_code_iso_format`: three upper-case letters.
- `currency_minor_units_lte_2`: stored amounts have two decimals, so a currency cannot claim more.
- `currency_single_default`: at most one default (partial unique index).
- `currency_default_is_active`: the default is always active.

Migration `labs.0002_currency` creates the table and seeds EUR, USD, GBP, JPY, CHF and VND, every code already stored
on a requisition or expense, and marks `LABS_DEFAULT_CURRENCY` (else EUR) as default, so nothing changes on deploy.
Rows are protected from deletion (`ProtectedReferenceMixin`); switch a currency off instead.

## Rules
- New records (create requisition, duplicate requisition, create expense) and a draft currency change must use an
  active currency (`resolve_new_record_currency`). No currency given means the default.
- Records already stored in a currency that was later switched off are unchanged and stay editable.
- Records keep the code itself (`Requisition.currency`, `Expense.currency`), not a foreign key. That keeps the
  migration additive. The trade-off is that the active-currency rule is enforced in the application commands, not by
  PostgreSQL (an "is active" rule cannot be a plain FK anyway).
- Stored amounts are never converted. Totals and reports are per currency, as before.

## Exchange rates (display only)
`exchange_rate` = units of the currency per 1 unit of the default currency; the default's rate is 1
(`currency_default_rate_is_one`), rates are positive (`currency_exchange_rate_positive`).
- Daily task `labs.currencies.sync_exchange_rates` (beat entry `currencies-sync-exchange-rates`, 06:30) and command
  `manage.py sync_exchange_rates` read `LABS_EXCHANGE_RATE_URL` (default ExchangeRate-API open access,
  `https://open.er-api.com/v6/latest/{base}`, no key, covers VND; attribution "Rates By Exchange Rate API" required
  where rates are shown). The HTTP call happens before any lock; rows are then locked and the default re-read.
  A feed error changes nothing. The server needs outbound HTTPS to that host.
- `rate_source=manual` (set automatically when an admin types a rate) keeps the typed rate; set it back to `feed`
  to follow the feed again.
- Choosing another default (`make_default_currency`, used by the admin) divides every rate by the new default's
  rate, under row locks. It refuses a new default with no rate while other rates exist.
- The client uses rates only to show amounts in a display currency the user picks, marked approximate.

## API
`GET /api/labs/currencies[?include_inactive=true]` lists currencies with their rates, default first (`ORGANIZATION_ACCESS`: every
Labs role reads). The financial report's `currency` query parameter now defaults to the default currency instead of
the literal `EUR`.

## Admin
Lab admin → Organisation → Currencies. Choosing a new default clears the old one in the same transaction.
