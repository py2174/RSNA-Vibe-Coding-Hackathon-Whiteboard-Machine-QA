"""Machine QA page and the lookups behind its Site -> Machine -> QA type dropdowns."""
from django.http import JsonResponse
from django.shortcuts import redirect, render

from app.models import Machine, QAType, Site, machineQA


def home(request):
    return redirect('machine_qa')


def machine_qa(request):
    recent = (machineQA.objects.select_related('machine__site', 'qatype', 'performed_by')
              .prefetch_related('results')[:20])
    context = {
        'segment': 'machine_qa',
        'sites': Site.objects.all(),
        'recent_runs': recent,
        'can_delete_runs': request.user.has_perm('app.delete_machineqa'),
    }
    return render(request, 'machine_qa.html', context)


def _int_param(request, name):
    try:
        return int(request.GET.get(name, ''))
    except ValueError:
        return None


def get_machines(request):
    """Machines at one site, for the Machine QA dropdowns."""
    site_id = _int_param(request, 'site_id')
    machines = Machine.objects.filter(site_id=site_id).values('machine_id', 'machine_name') if site_id else []
    return JsonResponse(list(machines), safe=False)


def get_qatypes(request):
    """QA types for one machine, for the Machine QA dropdowns."""
    machine_id = _int_param(request, 'machine_id')
    qatypes = QAType.objects.filter(machine_id=machine_id).values('qatype_id', 'qatype_name') if machine_id else []
    return JsonResponse(list(qatypes), safe=False)
