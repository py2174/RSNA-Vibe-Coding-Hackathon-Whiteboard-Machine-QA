"""Run machine QA from the Machine QA page and download its PDF reports."""
import logging
import os
import shutil

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

import mimetypes
import tempfile
from datetime import date

from django.core.files import File

from app.excel_convert import EXCEL_EXTENSIONS, ExcelConversionError, excel_to_pdf
from app.models import OtherQAFile, QAResult, QAType, machineQA

logger = logging.getLogger(__name__)


def _rel(path):
    """Path relative to MEDIA_ROOT, with forward slashes, for FileField.name."""
    return os.path.relpath(path, settings.MEDIA_ROOT).replace("\\", "/")


def run_to_dict(run):
    return {
        "id": run.pk,
        "machine": run.machine.machine_name,
        "site": run.machine.site.site_name,
        "qatype": run.qatype.qatype_name,
        "qa_date": timezone.localtime(run.qa_date).strftime("%Y-%m-%d %H:%M"),
        "image_date": run.image_date.isoformat() if run.image_date else "",
        "performed_by": run.performed_by.get_username() if run.performed_by else "",
        "status": run.status,
        "report_url": reverse("qa_report", args=[run.pk]) if run.report else "",
        "results": [
            {
                "test": r.test_name,
                "status": r.status,
                "summary": r.summary,
                "images": r.images,
                "report_url": reverse("qa_result_report", args=[r.pk]) if r.report else "",
            }
            for r in run.results.all()
        ],
    }


def _tolerances_for(qatype):
    """The machine's tolerance templates for this QA type, as plain data for the analysis."""
    from app.models import ToleranceTemplate

    templates = ToleranceTemplate.objects.filter(machine=qatype.machine, qatype=qatype).prefetch_related("items")
    return {t.test: {"name": t.name,
                     "items": [{"parameter": i.parameter, "unit": i.unit, "baseline": i.baseline, "warn": i.warn,
                                "fail": i.fail, "enabled": i.enabled, "display": i.display} for i in t.items.all()]}
            for t in templates}


