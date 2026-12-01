from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('app', '0014_cbct_hu_references'),
    ]

    operations = [
        migrations.AddField(
            model_name='finalizedreport',
            name='comments',
            field=models.TextField(blank=True, help_text='Comments shown on the first page of the report.'),
        ),
    ]
