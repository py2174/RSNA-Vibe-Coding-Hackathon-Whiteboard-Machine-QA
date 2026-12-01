from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('app', '0015_finalizedreport_comments'),
    ]

    operations = [
        migrations.AddField(
            model_name='finalizedreport',
            name='cover_data',
            field=models.JSONField(blank=True, default=dict, editable=False,
                                   help_text='What the first page shows, so it can be redrawn on approval.'),
        ),
    ]
