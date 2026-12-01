# This migration only created or changed models that are not part of the Machine QA module
# (a patient-list cache and a tutorial model). It is kept, empty, so later migrations still apply.

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('app', '0002_auto_20211123_1752'),
    ]

    operations = []
