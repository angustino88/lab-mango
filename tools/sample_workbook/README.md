# Sample data workbook (`tools/sample_workbook`)

Generates a data workbook full of consistent sample rows for testing the workbook import (Check / Apply) on any
server and account. It fills the **template downloaded from the server you will import into**, so the sheets,
columns, users and equipment categories always match that server. Only `openpyxl` is needed (no Django, no
database).

## Steps

1. Download a fresh template from the target server, as a Labs administrator: in the app, **Download template**,
   or `GET /api/labs/workbook-imports/template`. Download it again before each run: it lists the reference data the
   server has now, and the generator reuses or avoids those rows.
2. Generate:

   ```bash
   uv run python -m tools.sample_workbook labmango-data-template-v2.3.xlsx -o sample.xlsx --rows 100 --owner jdoe
   ```

3. Upload `sample.xlsx` with **Check**, then **Apply**.

## Options

| Option | Default | Meaning |
|---|---|---|
| `--owner LOGIN` | none | Owner ID of every room, station, bench and equipment unit. It must be in the template's Users sheet (active users of that server). Leave it out to leave Owner ID blank: the file then imports for any account |
| `--rows N` | 100 | Rows per reference and space sheet: departments, groups, buildings, station types, bench groups and types, screen sizes, resolutions, lookups, equipment kinds, types, manufacturers, product models, rooms, stations, station slots, benches |
| `--units N` | `--rows` | Equipment units per category, each with its detail-sheet row (Computing, Display ...). The Equipment sheet holds at most 5,000 rows |
| `--categories A,B` | all | Only these categories get equipment units |
| `--prefix P` | `LAB` | Starts every asset tag and generated name (`LAB-RM-001`, `LAB-EQ-COM-001` ...). Use a new prefix to import again into the same database; the generator stops if the server already has data with that prefix |
| `--seed N` | 1 | Random seed for weights and detail sizes; the same inputs give the same file |

## What is generated

- Each row `i` gets department `i`, its group `i`, building `i`, room `i` (2 x 2 slot grid), station `i` in slot
  `R1C1` of that room, station slot `SLOT-1`, and bench `i` on that slot.
- Countries and cities are real places (up to 30), reused when the server already has them.
- Equipment kinds, types, manufacturers and product models cover every category; product models carry a published
  size and datasheet link. Manufacturers supply the category of their models.
- Equipment: `--units` per category, in service and operational, kept in a storage room, except the first units of
  Computing (or the first category), which stand on the benches (**Bench Placements**, role `host`).
- **Connections**: each unit on a bench is connected to the unit with the same number in Power (AC power), Networking
  (Ethernet), Debugging (USB) and Display (video). Those units stay in their storage room.
- License sheets stay empty: licenses need the server's license catalog.

All values are sample data (`labmango.example.com` links, `SN-...` serials).
