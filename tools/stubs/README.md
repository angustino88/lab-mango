# Local identity stubs (`tools/stubs`)

Test routing, agents and user flows locally without a real Entra tenant or a real device. Development and
test only. Design and decisions: `docs/proposals/local-identity-stubs.md`.

Everything runs from the repository root through one entry point:

```bash
uv run python -m tools.stubs <tool> --help
```

| Tool | Runs | Does |
|---|---|---|
| `entra` | stand-alone | Stub Entra issuer: signing key, loopback JWKS server, ID / access / app tokens, persona login |
| `identities` | Django | Injects persona users with Entra bindings and Labs roles, through the user lifecycle commands (routing changes are published) |
| `lab` | Django | Seeds benches, computers placed on them, and a project |
| `room` | Django | Seeds a furnished DCIM room for the 3D view (walls, door, racks, benches, equipment on their tiers) |
| `demo` | Django | Fills a demo lab with bookings, sessions, purchases, costs and tickets |
| `agent` | stand-alone | Signed device API, booking actions, signing faults, operator API, `provision` |
| `router` | stand-alone | Routing sync consumer: info, snapshot, changes, digest, long-poll |
| `scenario` | stand-alone + Django | End-to-end scenarios with PASS/FAIL per step |

The former `tools/stub_agent.py` and `tools/stub_router.py` are now `agent` and `router` here: use
`python -m tools.stubs agent ...` and `python -m tools.stubs router ...` (same subcommands and flags).

## Quick start: several users in the browser (one command)

Needs PostgreSQL and Redis running (as for normal local development), Node.js, and the frontend checked out
next to this repository, in a folder of any name: it is found by its `package.json` name, `labmango-frontend`.
If it is elsewhere, set `LABMANGO_FRONTEND_DIR` or pass `--frontend PATH`. From this repository's root:

```bash
uv run python -m tools.stubs dev up
```

It writes the stub settings into `.env` and the frontend's `.env.local` (in a marked block; keys it replaces
elsewhere are commented out, not deleted), starts the stub issuer with browser login, the backend and
`npm run dev`, migrates, seeds the personas and lab, and prints one URL per persona. Open
`http://<persona>.localhost:3000` per user (olivia, eddie, paul, ...) and click the highlighted button under
**Developer sign-in**. Ctrl+C stops everything.

| Option | Does |
|---|---|
| `--approval-required` | also sets `PROCUREMENT_APPROVAL_REQUIRED=True` |
| `--demo` | also fills the demo lab (see "Demo data"); the first time takes a minute or two, later runs add only what is new |
| `--no-migrate`, `--no-seed` | faster restarts once the database is set up |
| `--frontend PATH` / `--no-frontend` | where the frontend is (default `$LABMANGO_FRONTEND_DIR`, else found by package name) / leave it alone |

`dev init` only writes the settings; `dev urls` prints the URLs again. The steps below do the same by hand.

## Demo data (`demo/`)

For a demo, the screens need a lab that looks used. This builds one and keeps it current:

```bash
uv run python -m tools.stubs dev up --demo     # start everything with it
uv run python -m tools.stubs demo seed         # or only the data; the backend need not run
uv run python -m tools.stubs demo status       # what is there
```

| Area | What it adds |
|---|---|
| Rooms, benches, equipment | two buildings, 4 rooms, 12 bookable benches with their computers and instruments, a store, projects and groups |
| Connections | what is connected to what on every bench (power, data, vehicle bus, video, Wi-Fi), one oscilloscope shared by two benches, one ended connection, and three setup templates; the check finds HIL-04, HIL-05, ECU-03 and ECU-04 incomplete |
| Bookings and sessions | 90 days of history and two weeks ahead: recurring bookings, approvals (some still waiting for carol), cancellations, no-shows, check-ins, session logs, walk-ins without a booking |
| Procurement | 21 requisitions in every channel and state, with approvals, sample PDFs, goods receipts, serial numbers, payments and the equipment they bought |
| Finance | rent, utilities, insurance, licenses, calibration and repairs with their payments (EUR) |
| Service desk | 13 tickets from new to closed, with comments, time logged and ratings |
| Upkeep | licenses that expire soon or have expired, calibration records, downtime, equipment on loan and overdue |
| Right now | at least five benches in use, whatever the hour; run `demo seed` again just before a demo |

