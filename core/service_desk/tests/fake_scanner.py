"""Test double for ``SERVICE_DESK_ATTACHMENT_SCANNER``."""

from core.service_desk.contracts import AttachmentScanStatus


def always_clean(attachment):
    return AttachmentScanStatus.CLEAN
