"""Tolerance templates on the Machine QA page: anyone logged in can view; only superusers can change them."""
import json
import logging
import math

from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from app.models import QAType, ToleranceItem, ToleranceTemplate
from app.tolerances import STANDARD_SETS, TEST_CHOICES, TEST_KIND, TEST_LABELS, item_dicts, standard_description

logger = logging.getLogger(__name__)

MAX_ITEMS = 50


def _id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _template_dict(t):
    changed = timezone.localtime(t.updated_at)
    return {
        "id": t.pk, "test": t.test, "test_label": TEST_LABELS.get(t.test, t.test), "kind": TEST_KIND.get(t.test),
        "name": t.name, "description": t.description,
        "site": t.machine.site.site_name, "machine_id": t.machine_id, "machine": t.machine.machine_name,
        "qatype_id": t.qatype_id, "qatype": t.qatype.qatype_name,
        "updated": changed.strftime("%Y-%m-%d %H:%M"),
        "updated_by": t.updated_by.get_username() if t.updated_by else "",
        "items": [{"parameter": i.parameter, "unit": i.unit, "baseline": i.baseline, "warn": i.warn,
                   "fail": i.fail, "enabled": i.enabled, "display": i.display} for i in t.items.all()],
    }


def tolerance_list(request):
    """Templates for the selected site / machine / QA type, plus what new templates can start from."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Please log in to see tolerance templates."}, status=401)
    site_id, machine_id, qatype_id = (_id(request.GET.get(n)) for n in ("site_id", "machine_id", "qatype_id"))

    everything = ToleranceTemplate.objects.select_related(
        "machine__site", "qatype", "updated_by").prefetch_related("items")
    shown = everything
    if machine_id:
        shown = shown.filter(machine_id=machine_id)
    elif site_id:
        shown = shown.filter(machine__site_id=site_id)
    if qatype_id:
        shown = shown.filter(qatype_id=qatype_id)

    all_dicts = [_template_dict(t) for t in everything]
    shown_ids = set(shown.values_list("pk", flat=True))
    return JsonResponse({
        "can_edit": request.user.is_superuser,
        "templates": [t for t in all_dicts if t["id"] in shown_ids],
        "tests": [{"value": v, "label": label, "kind": TEST_KIND.get(v)} for v, label in TEST_CHOICES],
        "standards": [{"name": s["name"], "kind": s["kind"], "description": standard_description(s),
                       "items": item_dicts(s["items"])} for s in STANDARD_SETS],
        # Existing templates on any machine, so a new template can be copied from one.
        "sources": all_dicts,
    })


class _Invalid(Exception):
    pass


def _number(value, label, row, allow_negative=True):
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise _Invalid(f"Row {row}: {label} must be a number.")
    if not math.isfinite(number):
        raise _Invalid(f"Row {row}: {label} must be a number.")
    if not allow_negative and number < 0:
        raise _Invalid(f"Row {row}: {label} cannot be negative (it is a +/- limit).")
    return number


def _clean_items(raw_items):
    if not isinstance(raw_items, list):
        raise _Invalid("The tolerance rows are missing.")
    if len(raw_items) > MAX_ITEMS:
        raise _Invalid(f"A template can have at most {MAX_ITEMS} rows.")
    items = []
    for row, raw in enumerate(raw_items, start=1):
        if not isinstance(raw, dict):
            raise _Invalid(f"Row {row} is not valid.")
        parameter = str(raw.get("parameter") or "").strip()
        if not parameter:
            raise _Invalid(f"Row {row}: enter a parameter name.")
        if len(parameter) > 100:
            raise _Invalid(f"Row {row}: the parameter name is too long (100 characters at most).")
        unit = str(raw.get("unit") or "").strip()
        if len(unit) > 20:
            raise _Invalid(f"Row {row}: the unit is too long (20 characters at most).")
        warn = _number(raw.get("warn"), "Warn", row, allow_negative=False)
        fail = _number(raw.get("fail"), "Fail", row, allow_negative=False)
        if warn is not None and fail is not None and fail < warn:
            raise _Invalid(f"Row {row} ({parameter}): the Fail limit must be at least the Warn limit.")
        enabled = bool(raw.get("enabled"))
        if enabled and fail is None:
            raise _Invalid(f"Row {row} ({parameter}): an enabled tolerance needs a Fail limit.")
        items.append(ToleranceItem(order=row, parameter=parameter, unit=unit,
                                   baseline=_number(raw.get("baseline"), "Baseline", row),
                                   warn=warn, fail=fail, enabled=enabled, display=bool(raw.get("display"))))
    return items


def _forbidden_unless_superuser(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Please log in first."}, status=401)
    if not request.user.is_superuser:
        return JsonResponse({"error": "Only the system administrator can change tolerance templates."}, status=403)
    return None


@require_POST
def tolerance_save(request):
    """Create a template (machine, QA type, test) or update one (name, description, rows)."""
    denied = _forbidden_unless_superuser(request)
    if denied:
        return denied
    try:
        data = json.loads(request.body or b"{}")
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        return JsonResponse({"error": "The request could not be read."}, status=400)

    try:
        name = str(data.get("name") or "").strip()
        if not name:
            raise _Invalid("Enter a template name.")
        if len(name) > 100:
            raise _Invalid("The template name is too long (100 characters at most).")
        description = str(data.get("description") or "").strip()[:2000]
        items = _clean_items(data.get("items"))

        template_id = _id(data.get("id"))
        if template_id:
            template = ToleranceTemplate.objects.filter(pk=template_id).first()
            if template is None:
                raise _Invalid("This template no longer exists. Reload the page.")
        else:
            qatype = QAType.objects.filter(pk=_id(data.get("qatype_id")), machine_id=_id(data.get("machine_id"))).first()
            if qatype is None:
                raise _Invalid("Choose a site, machine and QA type first.")
            test = data.get("test")
            if test not in TEST_LABELS:
                raise _Invalid("Choose which test this template is for.")
            template = ToleranceTemplate(machine_id=qatype.machine_id, qatype=qatype, test=test)
    except _Invalid as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    template.name = name
    template.description = description
    template.updated_by = request.user
    try:
        with transaction.atomic():
            template.save()
            template.items.all().delete()
            for item in items:
                item.template = template
            ToleranceItem.objects.bulk_create(items)
    except IntegrityError:
        return JsonResponse({"error": "This machine and QA type already have a template for that test."}, status=400)

    logger.info("Tolerance template %s (%s) saved by %s", template.pk, template, request.user.get_username())
    template = ToleranceTemplate.objects.select_related("machine__site", "qatype", "updated_by") \
        .prefetch_related("items").get(pk=template.pk)
    return JsonResponse(_template_dict(template))


@require_POST
def tolerance_delete(request):
    denied = _forbidden_unless_superuser(request)
    if denied:
        return denied
    template = ToleranceTemplate.objects.filter(pk=_id(request.POST.get("id"))).first()
    if template is None:
        return JsonResponse({"error": "This template no longer exists."}, status=400)
    logger.info("Tolerance template %s (%s) deleted by %s", template.pk, template, request.user.get_username())
    template.delete()
    return JsonResponse({"deleted": True})
