"""Finalize a month's QA into one PDF report, and review / approve finalized reports."""
import logging
import os
from datetime import date

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from app.models import FinalizedReport, OtherQAFile, machine_folder, machineQA
from app.qa_views import _file_doc, _id_param, _login_json, _pdf_response, _rel, _run_doc, _selected_qatype

logger = logging.getLogger(__name__)

APPROVE_PERMISSION = "app.approve_finalizedreport"
MAX_COMMENTS = 4000  # about a page of text on the report's summary page


# ------------------------------------------------------------------ helpers

def _month(text):
    """'2026-09' -> (first day, first day of next month, 'September 2026'), or None."""
    try:
        year, month = (int(x) for x in (text or "").split("-"))
        start = date(year, month, 1)
    except ValueError:
        return None
    return start, date(year + (month == 12), month % 12 + 1, 1), start.strftime("%B %Y")


def _image_month_date(run):
    """The date that decides a run's month: when the images were acquired (run date if unknown)."""
    return run.image_date or timezone.localdate(run.qa_date)


def _all_documents(qatype):
    """Every Image QA run and QA file of this machine and QA type."""
    runs = list(machineQA.objects.filter(machine=qatype.machine, qatype=qatype)
                .select_related("machine__site", "qatype", "performed_by").prefetch_related("results"))
    files = list(OtherQAFile.objects.filter(machine=qatype.machine, qatype=qatype)
                 .select_related("machine__site", "qatype", "uploaded_by"))
    return runs, files


def _month_defaults(runs, files, start, end):
    """The month's default report: the latest run with images from the month, then the month's files."""
    month_runs = [r for r in runs if start <= _image_month_date(r) < end]
    latest = max(month_runs, key=lambda r: r.qa_date) if month_runs else None
    return latest, month_runs, [f for f in files if start <= f.qa_date < end]


def _person(user):
    return (user.get_full_name() or user.get_username()) if user else ""


def _report_dict(r):
    finalized = timezone.localtime(r.finalized_at)
    approved = timezone.localtime(r.approved_at) if r.approved_at else None
    return {
        "id": r.pk, "month": r.month.strftime("%Y-%m"), "month_label": r.month.strftime("%B %Y"),
        "site": r.machine.site.site_name, "machine": r.machine.machine_name, "qatype": r.qatype.qatype_name,
        "documents": r.document_count, "contents": r.contents, "comments": r.comments,
        "finalized": finalized.strftime("%Y-%m-%d %H:%M"), "finalized_by": _person(r.finalized_by),
        "status": r.status, "approver": _person(r.approved_by),
        "approved": approved.strftime("%Y-%m-%d %H:%M") if approved else "",
        "url": reverse("finalized_report_file", args=[r.pk]) if r.report else "",
        "saved_as": os.path.join("reports", r.report.name.replace("/", os.sep)) if r.report else "",
    }


def _write_report(pdf, folder, filename):
    """Save into folder/filename; if that file is open elsewhere (Windows), save a time-stamped copy instead."""
    os.makedirs(folder, exist_ok=True)
    stem, ext = os.path.splitext(filename)
    for name in (filename, f"{stem}-{timezone.localtime():%Y%m%d-%H%M%S}{ext}"):
        path = os.path.join(folder, name)
        tmp = path + ".tmp"
        try:
            with open(tmp, "wb") as fh:
                fh.write(pdf)
            os.replace(tmp, path)
            return path
        except OSError:
            logger.warning("Could not save finalized report %s", path, exc_info=True)
            try:
                os.remove(tmp)
            except OSError:
                pass
    raise OSError(f"Could not save the report in {folder}.")


# ------------------------------------------------------------------ Finalize QA Report

def finalize_candidates(request):
    """The documents that can go into a month's report, with the default choice ticked."""
    denied = _login_json(request)
    if denied:
        return denied
    qatype = _selected_qatype(request.GET)
    if qatype is None:
        return JsonResponse({"error": "Choose a site, machine and QA type first."}, status=400)
    month = _month(request.GET.get("month"))
    if month is None:
        return JsonResponse({"error": "Choose a month."}, status=400)
    start, end, label = month

    runs, files = _all_documents(qatype)
    latest, month_runs, month_files = _month_defaults(runs, files, start, end)
    month_keys = {f"run:{r.pk}" for r in month_runs} | {f"file:{f.pk}" for f in month_files}

    docs = []
    for r in runs:
        d = _run_doc(r)
        d["note"] = "earlier run" if r in month_runs and r is not latest else ""
        docs.append(d)
    docs += [dict(_file_doc(f), note="") for f in files]
    for d in docs:
        d["in_month"] = d["key"] in month_keys
    docs.sort(key=lambda d: d["sort"], reverse=True)  # newest first

    defaults = ([_run_doc(latest)] if latest else []) + [_file_doc(f) for f in month_files]
    defaults.sort(key=lambda d: d["sort"])  # the report starts in date order, oldest first

    existing = FinalizedReport.objects.filter(machine=qatype.machine, qatype=qatype, month=start) \
        .select_related("machine__site", "qatype", "finalized_by", "approved_by").first()
    return JsonResponse({"month_label": label, "documents": docs, "default_keys": [d["key"] for d in defaults],
                         "existing": _report_dict(existing) if existing else None})


