"""
Monthly linac QA analysis with pylinac.

Finds the newest images for each test in a machine's image and CBCT folders,
runs the pylinac analysis, and writes one PDF report per test.

Images are matched to tests by the field name in the file name, for example
"RI.Edge_2024.FS-2-0-15-15-1_1-0.dcm" is a field size image. Edit
IMAGE_TESTS below if your plan uses different field names.
"""
from __future__ import annotations

import os
import threading
import traceback
import warnings
from dataclasses import dataclass, field
from datetime import datetime

import matplotlib

matplotlib.use("Agg")  # no screen on the server; must be set before pylinac loads pyplot

import pydicom  # noqa: E402
from pylinac import DRGS, DRMLC, CatPhan604, FieldAnalysis, PicketFence  # noqa: E402
from pylinac.picketfence import MLC  # noqa: E402
from pylinac.planar_imaging import SNCMV12510, SNCkV  # noqa: E402


class SNCMVQA(SNCMV12510):
    """SNC MV-QA (model 12510). Shorter name so the report title fits the page."""
    common_name = "SNC MV-QA"

# Text in the image file name (lower case) that identifies each test.
IMAGE_TESTS = {
    "field_size": ".fs-",
    "picket_fence": ".mlc-",
    "drgs": ".vmat-2-3-",
    "drmlc": ".vmat-2-4-",
    "mv_imaging": ".mv-",
    "kv_imaging": ".kv-",
}

# Tolerances. Field size follows TG-142 (jaw position +/- 2 mm). The rest are
# pylinac's defaults. Change them here to match your clinic.
FIELD_SIZE_TOL_MM = 2.0
PICKET_FENCE_TOL_MM = 0.5
VMAT_TOL_PERCENT = 1.5
CBCT_HU_TOL = 40
EDGE_MLC = MLC.HD_MILLENNIUM  # Edge / TrueBeam STx HD120 MLC

# Logo shown on every report page (replaces the pylinac logo); set in app/qa_reports.py.
from app.qa_reports import LOGO  # noqa: E402

PASS, REVIEW, WARNING, FAIL, ERROR = "Pass", "Review", "Warning", "Fail", "Error"
_SEVERITY = {PASS: 0, REVIEW: 1, WARNING: 2, FAIL: 3, ERROR: 4}

# ---------------------------------------------------------------- tolerance templates
# Template rows (by parameter name, case-insensitive) that pylinac measures the same way, so
# they are graded: within baseline +/- warn = Pass, up to +/- fail = Warning, beyond = Fail.
GRADED_ROWS = {
    "field": {"field size difference": "field_size_diff_cm", "flatness": "flatness",
              "symmetry": "symmetry", "penumbra width": "penumbra"},
    "mlc": {"maximum difference": "max_error", "failing peaks": "failing_pct",
            "distance between lines": "spacing"},
    "vmat": {"maximum deviation": "max_dev", "mean absolute deviation": "mean_dev"},
    "planar": {},
    "cbct": {"max hu deviation": "hu_dev", "slice width discrepancy": "slice_dev",
             "geometric distortion": "geo_dev", "scaling discrepancy": "scale_dev"},
}
# Rows pylinac measures differently from DoseLab (other ROIs or formulas), so DoseLab baselines
# don't apply: the pylinac value is shown but not graded. Re-baseline before grading them.
SHOWN_ONLY_ROWS = {
    # Positioning offsets: pylinac's phantom centre vs the image centre is not DoseLab's offset
    # (sample MV image: 4.14 mm here, 0.9 mm in DoseLab).
    "planar": {"spatial resolution": "mtf50", "contrast": "contrast", "cnr": "cnr", "minimum uniformity": "uniformity",
               "positioning offsets": "offset"},
    "cbct": {"spatial resolution": "mtf50", "contrast": None, "cnr": None, "overall uniformity": None,
             "minimum uniformity": None},
}


def _fmt(value):
    return f"{value:.3g}" if value is not None else "-"


