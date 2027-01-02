# Feature Specification: Operational Dashboard (`core/labs/features/dashboard`)

## 1. Domain Overview & Purpose
The Dashboard feature is the primary mission-control deck for lab coordinators and test engineers, synthesizing bench hardware state, live booking occupancy, active telemetry sessions, and aggregate facility KPIs.

---

## 2. Aggregations & Query Projections

### 2.1 Bench Operational State Card
- Consolidates for each bench:
  - Base metadata: `id`, `sku`, `name`, `lifecycle_status`, `criticality`.
  - Docking location: `setup_location` (Station), `station_slot`.
  - Active reservation: Current active `BenchBooking` and booking user.
  - Hardware status: Attached computing equipment (`Equipment` with a `ComputingProfile`) and recent heartbeat status.

### 2.2 Canonical Headline Metrics (`/summary`)
- Serves as the single source of truth for dashboard KPI cards:
  - Total benches, active benches, available benches, maintenance benches.
  - Total active bookings and occupancy rate.
  - Online vs offline computing units. A unit that has never reported counts as offline, as in the bench list and
    the `activity_status` filter. `activity_distribution` counts computers, so a bench with two counts twice.
  - `bench_activity_distribution` counts benches: for each status, the benches with at least one computer in it,
    which is what the `activity_status` filter lists. A bench whose computers differ counts under each of their
    statuses, so the values can add up to more than `total_benches`.

### 2.3 Benches with several computers
- `computers` on the bench list and the bench detail holds every computer on the bench, ordered by the position of
  its assignment. `computing` stays as the first of them (`null` when there is none), for existing clients.
- Each entry has the same fields as `computing`, so the detail endpoint still leaves out remote-access data.
- The booking belongs to the bench, not to one of its computers.

### 2.4 Remote desktop file
- `rdp_file_url` on the bench list is the path of the download below, `null` for a computer with neither
  host name nor SKU.
- The download builds the .rdp file from the computer's current host name (its SKU without one) and technical user,
  so it does not depend on the copy in storage. It holds no password.
- It serves only computers the bench list shows: on a live bench and not deleted. Any other id is `404`.
- Everyone who reads the dashboard (`dashboard.read`) may download it, so every Labs role can read the host name and
  technical user name in it. The link was already in the list, but production nginx answered it with `404`.
- Known gap: no `Range` and no `ETag` (FIL-5); the file is about 1 KB and built per request.

---

## 3. API Endpoints & Transport Contracts

| Method & Path | View Class | Purpose & Contract |
|---|---|---|
| `GET /api/labs/dashboard` | `DashboardOverviewAPIView` | Paginated live bench cards with telemetry. |
| `GET /api/labs/dashboard/summary` | `DashboardSummaryAPIView` | Canonical KPI summary metrics across the lab. |
| `GET /api/labs/dashboard/benches/{bench_id}` | `DashboardBenchDetailAPIView` | Deep operational status of a single bench. |
| `GET /api/labs/dashboard/computers/{equipment_id}/rdp-file` | `DashboardComputerRdpFileAPIView` | The .rdp file of a listed computer, as an attachment. |
| `GET /api/labs/dashboard/rooms` | `DashboardRoomListAPIView` | Rooms with their building and floor name, for navigation. |
| `GET /api/labs/dashboard/buildings` | `DashboardBuildingListAPIView` | Buildings for the site map: place, worst level, power, rack space. |
| `GET /api/labs/dashboard/buildings/{building_id}` | `DashboardBuildingDetailAPIView` | One building with its floors and rooms. |

The rules behind the building numbers are in [site-map.md](site-map.md).
