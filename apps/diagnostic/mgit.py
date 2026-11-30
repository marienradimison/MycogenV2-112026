"""Culture MGIT : sortie des cultures (positives, négatives à 42 jours, contaminées), comme la lecture d'étuve LJ."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.core.crud import log

from .lj import MONTHS_FR, reading_date, search_cultures
from .models import Culture

RESULTS = [("POSITIVE", "Positive"), ("NEGATIVE", "Négative"), ("CONTAMINATED", "Contaminée")]


def mgit_tabs(active):
    return [("list", "Cultures MGIT", "bi-list-ul", reverse("diagnostic:culture_list") + "?medium=MGIT", active == "list"),
            ("exit", "Sortie culture", "bi-box-arrow-right", reverse("diagnostic:mgit_exit"), active == "exit")]


def in_progress():
    return (Culture.objects.filter(medium="MGIT", result="PENDING")
            .select_related("sample", "sample__patient").order_by("inoculated_on", "sample__code"))


@login_required
@permission_required("diagnostic.change_culture", raise_exception=True)
def mgit_exit(request):
    """Sortie des cultures MGIT en cours : résultat, date de pousse détectée (positives) et date de sortie.
    Durée d'incubation et délai de positivité calculés ; négative proposée à partir de 42 jours sans pousse."""
    limit = Culture.MGIT_NEGATIVE_AFTER_DAYS
    if request.method == "POST":
        exit_date = reading_date(request.POST.get("date"))
        if not exit_date:
            messages.error(request, "Date de sortie invalide.")
            return redirect("diagnostic:mgit_exit")
        cultures = {str(c.pk): c for c in in_progress().filter(pk__in=request.POST.getlist("cultures"))}
        done, errors = 0, []
        with transaction.atomic():
            for pk, c in cultures.items():
                result = request.POST.get(f"result_{pk}", "")
                if result not in dict(RESULTS):
                    continue
                growth = reading_date(request.POST.get(f"growth_{pk}")) if request.POST.get(f"growth_{pk}") else None
                if exit_date < c.inoculated_on:
                    errors.append(f"{c.sample.code} : date de sortie antérieure à l'ensemencement")
                    continue
                if result == "POSITIVE":
                    growth = growth or exit_date
                    if not c.inoculated_on <= growth <= exit_date:
                        errors.append(f"{c.sample.code} : date de pousse hors de la période d'incubation")
                        continue
                    c.growth_on = growth
                elif result == "NEGATIVE" and (exit_date - c.inoculated_on).days < limit:
                    errors.append(f"{c.sample.code} : négative avant {limit} jours d'incubation")
                    continue
                c.result, c.result_date, c.updated_by = result, exit_date, request.user
                c.save()
                log(request.user, "UPDATE", c, {"sortie MGIT": dict(RESULTS)[result], "date de sortie": f"{exit_date:%d/%m/%Y}"})
                done += 1
        if done:
            messages.success(request, f"{done} culture(s) MGIT sortie(s) le {exit_date:%d/%m/%Y}.")
        for e in errors:
            messages.error(request, e)
        if not done and not errors:
            messages.warning(request, "Aucun résultat saisi.")
        return redirect(f"{reverse('diagnostic:mgit_exit')}?{request.POST.get('querystring', '')}")

    date = reading_date(request.GET.get("date")) or timezone.localdate()
    cultures = list(in_progress())
    total = len(cultures)
    months = sorted({c.inoculated_on.strftime("%Y-%m") for c in cultures}, reverse=True)
    search = {k: (request.GET.get(k) or "").strip() for k in ("q", "mois", "ensemence")}
    cultures = search_cultures(cultures, **search)
    due = request.GET.get("filtre") == "42"
    n_due = sum(1 for c in cultures if (date - c.inoculated_on).days >= limit)
    if due:
        cultures = [c for c in cultures if (date - c.inoculated_on).days >= limit]
    for c in cultures:
        c.days = (date - c.inoculated_on).days
        c.can_negative = c.days >= limit
    return render(request, "diagnostic/mgit_exit.html", {
        "tabs": mgit_tabs("exit"), "cultures": cultures, "total": total, "date": date, "limit": limit,
        "due": due, "n_due": n_due, "search": search, "results": RESULTS,
        "months": [(m, f"{MONTHS_FR[int(m[5:]) - 1]} {m[:4]}") for m in months],
        "querystring": request.GET.urlencode(),
    })
