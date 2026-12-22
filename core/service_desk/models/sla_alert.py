"""Early SLA warnings already sent."""

from django.db import models
from django.db.models import Q

from core.service_desk.contracts import SlaAlertStage, SlaClock


class TicketSlaAlert(models.Model):
    """One early warning per ticket, clock, stage and clock cycle (a reopened clock is a new cycle)."""

    ticket = models.ForeignKey("service_desk.Ticket", on_delete=models.CASCADE, related_name="sla_alerts")
    clock = models.CharField(max_length=12, choices=SlaClock.choices())
    stage = models.CharField(max_length=12, choices=SlaAlertStage.choices())
    cycle_started_at = models.DateTimeField(help_text="Origin of the clock the alert is about.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Ticket SLA Alert"
        verbose_name_plural = "Ticket SLA Alerts"
        constraints = [
            models.UniqueConstraint(
                fields=["ticket", "clock", "stage", "cycle_started_at"], name="sla_alert_once_per_cycle"
            ),
            models.CheckConstraint(condition=Q(clock__in=[c.value for c in SlaClock]), name="sla_alert_clock_valid"),
            models.CheckConstraint(
                condition=Q(stage__in=[s.value for s in SlaAlertStage]), name="sla_alert_stage_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.ticket_id} {self.clock} {self.stage}"
