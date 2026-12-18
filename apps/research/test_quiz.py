from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Quiz, QuizAttempt, QuizQuestion


class QuizTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("init_mycogen", verbosity=0)
        cls.al = User.objects.create_user("agent", password="x", first_name="Aina", last_name="Rabe")
        cls.al.groups.add(Group.objects.get(role_code__code="AL"))
        cls.stg = User.objects.create_user("stagiaire", password="x", first_name="Toky")
        cls.stg.groups.add(Group.objects.get(role_code__code="STG"))
        cls.sl = User.objects.create_user("superviseur", password="x")
        cls.sl.groups.add(Group.objects.get(role_code__code="SL"))
        cls.quiz = Quiz.objects.create(title="Bacilloscopie", published=True, max_attempts=2, pass_mark=50)
        cls.q1 = QuizQuestion.objects.create(quiz=cls.quiz, order=1, text="Coloration de Ziehl ?",
                                             choices="*Fuchsine phéniquée\nBleu de méthylène seul\nGram")
        cls.q2 = QuizQuestion.objects.create(quiz=cls.quiz, order=2, text="Cotations possibles ?", points=2,
                                             choices="*1+\n*2+\n5+", explanation="Échelle OMS / UICTMR")
        cls.draft = Quiz.objects.create(title="Quiz en préparation")
        QuizQuestion.objects.create(quiz=cls.draft, text="Secret ?", choices="*Oui\nNon")

    def take(self, user, answers):
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse("research:quiz_take", args=[self.quiz.pk])).status_code, 200)
        return self.client.post(reverse("research:quiz_take", args=[self.quiz.pk]), answers, follow=True)

    def test_question_parsing_and_validation(self):
        self.assertEqual(self.q1.options[0], ("Fuchsine phéniquée", True))
        self.assertFalse(self.q1.multiple)
        self.assertTrue(self.q2.multiple)
        self.assertTrue(self.q2.is_right([0, 1]))
        self.assertFalse(self.q2.is_right([0]))           # tout ou rien
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            QuizQuestion(quiz=self.quiz, text="?", choices="A\nB").clean()

    def test_take_score_and_leaderboard(self):
        r = self.take(self.al, {f"q{self.q1.pk}": "0", f"q{self.q2.pk}": ["0", "1"]})
        self.assertContains(r, "3 / 3")
        self.assertContains(r, "Échelle OMS / UICTMR")        # correction affichée
        r = self.take(self.stg, {f"q{self.q1.pk}": "1", f"q{self.q2.pk}": ["0", "1"]})
        self.assertContains(r, "2 / 3")
        a = QuizAttempt.objects.get(user=self.stg)
        self.assertEqual((a.score, a.max_score, a.percent, a.passed), (2, 3, 67, True))
        page = self.client.get(self.quiz.get_absolute_url())
        self.assertContains(page, "Classement")
        self.assertContains(page, "Aina Rabe")
        self.assertNotContains(page, "Fuchsine phéniquée")    # les réponses ne sont pas montrées sur la fiche
        home = self.client.get(reverse("research:quiz_home"))
        self.assertContains(home, "Classement général")
        self.assertContains(home, "Bacilloscopie")
        self.assertNotContains(home, "Quiz en préparation")   # brouillon invisible
        # 2 tentatives autorisées : la 3e est refusée
        self.take(self.stg, {f"q{self.q1.pk}": "0"})
        r = self.client.get(reverse("research:quiz_take", args=[self.quiz.pk]), follow=True)
        self.assertContains(r, "Nombre de tentatives atteint")

    def test_permissions_and_draft(self):
        self.client.force_login(self.al)
        self.assertEqual(self.client.get(self.draft.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(reverse("research:quiz_create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("research:quizquestion_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("research:quiz_export", args=[self.quiz.pk])).status_code, 403)
        other = QuizAttempt.objects.create(quiz=self.quiz, user=self.stg, submitted_at=timezone.now())
        self.assertEqual(self.client.get(reverse("research:quiz_attempt", args=[other.pk])).status_code, 403)
        self.client.force_login(self.sl)
        page = self.client.get(self.draft.get_absolute_url())
        self.assertContains(page, "Secret ?")
        self.assertContains(page, "Ajouter une question")
        csv = self.client.get(reverse("research:quiz_export", args=[self.quiz.pk]))
        self.assertTrue(csv.content.decode("utf-8").startswith("﻿Rang;Participant"))
        r = self.client.post(reverse("research:quiz_create"), {"title": "Nouveau", "level": "BEG", "pass_mark": 50,
                                                               "max_attempts": 1, "show_answers": "on"})
        self.assertEqual(r.status_code, 302)

    def test_time_limit(self):
        self.quiz.time_limit_min = 5
        self.quiz.save()
        self.client.force_login(self.al)
        self.assertContains(self.client.get(reverse("research:quiz_take", args=[self.quiz.pk])), "quiz-timer")
        QuizAttempt.objects.filter(user=self.al).update(started_at=timezone.now() - timedelta(minutes=10))
        r = self.client.post(reverse("research:quiz_take", args=[self.quiz.pk]), {f"q{self.q1.pk}": "0"}, follow=True)
        self.assertContains(r, "après la limite de temps")
        self.assertEqual(QuizAttempt.objects.get(user=self.al).score, 0)