def _grade(value, row):
    deviation = abs(value - (row["baseline"] or 0))
    if row["fail"] is not None and deviation > row["fail"] + 1e-9:
        return FAIL
    if row["warn"] is not None and deviation > row["warn"] + 1e-9:
        return WARNING
    return PASS


def _template_limit(template, parameter, which):
    """The warn or fail limit of an enabled template row, or None."""
    for row in (template or {}).get("items", []):
        if row["enabled"] and row["parameter"].strip().lower() == parameter and row[which] is not None:
            return row[which]
    return None


def _apply_template(kind, template, metrics):
    """Grade the measured metrics with the template. Returns (status, text)."""
    graded, shown = GRADED_ROWS[kind], SHOWN_ONLY_ROWS.get(kind, {})
    statuses, lines = [], []
    for row in template["items"]:
        name = row["parameter"].strip().lower()
        unit = f" {row['unit']}" if row["unit"] else ""
        key = graded.get(name)
        value = metrics.get(key) if key else None
        limits = f"baseline {_fmt(row['baseline'] or 0)} ±{_fmt(row['warn'])}/{_fmt(row['fail'])}"
        if value is not None and row["enabled"]:
            status = _grade(value, row)
            statuses.append(status)
            if row["display"] or status != PASS:
                lines.append(f"{row['parameter']} {_fmt(value)}{unit} ({limits}): {status}")
        elif value is not None:
            if row["display"]:
                lines.append(f"{row['parameter']} {_fmt(value)}{unit} (row not enabled, not graded)")
        elif name in shown:
            if row["enabled"] or row["display"]:
                measured = metrics.get(shown[name]) if shown[name] else None
                text = f" {_fmt(measured)}{unit}" if measured is not None else ""
                lines.append(f"{row['parameter']}{text} (not graded: pylinac measures this differently from DoseLab)")
        elif row["enabled"]:
            lines.append(f"{row['parameter']}: not measured by pylinac")
    status = max(statuses, key=_SEVERITY.__getitem__) if statuses else REVIEW
    header = f"Tolerance template '{template['name']}'" + ("" if statuses else " (no row could be graded; review)")
    return status, header + (": " + "; ".join(lines) if lines else "") + "."


NO_TEMPLATE = "No tolerance template for this machine and test; default limits used."

# CBCT templates can hold the clinic's reference HU per insert, as rows named
# "HU reference: <insert>" (baseline = expected HU). Names as in DoseLab or pylinac.
HU_REFERENCE_PREFIX = "hu reference:"
CATPHAN_INSERTS = {
    "air": "Air", "pmp": "PMP", "ldpe": "LDPE", "polystyrene": "Poly", "poly": "Poly", "acrylic": "Acrylic",
    "teflon": "Teflon", "delrin": "Delrin", "20% bone": "20% Bone", "50% bone": "50% Bone",
}


def _hu_references(template):
    """({pylinac insert name: expected HU}, [names not in the CatPhan 604 HU module]) from a CBCT template."""
    refs, unknown = {}, []
    for row in (template or {}).get("items", []):
        name = row["parameter"].strip().lower()
        if not name.startswith(HU_REFERENCE_PREFIX) or row["baseline"] is None:
            continue
        insert = name[len(HU_REFERENCE_PREFIX):].strip()
        if insert in CATPHAN_INSERTS:
            refs[CATPHAN_INSERTS[insert]] = row["baseline"]
        else:
            unknown.append(row["parameter"].split(":", 1)[1].strip())
    return refs, unknown

# matplotlib and pylinac are not thread-safe; run one QA at a time.
_RUN_LOCK = threading.Lock()


class QAFolderError(Exception):
    """A machine folder is missing or not set."""


@dataclass
class TestOutcome:
    name: str
    status: str
    summary: str
    images: list = field(default_factory=list)
    pdf_path: str | None = None           # cover page + analysis pages
    analysis_pdf_path: str | None = None  # pylinac's pages only


def overall_status(outcomes):
    if not outcomes:
        return ERROR
    return max((o.status for o in outcomes), key=_SEVERITY.__getitem__)


# ---------------------------------------------------------------- image lookup

@dataclass
class _Img:
    path: str
    when: datetime
    ds: pydicom.Dataset


