"""OpenAPI module configuration.

Module ownership is discovered from registered Django feature URL modules.

drf-spectacular discovers choices automatically. Explicit overrides below keep
published component names stable and resolve naming collisions. References
remain strings so settings can import this module before Django loads models.
"""

ENUM_NAME_OVERRIDES: dict[str, str | list[str]] = {
    # Pinned so a second "action" enum (agent commands) does not rename the monitoring one.
    "ActionEnum": "core.labs.models.monitoring.monitoring.MonitoringEventAction",
    "AgentCommandActionEnum": "core.agents.models.agent_command.AgentCommandAction",
    "AgentCommandReportStatusEnum": ["acked", "reboot_pending", "succeeded", "failed", "rejected_by_agent"],
    "AgentCommandShellEnum": ["cmd", "powershell"],
    "SoftwareNotReadyReasonEnum": "core.agents.models.software.SoftwareNotReadyReason",
    "AuditScopeKindEnum": "core.labs.models.auditing.audit_session.AuditScopeKind",
    "AuditSessionItemMembershipEnum": "core.labs.models.auditing.audit_session.AuditSessionItemMembership",
    "AuditSessionItemStatusEnum": "core.labs.models.auditing.audit_session.AuditSessionItemStatus",
    "AuditSessionStatusEnum": "core.labs.models.auditing.audit_session.AuditSessionStatus",
    "BookingStatusEnum": "core.labs.models.BookingStatus",
    "RequisitionCollaboratorRoleEnum": "core.labs.models.RequisitionCollaboratorRole",
    # The requisition item resource kinds; one stable name for the write field and the `{id, name, type}` read.
    "RequisitionItemResourceCreateResourceKindEnum": ["bench", "equipment", "license", "station"],
    "ComputingActivityStatusEnum": "core.labs.models.ComputingActivityStatus",
    "DcimLinkTypeEnum": "core.labs.models.DcimLinkType",
    "DcimNodeKindEnum": "core.labs.models.DcimNodeKind",
    # Downtime resource types (core.labs.features.downtime.application.targets.RESOURCE_MODELS).
    "DowntimeResourceTypeEnum": ["room", "station", "bench", "equipment"],
    # Downtime window state (core.labs.features.downtime.queries.STATES); keeps the agents StateEnum name.
    "DowntimeStateEnum": ["scheduled", "current", "ended", "cancelled"],
    "EquipmentConditionEnum": "core.labs.models.EquipmentCondition",
    # 5S audit (core/labs/features/five_s_audit): pinned so generic ``entry_mode``, ``decision`` and ``kind``
    # fields keep stable names and never rename another feature's enum.
    "FiveSEntryModeEnum": "core.labs.models.auditing.five_s.FiveSEntryMode",
    "FiveSPhotoUploadKindEnum": "core.labs.features.five_s_audit.api.serializers.FiveSPhotoUploadKind",
    "FiveSTargetTypeEnum": "core.labs.models.auditing.five_s.FiveSTargetKind",
    "FiveSReviewDecisionEnum": "core.labs.features.five_s_audit.api.serializers.FiveSReviewDecision",
    "FiveSAutoSourceEnum": "core.labs.models.auditing.five_s.FiveSAutoSource",
    "FiveSCadenceEnum": "core.labs.models.auditing.five_s.FiveSCadence",
    "FiveSFixKindEnum": "core.labs.models.auditing.five_s.FiveSFixKind",
    "FiveSFixStatusEnum": "core.labs.models.auditing.five_s.FiveSFixStatus",
    "FiveSPhotoRuleEnum": "core.labs.models.auditing.five_s.FiveSPhotoRule",
    "FiveSPillarEnum": "core.labs.models.auditing.five_s.FiveSPillar",
    "FiveSRedTagDecisionEnum": "core.labs.models.auditing.five_s.FiveSRedTagDecision",
    "EquipmentDisplayStatusEnum": "core.labs.models.EquipmentDisplayStatus",
    # Hardware ID kinds (equipment and agent observations): pinned so ``kind`` does not rename KindEnum.
    "EquipmentHardwareIdKindEnum": "core.labs.models.EquipmentHardwareIdKind",
    "EquipmentLifecycleStateEnum": "core.labs.models.EquipmentLifecycleState",
    # Telemetry target / install-location type (core.labs.models.telemetry.target.TelemetryTargetType). The same
    # choice set is published as ``type``, ``target_type`` and ``install_location_type``; pinned so it keeps one name.
    "InstallLocationTypeEnum": "core.labs.models.telemetry.target.TelemetryTargetType",
    "LicenseStatusEnum": "core.labs.models.LicenseStatus",
    # Service-desk ticket link ``link_type``: pinned so other ``link_type`` enums do not rename it.
    "LinkTypeEnum": "core.service_desk.contracts.LinkType.choices",
    # Downtime ``kind`` (planned / unplanned): pinned so other ``kind`` enums do not rename it.
    "KindEnum": "core.labs.models.resource.base.downtime.DowntimeKind",
    # Routing sync change-feed ``mode`` (core/routing/queries/selectors.py): pinned so the workbook import
    # ``mode`` field does not rename it.
    "ModeEnum": ["delta", "reset"],
    "RequisitionStatusEnum": "core.labs.models.procurement.requisition.RequisitionStatus",
    "ResourceAuditResultEnum": "core.labs.models.auditing.resource_audit.ResourceAudit.Result",
    # Service record ``kind``: pinned so the service desk's ``service_kind`` (same choices) does not rename it.
    "ServiceRecordCreateKindEnum": "core.labs.models.resource.base.service_record.ResourceServiceRecord.Kind",
    "ResourceTypeEnum": "core.service_desk.contracts.ResourceType.choices",
    # Routing sync change ``op`` (core/routing): pinned so the equipment match ``op`` does not rename it.
    "OpEnum": ["upsert", "delete"],
    # Equipment match requirement ``op``.
    "SpecRequirementOpEnum": "core.labs.features.equipment.api.matching.SPEC_REQUIREMENT_OPS",
    "SourceEnum": "core.service_desk.contracts.TicketSource.choices",
    # Agent identity state is distinct from downtime state.
    "StateEnum": "core.agents.models.agent_identity.AgentIdentity.State",
    "StationSlotStatusEnum": "core.labs.models.resource.location.station_slot.StationSlotStatus",
    "SystemStateEnum": "core.service_desk.contracts.SystemState.choices",
    "TicketTypeEnum": "core.service_desk.contracts.TicketType.choices",
    "UrgencyEnum": "core.service_desk.contracts.Urgency.choices",
    # Workbook import upload ``mode`` (workbook_import/contracts.py MODES): pinned so it does not take the
    # routing-sync ``ModeEnum`` name.
    "WorkbookImportModeEnum": "core.labs.features.workbook_import.contracts.MODE_CHOICES",
}