How it works: the story is in `demo/data/*.json`. `demo seed` replays it **through the features' own commands** with
the clock set to when each thing happened, so approvals, audit trails and histories are real. A second run adds only
what has happened since. It never deletes anything, and changes other rows only as the scheduled jobs do: it expires
and completes overdue bookings and recounts the daily booking and visitor figures.

- The story counts from the day of the first run. After changing `demo/data`, start with an empty database.
- You can change the demo lab. Steps that no longer fit (a retired bench, a new booking limit) are skipped and listed
  at the end of the run.
- Rent, purchases and equipment go back a year; bookings and sessions 90 days.
- `stub.*` users with history cannot be deleted, so `identities reset` fails on a database with demo data.
- Suppliers and people are invented, and every PDF says it is a sample.
- Times are lab time (`TIME_ZONE`, Asia/Ho_Chi_Minh); a browser in another time zone shifts them.
- The booking calendar is empty until you pick a bench, as in production.
- Not included: the 3D models (`room seed` has them), the device list under Monitoring (it needs a running agent: `agent`
  simulates one), telemetry, 5S audits, key lockers and inventory audits.
- `scenario all` uses the `STUB-` benches only, so both can live in one database.

## One-time setup

1. Create the issuer key and copy the printed block into your untracked `.env`:

   ```bash
   uv run python -m tools.stubs entra init
   ```

   The block sets `ENTRA_STUB_ISSUER_ENABLED=True`, the reserved stub tenant
   `00000000-0000-0000-0000-0000000057ab`, the loopback `AAD_JWKS_URL`, audiences, `BACKEND_ID` and a higher
   local login throttle. The backend refuses this configuration outside `DEBUG` (`users.E014`), and production
   refuses the stub tenant (`users.E015`).
2. Keep the JWKS server running in its own terminal (stop it to simulate "Entra unreachable"):

   ```bash
   uv run python -m tools.stubs entra serve
   ```

3. Start the backend with that `.env` (`uv run python manage.py runserver`), then seed and provision:

   ```bash
   uv run python -m tools.stubs scenario setup
   ```

   `setup` seeds the personas and the lab and enrolls stub agents for `pc-1`, `pc-2` and `pc-loose`.

## Personas (`personas.json`)

| Key | Username | Labs role (+ extra) | Bound | Active | Backend | Use |
|---|---|---|---|---|---|---|
| alice | stub.alice | member | yes | yes | workspace_a | books benches; normal user |
| carol | stub.carol | coord | yes | yes | workspace_a | operator API, approvals |
| adam | stub.adam | admin | yes | yes | workspace_a | admin access |
| dave | stub.dave | member | **no** | yes | workspace_a | binds on first login (by username) |
| ivy | stub.ivy | member | yes | **no** | workspace_a | inactive: refused, never routed |
| nora | stub.nora | none | yes | yes | workspace_a | authenticated but no Labs role: 403 |
| olivia | stub.olivia | coord | yes | yes | workspace_a | requisition owner: drafts, shares, requests approval, commits |
| eddie | stub.eddie | coord | yes | yes | workspace_a | requisition editor (invited by olivia); co-edits the sheet |
| ella | stub.ella | coord | yes | yes | workspace_a | second editor, for three people editing one sheet at once |
| paul | stub.paul | admin | yes | yes | workspace_a | requisition approver (`requisition.approve`) |
| priya | stub.priya | admin | yes | yes | workspace_a | second approver (one approves, the other sees the decision) |
| sam | stub.sam | coord + storekeeper | yes | yes | workspace_a | receives goods |
| fiona | stub.fiona | coord + finance | yes | yes | workspace_a | expenses and finance reports (`finance.manage`) |
| bob | stub.bob | member | yes | yes | **workspace_b** | owned by another backend (two-backend routing) |