def _acquired(ds, path):
    for d_tag, t_tag in (("AcquisitionDate", "AcquisitionTime"), ("ContentDate", "ContentTime")):
        d = str(ds.get(d_tag, "") or "")
        if len(d) == 8:
            t = (str(ds.get(t_tag, "") or "").split(".")[0] + "000000")[:6]
            try:
                return datetime.strptime(d + t, "%Y%m%d%H%M%S")
            except ValueError:
                pass
    return datetime.fromtimestamp(os.path.getmtime(path))


def _scan(folder):
    images = []
    for root, _dirs, files in os.walk(folder):
        for name in files:
            if not name.lower().endswith(".dcm"):
                continue
            path = os.path.join(root, name)
            try:
                ds = pydicom.dcmread(path, stop_before_pixels=True)
            except Exception:
                continue
            images.append(_Img(path, _acquired(ds, path), ds))
    return images


def _newest_day(images):
    if not images:
        return []
    day = max(i.when.date() for i in images)
    return sorted((i for i in images if i.when.date() == day), key=lambda i: i.when)


def _natural(value):
    """Sort "6X" before "10X"."""
    text = str(value)
    digits = "".join(c for c in text if c.isdigit())
    return (int(digits) if digits else float("inf"), text)


def _latest_per(images, key):
    by_key = {}
    for img in images:  # sorted oldest first, so the newest wins
        by_key[key(img)] = img
    return [by_key[k] for k in sorted(by_key, key=_natural)]


def _energy(img):
    # RTImageDescription starts like "6x [MV], 600 [MU/min]"
    return str(img.ds.get("RTImageDescription", "") or "").split("[")[0].strip().upper() or "?"


def _gantry(img):
    return int(round(float(img.ds.get("GantryAngle", 0) or 0) / 90.0) * 90) % 360


def _jaw_size_mm(ds):
    """Nominal field size (vertical=Y jaws, horizontal=X jaws) from the image header."""
    try:
        sizes = {}
        for dev in ds.ExposureSequence[0].BeamLimitingDeviceSequence:
            kind = dev.RTBeamLimitingDeviceType
            if kind in ("ASYMX", "X", "ASYMY", "Y"):
                pos = [float(v) for v in dev.LeafJawPositions]
                sizes[kind[-1]] = pos[1] - pos[0]
        return sizes.get("Y"), sizes.get("X")
    except (AttributeError, IndexError, KeyError, ValueError):
        return None, None


# ---------------------------------------------------------------- reports

_STATUS_COLOURS = {PASS: "#2dce89", REVIEW: "#11cdef", WARNING: "#fb6340", FAIL: "#f5365c", ERROR: "#172b4d"}


