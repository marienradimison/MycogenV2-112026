"""MycoLearn — quiz : création (questions à choix unique ou multiple), passage, correction automatique et classements.

    Quiz / QuizQuestion : gérés par les rôles qui gèrent MycoLearn (SL, RSR, RQ/CQ, CDS).
    Tous les utilisateurs passent les quiz publiés et ouverts ; chaque participation (QuizAttempt) est notée en
    tout ou rien par question. Classement d'un quiz : meilleure participation de chacun (score, puis durée) ;
    classement général : somme des meilleurs scores sur l'ensemble des quiz.
"""
import csv
import random
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.core.crud import Crud

from .models import Quiz, QuizAttempt, QuizQuestion

MANAGE = "research.change_quiz"


def person(user):
    return (user.get_full_name() or user.username) if user else "—"


def fmt_duration(seconds):
    if seconds is None:
        return "—"
    m, s = divmod(int(seconds), 60)
    return f"{m} min {s:02d} s" if m else f"{s} s"


def visible_quizzes(user):
    qs = Quiz.objects.select_related("domain")
    return qs if user.has_perm(MANAGE) else qs.filter(published=True)


def leaderboard(quiz):
    """Meilleure participation envoyée de chaque utilisateur : score décroissant, puis durée, puis date."""
    best = {}
    for a in quiz.attempts.filter(submitted_at__isnull=False).select_related("user"):
        key = (-a.score, a.duration_s or 0, a.submitted_at)
        if a.user_id not in best or key < best[a.user_id][0]:
            best[a.user_id] = (key, a)
    rows = [a for _, a in sorted(best.values(), key=lambda t: t[0])]
    for i, a in enumerate(rows, 1):
        a.rank, a.duration_label, a.name = i, fmt_duration(a.duration_s), person(a.user)
    return rows


def global_leaderboard(quizzes):
    """Classement général : somme des meilleurs scores, nombre de quiz passés, réussite moyenne."""
    totals = {}
    for quiz in quizzes:
        for a in leaderboard(quiz):
            t = totals.setdefault(a.user_id, {"user_id": a.user_id, "name": a.name, "points": 0, "max": 0, "quizzes": 0, "passed": 0})
            t["points"] += a.score
            t["max"] += a.max_score
            t["quizzes"] += 1
            t["passed"] += a.passed
    rows = sorted(totals.values(), key=lambda t: (-t["points"], -t["passed"], t["name"].lower()))
    for i, t in enumerate(rows, 1):
        t["rank"] = i
        t["percent"] = round(100 * t["points"] / t["max"]) if t["max"] else 0
    return rows


def user_attempts(quiz, user):
    return quiz.attempts.filter(user=user)


def can_start(quiz, user):
    """(peut commencer / reprendre ?, motif sinon)."""
    if not quiz.is_open:
        return False, "Ce quiz n'est pas ouvert." if quiz.published else "Ce quiz n'est pas encore publié."
    if not quiz.questions.exists():
        return False, "Ce quiz ne contient pas encore de question."
    if pending_attempt(quiz, user):
        return True, ""
    done = user_attempts(quiz, user).filter(submitted_at__isnull=False).count()
    if quiz.max_attempts and done >= quiz.max_attempts:
        return False, f"Nombre de tentatives atteint ({quiz.max_attempts})."
    return True, ""


def pending_attempt(quiz, user):
    return user_attempts(quiz, user).filter(submitted_at__isnull=True).first()


def quiz_context(obj, request):
    user = request.user
    manage = user.has_perm(MANAGE)
    if not obj.published and not manage:
        raise Http404
    questions = list(obj.questions.all())
    ok, reason = can_start(obj, user)
    mine = list(user_attempts(obj, user).filter(submitted_at__isnull=False))
    for a in mine:
        a.duration_label = fmt_duration(a.duration_s)
    board = leaderboard(obj)
    return {"back_url": reverse("research:quiz_home"), "questions": questions, "n_questions": len(questions),
            "total_points": sum(q.points for q in questions), "can_start": ok, "start_reason": reason,
            "pending": pending_attempt(obj, user), "my_attempts": mine, "board": board,
            "my_rank": next((a.rank for a in board if a.user_id == user.pk), None),
            "can_manage": manage, "attempt_count": obj.attempts.filter(submitted_at__isnull=False).count()}


