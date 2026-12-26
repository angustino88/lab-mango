"""Fill a downloaded data workbook template with consistent sample rows.

The template is the file the server serves at ``GET /api/labs/workbook-imports/template`` (the app's
"Download template"). Its sheets, columns, users and equipment categories come from that server, so the generated
file always matches the server it will be imported into. Only openpyxl is needed; Django is not.

Every row refers to rows earlier in the same file (groups to departments, rooms to buildings, benches to station
slots, equipment to product models ...), so a Check on a database without these rows reports no errors.
"""

from __future__ import annotations

import io
import random
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

FIRST_DATA_ROW = 4
HEADER_ROW = 2
MAX_DATA_ROWS = 5000

# What a unit on a bench is connected to: (category key, connection type, port on that unit, port on the other).
CONNECTIONS = (
    ("power", "AC power", "PSU", "OUT 1"),
    ("networking", "Ethernet", "LAN", "1"),
    ("debugging", "USB", "USB-A", "USB"),
    ("display", "Video (HDMI, DisplayPort)", "DP-1", "HDMI 1"),
)
# These supply or host the unit on the bench, so the connection starts at them.
FEEDS_THE_HOST = frozenset({"power", "networking"})

# (country code, country, city): real places, used in turn. Reference rows that already exist are matched by name.
GEOGRAPHY = (
    ("VN", "Vietnam", "Ho Chi Minh City"),
    ("DE", "Germany", "Stuttgart"),
    ("US", "United States", "Detroit"),
    ("JP", "Japan", "Nagoya"),
    ("CN", "China", "Shanghai"),
    ("KR", "South Korea", "Seoul"),
    ("IN", "India", "Bengaluru"),
    ("FR", "France", "Toulouse"),
    ("IT", "Italy", "Turin"),
    ("ES", "Spain", "Barcelona"),
    ("GB", "United Kingdom", "Coventry"),
    ("SE", "Sweden", "Gothenburg"),
    ("CZ", "Czechia", "Mlada Boleslav"),
    ("PL", "Poland", "Wroclaw"),
    ("HU", "Hungary", "Budapest"),
    ("RO", "Romania", "Cluj-Napoca"),
    ("PT", "Portugal", "Braga"),
    ("MX", "Mexico", "Queretaro"),
    ("BR", "Brazil", "Campinas"),
    ("CA", "Canada", "Windsor"),
    ("SG", "Singapore", "Singapore"),
    ("MY", "Malaysia", "Penang"),
    ("TH", "Thailand", "Bangkok"),
    ("TR", "Turkey", "Bursa"),
    ("MA", "Morocco", "Tangier"),
    ("ZA", "South Africa", "Pretoria"),
    ("AU", "Australia", "Melbourne"),
    ("AT", "Austria", "Graz"),
    ("CH", "Switzerland", "Zurich"),
    ("NL", "Netherlands", "Eindhoven"),
)