def _cover_page(path, title, metadata, outcomes, image_date=None):
    """One page with the run details and a wrapped table of test results."""
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    small = styles["BodyText"].clone("small", fontSize=8.5, leading=10.5)

    details = list(metadata.items())
    if image_date:
        details.append(("Images acquired", str(image_date)))
    from app.qa_reports import _now_text

    details.append(("Report created", _now_text()))

    story = []
    if LOGO:
        from reportlab.platypus import Image
        from reportlab.lib.utils import ImageReader

        w, h = ImageReader(LOGO).getSize()
        logo = Image(LOGO, width=5 * cm, height=5 * cm * h / w)
        logo.hAlign = "LEFT"
        story += [logo, Spacer(1, 0.3 * cm)]
    story += [Paragraph(escape(title), styles["Title"]), Spacer(1, 0.3 * cm)]
    info = Table([[Paragraph(f"<b>{escape(k)}</b>", body), Paragraph(escape(str(v)), body)] for k, v in details],
                 colWidths=[4 * cm, 13 * cm])
    info.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 2)]))
    story += [info, Spacer(1, 0.6 * cm)]

    rows = [[Paragraph("<b>Test</b>", body), Paragraph("<b>Result</b>", body), Paragraph("<b>Details</b>", body)]]
    style = [("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
             ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f6f9fc")),
             ("VALIGN", (0, 0), (-1, -1), "TOP")]
    for i, o in enumerate(outcomes, start=1):
        text = escape(o.summary)
        if o.images:
            text += f"<br/><font color='#8898aa'>Images: {escape(', '.join(o.images))}</font>"
        rows.append([Paragraph(escape(o.name), small),
                     Paragraph(f"<b>{escape(o.status)}</b>", small),
                     Paragraph(text, small)])
        style.append(("TEXTCOLOR", (1, i), (1, i), colors.HexColor(_STATUS_COLOURS.get(o.status, "#000000"))))
    table = Table(rows, colWidths=[3.8 * cm, 1.8 * cm, 11.4 * cm], repeatRows=1)
    table.setStyle(TableStyle(style))
    story.append(table)

    SimpleDocTemplate(path, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                      topMargin=1.8 * cm, bottomMargin=1.8 * cm, title=title).build(story)


def _write_report(path, title, metadata, outcomes, analysis_pdfs, image_date=None):
    """Cover page followed by the given pylinac PDFs."""
    from pypdf import PdfWriter

    cover = path + ".cover.pdf"
    _cover_page(cover, title, metadata, outcomes, image_date)
    writer = PdfWriter()
    try:
        for part in [cover] + [p for p in analysis_pdfs if p and os.path.exists(p)]:
            writer.append(part)
        with open(path, "wb") as fh:
            writer.write(fh)
    finally:
        writer.close()
        os.remove(cover)


def write_run_report(path, metadata, outcomes, image_date=None):
    """The full report for a run: a summary page for all tests, then every analysis."""
    _write_report(path, f"{metadata.get('QA type', 'QA')}: {overall_status(outcomes)}", metadata, outcomes,
                  [o.analysis_pdf_path for o in outcomes], image_date)


# ---------------------------------------------------------------- the tests

def _safe_name(text):
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in text).strip("_")


def _run(name, images, out_dir, metadata, work, image_names=None):
    """Run one test, catching any error so the other tests still run."""
    outcome = TestOutcome(name=name, status=ERROR, summary="",
                          images=image_names or [os.path.basename(i.path) for i in images])
    base = _safe_name(name)
    analysis_pdf = os.path.join(out_dir, "analysis", base + ".pdf")  # pylinac pages only
    os.makedirs(os.path.dirname(analysis_pdf), exist_ok=True)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            outcome.status, outcome.summary = work(analysis_pdf)
        if os.path.exists(analysis_pdf):
            outcome.analysis_pdf_path = analysis_pdf
    except Exception as exc:
        outcome.status = ERROR
        outcome.summary = f"Analysis failed: {exc}"
        traceback.print_exc()
    # The downloadable test report: our cover page, then pylinac's pages.
    try:
        pdf = os.path.join(out_dir, base + ".pdf")
        _write_report(pdf, f"{name}: {outcome.status}", metadata, [outcome], [outcome.analysis_pdf_path])
        outcome.pdf_path = pdf
    except Exception:
        traceback.print_exc()
    return outcome


def _missing(name, pattern):
    return TestOutcome(name=name, status=ERROR,
                       summary=f"No images found with '{pattern}' in the file name.")


