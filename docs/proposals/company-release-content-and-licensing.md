# Company release: user-facing content and licensing review

Status: proposal. The text fixes listed under "Changed in this branch" are applied; every item under
"Needs an owner decision" is a recommendation that is not applied.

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

## Needs an owner decision

### Content

1. **Unused email templates.** `email_base.html`, `booking_notification.html`, `borrow_return_reminder.html`,
   `license_expiry_reminder.html`, `maintenance_due_reminder.html` and `monitoring_report.html` are not
   referenced by any code. Their text was corrected, but they still describe behavior that is not implemented
   (for example "Reminder schedule: 30 days before expiry…"). Recommendation: delete them.
2. **"Wont Fix" ticket resolution label.** `core/service_desk/contracts.py:119` generates the label "Wont Fix"
   (shown in the API and admin). Correct spelling is "Won't Fix". Changing it needs a migration (choices
   label only, no schema change) and an OpenAPI regeneration, so it is T2 under `AGENTS.md`.
3. **User performance ratings.** The leaderboard assessment rates named people ("Below expectations",
   "Meets expectations"). Before company-wide release, confirm with HR / the works council that rating
   individual users is permitted and that its visibility (owner and coordinators only today) is acceptable.
4. **Hard-coded email domain.** `core/users/features/auth/send_otp/service.py:26` sends OTP codes to
   `<username>@bosch.com`. Move the domain to a setting if other legal entities or domains will use Lab Mango.
5. **Style nits (optional).** Some messages start with "Give …" / "Say …" ("Give a borrower: …",
   "Say why the units will not come."). They are clear but terse; "Provide …" / "Explain …" reads more
   formally. Service desk email subjects use Title Case ("Ticket Created: …") while booking mails use
   sentence case ("Booking created").

### Licensing

1. **No license or terms for the repository.** There is no `LICENSE`, `NOTICE` or copyright statement at the
   root, and `pyproject.toml` declares no license. For an internal product, add a proprietary notice naming
   the legal entity that owns the code (for example "Copyright © 2026 <legal entity>. All rights reserved.
   For internal use only."). The exact entity name and wording must come from Legal; it is not invented here.
2. **`packages/drf-api-contracts` is marked MIT** (`packages/drf-api-contracts/pyproject.toml:11`). MIT lets
   anyone who receives the code reuse it. If the package is company code that is not meant to be open source,
   change it to the same proprietary notice; if open-sourcing is intended, that needs the company's
   open-source approval process.
3. **Third-party dependencies** (from `uv.lock`, 140 packages): 63 MIT, 43 BSD, 13 Apache-2.0 and other
   permissive licenses (ISC, PSF, MIT-CMU). Copyleft or weak-copyleft:
   - LGPL-3.0: `psycopg`, `psycopg-binary`, `psycopg-pool`, `ldap3`, `python-crontab`
   - MPL-2.0: `certifi`, `pathspec`
   - Artistic or GPL (dual, Artistic chosen): `text-unidecode` (via `python-slugify`)

   All are used unmodified as libraries in a server application that is not distributed outside the
   company, which normally triggers no source-disclosure obligation. Confirm with the company's open-source
   compliance process, and re-check if the software (including the Docker images) is ever given to third
   parties. `matplotlib-inline` (BSD-3-Clause) and `mypy-extensions` (MIT) declare no license on PyPI;
   their licenses come from their source repositories.
4. **Bundled fonts.** `core/labs/features/procurement/api/fonts/` ships DejaVu Sans with its license file
   (`LICENSE-DejaVu.txt`); this is compliant as is.
5. **Third-party trademarks in 3D model textures.** `core/labs/features/visual_models/textures.py` draws vendor
   names and logos (Fluke, Keysight, Rigol, Segger, Lauterbach, Saleae, Itech, Toellner, Vector) and the
   Segger slogan "It simply works!" (line 293) onto generated equipment textures. Naming the equipment the lab
   owns is usually fine for internal use; reproducing slogans and logo-style artwork is not needed and should
   be cleared with Legal or replaced by plain model names.

### Repository hygiene before wider visibility

- `dump.rdb` (an empty 89-byte Redis dump) is committed at the root; remove it and add it to `.gitignore`.
- `README.md` describes a root `test_email.py` that does not exist.
- The folder name `ssl_certifactes/` is misspelled (`certificates`); renaming it touches deployment scripts.
