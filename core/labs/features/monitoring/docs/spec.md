# Feature Specification: Monitoring & Telemetry Events (`core/labs/features/monitoring`)

## 1. Domain Overview & Purpose
The Monitoring feature ingests real-time hardware telemetry, peripheral attach/detach signals, device heartbeat pulses, and inventory snapshots from daemon runner agents deployed on lab computing stations.

---

## 2. Data Models & Database Invariants

### 2.1 `core.labs.models.MonitoringEvent`
- **Inheritance:** `AgentReportedModel`, `TimeStampedModel`.
- **Fields:**
  - `computer` (FK `Equipment`, PROTECT; resolved only among units with a `ComputingProfile`).
  - `occurred_at` (DateTimeField).
  - `action`: Enum (`heartbeat`, `device_inserted`, `device_removed`, `device_changed`, `device_status_changed`, `inventory_snapshot`, `metric_reported`, `alert_raised`, `alert_resolved`, `custom`).
  - `action_name` (CharField(128), required if action is `custom`).
  - `subject_type`, `subject_id`, `subject_name` (CharField).
  - `payload` (JSONField, default=dict).
- **Invariants:**
  - `clean()` enforces: `custom` actions require a non-blank `action_name`; `payload` must be a JSON object.
  - Legacy event ingestion uses the shared Labs staff/API-key policy. Signed device
    snapshots use the separate credential-scoped endpoint.

Current device connections and reconciliation follow the
[device connection contract](device-connections.md). Generic event insertion alone
does not update that projection.

---

## 3. API Endpoints & Transport Contracts

| Method & Path | View Class | Purpose & Contract |
|---|---|---|
| `GET /api/labs/monitoring-events` | `MonitoringEventListCreateAPIView` | Query events with computer, action, and time filters (`occurred_at_gte` included, `occurred_at_lt` excluded). |
| `POST /api/labs/monitoring-events` | `MonitoringEventListCreateAPIView` | Ingest agent telemetry event. |
| `GET /api/labs/monitoring-events/{id}` | `MonitoringEventDetailAPIView` | Single telemetry event details. |
| `GET /api/labs/monitoring-events/export` | `MonitoringEventExportAPIView` | Stream export of monitoring events; same filters as the list. |
