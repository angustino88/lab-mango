# Last audit on resource responses

Rooms, stations, benches, equipment and licenses carry `last_audit` on their list and detail
responses: `{audited_at, result: {value, label}}` of the newest `ResourceAudit` for the resource's
`uid`, or `null` when it has never been audited.

- **Query:** `with_last_audit(queryset)` (or `**last_audit_subqueries()` inside an existing
  `annotate`) adds two correlated subqueries on `resource_audit_uid_latest_idx`. They run only for
  the rows a page returns, so list query counts do not change. The audit catalog uses the same
  subqueries.
- **Wire:** `LastAuditField` reads those annotations; a queryset that was not annotated returns
  `null`, so every list/detail query function of the five resources applies `with_last_audit`.
- **Access:** these endpoints already require lab-operations access, the same audience as the
  audit log, so no new data reaches a new role.
- **Freshness:** list responses are read-cached for 15 s per feature namespace; a new audit
  appears on the next uncached read.
