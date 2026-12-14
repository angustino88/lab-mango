# Shared purchase orders and Excel export

Proposal for review · One purchase per workspace · Internal accounts first

## What the team would see

Open an order from Purchases or a saved link. Expand the existing detail drawer into a full page at a proposed /purchases/:id route. Both views use the same data and editing controls.

```text
PO-1042   Acme Labs   Draft   Saved                     [Share] [Export Excel]
Declared EUR 250.00    Lines EUR 240.00    Difference EUR 10.00
Description      Purpose       Priority    Qty   Unit    Price    Amount
Sample trays     Storage       High         12   box     20.00    240.00   Edit
+ Add line
```

Share opens a people picker with Viewer and Editor choices, current access, Remove and Copy link. Explain that the link requires sign-in and grants no access. Invitees find orders in Shared with me. Show effective access so removing an invitation never implies that independent finance access was revoked.

## What exists and what must change

- **High risk for sharing.** core/labs/features/base/access.py:47 and procurement/api/views.py:44 under core/labs/features use FINANCE_ACCESS for both reads and writes. Granting finance.manage for one invitation would expose other finance data. Draft writes also require a user. Preserve existing finance and API key contracts separately.
- **High risk for concurrent edits.** beauty/src/features/purchase/api.ts:92,148,171 falls back to a wildcard. core/labs/features/procurement/application/commands.py:139 accepts it without comparing versions. The commands already lock the draft and increment versions. Use those protections for collaboration.
- **Integration risk.** Follow core/labs/features/procurement/api/urls.py:19–43. The feature spec lists different paths. The frontend posts additions to /items, while /items/draft has a dedicated draft command. Route shared additions through the draft command.
- core/infrastructure/exports/excel.py:53 provides an openpyxl starting point. Verify typed cells and safe text handling before reusing the writer.

## Access design

Store one grant per (purchase, user) with role, grantor and timestamps. Restrict selection to eligible active internal accounts in the same organizational scope. Confirm the identity boundary before rollout. Keep an audit trail for grants, role changes, revocations, edits and exports. Only authorized finance managers manage grants. Existing orders start without grants.

| Action | Viewer | Editor | Finance manager |
|---|---|---|---|
| Read shared header, notes and lines | Yes | Yes | Yes |
| Add, change or delete draft lines | No | Yes | Yes |
| Change supplier, currency, declared total or other header fields | No | No | Draft only |
| Export order | No | Yes | Yes |
| Manage access | No | No | Yes |

Use dedicated user-only endpoints under /api/labs/purchases/{id}/workspace for GET, POST lines, PATCH/DELETE lines/{line_id}, GET/PUT/DELETE members/{user_id} (list via GET members), and GET export.xlsx. Add a paginated GET /api/labs/shared-purchases for discovery. Return capabilities and a limited projection. Exclude transactions, allocations, unrelated resources and member details from collaborator reads. Provide scoped priority options. Existing lifecycle and financial actions retain their own checks.

Check effective access on every request, scope line lookups to the parent and return 404 for inaccessible orders. Serialize revocation and writes under the same purchase lock and recheck permissions inside it. After draft exit, keep read/export permissions and reject edits. Clear cached data on access loss. Downloaded copies cannot be recalled.

## Two people editing

1. Refresh visible orders every 10 seconds and on focus. Show last sync and retry on disconnect. Keep unsaved fields and their original version separate from refreshed data.
2. Save each row explicitly. Require the original strong item ETag for change/delete and purchase ETag for header edits. Reject missing or wildcard preconditions on the new routes. Use separate item versions so edits to different rows succeed. Require the displayed currency on price writes. Deduplicate retried additions using a client request ID scoped to user and order.
3. On stale save (412), show saved and local values side by side. Offer discard or review and reapply against the new version. Never silently retry. If deleted, offer copy of local text. On status change disable editing and explain why. A line edit also advances the purchase version, so header saves may need review.
4. This supports concurrent row editing with delayed visibility. Live cursors and simultaneous typing in one field are deferred.

## Excel contract

Export one saved order across all lines regardless of screen filters. Disable export while local edits are pending. Send the displayed purchase version and reject a changed snapshot with a refresh prompt. Read header and lines consistently under the purchase lock, then render outside the transaction. Verify every included write path advances the version before relying on it. Use a private, no-store attachment named purchase-{id}-v{version}.xlsx.

- **Order** contains PO number as text, supplier, date, status, currency, notes, version, UTC export time, declared total, sum of line values and signed difference (declared minus sum). Keep both totals even when they differ.
- **Lines** contains line ID, description, purpose, priority, quantity, unit, unit price, currency, line value and notes. Sort by stable ID, freeze headers, enable filters and wrap notes.
- Use server decimal calculations, numeric money cells with two decimals and native dates. Force all user text to literal strings including leading equals signs. No macros, external links or hidden financial data. Warn that the file is a saved copy. No round-trip import.

## Delivery and verification

1. Start with deep links, strict version checks in the UI and Excel for existing finance users. Label Copy link as existing access only. Check a zero-line order, 500 draft lines, leading zeros, formula-like notes, non-ASCII text, mismatched totals and a concurrent save during export. Reopen the workbook and assert cell types and values.
2. Add grants and scoped endpoints behind a feature flag. Test with two real sessions editing different rows, the same row, deletion during editing and a lost add response. Verify no duplicate rows or lost updates.
3. Before enabling invitations, test direct URL, list, cross-order line IDs, export, downgrade, revocation during save and draft closure for each role. Verify legacy finance routes remain inaccessible to grant-only users. Require security, QA and owner review for the permission and schema changes.

Confirm before implementation whether external suppliers need access, whether internal notes and prices may be shared, and whether editors may download copies. If notes are confidential, omit them from both projection and workbook before enabling sharing.
