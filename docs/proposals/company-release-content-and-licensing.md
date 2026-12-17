# Company release: user-facing content and licensing review

Status: applied in this branch, except the items under "Open" at the end. The owner decided that no
repository license notice is needed.

Scope: the backend repository only (email and Teams templates, API error and validation messages,
notification titles, admin texts, workbook import hints, OpenAPI title, repository licensing). The React
frontend is in a separate repository and was not reviewed (not verified).

## Method

- Read the visible text of every template under `core/templates/` (13 email templates, 2 Teams/text
  templates, admin widgets).
- Extracted every string literal in `core/` and `config/` that reads as a sentence or label (about 2,200
  unique runtime strings; log messages, docstrings, tests and migrations excluded) and read each one.
- Ran `codespell` over `core`, `config`, `docs` and `openapi`.
- Listed the licenses of the 140 locked PyPI dependencies in `uv.lock` from their PyPI metadata.

## Overall finding

API and validation messages are professional, specific and consistent in tone (for example
"The bench is not free for the requested period.", "Only lab coordinators and administrators can see this
assessment."). No profanity, slang, jokes, emoji or offensive wording was found anywhere in the code,
templates or docs. The problems were concentrated in the email templates and in product naming.

## Changed in this branch

Note: #117 (merged to `main` afterwards) rewrote the notification emails and Teams texts. Where both changed the same email, the #117 version is kept.

| Area | Before | After |
| --- | --- | --- |
| `emails/email_base.html` (unused) | `© EDS-XC-Core. All rights reserved.` (wrong product/team name) | `© <year> Lab Mango` |
| Email branding (`equipment_overdue_reminder`, quota emails, unused reminder templates) | "Lab Management System" | "Lab Mango" (the name used everywhere else) |
| `emails/borrow_return_reminder.html` (unused) | Greets "Lab Management Team" but asks *you* to return equipment you borrowed | "Hello," |
| `emails/send_otp.html` | "Hi", no guidance if the code was not requested, no automated-message footer | "Hello", "Lab Mango staff will never ask you for it", "If you did not request this code, you can ignore this email.", standard footer |
| `emails/user_exceed_quota.html` | "+ Delete unnecessary files", "+ Contact lab support for quota increase" | Bulleted, complete sentences: "Contact lab support to request a quota increase" |
| `emails/manage_exceed_quota.html` | "…exceeded storage quotas in labs. Please review the details below:" | "…exceeded their storage quotas on lab computers. Please review the details below." |
| Weekly quota email subject | "[Lab Mango] Storage Quota Incident Summary" (alarming; body says "Weekly Storage Quota Report") | "[Lab Mango] Weekly Storage Quota Report" |
| `emails/equipment_overdue_reminder.html` | "Please bring it to the lab coordinator." | "Please return it to the lab coordinator as soon as possible." |
| Microsoft sign-in error (`aad_login/api.py`) | "Microsoft Token is invalid or expired" | "The Microsoft token is invalid or has expired." |
| Token / claim errors | "Invalid refresh token", "Invalid identity claims", "Expected a hyphenated UUID" (no full stop) | Same text with a full stop, matching every other message |
| Spelling consistency (US English, as in "Utilization Rate") | "Well utilised", "Low utilisation", "Name the organisation…", "Organisation departments" | "utilized", "utilization", "organization" (API field name `receiving_organisation` is unchanged) |
| Permission description (admin, access matrix) | "…lookups equipment points at (OD12)" (internal design-note code) | "…lookups equipment points at" |
| Product name in API docs and email defaults | "LabMango API", "LabMango Backend REST API", `[LabMango]` subject prefix, `LabMango <noreply@…>` sender | "Lab Mango" (OpenAPI regenerated; production `.env` values override the defaults) |

## Second pass (owner: "fix all, no license needed")

| Item | Change |
| --- | --- |
| Unused email templates | Deleted `borrow_return_reminder.html`, `license_expiry_reminder.html`, `maintenance_due_reminder.html` and `monitoring_report.html`. `email_base.html` and `booking_notification.html` are kept: #117 uses them again. |
| "Wont Fix" resolution label | Now "Won't Fix" (`core/service_desk/contracts.py`, label override). The label is set in `service_desk/0001_initial` (no new migration; production databases are blank). OpenAPI regenerated. |
| Hard-coded OTP email domain | `send_otp` uses the existing `EMAIL_USER_DOMAIN` setting (default `bosch.com`, so deployed behavior is unchanged). |
| Terse messages | "Give …" / "Say …" validation messages now read "Provide …", "Describe …", "Explain …", "Specify …" (for example "Explain why the remaining units will not be delivered."). |
| Service desk subjects | Sentence case, matching booking mails ("Ticket created: …", "Status changed to …", "SLA breached (…)", "Service desk notification"); "marked Resolved" → "marked as resolved". |
| Third-party trademarks in 3D textures | Removed vendor wordmarks and logos (Vector, Lauterbach, Saleae, Segger, Keysight, Rigol, Toellner, Itech, Fluke), the Segger slogan "It simply works!", `www.segger.com` and the "CE UKCA UL FCC RoHS" certification marks from `core/labs/features/visual_models/textures.py`. Model designations that identify the lab's own equipment (for example "J-Link PRO", "VN1630A") stay. Existing libraries pick up the new textures when `manage.py seed_reference_models` is run again (it updates built-in models whose content changed). |
| `dump.rdb` | Removed; `*.rdb` added to `.gitignore`. |
| README | Removed the paragraph about the non-existent `test_email.py`; product name "Lab Mango". |
| `ssl_certifactes/` | Renamed to `ssl_certificates/` in the Dockerfiles, `scripts/deploy/backend.sh`, `.gitignore`, `.dockerignore` and the nginx template comment. The old name stays in `.gitignore` and `.dockerignore` so certificates left in an old local folder are neither committed nor sent to a Docker build. Developers with local CA certificates must move them to `ssl_certificates/`. Servers are unaffected: `backend.sh deploy` copies them from `/srv/labmango/ca-certificates/` on every deploy. |

## Licensing (no change, by owner decision)

For reference only. Third-party dependencies (from `uv.lock`, 140 packages): 63 MIT, 43 BSD, 13 Apache-2.0
and other permissive licenses. Weak copyleft: LGPL-3.0 (`psycopg`, `psycopg-binary`, `psycopg-pool`,
`ldap3`, `python-crontab`), MPL-2.0 (`certifi`, `pathspec`), Artistic/GPL dual (`text-unidecode`). All are
used unmodified in a server application that stays inside the company. The bundled DejaVu fonts ship with
their license file. `packages/drf-api-contracts` still declares MIT.

## Open

- **User performance ratings.** The leaderboard assessment rates named people ("Below expectations").
  This is a policy question for HR / the works council, not a code fix.
- `core/users/features/auth/login/ldap_service.py:77` still builds the LDAP user principal as
  `<username>@bosch.com`. It is the directory sign-in suffix, not an email address, so it was left as is.