class QuizForm(forms.ModelForm):
    class Meta:
        model = Quiz
        fields = ["title", "domain", "level", "resource", "description", "time_limit_min", "pass_mark",
                  "max_attempts", "shuffle", "show_answers", "opens_at", "closes_at", "published"]
        widgets = {"opens_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                   "closes_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
                   "description": forms.Textarea(attrs={"rows": 3})}

    def clean_pass_mark(self):
        v = self.cleaned_data["pass_mark"]
        if v > 100:
            raise forms.ValidationError("Le seuil est un pourcentage (0 à 100).")
        return v

    def clean(self):
        data = super().clean()
        if data.get("opens_at") and data.get("closes_at") and data["closes_at"] <= data["opens_at"]:
            self.add_error("closes_at", "La clôture doit suivre l'ouverture.")
        return data


class QuizQuestionForm(forms.ModelForm):
    class Meta:
        model = QuizQuestion
        fields = ["quiz", "order", "text", "image", "choices", "points", "explanation"]
        widgets = {"text": forms.Textarea(attrs={"rows": 3}),
                   "choices": forms.Textarea(attrs={"rows": 6, "placeholder": "*Bonne réponse\nAutre réponse\nAutre réponse"}),
                   "explanation": forms.Textarea(attrs={"rows": 2})}


CRUDS = [
    Crud(
        Quiz, "quiz",
        form_class=QuizForm,
        fields=QuizForm.Meta.fields,
        list_display=["title", "domain", "level", "time_limit_min", "max_attempts", "published", "closes_at"],
        search_fields=["title", "description"],
        list_filter=["domain", "level", "published"],
        icon="bi-patch-question",
        detail_template="research/quiz_detail.html",
        extra_context=quiz_context,
        header_links=[("Quiz et classements", "research:quiz_home", "bi-trophy")],
    ),
    Crud(
        QuizQuestion, "quizquestion",
        parent="quiz",
        form_class=QuizQuestionForm,
        fields=QuizQuestionForm.Meta.fields,
        list_display=["quiz", "order", "text", "points"],
        search_fields=["quiz__title", "text"],
        list_filter=["quiz"],
        icon="bi-question-circle",
    ),
]


@login_required
@permission_required("research.view_quiz", raise_exception=True)
def quiz_home(request):
    """Quiz publiés (ouverts / à venir / clôturés), mes résultats et classement général."""
    user = request.user
    quizzes = list(visible_quizzes(user))
    done = {}
    for a in QuizAttempt.objects.filter(user=user, submitted_at__isnull=False):
        if a.quiz_id not in done or a.score > done[a.quiz_id].score:
            done[a.quiz_id] = a
    for q in quizzes:
        q.best = done.get(q.pk)
        q.n_questions = q.questions.count()
    published = [q for q in quizzes if q.published]
    return render(request, "research/quiz_home.html", {
        "quizzes": quizzes, "board": global_leaderboard(published), "can_manage": user.has_perm(MANAGE),
        "can_add": user.has_perm("research.add_quiz")})