The UPN is `stub.<key>@stub.labmango.test`. The object ID is `uuid5(namespace, "<tenant>:<key>:<generation>")`, so
a persona has the same routing key after a database reset. `identities replace` bumps the generation.

Approval is segregated: an approver may not be the owner, an editor or the requester of the draft
(`core/labs/features/procurement/application/approval.py`). That is why the requisition personas are separate
people: olivia owns, eddie and ella edit, paul and priya approve, sam receives.

Stub users have unusable passwords and `is_urs_managed=False`. Their main roles come from inactive URS groups
with reserved ids (`9000000000001..3`), which the scheduled URS sync never fetches; id `9000000000004` (the former
storekeeper group) stays reserved so an older stub's membership is removed. Extra roles (`extra_labs_roles` in
`personas.json`: `storekeeper`, `finance`) are set on the user and need `labs_role` `coord` or `admin`. Every stub command refuses
any user that is not `stub.*`, is URS-managed, or is bound in another tenant.

## Sign in from the browser as any persona

Run the JWKS server with browser login on, and point the frontend at it (frontend `.env.local`:
`VITE_STUB_ENTRA_URL=http://127.0.0.1:8765`, only read by `npm run dev`):

```bash
uv run python -m tools.stubs entra serve --browser-login
```

The sign-in page then shows **Developer sign-in** with one button per persona. The button fetches an ID token for
that persona from `POST /browser/id-token` and sends it to the **unchanged** `POST /api/aad-login`, exactly as
after a Microsoft redirect, so the backend validates it with the production validators. Only loopback origins
(`localhost`, `*.localhost`, `127.0.0.1`) are answered, and without `--browser-login` the endpoints are 404.

### Several users in one browser

The refresh-token cookie and the session flag belong to the page's host name, so two tabs on
`localhost:3000` are always the same user. Give each persona its own host name instead; every browser resolves
`*.localhost` to your machine, and each name gets its own cookies:

| Tab | URL | Sign in as |
|---|---|---|
| 1 | `http://olivia.localhost:3000` | olivia (owner) |
| 2 | `http://eddie.localhost:3000` | eddie (editor) |
| 3 | `http://ella.localhost:3000` | ella (editor) |
| 4 | `http://paul.localhost:3000` | paul (approver) |
| 5 | `http://sam.localhost:3000` | sam (coordinator + storekeeper) |

On a `<persona>.localhost` host the Developer sign-in highlights that persona. `config/settings/local.py`
trusts `http://*.localhost:3000` for CSRF by default; if your `.env` sets `CSRF_TRUSTED_ORIGINS`, add it there.
Separate browser profiles or a private window work too.

To test required approval, also set `PROCUREMENT_APPROVAL_REQUIRED=True` in the backend `.env`.

## Common commands