# Kind names and published size (width, depth, height mm) per category key. Unknown categories get a generic kind.
KINDS: dict[str, tuple[tuple[str, tuple[int, int, int]], ...]] = {
    "accessory": (
        ("Breakout Harness Box", (300, 200, 90)),
        ("Docking Station", (220, 90, 30)),
        ("Precision Probe Set", (350, 250, 80)),
        ("RF Coaxial Cable Kit", (400, 300, 100)),
    ),
    "computing": (
        ("Workstation PC", (210, 520, 450)),
        ("Rack Server", (440, 750, 88)),
        ("HIL Real-Time Host", (440, 500, 177)),
        ("Compact Mini-PC", (180, 180, 60)),
        ("Engineering Laptop", (360, 245, 22)),
    ),
    "debugging": (
        ("CAN-FD Bus Interface", (110, 75, 30)),
        ("JTAG Trace Debugger", (180, 120, 40)),
        ("Serial Protocol Analyzer", (160, 110, 35)),
    ),
    "display": (
        ("4K Lab Monitor", (615, 200, 530)),
        ("Ultrawide Monitor", (890, 250, 560)),
        ("Touch Control Panel", (300, 60, 220)),
        ("Rack KVM Display", (440, 600, 44)),
    ),
    "furniture": (
        ("Adjustable Lab Desk", (1600, 800, 740)),
        ("ESD Storage Cabinet", (1000, 500, 1950)),
        ("Rolling Instrument Cart", (700, 500, 950)),
        ("Cleanroom Work Table", (1500, 750, 900)),
    ),
    "instrument": (
        ("Mixed-Signal Oscilloscope", (430, 155, 290)),
        ("Digital Multimeter", (215, 300, 90)),
        ("Spectrum Analyzer", (410, 400, 200)),
        ("Data Acquisition Unit", (255, 370, 105)),
        ("Function Generator", (260, 300, 105)),
    ),
    "laboratory": (
        ("Digital Stereo Microscope", (300, 400, 500)),
        ("Solder Rework Station", (250, 200, 150)),
        ("Environmental Chamber", (900, 1100, 1700)),
    ),
    "mechanical": (
        ("Aluminum Mounting Frame", (600, 400, 400)),
        ("Rotary Calibration Stage", (400, 300, 200)),
        ("Sensor Alignment Jig", (500, 400, 300)),
        ("Vibration Test Fixture", (600, 600, 250)),
    ),
    "networking": (
        ("Automotive Ethernet Switch", (200, 150, 45)),
        ("Managed L3 Switch", (440, 350, 44)),
        ("CAN-Ethernet Gateway", (160, 110, 40)),
        ("PTP Grandmaster Clock", (440, 300, 44)),
    ),
    "other": (
        ("Barcode Label Printer", (180, 230, 170)),
        ("Environmental Sensor Hub", (120, 120, 40)),
        ("Lab Utility Meter", (90, 70, 65)),
    ),
    "power": (
        ("Programmable DC Supply", (215, 420, 90)),
        ("Battery Simulator", (440, 550, 133)),
        ("Electronic DC Load", (440, 600, 88)),
        ("Managed Rack PDU", (60, 55, 1780)),
    ),
    "sample": (
        ("Radar Sensor ECU", (100, 80, 30)),
        ("Front Camera ECU", (120, 90, 60)),
        ("Domain Controller ECU", (260, 200, 50)),
        ("Battery Management ECU", (220, 160, 45)),
    ),
}
GENERIC_KIND = ("Lab Unit", (300, 200, 100))
NO_FIRMWARE = {"furniture", "mechanical", "accessory"}
NO_POWER = {"furniture", "mechanical", "accessory"}

BRANDS = ("Keysight", "Rohde & Schwarz", "Tektronix", "Vector", "National Instruments", "Bosch", "Fluke", "Treston")
STATION_TYPES = ("42U Test Rack", "HIL Workbench", "ESD Lab Table", "Endurance Rig", "Climate Cabinet")
BENCH_GROUPS = ("Radar HIL", "Video Perception", "CAN-FD Integration", "Power Electronics", "Firmware Regression")
BENCH_TYPES = ("Standard HIL", "Compact Desktop", "High-Power Rack", "Dual-Monitor Dev", "Multi-ECU Cluster")
TEAMS = ("ADAS Validation", "Powertrain", "Body Electronics", "Infotainment", "Chassis Control")
INTERFACES = ("HDMI", "DisplayPort", "USB-C", "USB-3.2", "Ethernet", "CAN-FD", "LIN", "GPIB", "RS-232", "SPI")
MATERIALS = ("Aluminum 6061", "Stainless Steel 304", "Carbon Steel", "ABS Polymer", "Polycarbonate", "Oak Laminate")
PROTOCOLS = ("ETH", "CANFD", "SOMEIP", "DOIP", "XCP", "OPCUA", "MQTT", "TSN")
CHARACTERISTICS = ("High-Temp", "Low-Noise", "AEC-Q100", "ESD-Safe", "Waterproof", "Shock-Tested")
RESOLUTIONS = ((1280, 720), (1920, 1080), (2560, 1440), (3440, 1440), (3840, 2160), (5120, 2880))
CRITICALITY = ("High", "Medium", "Low")
URL_BASE = "https://labmango.example.com"


