from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("parladata", "0103_legislationconsideration_timestamp_manual_and_more")]

    operations = [
        migrations.AddField(
            model_name="session",
            name="minutes_attendance",
            field=models.JSONField(
                blank=True, null=True, verbose_name="attendance as recorded in minutes"
            ),
        ),
    ]
