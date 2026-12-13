from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("planning", "0013_day_ends")]

    # Repair databases that had already applied 0005–0013 before the defaults
    # were recorded in those migrations. Reversal keeps their declared defaults.
    operations = [
        migrations.RunSQL(
            """
            ALTER TABLE planning_planningsession
              ALTER COLUMN access_mode SET DEFAULT 'transit',
              ALTER COLUMN egress_mode SET DEFAULT 'transit',
              ALTER COLUMN return_access_mode SET DEFAULT 'transit',
              ALTER COLUMN return_egress_mode SET DEFAULT 'transit',
              ALTER COLUMN way_options SET DEFAULT '{}'::jsonb,
              ALTER COLUMN day_ways SET DEFAULT '{}'::jsonb,
              ALTER COLUMN talk_day SET DEFAULT '',
              ALTER COLUMN asked_topic SET DEFAULT '',
              ALTER COLUMN topic_notes SET DEFAULT '{}'::jsonb,
              ALTER COLUMN day_ends SET DEFAULT '{}'::jsonb
            """,
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