class WorkbookGenerationError(ValueError):
    """The template or the options cannot produce a valid workbook."""


@dataclass(frozen=True, slots=True)
class Options:
    rows: int = 100
    units_per_category: int | None = None  # default: ``rows``
    owner: str | None = None  # login of the owner of spaces and equipment; None leaves Owner ID blank
    prefix: str = "LAB"
    categories: tuple[str, ...] = ()  # category names that get equipment; empty = every category
    seed: int = 1


@dataclass(frozen=True, slots=True)
class Summary:
    rows_per_sheet: dict[str, int]
    owner: str | None


def _header(value: Any) -> str:
    return re.sub(r"\s*\*\s*$", "", str(value or "")).strip()


class _Sheet:
    """Append rows to one template sheet by column name, after any rows it already holds."""

    def __init__(self, sheet: Worksheet) -> None:
        self.sheet = sheet
        self.columns = {_header(c.value): c.column for c in sheet[HEADER_ROW] if _header(c.value)}
        last = FIRST_DATA_ROW - 1
        for row in sheet.iter_rows(min_row=FIRST_DATA_ROW):
            if any(cell.value not in (None, "") for cell in row):
                last = row[0].row
        self.next_row = last + 1
        self.written = 0

    def existing(self, header: str) -> list[Any]:
        column = self.columns.get(header)
        if column is None:
            return []
        values = (self.sheet.cell(row, column).value for row in range(FIRST_DATA_ROW, self.next_row))
        return [value for value in values if value not in (None, "")]

    def add(self, values: dict[str, Any]) -> None:
        if self.next_row - FIRST_DATA_ROW >= MAX_DATA_ROWS:
            raise WorkbookGenerationError(f"'{self.sheet.title}' would exceed {MAX_DATA_ROWS} rows.")
        for header, value in values.items():
            column = self.columns.get(header)
            if column is not None and value is not None:
                self.sheet.cell(self.next_row, column, value)
        self.next_row += 1
        self.written += 1


def _tag(prefix: str, *parts: str | int, width: int = 3) -> str:
    return "-".join([prefix, *(f"{p:0{width}d}" if isinstance(p, int) else p for p in parts)])


def _short_codes(keys: Iterable[str]) -> dict[str, str]:
    codes: dict[str, str] = {}
    for key in keys:
        code = re.sub(r"[^A-Z]", "", key.upper())[:3] or "CAT"
        while code in codes.values():
            code = code[:2] + str(len(codes))
        codes[key] = code
    return codes


