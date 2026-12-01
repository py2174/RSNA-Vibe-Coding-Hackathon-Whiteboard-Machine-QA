# This migration only created or changed models that are not part of the Machine QA module
# (a patient-list cache and a tutorial model). It is kept, empty, so later migrations still apply.

from django.db import migrations


class Migration(migrations.Migration):

    initial = True

    dependencies = [
    ]

    operations = []