```bash
# Users
uv run python -m tools.stubs identities seed          # converge; safe to rerun
uv run python -m tools.stubs identities list
uv run python -m tools.stubs identities deactivate ivy   # | activate | unlink | replace | delete <persona>
uv run python -m tools.stubs entra login alice
uv run python -m tools.stubs entra call alice GET /api/labs/bench-bookings

# Lab and bookings (bookings are made as a user through the API; agents never create them)
uv run python -m tools.stubs lab seed
uv run python -m tools.stubs lab list
uv run python -m tools.stubs scenario book --as @alice --bench bench-1 --minutes 60   # prints booking_code

# A furnished DCIM room for the 3D view (adds the built-in models to the library first when missing)
uv run python -m tools.stubs room seed
uv run python -m tools.stubs room list

# Agents
uv run python -m tools.stubs agent --profile pc-1 provision --equipment pc-1          # as carol
uv run python -m tools.stubs agent --profile pc-1 heartbeat --every 60 --count 10
uv run python -m tools.stubs agent --profile pc-1 activity --status active --remote-user @alice
uv run python -m tools.stubs agent --profile pc-1 booking validate --code <code>     # check-in | extend --by 30m | complete
uv run python -m tools.stubs agent --profile pc-1 session --user @alice --code <code> --extend-by 30m
uv run python -m tools.stubs agent --profile pc-1 session-log --remote-user @alice --minutes 45
uv run python -m tools.stubs agent --profile pc-1 session-log --remote-user @alice --repeat-last
uv run python -m tools.stubs agent --profile pc-1 heartbeat --replay                  # signing faults → 401
uv run python -m tools.stubs agent agents list                                         # operator API, as carol
uv run python -m tools.stubs agent --as @alice grant create --equipment pc-2           # 403: users cannot

# Routing
uv run python -m tools.stubs router --action snapshot --entity users                  # minted app token
uv run python -m tools.stubs entra app-token --no-role                                 # negative tokens

# Everything
uv run python -m tools.stubs scenario all
```

## DCIM room (`room.json`)

`room seed` builds a 9 x 7 m embedded systems lab, `STUB Embedded systems lab`, from the built-in reference models:
walls with a door and a window, a 600 mm raised floor with perforated tiles in front of the racks, the mobile
embedded test rack, two lab workbenches, an ESD assembly table, a two-tier instrument bench, storage, dry and
tool-drawer cabinets, a pegboard, a server rack, a network rack, the HIL cabinet and a mobile HIL cart. 76
devices (monitors, PCs, keyboards, mice, Vector interfaces, a TRACE32 debugger, J-Links, power supplies,
oscilloscopes, DUTs and boards) are placed on bench tiers at a position, in storage compartments, or at rack units.
On the test rack the monitors sit on the two monitor carriages, the keyboard and mouse on the keyboard tray and
the DUTs on the ESD tray.

Everything goes through the features' own commands, so the same validation applies as in the app: a device that
does not fit its tier or compartment is refused, and no bench or storage layout is left with a warning. The rows
are `STUB-ROOM-<KEY>`; a rerun changes nothing. The first run adds the whole reference library when any model it
needs is missing, which takes a few minutes.

Every slot of the room's 4 x 4 grid gets a position on the floor plan: 13 hold the stations and 3 are `spare_slots`
(a free rack position on the rack row and two free workbench positions on the front wall). The frontend draws a
room to scale, with its walls, door and window, only when every slot has a position.

Screenshots of the seeded room in the frontend (`dev up`, then `room seed`, signed in as `adam`):
`docs/screenshots/visual-models/dcim-room/`. The test rack's bench is drawn in the rack model's compartments only
with the frontend change that lets a rack without a rack height use them (`angustino88/beauty`, branch
`claude/unitless-rack-compartments-1797698982`); without it the frontend draws a plain table.

## Scenarios

`setup`, `booking-happy-path`, `booking-wrong-bench`, `booking-unassigned-agent`, `booking-early`,
`booking-extend-conflict`, `booking-idempotent`, `signing-faults`, `operator-authz`, `entra-faults`,
`routing-users`, `agent-lifecycle`. Each prints PASS/FAIL per step and exits non-zero on any failure.
Scenarios delete bookings on `STUB-` benches when they start and when they finish.

## Tests

`tests/stubs/` runs in CI with the normal `pytest` gate. `tools/stubs/testing.py` provides
`stub_entra_environment(issuer)`, which applies the stub settings and serves the issuer's keys to the three
production JWKS lookups in-process. `tests/stubs/test_agent_stub.py` drives the stubs over HTTP against
pytest-django's `live_server`.

## State and safety

State lives in `$LABMANGO_STUB_HOME` (default `~/.labmango-stub`): the issuer key, persona sessions, agent profiles
and generations, all with mode 0600. It holds private keys and tokens for local use only. Never put it in the
repository (it is git-ignored) and never use it for a real device or tenant.