def generate(template: bytes, options: Options) -> tuple[bytes, Summary]:
    """Return the filled workbook (.xlsx bytes) and the number of rows written per sheet."""
    n = options.rows
    if not 1 <= n <= MAX_DATA_ROWS:
        raise WorkbookGenerationError(f"rows must be between 1 and {MAX_DATA_ROWS}.")
    units = options.units_per_category if options.units_per_category is not None else n
    if units < 0:
        raise WorkbookGenerationError("units per category must not be negative.")
    prefix = re.sub(r"[^A-Za-z0-9]", "", options.prefix).upper()
    if not prefix or len(prefix) > 8:
        raise WorkbookGenerationError("prefix must be 1 to 8 letters or digits.")
    rng = random.Random(options.seed)
    width = max(3, len(str(max(n, units))))

    workbook = load_workbook(io.BytesIO(template))
    missing = [name for name in ("Users", "Equipment Categories", "Equipment", "Rooms") if name not in workbook]
    if missing:
        raise WorkbookGenerationError(
            f"Not a data workbook template (missing {', '.join(missing)}). Download it from the app first."
        )
    sheets = {ws.title: _Sheet(ws) for ws in workbook.worksheets if ws.sheet_state == "visible"}

    def sheet(name: str) -> _Sheet:
        if name not in sheets:
            raise WorkbookGenerationError(f"The template has no '{name}' sheet.")
        return sheets[name]

    # Owner: must be a login the server listed in the Users sheet.
    owner = options.owner or None
    if owner is not None:
        logins = {str(login).casefold(): str(login) for login in sheet("Users").existing("User ID")}
        if owner.casefold() not in logins:
            listed = ", ".join(sorted(logins.values())[:10]) or "none"
            raise WorkbookGenerationError(
                f"No user '{owner}' in the template's Users sheet (listed: {listed}). Download the template from the "
                "server you will import into, or leave the owner out."
            )
        owner = logins[owner.casefold()]

    # Equipment categories are provisioned by the server: read them from the template.
    category_sheet = sheet("Equipment Categories")
    categories = [
        (str(name), str(key or name).lower(), None if detail in (None, "", "(none)") else str(detail))
        for name, key, detail in category_sheet.sheet.iter_rows(min_row=FIRST_DATA_ROW, max_col=3, values_only=True)
        if name
    ]
    if not categories:
        raise WorkbookGenerationError("The template lists no equipment categories; run provision_reference_data.")
    if options.categories:
        wanted = {name.casefold() for name in options.categories}
        unknown = wanted - {name.casefold() for name, _, _ in categories}
        if unknown:
            raise WorkbookGenerationError(f"Unknown categories: {', '.join(sorted(unknown))}.")
    equipment_categories = [c for c in categories if not options.categories or c[0].casefold() in wanted]
    if units * len(equipment_categories) > MAX_DATA_ROWS:
        raise WorkbookGenerationError(
            f"{units} units x {len(equipment_categories)} categories exceeds {MAX_DATA_ROWS} Equipment rows; "
            "lower --units or pick --categories."
        )
    codes = _short_codes(key for _, key, _ in categories)

    def at(values: tuple[Any, ...], i: int) -> Any:
        return values[i % len(values)]

    # --- Reference data -------------------------------------------------------------------------------------
    departments = [_tag(prefix, "DEPT", i + 1, width=width) for i in range(n)]
    # The template lists the server's departments: one with this prefix means the prefix was imported already,
    # and its asset tags (rooms, benches, equipment ...) exist.
    used = {str(v).casefold() for v in sheet("Departments").existing("Name")}
    if any(name.casefold() in used for name in departments):
        raise WorkbookGenerationError(
            f"The server already has data with prefix '{prefix}' (e.g. {departments[0]}); choose another --prefix."
        )
    groups = [_tag(prefix, "GRP", i + 1, width=width) for i in range(n)]
    for i in range(n):
        sheet("Departments").add(
            {"Name": departments[i], "Description": f"{at(TEAMS, i)} department {i + 1}", "Active": "Yes"}
        )
    for i in range(n):
        sheet("Groups").add(
            {
                "Name": groups[i],
                "Department": departments[i],
                "Description": f"{at(TEAMS, i)} team {i + 1}",
                "Active": "Yes",
            }
        )
    # Countries and cities the template already lists exist on the server: they are reused, not added again.
    geography = GEOGRAPHY[: min(n, len(GEOGRAPHY))]
    known_codes = {str(v).casefold() for v in sheet("Countries").existing("Code")}
    known_cities = {str(v).casefold() for v in sheet("Cities").existing("City")}
    for code, country, _ in geography:
        if code.casefold() not in known_codes:
            sheet("Countries").add({"Code": code, "Name": country})
    for _, country, city in geography:
        if city.casefold() not in known_cities:
            sheet("Cities").add({"City": city, "Country": country})
    buildings = []
    for i in range(n):
        _, country, city = at(geography, i)
        name = _tag(prefix, "BLDG", i + 1, width=width)
        buildings.append((name, country, city))
        sheet("Buildings").add({"Building": name, "City": city, "Address": f"{100 + i} Innovation Park, {city}"})
    station_types = [f"{_tag(prefix, 'STT', i + 1, width=width)} {at(STATION_TYPES, i)}" for i in range(n)]
    for name in station_types:
        sheet("Station Types").add({"Name": name})
    bench_groups = [f"{_tag(prefix, 'BG', i + 1, width=width)} {at(BENCH_GROUPS, i)}" for i in range(n)]
    for name in bench_groups:
        sheet("Bench Groups").add({"Name": name, "Description": f"Benches for {name}", "Active": "Yes"})
    bench_types = [f"{_tag(prefix, 'BT', i + 1, width=width)} {at(BENCH_TYPES, i)}" for i in range(n)]
    for name in bench_types:
        sheet("Bench Types").add({"Name": name, "Description": f"Bench setup {name}", "Active": "Yes"})

    existing_diagonals = {float(v) for v in sheet("Screen Sizes").existing("Diagonal (inch)")}
    step = 0.5 if 10 + n * 0.5 < 999 else 0.1
    screen_sizes: list[str] = []
    diagonal = 10.0
    while len(screen_sizes) < n:
        if round(diagonal, 1) not in existing_diagonals:
            label = f'{diagonal:.1f}"'
            screen_sizes.append(label)
            sheet("Screen Sizes").add({"Label": label, "Diagonal (inch)": round(diagonal, 1)})
        diagonal += step
        if diagonal > 999.9:
            raise WorkbookGenerationError("No free screen-size diagonals left (max 999.9).")
    # Width x height must be unique: the common sizes first, then 16:9 sizes in 16 px steps.
    resolution_sheet = sheet("Resolutions")
    taken = set(zip(resolution_sheet.existing("Width (px)"), resolution_sheet.existing("Height (px)"), strict=False))
    sizes = [size for size in RESOLUTIONS if size not in taken]
    w = 1024
    while len(sizes) < n:
        size = (w, w * 9 // 16)
        if size not in taken and size not in sizes:
            sizes.append(size)
        w += 16
    resolutions = []
    for i in range(n):
        w, h = sizes[i]
        label = f"{_tag(prefix, 'RES', i + 1, width=width)} ({w}x{h})"
        resolutions.append(label)
        resolution_sheet.add({"Label": label, "Width (px)": w, "Height (px)": h})

    lookups = {
        "Interfaces": [f"{_tag(prefix, 'IF', i + 1, width=width)} {at(INTERFACES, i)}" for i in range(n)],
        "Materials": [f"{_tag(prefix, 'MAT', i + 1, width=width)} {at(MATERIALS, i)}" for i in range(n)],
        "Network Protocols": [f"{prefix}{i + 1:0{width}d}-{at(PROTOCOLS, i)}"[:25] for i in range(n)],
        "Customers": [f"{_tag(prefix, 'CUST', i + 1, width=width)} OEM Partner" for i in range(n)],
        "Characteristics": [f"{_tag(prefix, 'CHAR', i + 1, width=width)} {at(CHARACTERISTICS, i)}" for i in range(n)],
        "Technical Users": [f"{prefix.lower()}tech{i + 1:0{width}d}" for i in range(n)],
    }
    lookup_sheet = sheet("Lookups")
    for i in range(n):
        lookup_sheet.add({header: values[i] for header, values in lookups.items()})

    # Kinds, types, manufacturers and product models: at least one per category.
    count = max(n, len(categories))
    kinds: list[dict[str, Any]] = []
    per_category: dict[str, int] = {}
    for j in range(count):
        cat_name, cat_key, _ = categories[j % len(categories)]
        k = per_category.get(cat_key, 0)
        per_category[cat_key] = k + 1
        base, size = at(KINDS.get(cat_key, (GENERIC_KIND,)), k)
        kind = f"{prefix} {cat_name} {base} {j + 1:0{width}d}"
        maker_categories = list(dict.fromkeys(categories[(j + d) % len(categories)][0] for d in range(3)))
        maker = f"{prefix} {at(BRANDS, j)} {j + 1:0{width}d}"
        kinds.append(
            {
                "category": cat_name,
                "key": cat_key,
                "kind": kind,
                "type": f"{kind} Std",
                "maker": maker,
                "maker_categories": maker_categories,
                "model": f"{_tag(prefix, 'MDL', j + 1, width=width)}-{codes[cat_key]}",
                "size": size,
                "power": None if cat_key in NO_POWER else rng.choice((50, 90, 130, 210, 330, 450)),
                "weight": round(rng.uniform(0.5, 25), 2),
            }
        )
    for k in kinds:
        sheet("Equipment Kinds").add({"Category": k["category"], "Name": k["kind"], "Active": "Yes"})
    for k in kinds:
        sheet("Equipment Types").add(
            {"Category": k["category"], "Kind": k["kind"], "Name": k["type"], "Active": "Yes"}
        )
    for k in kinds:
        values = {"Name": k["maker"], "Active": "Yes"}
        values.update({f"Category {i + 1}": name for i, name in enumerate(k["maker_categories"])})
        sheet("Manufacturers").add(values)
    for k in kinds:
        w, d, h = k["size"]
        sheet("Product Models").add(
            {
                "Manufacturer": k["maker"],
                "Kind": k["kind"],
                "Equipment Type": k["type"],
                "Model Name": k["model"],
                "Active": "Yes",
                "Default Power Draw (W)": k["power"],
                "Default Weight (kg)": k["weight"],
                "Width (mm)": w,
                "Depth (mm)": d,
                "Height (mm)": h,
                "Size Source (URL)": f"{URL_BASE}/datasheets/{k['model'].lower()}",
            }
        )

    # --- Spaces: one room, one station, one station slot and one bench per row --------------------------------
    rooms, stations, benches = [], [], []
    for i in range(n):
        building, country, city = buildings[i]
        room = _tag(prefix, "RM", i + 1, width=width)
        rooms.append(room)
        sheet("Rooms").add(
            {
                "Asset Tag": room,
                "Name": f"Lab Room {i + 1:0{width}d}",
                "Short Label": f"R{i + 1:0{width}d}",
                "Department": departments[i],
                "Group": groups[i],
                "Owner ID": owner,
                "Country": country,
                "City": city,
                "Building": building,
                "Floor": str(i % 10 + 1),
                "Length (m)": 10 + (i % 10) * 1.5,
                "Width (m)": 6 + i % 4,
                "Usable Height (m)": 2.8,
                "Grid Rows": 2,
                "Grid Columns": 2,
                "Floor Plan Revision": f"rev-{i % 5 + 1}.0",
                "Floor Plan Link": f"{URL_BASE}/floor-plans/{room.lower()}",
                "Map Link": f"{URL_BASE}/maps/{room.lower()}",
                "Max Occupancy (people)": 8 + i % 4,
                "Power Capacity (W)": 20000 + (i % 5) * 5000,
                "Cooling Capacity (W)": 15000 + (i % 5) * 3000,
                "Network Ports": 24 + (i % 4) * 12,
                "Utilities": "230V, ethernet=24, compressed_air=6bar",
                "Lifecycle": "In service",
                "Access": "Restricted" if i % 10 == 9 else "Open",
                "Condition": "Operational",
                "Remarks": f"Sample lab room {i + 1}",
            }
        )
    for i in range(n):
        station = _tag(prefix, "ST", i + 1, width=width)
        stations.append(station)
        sheet("Stations").add(
            {
                "Asset Tag": station,
                "Name": f"Test Station {i + 1:0{width}d}",
                "Short Label": f"S{i + 1:0{width}d}",
                "Department": departments[i],
                "Group": groups[i],
                "Owner ID": owner,
                "Station Type": station_types[i],
                "Room Asset Tag": rooms[i],
                "Room Slot Code": "R1C1",
                "Position X (mm)": 1000 + (i % 5) * 200,
                "Position Y (mm)": 1500 + (i % 4) * 250,
                "Position Z (mm)": 0,
                "Height (mm)": 2000,
                "Width (mm)": 1200,
                "Depth (mm)": 1000,
                "Rotation (degrees)": (i % 4) * 90,
                "Max Load (kg)": 500,
                "Bench Capacity": 2,
                "Max Users": 4,
                "Usable Surface (mm²)": 1200000,
                "Power Capacity (W)": 5000,
                "Power Reserved (W)": 1000,
                "Cooling Capacity (W)": 4000,
                "Network Ports": 16,
                "Utilities": "230V, ethernet=8",
                "Safety Class": "Class I",
                "Lifecycle": "In service",
                "Access": "Open",
                "Condition": "Operational",
                "Remarks": f"Sample station {i + 1}",
            }
        )
    for i in range(n):
        sheet("Station Slots").add(
            {
                "Station Asset Tag": stations[i],
                "Position No.": 0,
                "Slot Code": "SLOT-1",
                "Label": f"Primary shelf {i + 1}",
                "Status": "In service",
                "Width (mm)": 1100,
                "Depth (mm)": 900,
                "Height (mm)": 800,
                "Max Load (kg)": 200,
                "Power Capacity (W)": 3000,
                "Network Ports": 8,
                "Utilities": "230V, ethernet=4",
                "Compatible Bench Type 1": bench_types[i],
                "Compatible Bench Type 2": bench_types[(i + 1) % n] if n > 1 else None,
            }
        )
    for i in range(n):
        bench = _tag(prefix, "BN", i + 1, width=width)
        benches.append(bench)
        sheet("Benches").add(
            {
                "Asset Tag": bench,
                "Name": f"Test Bench {i + 1:0{width}d}",
                "Group": groups[i],
                "Owner ID": owner,
                "Bench Group": bench_groups[i],
                "Bench Type": bench_types[i],
                "Description": f"Validation bench {i + 1} ({bench_groups[i]})",
                "Documentation Link": f"{URL_BASE}/docs/{bench.lower()}",
                "Station Asset Tag": stations[i],
                "Station Slot Code": "SLOT-1",
                "Lifecycle": "In service",
                "Condition": "Operational",
                "Criticality": at(CRITICALITY, i),
                "Requested Power (W)": 1500,
                "Requested Load (kg)": 80,
                "Requested Cooling (W)": 1200,
                "Required Utilities": "230V, ethernet=2",
                "Commissioning Date": f"2026-{i % 12 + 1:02d}-{i % 28 + 1:02d}",
                "Remarks": f"Sample bench {i + 1}",
            }
        )

    # --- Equipment: ``units`` per category; the first units of the first category stand on the benches ---------
    kinds_by_category: dict[str, list[dict[str, Any]]] = {}
    for k in kinds:
        kinds_by_category.setdefault(k["key"], []).append(k)
    placed_key = next((key for _, key, _ in equipment_categories if key == "computing"), None)
    if placed_key is None and equipment_categories:
        placed_key = equipment_categories[0][1]
    skus: dict[str, list[str]] = {}
    placements = 0
    detail_writers = _detail_writers(lookups, screen_sizes, resolutions, rng)
    for cat_name, cat_key, detail in equipment_categories:
        code = codes[cat_key]
        for u in range(units):
            k = kinds_by_category[cat_key][u % len(kinds_by_category[cat_key])]
            sku = _tag(prefix, "EQ", code, u + 1, width=width)
            on_bench = cat_key == placed_key and u < n
            sheet("Equipment").add(
                {
                    "Asset Tag": sku,
                    "Name": f"{cat_name} Unit {u + 1:0{width}d}",
                    "Category": cat_name,
                    "Kind": k["kind"],
                    "Type": k["type"],
                    "Manufacturer": k["maker"],
                    "Product Model": k["model"],
                    "Serial Number": f"SN-{prefix}-{code}-{u + 1:05d}",
                    "Firmware Version": None if cat_key in NO_FIRMWARE else f"v{u % 5 + 1}.{u % 3}.0",
                    "LOG Label": _tag("LOG", prefix, code, u + 1, width=width),
                    "Department": departments[u % n],
                    "Group": groups[u % n],
                    "Owner ID": owner,
                    "Lifecycle": "In service",
                    "Condition": "Operational",
                    "Storage Room": None if on_bench else rooms[u % n],
                    "Replacement Date": f"{2027 + u % 3}-Q{u % 4 + 1}",
                    "Warranty Until": f"2029-{u % 12 + 1:02d}-15",
                    "Power Draw (W)": k["power"],
                    "Weight (kg)": k["weight"],
                    "Calibration Required": "Yes" if cat_key == "instrument" else "No",
                    "Details": f"Sample {cat_name.lower()} unit {u + 1} ({k['model']})",
                }
            )
            if detail and detail in sheets:
                target = sheets[detail]
                values = {"Asset Tag": sku}
                for header in target.columns:
                    writer = detail_writers.get(re.sub(r"\s+\d+$", "", header))
                    if writer is not None and header != "Asset Tag":
                        values[header] = writer(header, u, k)
                target.add(values)
            if on_bench:
                sheet("Bench Placements").add(
                    {"Bench Asset Tag": benches[u], "Equipment Asset Tag": sku, "Role": "host", "Position No.": 1}
                )
                placements += 1
            skus.setdefault(cat_key, []).append(sku)

    # --- Connections: each unit on a bench with the same-numbered unit of these categories ----------------------
    if placed_key is not None and "Connections" in sheets:
        for u, host in enumerate(skus[placed_key][:placements]):
            for cat_key, label, host_port, other_port in CONNECTIONS:
                if cat_key == placed_key or u >= len(skus.get(cat_key, ())):
                    continue
                ends = [(host, host_port), (skus[cat_key][u], other_port)]
                if cat_key in FEEDS_THE_HOST:
                    ends.reverse()
                (source, source_port), (target, target_port) = ends
                sheet("Connections").add(
                    {
                        "From Asset Tag": source,
                        "To Asset Tag": target,
                        "Type": label,
                        "From Port": source_port,
                        "To Port": target_port,
                        "Cable Label": _tag(prefix, "CBL", codes[cat_key], u + 1, width=width),
                    }
                )

    output = io.BytesIO()
    workbook.save(output)
    written = {name: s.written for name, s in sheets.items() if s.written}
    return output.getvalue(), Summary(rows_per_sheet=written, owner=owner)


def _detail_writers(
    lookups: dict[str, list[str]],
    screen_sizes: list[str],
    resolutions: list[str],
    rng: random.Random,
) -> dict[str, Callable[[str, int, dict[str, Any]], Any]]:
    """Value for a detail-sheet column (numbered columns share one writer), by header without its number."""

    def numbered(values: list[str], filled: int) -> Callable[[str, int, dict[str, Any]], Any]:
        def write(header: str, u: int, _k: dict[str, Any]) -> Any:
            number = int(header.rsplit(" ", 1)[1]) if header[-1].isdigit() else 1
            return values[(u + number - 1) % len(values)] if number <= filled else None

        return write

    def mac(u: int, block: int) -> str:
        return f"02:1A:2B:{block:02X}:{(u >> 8) & 0xFF:02X}:{u & 0xFF:02X}"

    return {
        "Hostname": lambda _h, u, k: f"{k['model'].lower()}-{u + 1}.lab.local",
        "MAC Address": lambda _h, u, k: mac(u, 1 if k["key"] == "computing" else 2),
        "Technical User": lambda _h, u, _k: lookups["Technical Users"][u % len(lookups["Technical Users"])],
        "Screen Size": lambda _h, u, _k: screen_sizes[u % len(screen_sizes)],
        "Resolution": lambda _h, u, _k: resolutions[u % len(resolutions)],
        "Interface": numbered(lookups["Interfaces"], 2),
        "Channels": lambda _h, u, _k: u % 4 + 1,
        "Power Rating (W)": lambda _h, u, _k: (u % 6 + 1) * 150,
        "Network Protocol": lambda _h, u, _k: lookups["Network Protocols"][u % len(lookups["Network Protocols"])],
        "Customer": lambda _h, u, _k: lookups["Customers"][u % len(lookups["Customers"])],
        "Characteristic": numbered(lookups["Characteristics"], 2),
        "Length (mm)": lambda _h, _u, k: k["size"][0] + rng.randint(0, 9),
        "Width (mm)": lambda _h, _u, k: k["size"][1] + rng.randint(0, 9),
        "Height (mm)": lambda _h, _u, k: k["size"][2],
        "Material": lambda _h, u, _k: lookups["Materials"][u % len(lookups["Materials"])],
    }


__all__ = ["Options", "Summary", "WorkbookGenerationError", "generate"]
