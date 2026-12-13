from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('planning', '0012_conversation_state'),
    ]

    operations = [
        migrations.AddField(
            model_name='planningsession',
            name='day_ends',
            field=models.JSONField(blank=True, default=dict, db_default={}),
        ),
    ]
