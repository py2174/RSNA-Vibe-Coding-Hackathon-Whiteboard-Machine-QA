"""Tolerance templates: the tests they apply to, and the standard sets (from DoseLab) to start new ones from."""

# Tests in a Monthly QA that can have a tolerance template.
TEST_CHOICES = [
    ("field_size", "Field size / flatness and symmetry"),
    ("picket_fence", "Picket fence (MLC strip test)"),
    ("drgs", "Dose rate and gantry speed"),
    ("drmlc", "MLC speed"),
    ("mv_imaging", "MV imaging"),
    ("kv_imaging", "kV imaging"),
    ("cbct_head", "CBCT Head"),
    ("cbct_pelvis", "CBCT Pelvis"),
    ("cbct_pelvis_large", "CBCT Pelvis Large"),
]
TEST_LABELS = dict(TEST_CHOICES)

# Which kind of standard set fits each test (DoseLab groups its tolerance sets this way).
TEST_KIND = {
    "field_size": "flatness", "picket_fence": "mlc_strip",
    "mv_imaging": "imaging", "kv_imaging": "imaging",
    "cbct_head": "cbct", "cbct_pelvis": "cbct", "cbct_pelvis_large": "cbct",
    "drgs": None, "drmlc": None,
}

# Item rows: (parameter, unit, baseline, warn, fail, enabled, display)
_IMAGING = ["Scaling discrepancy", "Spatial resolution", "Minimum uniformity", "Contrast", "CNR",
            "Positioning offsets"]
_IMAGING_UNITS = ["mm", "lp/mm", "%", "%", "", "mm"]


def _imaging(baseline, warn, fail):
    return [(p, u, b, w, f, True, True) for p, u, b, w, f in zip(_IMAGING, _IMAGING_UNITS, baseline, warn, fail)]


STANDARD_SETS = [
    {"name": "SNC MV-QA", "kind": "imaging", "atlas_id": 216,
     "items": _imaging([0, 0.5, 100, 2, 33, 0], [0.8, 0.1, 1, 0.5, 3, 0.8], [1, 0.2, 2, 1, 4, 1])},
    {"name": "SNC kV-QA", "kind": "imaging", "atlas_id": 215,
     "items": _imaging([0, 2, 100, 15, 60, 0], [0.8, 1, 1, 0.5, 2, 1], [1, 1.1, 2, 1, 5, 2])},
    {"name": "SNC MV-QA TrueBeam", "kind": "imaging", "atlas_id": 216,
     "items": _imaging([0, 0.5, 100, 1, 45, 0], [1, 0.1, 1, 0.5, 6, 1], [2, 0.2, 2, 1, 9, 2])},
    {"name": "SNC kV-QA Truebeam", "kind": "imaging", "atlas_id": 215,
     "items": _imaging([0, 2, 100, 14, 50, 0], [0.8, 1, 1, 0.5, 2, 1], [1, 1.1, 2, 1, 5, 2])},
    {"name": "SNC kV-QA Radixact", "kind": "imaging", "atlas_id": 215,
     "items": _imaging([0, 2, 99, 37.5, 60, 0], [0.8, 1, 1, 0.5, 2, 1], [1, 1.1, 2, 1, 5, 2])},
    {"name": "Flatness and symmetry - Default", "kind": "flatness", "atlas_id": 200, "items": [
        ("Flatness", "%", 2, 1.5, 2, False, True),
        ("Symmetry", "%", 0, 2, 3, False, True),
        ("Light/rad offset", "mm", 3, 1.5, 2, True, True),
        ("Difference from base profiles", "%", 0, 2, 3, False, True),
        ("Field size difference", "cm", 0, 0.15, 0.2, True, True),
        ("Minimum profile value", "%", 100, 2, 3, False, True),
        ("Maximum profile value", "%", 103, 2, 3, False, True),
        ("Penumbra width", "mm", 4, 2, 3, False, True),
    ]},
    {"name": "MLC strip test - TG142", "kind": "mlc_strip", "atlas_id": 203, "items": [
        ("Failing peaks", "%", 0, 0.3, 0.5, False, False),
        ("Maximum difference", "mm", 0, 0.5, 1, True, True),
        ("Standard deviation", "mm", 0, 0.2, 0.4, False, True),
        ("Interstrip ratio", "%", 30, 2, 3, False, False),
        ("Iso to strip distance", "mm", 0, 2, 3, False, False),
        ("Distance between lines", "mm", 20, 0.1, 0.2, False, True),
        ("Slope of lines", "°", 0, 0.2, 0.3, False, False),
        ("Default tolerance", "mm", 1, None, None, False, True),
    ]},
    {"name": "CT/CBCT - Default", "kind": "cbct", "atlas_id": 205, "items": [
        ("Scaling discrepancy", "mm", 0, 1, 2, True, True),
        ("Geometric distortion", "mm", 0, 0.8, 1, True, True),
        ("Spatial resolution", "lp/mm", 0.6, 0.1, 0.2, True, True),
        ("Overall uniformity", "%", 100, 6, 8, True, True),
        ("Minimum uniformity", "%", 100, 3, 4, True, True),
        ("Contrast", "%", 12, 0.5, 1, True, True),
        ("CNR", "", 9, 0.5, 1, True, True),
        ("Max HU deviation", "HU", 0, 20, 30, True, True),
        ("Slice width discrepancy", "mm", 0, 0.4, 0.5, True, True),
    ]},
]


def standard_description(std):
    return f"From DoseLab tolerance set '{std['name']}' (Atlas Mapping ID {std['atlas_id']})."


def item_dicts(items):
    keys = ("parameter", "unit", "baseline", "warn", "fail", "enabled", "display")
    return [dict(zip(keys, row)) for row in items]