@require_POST
def run_qa(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Please log in to run QA."}, status=401)

    try:
        qatype = (QAType.objects.select_related("machine__site")
                  .get(pk=int(request.POST.get("qatype_id", "")),
                       machine_id=int(request.POST.get("machine_id", ""))))
    except (ValueError, QAType.DoesNotExist):
        return JsonResponse({"error": "Choose a site, machine and QA type first."}, status=400)

    from app import qa_analysis  # loads pylinac; only needed when a run starts

    machine = qatype.machine
    started = timezone.localtime()
    out_dir = os.path.join(
        settings.MEDIA_ROOT,
        slugify(f"{machine.site.site_name}-{machine.machine_name}") or f"machine-{machine.pk}",
        started.strftime("%Y%m%d-%H%M%S"),
    )
    metadata = {
        "Site": machine.site.site_name,
        "Machine": machine.machine_name,
        "QA type": qatype.qatype_name,
        "Performed by": request.user.get_full_name() or request.user.get_username(),
    }

    try:
        image_date, outcomes = qa_analysis.run_monthly_qa(machine.image_folder, machine.ct_folder, out_dir, metadata,
                                                          tolerances=_tolerances_for(qatype))
    except qa_analysis.QAFolderError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except Exception:
        logger.exception("Machine QA run failed")
        return JsonResponse({"error": "The QA run failed unexpectedly. See the server log for details."}, status=500)

    report_name = ""
    combined = os.path.join(out_dir, f"{slugify(machine.machine_name)}-{qatype.qatype_name}-{started:%Y%m%d}.pdf"
                            .replace(" ", "_"))
    try:
        qa_analysis.write_run_report(combined, metadata, outcomes, image_date)
        report_name = _rel(combined)
    except Exception:
        logger.exception("Could not create the combined QA report")
    # The per-test PDFs already contain these pages; remove the working copies.
    shutil.rmtree(os.path.join(out_dir, "analysis"), ignore_errors=True)

    run = machineQA.objects.create(
        machine=machine,
        qatype=qatype,
        qa_date=started,
        image_date=image_date,
        performed_by=request.user,
        status=qa_analysis.overall_status(outcomes),
        report=report_name,
    )
    QAResult.objects.bulk_create([
        QAResult(run=run, test_name=o.name, status=o.status, summary=o.summary,
                 images=", ".join(o.images), report=_rel(o.pdf_path) if o.pdf_path else "")
        for o in outcomes
    ])
    return JsonResponse(run_to_dict(run))


def _run_folders(run):
    """Report folders used by a run (normally one: reports/<site-machine>/<date-time>)."""
    folders = set()
    for f in [run.report] + [r.report for r in run.results.all()]:
        if f:
            folders.add(os.path.dirname(os.path.realpath(f.path)))
    return folders


def _folder_in_use(folder):
    prefix = _rel(folder) + "/"
    return (machineQA.objects.filter(report__startswith=prefix).exists()
            or QAResult.objects.filter(report__startswith=prefix).exists()
            or OtherQAFile.objects.filter(file__startswith=prefix).exists())


@require_POST
def delete_qa_runs(request):
    """Delete the selected QA runs, their test results and their report folders."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Please log in to delete QA runs."}, status=401)
    if not request.user.has_perm("app.delete_machineqa"):
        return JsonResponse({"error": "You don't have permission to delete QA runs."}, status=403)
    try:
        ids = {int(x) for x in request.POST.getlist("ids")}
    except ValueError:
        return JsonResponse({"error": "Invalid selection."}, status=400)
    if not ids:
        return JsonResponse({"error": "No QA runs selected."}, status=400)

    runs = list(machineQA.objects.filter(pk__in=ids).prefetch_related("results"))
    folders = set().union(*(_run_folders(r) for r in runs)) if runs else set()
    deleted = [r.pk for r in runs]
    for run in runs:
        logger.info("QA run %s (%s) deleted by %s", run.pk, run, request.user.get_username())
    machineQA.objects.filter(pk__in=deleted).delete()  # QA results are deleted with their run

    # Remove report folders only if they are a run folder inside reports/ and nothing else uses them.
    root = os.path.realpath(settings.MEDIA_ROOT)
    for folder in folders:
        rel = os.path.relpath(folder, root)
        is_run_folder = folder.startswith(root + os.sep) and len(rel.split(os.sep)) == 2
        if is_run_folder and os.path.isdir(folder) and not _folder_in_use(folder):
            shutil.rmtree(folder, ignore_errors=True)

    return JsonResponse({"deleted": deleted})


def _pdf_response(field_file):
    if not field_file:
        raise Http404("No report for this QA run.")
    path = os.path.realpath(field_file.path)
    root = os.path.realpath(settings.MEDIA_ROOT)
    if not path.startswith(root + os.sep) or not os.path.isfile(path):
        raise Http404("Report file not found.")
    return FileResponse(open(path, "rb"), content_type="application/pdf", filename=os.path.basename(path))


@login_required(login_url="/login/")
def qa_report(request, pk):
    return _pdf_response(get_object_or_404(machineQA, pk=pk).report)


@login_required(login_url="/login/")
def qa_result_report(request, pk):
    return _pdf_response(get_object_or_404(QAResult, pk=pk).report)


# ------------------------------------------------------------------ Other QA files and combined reports

UPLOAD_TYPES = {".pdf": "a PDF", ".png": "an image", ".jpg": "an image", ".jpeg": "an image",
                **{ext: "an Excel workbook" for ext in EXCEL_EXTENSIONS}}
MAX_UPLOAD_MB = 50


class PasswordProtectedPDF(Exception):
    pass


def _check_pdf(source):
    """Raise if source (a path or file) is not a readable, unprotected PDF with pages."""
    from pypdf import PdfReader

    reader = PdfReader(source)
    if reader.is_encrypted:
        raise PasswordProtectedPDF()
    if not reader.pages:
        raise ValueError("no pages")


def _login_json(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Please log in first."}, status=401)
    return None


def _id_param(data, name):
    try:
        return int(data.get(name, ""))
    except (TypeError, ValueError):
        return None


def _selected_qatype(data):
    try:
        return (QAType.objects.select_related("machine__site")
                .get(pk=_id_param(data, "qatype_id"), machine_id=_id_param(data, "machine_id")))
    except QAType.DoesNotExist:
        return None


def _run_doc(run):
    when = timezone.localtime(run.qa_date)
    return {
        "key": f"run:{run.pk}", "kind": "Image QA", "date": when.strftime("%Y-%m-%d %H:%M"),
        "sort": when.isoformat(), "site": run.machine.site.site_name, "machine": run.machine.machine_name,
        "qatype": run.qatype.qatype_name,
        "name": f"Image QA ({run.results.count()} tests"
                + (f", images {run.image_date.isoformat()})" if run.image_date else ")"),
        "result": run.status, "by": run.performed_by.get_username() if run.performed_by else "",
        "url": reverse("qa_report", args=[run.pk]) if run.report else "",
    }


def _file_doc(doc):
    uploaded = timezone.localtime(doc.uploaded_at)
    name = doc.description or doc.original_name
    if doc.description:
        name += f" ({doc.original_name})"
    return {
        "key": f"file:{doc.pk}", "kind": "QA file", "date": doc.qa_date.isoformat(),
        "sort": f"{doc.qa_date.isoformat()}T{uploaded.strftime('%H:%M:%S')}",
        "site": doc.machine.site.site_name, "machine": doc.machine.machine_name,
        "qatype": doc.qatype.qatype_name, "name": name, "result": "",
        "by": doc.uploaded_by.get_username() if doc.uploaded_by else "",
        "url": reverse("other_qa_file", args=[doc.pk]),
        # Excel uploads also have a PDF version, which is what goes into combined reports.
        "pdf_url": reverse("other_qa_pdf", args=[doc.pk]) if doc.pdf_file else "",
    }


@require_POST
def upload_other_qa(request):
    denied = _login_json(request)
    if denied:
        return denied
    qatype = _selected_qatype(request.POST)
    if qatype is None:
        return JsonResponse({"error": "Choose a site, machine and QA type first."}, status=400)

    upload = request.FILES.get("file")
    if upload is None:
        return JsonResponse({"error": "Choose a file to upload."}, status=400)
    ext = os.path.splitext(upload.name)[1].lower()
    if ext not in UPLOAD_TYPES:
        return JsonResponse({"error": "Only Excel, PDF, PNG or JPG files can be uploaded."}, status=400)
    if upload.size > MAX_UPLOAD_MB * 1024 * 1024:
        return JsonResponse({"error": f"The file is larger than {MAX_UPLOAD_MB} MB."}, status=400)

    qa_date_text = (request.POST.get("qa_date") or "").strip()
    try:
        qa_date = date.fromisoformat(qa_date_text) if qa_date_text else timezone.localdate()
    except ValueError:
        return JsonResponse({"error": "The QA date is not valid."}, status=400)

    doc = OtherQAFile(
        machine=qatype.machine, qatype=qatype, qa_date=qa_date,
        description=(request.POST.get("description") or "").strip()[:200],
        original_name=os.path.basename(upload.name)[:255], uploaded_by=request.user,
    )

    if ext in EXCEL_EXTENSIONS:
        # Convert with Excel now, so a workbook that can't be converted is rejected at upload.
        work_dir = tempfile.mkdtemp(prefix="other-qa-")
        try:
            src = os.path.join(work_dir, "workbook" + ext)
            with open(src, "wb") as fh:
                for chunk in upload.chunks():
                    fh.write(chunk)
            pdf_path = os.path.join(work_dir, "workbook.pdf")
            try:
                excel_to_pdf(src, pdf_path)
                _check_pdf(pdf_path)
            except ExcelConversionError as exc:
                return JsonResponse({"error": str(exc)}, status=400)
            except Exception:
                return JsonResponse({"error": "Excel produced a PDF that could not be read."}, status=400)
            upload.seek(0)
            doc.file = upload
            with open(pdf_path, "rb") as fh:
                doc.pdf_file.save(os.path.splitext(doc.original_name)[0] + ".pdf", File(fh), save=False)
            doc.save()
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
    else:
        # Check the content really is a PDF or image, so it can be added to the combined report.
        try:
            if ext == ".pdf":
                _check_pdf(upload)
            else:
                from PIL import Image

                Image.open(upload).verify()
        except PasswordProtectedPDF:
            return JsonResponse({"error": "This PDF is password protected and cannot be combined."}, status=400)
        except Exception:
            return JsonResponse({"error": f"The file could not be read as {UPLOAD_TYPES[ext]}."}, status=400)
        upload.seek(0)
        doc.file = upload
        doc.save()

    logger.info("Other QA file %s uploaded by %s", doc.pk, request.user.get_username())
    return JsonResponse(_file_doc(doc))


def qa_documents(request):
    """Image QA runs and Other QA files, newest first, filtered by site / machine / QA type."""
    denied = _login_json(request)
    if denied:
        return denied
    site_id, machine_id, qatype_id = (_id_param(request.GET, n) for n in ("site_id", "machine_id", "qatype_id"))
    kind = request.GET.get("kind", "")

    runs = (machineQA.objects.select_related("machine__site", "qatype", "performed_by")
            .prefetch_related("results"))
    files = OtherQAFile.objects.select_related("machine__site", "qatype", "uploaded_by")
    if machine_id:
        runs, files = runs.filter(machine_id=machine_id), files.filter(machine_id=machine_id)
    elif site_id:
        runs, files = runs.filter(machine__site_id=site_id), files.filter(machine__site_id=site_id)
    if qatype_id:
        runs, files = runs.filter(qatype_id=qatype_id), files.filter(qatype_id=qatype_id)

    docs = []
    if kind != "other":
        docs += [_run_doc(r) for r in runs[:500]]
    if kind != "image":
        docs += [_file_doc(f) for f in files[:500]]
    docs.sort(key=lambda d: d["sort"], reverse=True)
    return JsonResponse({"documents": docs[:500]})


def _serve_upload(field_file, download_name):
    if not field_file:
        raise Http404("No file.")
    path = os.path.realpath(field_file.path)
    root = os.path.realpath(settings.MEDIA_ROOT)
    if not path.startswith(root + os.sep) or not os.path.isfile(path):
        raise Http404("File not found.")
    content_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
    # PDFs and images open in the browser; Excel files download under their original name.
    as_attachment = os.path.splitext(path)[1].lower() in EXCEL_EXTENSIONS
    return FileResponse(open(path, "rb"), content_type=content_type, as_attachment=as_attachment,
                        filename=download_name)


@login_required(login_url="/login/")
def other_qa_file(request, pk):
    doc = get_object_or_404(OtherQAFile, pk=pk)
    return _serve_upload(doc.file, doc.original_name)


@login_required(login_url="/login/")
def other_qa_pdf(request, pk):
    doc = get_object_or_404(OtherQAFile, pk=pk)
    return _serve_upload(doc.pdf_file, os.path.splitext(doc.original_name)[0] + ".pdf")