def _field_size(img, template=None):
    def work(pdf):
        a = FieldAnalysis(img.path)
        a.analyze()
        r = a.results_data(as_dict=True)
        v, h = r["field_size_vertical_mm"], r["field_size_horizontal_mm"]
        pr = r["protocol_results"]
        exp_v, exp_h = _jaw_size_mm(img.ds)
        expected = f"expected {exp_v:.1f} x {exp_h:.1f} mm" if exp_v and exp_h else "expected size not in image header"
        summary = (f"Field size {v:.1f} x {h:.1f} mm (V x H; {expected}). "
                   f"Flatness V/H {pr['flatness_vertical']:.2f}/{pr['flatness_horizontal']:.2f}%, "
                   f"symmetry V/H {pr['symmetry_vertical']:.2f}/{pr['symmetry_horizontal']:.2f}%. ")
        if template:
            metrics = {
                "field_size_diff_cm": max(abs(v - exp_v), abs(h - exp_h)) / 10 if exp_v and exp_h else None,
                "flatness": max(abs(pr["flatness_vertical"]), abs(pr["flatness_horizontal"])),
                "symmetry": max(abs(pr["symmetry_vertical"]), abs(pr["symmetry_horizontal"])),
                "penumbra": max(r[f"{side}_penumbra_mm"] for side in ("top", "bottom", "left", "right")),
            }
            status, graded = _apply_template("field", template, metrics)
            summary += graded
        elif exp_v and exp_h:
            ok = abs(v - exp_v) <= FIELD_SIZE_TOL_MM and abs(h - exp_h) <= FIELD_SIZE_TOL_MM
            status = PASS if ok else FAIL
            summary += f"Field size tolerance +/-{FIELD_SIZE_TOL_MM:g} mm; flatness and symmetry not graded. {NO_TEMPLATE}"
        else:
            status = REVIEW
            summary += f"Review the field size. {NO_TEMPLATE}"
        a.publish_pdf(pdf, logo=LOGO)
        return status, summary
    return work


def _picket_fence(img, template=None):
    def work(pdf):
        fail = _template_limit(template, "maximum difference", "fail")
        warn = _template_limit(template, "maximum difference", "warn")
        tolerance = fail if fail else PICKET_FENCE_TOL_MM
        action = warn if warn and warn < tolerance else None
        a = PicketFence(img.path, mlc=EDGE_MLC)
        a.analyze(tolerance=tolerance, action_tolerance=action)
        r = a.results_data(as_dict=True)
        summary = (f"Max error {r['max_error_mm']:.2f} mm, median {r['absolute_median_error_mm']:.2f} mm, "
                   f"{r['percent_leaves_passing']:.1f}% of leaves within {tolerance:g} mm, "
                   f"{r['number_of_pickets']} pickets, spacing {r['mean_picket_spacing_mm']:.2f} mm. ")
        if template:
            metrics = {"max_error": r["max_error_mm"], "failing_pct": 100 - r["percent_leaves_passing"],
                       "spacing": r["mean_picket_spacing_mm"]}
            status, graded = _apply_template("mlc", template, metrics)
            summary += graded
        else:
            status = PASS if a.passed else FAIL
            summary += f"Tolerance {tolerance:g} mm. {NO_TEMPLATE}"
        a.publish_pdf(pdf, logo=LOGO)
        return status, summary
    return work


def _vmat(cls, pair, template=None):
    def work(pdf):
        tolerance = _template_limit(template, "maximum deviation", "fail") or VMAT_TOL_PERCENT
        a = cls(image_paths=[i.path for i in pair])
        a.analyze(tolerance=tolerance)
        r = a.results_data(as_dict=True)
        summary = (f"Max deviation {r['max_deviation_percent']:.2f}%, mean absolute "
                   f"{r['abs_mean_deviation']:.2f}%, {len(r['segment_data'])} ROIs. ")
        if template:
            metrics = {"max_dev": abs(r["max_deviation_percent"]), "mean_dev": r["abs_mean_deviation"]}
            status, graded = _apply_template("vmat", template, metrics)
            summary += graded
        else:
            status = PASS if a.passed else FAIL
            summary += f"Tolerance +/-{tolerance:g}%. {NO_TEMPLATE}"
        a.publish_pdf(pdf, logo=LOGO)
        return status, summary
    return work


