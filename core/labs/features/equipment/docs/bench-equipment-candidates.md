# Equipment candidates for a bench

Status: proposed. This adds a public API contract (risk tier T2), so it needs owner approval before merge.

## Problem

Setting up a bench means picking units that can go on it. Today a client must combine several reads, and
none of them answers the question:

- `GET /labs/equipment/options?assignable=true` means "display status is available". It does not check
  whether the category is placeable on a bench, ignores upcoming reservations, and does not say where a
  unit is.
- `GET /labs/equipment` gives every property but needs client-side filtering against the assignment rules
  and placement.

The booking chatbot hit the same gap. Filtering with the language model would send hundreds of units
through it, cost tokens and could still be wrong. The backend should apply the rules and the model should
only relay the result.

## Endpoint

`GET /api/labs/benches/{bench_id}/equipment-candidates`, lab operators only (`LAB_OPERATIONS_ACCESS`).
Read only. Paginated with the standard envelope. 404 for an unknown or deleted bench.

| Query | Meaning |
| --- | --- |
| `readiness` | `ready` (default): only units with no problem. `all`: also soft problems, with warnings. |
| `near` | `station`: only units resting at the bench's station. `room`: also elsewhere in its room. |
| `q` | Name, SKU, serial number, old label, kind, manufacturer, product model (the inventory search). |
| `category`, `kind`, `type`, `manufacturer`, `product_model_id` | Comma-separated ids. |
| `page`, `page_size` | Standard; `page_size` at most 100. |

Each row: `id`, `uid`, `sku`, `name`, `category`, `kind`, `type`, `manufacturer`, `product_model`,
`serial_number`, `display_status`, `proximity` (`same_station`, `same_room`, `elsewhere`, `unknown`),
`resting_place` (`station`, `room`, `location_note`, or null), `reservation_starts_at` and `warnings`
(`[{code, message}]`, codes `broken`, `maintenance`, `calibration_overdue`, `reserved`).

Rows are ordered by proximity, then name, then id. The first page is the most practical choice.

## Rules

Hard rules, the same as `assign_equipment` (`application/assign_equipment.py`). A unit that fails any of
them is never listed:

1. not deleted;
2. lifecycle `in_service`;
3. its category has `placeable_on_bench`;
4. no open loan;
5. no open bench placement.

Soft problems, listed only with `readiness=all`, each as a warning: display status `broken`, `maintenance`
or `calibration_overdue`, or a `reserved` equipment reservation that has not ended. Placing a reserved unit
on a bench would block its hand-over.

Proximity compares the unit's open placement that is not on a bench (station, room or note) with the
bench's `setup_location` and that station's room. A unit at a station of the same room counts as
`same_room`.

## Placement in the code

- Query: `core/labs/features/equipment/queries/bench_candidates.py`, exported from `equipment/public.py` as
  `list_bench_equipment_candidates`. Equipment owns the rules.
- HTTP: `benches/api/views.py` (`BenchEquipmentCandidatesAPIView`) and `benches/api/serializers.py`. The
  route sits under the bench, next to `benches/{id}/equipment`.
- Queries: three per request (bench, page count, rows), whatever the page size; covered by a test.
- Nothing is written; there is no migration and no new dependency.

## Not in scope

- Units already on another bench (moving them). A later `include=on_other_bench` could list them with an
  `on_bench` warning.
- Bench-type requirements (which kinds a bench type needs). The data model has no such rule yet.
- Assigning from this endpoint. Clients keep using `PUT /labs/equipment/{id}/placement`.

## Tests

`core/labs/features/benches/tests/test_equipment_candidates.py`: ordering by proximity and resting place;
each hard rule; `ready` vs `all` with warnings; every filter; an unplaced bench; a constant query count;
invalid filters (400); unknown bench (404); a lab member (403).
