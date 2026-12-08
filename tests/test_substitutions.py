from datetime import timedelta

from django.urls import reverse

from deputy.models import SchoolAccount, TeachingAssignment, TimetableSlot, weekday_index
from deputy.substitution_models import TeacherSubstitution
from deputy.substitutions import effective_teacher_slots
from tests.test_bells import Fixture


class SubstitutionTests(Fixture):
    def setUp(self):
        super().setUp()
        self.date = self.today + timedelta(days=1) if weekday_index(self.today) == 6 else self.today
        self.slot = TimetableSlot.objects.create(
            assignment=self.a_persian, bell=self.bell1, weekday=weekday_index(self.date),
        )
        self.as_deputy()
        self.url = reverse("teacher_substitutions")

    def decide(self, candidate, action="assign", slot=None):
        return self.client.post(self.url, {
            "date": self.date.isoformat(), "slot": (slot or self.slot).pk,
            "substitute": candidate.pk, "action": action,
        })

    def test_confirm_reassigns_one_date_then_can_cancel(self):
        self.assertEqual(self.decide(self.teacher2).status_code, 302)
        change = TeacherSubstitution.objects.get()
        self.assertEqual((change.approved_by, change.substitute, change.bell), (self.deputy, self.teacher2, self.bell1))
        self.assertTrue(effective_teacher_slots(self.teacher2, self.date).filter(pk=self.slot.pk).exists())
        self.assertFalse(effective_teacher_slots(self.teacher, self.date).filter(pk=self.slot.pk).exists())
        self.assertTrue(effective_teacher_slots(self.teacher, self.date + timedelta(days=7)).filter(pk=self.slot.pk).exists())
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.teacher, self.teacher)
        self.decide(self.teacher2, action="cancel")
        self.assertFalse(TeacherSubstitution.objects.exists())
        self.assertTrue(effective_teacher_slots(self.teacher, self.date).filter(pk=self.slot.pk).exists())

    def test_busy_or_other_school_teacher_is_rejected(self):
        other = self.account("other-teacher", self.other_school, SchoolAccount.TEACHER)
        busy_assignment = TeachingAssignment.objects.create(
            school_account=self.teacher2, subject=self.persian, school_class=self.klass2,
        )
        other_slot = TimetableSlot.objects.create(
            assignment=busy_assignment, bell=self.bell1, weekday=weekday_index(self.date),
        )
        response = self.client.get(self.url, {"slot": self.slot.pk, "date": self.date.isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(self.teacher2, list(response.context["candidates"]))
        self.decide(self.teacher2)
        self.decide(other)
        self.assertFalse(TeacherSubstitution.objects.exists())
        other_slot.delete()
        self.decide(self.teacher2)
        self.assertTrue(TeacherSubstitution.objects.exists())

    def test_substitute_cannot_take_two_classes_at_the_same_time(self):
        current = self.account("current", self.school, SchoolAccount.TEACHER)
        assignment = TeachingAssignment.objects.create(
            school_account=current, subject=self.persian, school_class=self.klass2,
        )
        second = TimetableSlot.objects.create(
            assignment=assignment, bell=self.bell1, weekday=weekday_index(self.date),
        )
        self.decide(self.teacher2)
        self.decide(self.teacher2, slot=second)
        self.assertEqual(list(TeacherSubstitution.objects.values_list("slot_id", flat=True)), [self.slot.pk])

    def test_teacher_cannot_confirm_substitutions(self):
        self.as_teacher()
        self.assertEqual(self.decide(self.teacher2).status_code, 403)
        self.assertFalse(TeacherSubstitution.objects.exists())
