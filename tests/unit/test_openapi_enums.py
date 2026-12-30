"""Regression coverage for the settings-level OpenAPI enum registry."""

from django.conf import settings
from drf_spectacular.plumbing import load_enum_name_overrides

from config.openapi import ENUM_NAME_OVERRIDES


def test_settings_use_the_shared_enum_registry() -> None:
    assert settings.SPECTACULAR_SETTINGS["ENUM_NAME_OVERRIDES"] is ENUM_NAME_OVERRIDES


def test_enum_registry_preserves_existing_names_and_choice_hashes() -> None:
    # These hashes capture the choice values and labels. A broken import path,
    # duplicate choice set, or renamed enum must fail this test.
    assert (
        load_enum_name_overrides()
        == {
            "cda5526802170f41": "ActionEnum",  # monitoring event action; pinned when agent commands added a second `action`
            "f6e4694cafd8b14d": "AgentCommandActionEnum",  # restart, shutdown, logoff, lock, restart_agent, ...
            "20af347fa820c1e9": "SoftwareNotReadyReasonEnum",  # chocolatey_missing, tls_not_verified, ...
            "253ec32237c7703b": "AgentCommandReportStatusEnum",  # acked, reboot_pending, succeeded, failed, rejected_by_agent
            "625027852f258576": "AgentCommandShellEnum",  # cmd, powershell (run_command)
            "c3b949c1cf9f0405": "AuditScopeKindEnum",
            "b0cc9ff316268127": "AuditSessionItemMembershipEnum",
            "8370d3fadbc40665": "AuditSessionItemStatusEnum",
            "36d5cb1ee4c0ed5c": "AuditSessionStatusEnum",
            "39d29be5c7b9d988": "BookingStatusEnum",
            "b0a8218aeff7f4b7": "ComputingActivityStatusEnum",
            "5bf7e65c894126b4": "DcimLinkTypeEnum",  # power, fiber, copper, cooling
            "974a8c1b2bcf5415": "DcimNodeKindEnum",  # ups, pdu, busway, crac, crah, ... in_row_cooler, leak_sensor
            "6ad861436ae881f9": "DowntimeResourceTypeEnum",
            "e220e692b2cc64ba": "DowntimeStateEnum",
            "7a6b331729276340": "EquipmentConditionEnum",
            "b7d056b64c1fe0f4": "EquipmentDisplayStatusEnum",
            "df98579bcd6ad520": "EquipmentHardwareIdKindEnum",  # pnp_id, vector_device
            "21abcf9aa8c290a6": "EquipmentLifecycleStateEnum",
            "53711f19ff042a4d": "FiveSAutoSourceEnum",  # 5S check hint source: none .. trend
            "454afdc07b03a222": "FiveSCadenceEnum",  # 5S schedule: weekly .. every_2_months
            "69eb22e759eae9bc": "FiveSEntryModeEnum",  # 5S audit: live, paper
            "9f5bf18fb61e3045": "FiveSFixKindEnum",  # 5S fix: fix, red_tag
            "64fd7c37a7bd26d0": "FiveSFixStatusEnum",  # 5S fix: open, done, verified, cancelled
            "db52e4b167efa510": "FiveSPhotoRuleEnum",  # 5S check photo rule: never, on_low, always
            "cd2282c816c83b0f": "FiveSPhotoUploadKindEnum",  # 5S photo upload: overview, before, general, after
            "1ed9321193f96e07": "FiveSPillarEnum",  # 5S pillars: sort .. sustain
            "a039ff5888f69486": "FiveSRedTagDecisionEnum",  # 5S red tag: dispose, move, keep, return_to_owner
            "474f0057adf5d99c": "FiveSReviewDecisionEnum",  # 5S review: approve, return
            "9fb82cba609b0f89": "FiveSTargetTypeEnum",  # 5S target: room, station, bench
            "e730152b58b8fe8b": "InstallLocationTypeEnum",  # telemetry target: room, station, bench, equipment
            "9bee396392663d06": "KindEnum",  # downtime: planned, unplanned (kept as before)
            "c23a21501f38221e": "LicenseStatusEnum",
            "a05ce7d616071a8e": "LinkTypeEnum",  # service-desk ticket link: relates_to..caused_by (kept as before)
            "ff5970c909e77bf2": "ModeEnum",  # routing sync: delta, reset
            "3fe8f10cd5e5cd70": "OpEnum",  # routing sync change op: upsert, delete
            "1c69976e95ab1399": "RequisitionCollaboratorRoleEnum",  # editor, viewer
            "97a4e000e0a9174d": "RequisitionItemResourceCreateResourceKindEnum",  # bench, equipment, license, station
            "78b67d9b17c01d9e": "RequisitionStatusEnum",  # draft, submitted (sent to company), ordered, received, returned, cancelled
            "5e6901926c14a85f": "ResourceAuditResultEnum",  # PASS, FAIL, MISSING, NOT_ASSESSED
            "3d3b763dccf05b05": "ServiceRecordCreateKindEnum",  # calibration, inspection, maintenance, safety_test (kept)
            "241789807f273812": "ResourceTypeEnum",
            "36424dd3c434b095": "SourceEnum",
            "37b72c7090c531d2": "SpecRequirementOpEnum",  # equipment match: eq, neq, gte, lte, between, in, contains
            "bd28f179d97080db": "StateEnum",
            "e6f53645e41eca98": "StationSlotStatusEnum",  # in_service, out_of_service, retired (RS1)
            "1800d01ae51a5646": "SystemStateEnum",
            "d34992e1690d5c7e": "TicketTypeEnum",  # incident..question + bug, feature_request, feedback
            "70d6cee90699d25a": "UrgencyEnum",
            "c7a20840aa49e3bc": "WorkbookImportModeEnum",  # create, upsert
        }
    )