@require_POST
def finalize_qa_report(request):
    """Combine the chosen documents into the month's report, save it in the finalized folder and record it."""
    denied = _login_json(request)
    if denied:
        return denied
    qatype = _selected_qatype(request.POST)
    if qatype is None:
        return JsonResponse({"error": "Choose a site, machine and QA type first."}, status=400)
    month = _month(request.POST.get("month"))
    if month is None:
        return JsonResponse({"error": "Choose a month."}, status=400)
    start, end, label = month

    # Any document of this machine and QA type can be included, from any month.
    runs, files = _all_documents(qatype)
    allowed = {f"run:{r.pk}": r for r in runs} | {f"file:{f.pk}": f for f in files}
    chosen = [allowed[k] for k in dict.fromkeys(request.POST.getlist("docs")) if k in allowed]
    if not chosen:
        return JsonResponse({"error": "Tick at least one document to include."}, status=400)
    comments = (request.POST.get("comments") or "").strip().replace("\r\n", "\n")
    if len(comments) > MAX_COMMENTS:
        return JsonResponse({"error": f"The comments are too long ({MAX_COMMENTS} characters at most)."}, status=400)

    existing = FinalizedReport.objects.filter(machine=qatype.machine, qatype=qatype, month=start).first()
    if existing and existing.status == "Approved":
        return JsonResponse({"error": f"The {label} report is already approved. Unapprove it in Review QA Reports "
                                      "before finalizing it again."}, status=400)

    # Keep the order chosen on the page: the first document comes first in the report.
    docs = [(_run_doc(o), o.report.path if o.report else None) if isinstance(o, machineQA)
            else (_file_doc(o), (o.pdf_file or o.file).path if (o.pdf_file or o.file) else None) for o in chosen]
    dates = sorted(d["date"][:10] for d, _ in docs)
    details = [
        ("Site", qatype.machine.site.site_name), ("Machine", qatype.machine.machine_name),
        ("QA type", qatype.qatype_name), ("Month", label),
        ("QA dates", dates[0] if dates[0] == dates[-1] else f"{dates[0]} to {dates[-1]}"),
        ("Finalized by", _person(request.user)),
    ]
    parts = [{"date": d["date"], "kind": d["kind"], "name": d["name"], "result": d["result"],
              "path": path, "heading": f"{d['kind']}: {d['name']} ({d['date']})"} for d, path in docs]

    from app import qa_reports

    pdf, cover = qa_reports.build_combined_report(f"QA Report: {qatype.qatype_name}, {label}", details, parts,
                                                  comments)
    filename = slugify(f"{qatype.machine.machine_name}-{qatype.qatype_name}-{start:%Y-%m}") + ".pdf"
    folder = os.path.join(settings.MEDIA_ROOT, machine_folder(qatype.machine), "finalized")
    try:
        path = _write_report(pdf, folder, filename)
    except OSError as exc:
        logger.exception("Finalizing failed")
        return JsonResponse({"error": str(exc)}, status=500)

    old_path = existing.report.path if existing and existing.report else None
    with transaction.atomic():
        report = existing or FinalizedReport(machine=qatype.machine, qatype=qatype, month=start)
        report.report = _rel(path)
        report.contents = "\n".join(f"{d['date']}  {d['kind']}: {d['name']}" for d, _ in docs)
        report.document_count = len(docs)
        report.comments = comments
        report.cover_data = cover
        report.finalized_at = timezone.now()
        report.finalized_by = request.user
        report.status, report.approved_by, report.approved_at = "Unapproved", None, None
        report.save()
    # A re-finalized report saved under a different name: remove the replaced file.
    if old_path and os.path.realpath(old_path) != os.path.realpath(path):
        try:
            os.remove(old_path)
        except OSError:
            logger.warning("Could not remove replaced report %s", old_path)

    logger.info("QA report %s finalized by %s (%d documents)", report, request.user.get_username(), len(docs))
    report = FinalizedReport.objects.select_related("machine__site", "qatype", "finalized_by", "approved_by") \
        .get(pk=report.pk)
    return JsonResponse(dict(_report_dict(report), replaced=bool(existing)))


