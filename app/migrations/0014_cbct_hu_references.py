"""
Add the clinic's reference HU values (from the cEdge DoseLab CBCT reports) to cEdge's CBCT
tolerance templates, as "HU reference: <insert>" rows. Max HU deviation is then measured
against these values for these inserts only, as DoseLab does.

The DoseLab CTP732 insert (50 HU) is left out: pylinac's CatPhan 604 analysis doesn't measure it.
Other machines keep pylinac's nominal values until reference rows are added to their templates.
"""
from django.db import migrations

REFERENCES = [("Air", -1000), ("PMP", -190), ("LDPE", -100), ("Polystyrene", -35), ("Acrylic", 130), ("Teflon", 945)]
TESTS = ("cbct_head", "cbct_pelvis", "cbct_pelvis_large")


def add(apps, schema_editor):
    Template = apps.get_model("app", "ToleranceTemplate")
    Item = apps.get_model("app", "ToleranceItem")
    for template in Template.objects.filter(machine__machine_name__iexact="cedge", test__in=TESTS):
        existing = {i.parameter.strip().lower() for i in Item.objects.filter(template=template)}
        order = max([i.order for i in Item.objects.filter(template=template)] or [0])
        for insert, hu in REFERENCES:
            name = f"HU reference: {insert}"
            if name.lower() in existing:
                continue
            order += 1
            Item.objects.create(template=template, order=order, parameter=name, unit="HU", baseline=hu,
                                warn=None, fail=None, enabled=False, display=True)


def remove(apps, schema_editor):
    Item = apps.get_model("app", "ToleranceItem")
    Item.objects.filter(template__machine__machine_name__iexact="cedge", template__test__in=TESTS,
                        parameter__in=[f"HU reference: {i}" for i, _ in REFERENCES]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("app", "0013_warning_status"),
    ]

    operations = [
        migrations.RunPython(add, remove),
    ]
