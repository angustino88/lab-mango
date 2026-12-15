import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("labs", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="RequisitionComment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("client_id", models.UUIDField()),
                ("item_id", models.PositiveBigIntegerField(null=True)),
                ("body", models.CharField(max_length=2000)),
                ("mentions", models.JSONField(default=list)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("author", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL,
                )),
                ("requisition", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE, related_name="comments", to="labs.requisition",
                )),
            ],
            options={
                "indexes": [models.Index(fields=["requisition", "-id"], name="rq_comment_recent")],
                "constraints": [
                    models.UniqueConstraint(fields=("requisition", "author", "client_id"), name="rq_comment_retry"),
                ],
            },
        ),
    ]
