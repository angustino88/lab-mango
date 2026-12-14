# Feature Specification: Procurement Management (`core/labs/features/procurement`)

## 1. Domain Overview & Purpose
The Procurement feature tracks commercial purchasing workflows, supplier relationships, purchase orders, line-item allocations to lab resources, and acquisition cash-flow events.

---

## 2. Data Models & Database Invariants

### 2.1 `core.labs.models.Purchase`
- **Fields:**
  - `supplier` (CharField(255)).
  - `purchase_order_number` (CharField(100), default="").
  - `purchase_date` (DateField).
  - `currency` (CharField(3), default="EUR").
  - `total_amount` (DecimalField, min 0.00).
  - `status`: Enum (`draft`, `ordered`, `received`, `cancelled`). Default `draft`.
  - `notes` (TextField).

### 2.2 `core.labs.models.PurchaseItem` & `PurchaseItemResource`
- **`PurchaseItem`**: `purchase` (FK `Purchase`, CASCADE), `description`, `quantity` (PositiveIntegerField), `unit_price` (DecimalField), `total_price` (DecimalField).
- **`PurchaseItemResource`**: Polymorphic generic relation linking line items to lab resources:
  - Restricted to: `("labs", "bench")`, `("labs", "equipment")`, `("labs", "license")`, `("labs", "station")`.
  - Allocation `POST` accepts stable `resource_kind` values `bench`, `equipment`, `license`, or `station`; legacy `resource_type_id` remains supported. At least one is required, and both supplied values must agree. Reads return `resource_kind`. There is no kind-discovery endpoint; the enum is published in OpenAPI.

### 2.3 `core.labs.models.PurchaseTransaction`
- Financial ledger entries: `purchase` (FK `Purchase`), `transaction_type` (`payment`, `refund`), `amount`, `transaction_date`.

---

## 3. API Endpoints & Transport Contracts

| Method & Path | View Class | Purpose & Contract |
|---|---|---|
| `GET /api/labs/procurement/purchases` | `PurchaseListCreateAPIView` | Filtered list of purchase orders. |
| `POST /api/labs/procurement/purchases` | `PurchaseListCreateAPIView` | Create purchase order. |
| `GET /api/labs/procurement/purchases/{id}` | `PurchaseDetailAPIView` | PO detail with line items and transactions. |
| `PATCH /api/labs/procurement/purchases/{id}` | `PurchaseDetailAPIView` | Update purchase order. |
| `POST /api/labs/procurement/purchases/{id}/items` | `PurchaseItemListCreateAPIView` | Add line items and resource allocations. |
| `POST /api/labs/procurement/purchases/{id}/transactions` | `PurchaseTransactionListCreateAPIView` | Record payment/refund. |

## Shared purchase orders

Finance managers open **Share & collaborate** from an order and enter an active Labs username. The recipient finds the order under **Shared with me**. Copying a link requires the recipient to have a grant or independent finance access. Managers can change or revoke grants from the sharing dialog.

| Role | Workspace access |
|---|---|
| Viewer | Read the order, line prices, notes, presence and recent activity |
| Editor | Viewer access plus draft line changes and Excel export |
| Finance manager | Editor access plus grant management and a link to finance details |

The workspace uses `GET /api/labs/shared-purchases` for discovery and `POST /api/labs/purchases/{purchase_id}/actions/workspace` for synchronization and actions. These routes require an active authenticated Labs user. The workspace does not expose transactions or resource allocations, and a grant provides no access to the finance endpoints.

The open page synchronizes every three seconds and reports active users seen in the last 30 seconds. Line edits and deletes compare the version from the editor's starting snapshot. A conflicting save lets the editor compare current and unsaved values before retrying. Adding a line compares the order version and advances it, which prevents a retry with the original version from inserting a second copy. The purchase row lock serializes changes, export snapshots and grant revocation.

Excel export returns the matching saved snapshot to the client for workbook generation. It includes an Order sheet and up to 500 lines on a Lines sheet. The UI disables export when the loaded lines are incomplete. The activity list includes the latest 25 recorded changes and export requests.