@login_required
@permission_required("research.view_quiz", raise_exception=True)
def take(request, pk):
    """Passage du quiz : une participation est ouverte à l'affichage (chronomètre), notée à l'envoi."""
    quiz = get_object_or_404(visible_quizzes(request.user), pk=pk)
    attempt = pending_attempt(quiz, request.user)
    if attempt is None:
        ok, reason = can_start(quiz, request.user)
        if not ok:
            messages.warning(request, reason)
            return redirect(quiz.get_absolute_url())
        questions = list(quiz.questions.all())
        if quiz.shuffle:
            random.shuffle(questions)
        attempt = QuizAttempt.objects.create(quiz=quiz, user=request.user, order=[q.pk for q in questions])
    elif not quiz.is_open:
        messages.warning(request, "Ce quiz est clôturé.")
        return redirect(quiz.get_absolute_url())

    by_id = {q.pk: q for q in quiz.questions.all()}
    questions = [by_id[i] for i in attempt.order if i in by_id] + \
                [q for i, q in by_id.items() if i not in attempt.order]

    if request.method == "POST":
        now = timezone.now()
        answers, score = {}, 0
        for q in questions:
            picked = sorted({int(v) for v in request.POST.getlist(f"q{q.pk}") if v.isdigit()
                             and int(v) < len(q.options)})
            answers[str(q.pk)] = picked
            if q.is_right(picked):
                score += q.points
        attempt.answers, attempt.score = answers, score
        attempt.max_score = sum(q.points for q in questions)
        attempt.submitted_at = now
        # marge de 30 s pour l'envoi automatique en fin de chrono
        attempt.late = bool(attempt.deadline and now > attempt.deadline + timedelta(seconds=30))
        if attempt.late:
            attempt.score = 0
        attempt.save()
        if attempt.late:
            messages.error(request, "Réponses envoyées après la limite de temps : participation notée 0.")
        else:
            messages.success(request, f"Réponses envoyées : {attempt.score} / {attempt.max_score} ({attempt.percent} %).")
        return redirect("research:quiz_attempt", attempt.pk)

    remaining = None
    if attempt.deadline:
        remaining = max(0, int((attempt.deadline - timezone.now()).total_seconds()))
    return render(request, "research/quiz_take.html", {
        "quiz": quiz, "attempt": attempt, "questions": questions, "remaining": remaining,
        "back_url": quiz.get_absolute_url()})


@login_required
@permission_required("research.view_quiz", raise_exception=True)
def attempt_detail(request, pk):
    """Résultat d'une participation (et correction si le quiz l'autorise ; toujours pour les gestionnaires)."""
    attempt = get_object_or_404(QuizAttempt.objects.select_related("quiz", "user"), pk=pk)
    manage = request.user.has_perm(MANAGE)
    if attempt.user_id != request.user.pk and not manage:
        raise PermissionDenied
    if attempt.submitted_at is None:
        return redirect("research:quiz_take", attempt.quiz_id)
    quiz = attempt.quiz
    show = quiz.show_answers or manage
    rows = []
    by_id = {q.pk: q for q in quiz.questions.all()}
    for qid in attempt.order or list(by_id):
        q = by_id.get(qid)
        if q is None:
            continue
        picked = set(attempt.answers.get(str(q.pk), []))
        rows.append({"q": q, "right": q.is_right(picked) and not attempt.late,
                     "options": [{"text": t, "correct": ok, "picked": i in picked} for i, (t, ok) in enumerate(q.options)]})
    board = leaderboard(quiz)
    return render(request, "research/quiz_attempt.html", {
        "quiz": quiz, "attempt": attempt, "rows": rows, "show": show, "duration": fmt_duration(attempt.duration_s),
        "rank": next((a.rank for a in board if a.pk == attempt.pk), None), "n_board": len(board),
        "participant": person(attempt.user), "back_url": quiz.get_absolute_url()})


@login_required
@permission_required(MANAGE, raise_exception=True)
def export_results(request, pk):
    """Toutes les participations envoyées d'un quiz (CSV UTF-8 avec BOM, séparateur « ; »)."""
    quiz = get_object_or_404(Quiz, pk=pk)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="quiz_{quiz.pk}_resultats.csv"'
    resp.write("﻿")
    w = csv.writer(resp, delimiter=";")
    best = {a.pk: a.rank for a in leaderboard(quiz)}
    w.writerow(["Rang", "Participant", "Identifiant", "Commencé le", "Envoyé le", "Durée", "Points",
                "Points possibles", "Score (%)", "Réussi", "Hors délai"])
    for a in quiz.attempts.filter(submitted_at__isnull=False).select_related("user").order_by("-score", "submitted_at"):
        w.writerow([best.get(a.pk, ""), person(a.user), a.user.username,
                    timezone.localtime(a.started_at).strftime("%d/%m/%Y %H:%M"),
                    timezone.localtime(a.submitted_at).strftime("%d/%m/%Y %H:%M"), fmt_duration(a.duration_s),
                    a.score, a.max_score, a.percent, "Oui" if a.passed else "Non", "Oui" if a.late else "Non"])
    return resp