def _planar(cls, img, template=None):
    def work(pdf):
        a = cls(img.path)
        a.analyze()
        r = a.results_data(as_dict=True)
        mtf50 = next((list(m.values())[0] for m in r.get("mtf_lp_mm", []) if "50" in m), None)
        # Phantom centre relative to the image centre (taken as the beam axis), in mm at isocenter.
        offset = None
        try:
            cx, cy = r["phantom_center_x_y"]
            rows, cols = a.image.shape
            offset = max(abs(cx - (cols - 1) / 2), abs(cy - (rows - 1) / 2)) / a.image.dpmm
        except (KeyError, TypeError, ValueError, AttributeError, ZeroDivisionError):
            pass
        mtf = f", MTF50 {mtf50:.2f} lp/mm" if mtf50 is not None else ""
        off = f", positioning offset {offset:.2f} mm" if offset is not None else ""
        summary = (f"Median contrast {r['median_contrast']:.3f}, median CNR {r['median_cnr']:.1f}{mtf}{off}, "
                   f"{r['num_contrast_rois_seen']} contrast ROIs seen. ")
        if template:
            metrics = {"offset": offset, "mtf50": mtf50, "contrast": r["median_contrast"] * 100,
                       "cnr": r["median_cnr"], "uniformity": r.get("percent_integral_uniformity")}
            status, graded = _apply_template("planar", template, metrics)
            summary += graded
        else:
            status = REVIEW
            summary += f"pylinac has no pass/fail for this phantom; review against your baseline. {NO_TEMPLATE}"
        a.publish_pdf(pdf, logo=LOGO)
        return status, summary
    return work


def _cbct(paths, template=None):
    def work(pdf):
        hu_tolerance = _template_limit(template, "max hu deviation", "fail") or CBCT_HU_TOL
        refs, unknown = _hu_references(template)
        a = CatPhan604(paths)
        a.analyze(hu_tolerance=hu_tolerance, expected_hu_values=refs or None)
        r = a.results_data(as_dict=True)
        c404 = r["ctp404"]
        hu_rois = c404["hu_rois"]
        if refs:
            # Like DoseLab: only the inserts with a reference value are checked, against that value.
            hu_diffs = {n: hu_rois[n]["difference"] for n in refs if n in hu_rois}
            hu_text = ("HU vs reference: " + ", ".join(f"{n} {hu_diffs[n]:+.0f}" for n in hu_diffs)
                       + (f" (no reference for {', '.join(sorted(set(hu_rois) - set(hu_diffs)))}; not checked)"
                          if set(hu_rois) - set(hu_diffs) else ""))
            if unknown:
                hu_text += f"; ignored, not in the CatPhan 604 HU module: {', '.join(unknown)}"
        else:
            hu_diffs = {n: d["difference"] for n, d in hu_rois.items()}
            worst = max(hu_diffs, key=lambda n: abs(hu_diffs[n]))
            hu_text = f"Worst HU difference {worst} {hu_diffs[worst]:+.0f} HU (pylinac nominal values)"
        worst_hu = max(hu_diffs, key=lambda n: abs(hu_diffs[n]))
        lines_mm = c404["line_distances_mm"]
        summary = (f"{hu_text}; slice thickness {c404['measured_slice_thickness_mm']:.2f} mm, "
                   f"mean line distance {c404['avg_line_distance_mm']:.2f} mm (nominal 50). ")
        if template:
            nominal_slice = None
            try:
                nominal_slice = float(pydicom.dcmread(paths[0], stop_before_pixels=True).SliceThickness)
            except Exception:
                pass
            mtf50 = None
            try:
                mtf50 = a.ctp528.mtf.relative_resolution(50)
            except Exception:
                pass
            metrics = {
                "hu_dev": abs(hu_diffs[worst_hu]),
                "slice_dev": abs(c404["measured_slice_thickness_mm"] - nominal_slice) if nominal_slice else None,
                "geo_dev": max(abs(d - 50) for d in lines_mm),
                "scale_dev": abs(c404["avg_line_distance_mm"] - 50),
                "mtf50": mtf50,
            }
            status, graded = _apply_template("cbct", template, metrics)
            summary += graded
        else:
            checks = {"HU": bool(a.ctp404.passed_hu), "geometry": bool(a.ctp404.passed_geometry),
                      "slice thickness": bool(a.ctp404.passed_thickness), "uniformity": bool(a.ctp486.overall_passed)}
            status = PASS if all(checks.values()) else FAIL
            summary += (", ".join(f"{k} {'pass' if v else 'FAIL'}" for k, v in checks.items())
                        + f" (HU tolerance +/-{hu_tolerance:g}). {NO_TEMPLATE}")
        a.publish_pdf(pdf, logo=LOGO)
        return status, summary
    return work


# ---------------------------------------------------------------- entry point

