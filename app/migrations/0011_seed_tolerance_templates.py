"""
Fill in tolerance templates from the DoseLab tolerance sets (screenshots in
the clinic's DoseLab tolerance tables), for the Monthly QA of these machines:

  cEdge                 SNC MV-QA, SNC kV-QA, flatness/symmetry Default, MLC strip TG142, CT/CBCT Default x3
  MTrueBeam             SNC MV-QA TrueBeam, SNC kV-QA Truebeam, and the same flatness, MLC strip and CBCT sets
  Radixact, SLC-Radixact  SNC kV-QA Radixact

Existing templates are never changed. The values are copied here (not imported) so this
migration always creates the same data.
"""
from django.db import migrations

_IMG = [("Scaling discrepancy", "mm"), ("Spatial resolution", "lp/mm"), ("Minimum uniformity", "%"),
        ("Contrast", "%"), ("CNR", ""), ("Positioning offsets", "mm")]


def _imaging(baseline, warn, fail):
    return [(p, u, b, w, f, True, True) for (p, u), b, w, f in zip(_IMG, baseline, warn, fail)]


SETS = {
    "SNC MV-QA": (216, _imaging([0, 0.5, 100, 2, 33, 0], [0.8, 0.1, 1, 0.5, 3, 0.8], [1, 0.2, 2, 1, 4, 1])),
    "SNC kV-QA": (215, _imaging([0, 2, 100, 15, 60, 0], [0.8, 1, 1, 0.5, 2, 1], [1, 1.1, 2, 1, 5, 2])),
    "SNC MV-QA TrueBeam": (216, _imaging([0, 0.5, 100, 1, 45, 0], [1, 0.1, 1, 0.5, 6, 1], [2, 0.2, 2, 1, 9, 2])),
    "SNC kV-QA Truebeam": (215, _imaging([0, 2, 100, 14, 50, 0], [0.8, 1, 1, 0.5, 2, 1], [1, 1.1, 2, 1, 5, 2])),
    "SNC kV-QA Radixact": (215, _imaging([0, 2, 99, 37.5, 60, 0], [0.8, 1, 1, 0.5, 2, 1], [1, 1.1, 2, 1, 5, 2])),
    "Flatness and symmetry - Default": (200, [
        ("Flatness", "%", 2, 1.5, 2, False, True),
        ("Symmetry", "%", 0, 2, 3, False, True),
        ("Light/rad offset", "mm", 3, 1.5, 2, True, True),
        ("Difference from base profiles", "%", 0, 2, 3, False, True),
        ("Field size difference", "cm", 0, 0.15, 0.2, True, True),
        ("Minimum profile value", "%", 100, 2, 3, False, True),
        ("Maximum profile value", "%", 103, 2, 3, False, True),
        ("Penumbra width", "mm", 4, 2, 3, False, True),
    ]),
    "MLC strip test - TG142": (203, [
        ("Failing peaks", "%", 0, 0.3, 0.5, False, False),
        ("Maximum difference", "mm", 0, 0.5, 1, True, True),
        ("Standard deviation", "mm", 0, 0.2, 0.4, False, True),
        ("Interstrip ratio", "%", 30, 2, 3, False, False),
        ("Iso to strip distance", "mm", 0, 2, 3, False, False),
        ("Distance between lines", "mm", 20, 0.1, 0.2, False, True),
        ("Slope of lines", "°", 0, 0.2, 0.3, False, False),
        ("Default tolerance", "mm", 1, None, None, False, True),
    ]),
    "CT/CBCT - Default": (205, [
        ("Scaling discrepancy", "mm", 0, 1, 2, True, True),
        ("Geometric distortion", "mm", 0, 0.8, 1, True, True),
        ("Spatial resolution", "lp/mm", 0.6, 0.1, 0.2, True, True),
        ("Overall uniformity", "%", 100, 6, 8, True, True),
        ("Minimum uniformity", "%", 100, 3, 4, True, True),
        ("Contrast", "%", 12, 0.5, 1, True, True),
        ("CNR", "", 9, 0.5, 1, True, True),
        ("Max HU deviation", "HU", 0, 20, 30, True, True),
        ("Slice width discrepancy", "mm", 0, 0.4, 0.5, True, True),
    ]),
}

_LINAC_COMMON = {
    "field_size": "Flatness and symmetry - Default",
    "picket_fence": "MLC strip test - TG142",
    "cbct_head": "CT/CBCT - Default",
    "cbct_pelvis": "CT/CBCT - Default",
    "cbct_pelvis_large": "CT/CBCT - Default",
}

# machine name (case-insensitive) -> {test: set name}
MACHINES = {
    "cedge": {"mv_imaging": "SNC MV-QA", "kv_imaging": "SNC kV-QA", **_LINAC_COMMON},
    "mtruebeam": {"mv_imaging": "SNC MV-QA TrueBeam", "kv_imaging": "SNC kV-QA Truebeam", **_LINAC_COMMON},
    "radixact": {"kv_imaging": "SNC kV-QA Radixact"},
    "slc-radixact": {"kv_imaging": "SNC kV-QA Radixact"},
}

SEED_NOTE = "From DoseLab tolerance set"


def seed(apps, schema_editor):
    Machine = apps.get_model("app", "Machine")
    QAType = apps.get_model("app", "QAType")
    Template = apps.get_model("app", "ToleranceTemplate")
    Item = apps.get_model("app", "ToleranceItem")
    for machine in Machine.objects.all():
        plan = MACHINES.get(machine.machine_name.strip().lower())
        if not plan:
            continue
        for qatype in QAType.objects.filter(machine=machine, qatype_name__icontains="monthly"):
            for test, set_name in plan.items():
                if Template.objects.filter(machine=machine, qatype=qatype, test=test).exists():
                    continue
                atlas_id, rows = SETS[set_name]
                template = Template.objects.create(
                    machine=machine, qatype=qatype, test=test, name=set_name,
                    description=f"{SEED_NOTE} '{set_name}' (Atlas Mapping ID {atlas_id}).")
                Item.objects.bulk_create([
                    Item(template=template, order=n, parameter=p, unit=u, baseline=b, warn=w, fail=f,
                         enabled=e, display=d)
                    for n, (p, u, b, w, f, e, d) in enumerate(rows, start=1)])


def unseed(apps, schema_editor):
    # Remove only templates this migration created and nobody has edited since.
    Template = apps.get_model("app", "ToleranceTemplate")
    Template.objects.filter(updated_by__isnull=True, description__startswith=SEED_NOTE).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("app", "0010_tolerance_templates"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