# ------------------------------------------------------------------ Review QA Reports

def finalized_reports(request):
    """All finalized reports, filtered by site / machine / QA type."""
    denied = _login_json(request)
    if denied:
        return denied
    site_id, machine_id, qatype_id = (_id_param(request.GET, n) for n in ("site_id", "machine_id", "qatype_id"))
    reports = FinalizedReport.objects.select_related("machine__site", "qatype", "finalized_by", "approved_by")
    if machine_id:
        reports = reports.filter(machine_id=machine_id)
    elif site_id:
        reports = reports.filter(machine__site_id=site_id)
    if qatype_id:
        reports = reports.filter(qatype_id=qatype_id)
    return JsonResponse({"can_approve": request.user.has_perm(APPROVE_PERMISSION),
                         "reports": [_report_dict(r) for r in reports[:500]]})


@require_POST
def set_report_status(request):
    """Approve or unapprove the selected finalized reports."""
    denied = _login_json(request)
    if denied:
        return denied
    if not request.user.has_perm(APPROVE_PERMISSION):
        return JsonResponse({"error": "You don't have permission to approve QA reports. "
                                      "Ask the system administrator."}, status=403)
    action = request.POST.get("action")
    if action not in ("approve", "unapprove"):
        return JsonResponse({"error": "Unknown action."}, status=400)
    try:
        ids = {int(x) for x in request.POST.getlist("ids")}
    except ValueError:
        return JsonResponse({"error": "Invalid selection."}, status=400)
    reports = list(FinalizedReport.objects.filter(pk__in=ids).select_related("machine__site", "qatype"))
    if not reports:
        return JsonResponse({"error": "Select at least one report."}, status=400)

    now = timezone.now()
    done, problems, notes = [], [], []
    for r in reports:
        if action == "approve":
            r.status, r.approved_by, r.approved_at = "Approved", request.user, now
        else:
            r.status, r.approved_by, r.approved_at = "Unapproved", None, None
        # Redraw the first page with the new approval lines before saving the status, so the PDF and the
        # status never disagree. A report that can't be redrawn keeps its old status.
        old_path = r.report.path if r.report else None
        try:
            new_path = _stamp_approval(r)
        except Exception as exc:
            logger.exception("Could not update the approval lines of %s", r)
            problems.append(f"{r.month:%B %Y} {r.machine.machine_name}: {exc}")
            continue
        fields = ["status", "approved_by", "approved_at"]
        if new_path:
            new_path, pages = new_path
            r.report = _rel(new_path)
            r.cover_data = dict(r.cover_data, pages=pages)
            fields += ["report", "cover_data"]
        r.save(update_fields=fields)
        if new_path and old_path and os.path.realpath(old_path) != os.path.realpath(new_path):
            try:
                os.remove(old_path)
            except OSError:
                logger.warning("Could not remove replaced report %s", old_path)
        done.append(r.pk)
        if not new_path:
            notes.append(f"{r.month:%B %Y} {r.machine.machine_name} was finalized before reports had approval "
                         "lines, so its PDF was not changed; finalize it again to add them.")
        logger.info("QA report %s %sd by %s", r, action, request.user.get_username())
    if not done:
        return JsonResponse({"error": "Nothing was changed. " + " ".join(problems)}, status=500)
    updated = FinalizedReport.objects.filter(pk__in=done) \
        .select_related("machine__site", "qatype", "finalized_by", "approved_by")
    return JsonResponse({"reports": [_report_dict(r) for r in updated], "problems": problems, "notes": notes})


def _stamp_approval(report):
    """
    Rewrite the report's PDF with the current approval on its first page.
    Returns (saved path, summary page count), or None for reports finalized before this was possible
    (no cover data kept); their PDF is left as it is.
    """
    if not report.cover_data or not report.report:
        return None
    from app import qa_reports

    approved = timezone.localtime(report.approved_at).strftime("%Y-%m-%d %H:%M") if report.approved_at else ""
    pdf, pages = qa_reports.restamp_cover(report.report.path, report.cover_data,
                                          approved_by=_person(report.approved_by) if report.approved_by else "",
                                          approved_on=approved)
    path = report.report.path
    return _write_report(pdf, os.path.dirname(path), os.path.basename(path)), pages


@login_required(login_url="/login/")
def finalized_report_file(request, pk):
    return _pdf_response(get_object_or_404(FinalizedReport, pk=pk).report)