def _check_folder(label, folder):
    if not folder:
        raise QAFolderError(f"No {label} folder is set for this machine. Set it in the admin under Machines.")
    if not os.path.isdir(folder):
        raise QAFolderError(f"The {label} folder does not exist or cannot be reached: {folder}")


def run_monthly_qa(image_folder, ct_folder, out_dir, metadata, tolerances=None):
    """
    Run every monthly test and return (newest image date, [TestOutcome]).
    tolerances: {test: {"name": ..., "items": [row dicts]}} from the machine's tolerance templates;
    tests without a template use the default limits above.
    """
    tolerances = tolerances or {}
    _check_folder("image", image_folder)
    _check_folder("CBCT", ct_folder)
    os.makedirs(out_dir, exist_ok=True)

    with _RUN_LOCK:
        outcomes = []
        dates = []

        planar = [i for i in _scan(image_folder) if i.ds.get("Modality") == "RTIMAGE"]

        def pick(key):
            pattern = IMAGE_TESTS[key]
            chosen = _newest_day([i for i in planar if pattern in os.path.basename(i.path).lower()])
            dates.extend(i.when.date() for i in chosen)
            return chosen, pattern

        imgs, pat = pick("field_size")
        if not imgs:
            outcomes.append(_missing("Field size", pat))
        for img in _latest_per(imgs, _energy):
            outcomes.append(_run(f"Field size {_energy(img)}", [img], out_dir, metadata,
                                 _field_size(img, tolerances.get("field_size"))))

        imgs, pat = pick("picket_fence")
        if not imgs:
            outcomes.append(_missing("Picket fence", pat))
        for img in _latest_per(imgs, _gantry):
            outcomes.append(_run(f"Picket fence G{_gantry(img)}", [img], out_dir, metadata,
                                 _picket_fence(img, tolerances.get("picket_fence"))))

        for key, name, cls in (("drgs", "Dose rate and gantry speed", DRGS), ("drmlc", "MLC speed", DRMLC)):
            imgs, pat = pick(key)
            if len(imgs) < 2:
                outcomes.append(TestOutcome(name=name, status=ERROR, images=[os.path.basename(i.path) for i in imgs],
                                            summary=f"Needs an open field and an MLC image with '{pat}' "
                                                    f"in the file name; found {len(imgs)}."))
                continue
            outcomes.append(_run(name, imgs[-2:], out_dir, metadata, _vmat(cls, imgs[-2:], tolerances.get(key))))

        for key, name, cls in (("mv_imaging", "MV imaging", SNCMVQA), ("kv_imaging", "kV imaging", SNCkV)):
            imgs, pat = pick(key)
            if not imgs:
                outcomes.append(_missing(name, pat))
                continue
            outcomes.append(_run(name, [imgs[-1]], out_dir, metadata, _planar(cls, imgs[-1], tolerances.get(key))))

        # CBCT: each sub-folder (Head, Pelvis, Pelvis Large) is one test; use its newest series.
        ct_found = False
        for sub in sorted(os.listdir(ct_folder)):
            sub_path = os.path.join(ct_folder, sub)
            if not os.path.isdir(sub_path):
                continue
            series = {}
            for img in _scan(sub_path):
                if img.ds.get("Modality") == "CT":
                    series.setdefault(img.ds.get("SeriesInstanceUID", "?"), []).append(img)
            if not series:
                continue
            ct_found = True
            newest = max(series.values(), key=lambda s: max(i.when for i in s))
            dates.append(max(i.when for i in newest).date())
            name = f"CBCT {sub}"
            test = "cbct_" + "_".join(sub.lower().split())  # "Pelvis Large" -> cbct_pelvis_large
            outcomes.append(_run(name, newest, out_dir, metadata, _cbct([i.path for i in newest], tolerances.get(test)),
                                 image_names=[f"{len(newest)} slices in {sub}"]))
        if not ct_found:
            outcomes.append(TestOutcome(name="CBCT", status=ERROR,
                                        summary=f"No CBCT series found in the sub-folders of {ct_folder}."))

        return (max(dates) if dates else None), outcomes
