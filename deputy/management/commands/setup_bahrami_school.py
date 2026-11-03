from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from deputy.models import GradeAssessment, School, SchoolSubject, TeachingAssignment
from deputy.vocational_subjects import READY_MAJORS, RENAMED_SUBJECTS, SUBJECTS

SCHOOL_NAME = "هنرستان شهید بهرامی"
OLD_SCHOOL_NAMES = ("مدرسه شهید بهرامی", SCHOOL_NAME)


class Command(BaseCommand):
    help = (
        "Rename the Shahid Bahrami school and replace all its subjects with the official list of its three majors. "
        "Subjects not on that list are deleted, so run it once. Grades are never lost: it stops instead."
    )

    def add_arguments(self, parser):
        parser.add_argument("--school-code", help="The school's code, when its name is not one of the known names.")
        parser.add_argument("--dry-run", action="store_true", help="Report the changes without saving them.")

    def _school(self, code):
        schools = School.objects.filter(code=code) if code else School.objects.filter(name__in=OLD_SCHOOL_NAMES)
        if schools.count() != 1:
            raise CommandError("Exactly one school must match; pass the right one with --school-code.")
        return schools.get()

    def _move_assignments(self, school, old):
        moved, dropped = [], []
        for assignment in TeachingAssignment.objects.filter(subject__in=old).select_related("subject", "school_class"):
            label = f"{assignment.school_class} / {assignment.subject.name}"
            target = RENAMED_SUBJECTS.get(assignment.subject.name)
            if target:
                assignment.subject = SchoolSubject.objects.get(school=school, name=target)
                assignment.save(update_fields=["subject"])
                moved.append(f"{label} -> {target}")
            elif GradeAssessment.objects.filter(assignment=assignment).exists():
                raise CommandError(f"«{label}» has grades but no official subject; add it to RENAMED_SUBJECTS first.")
            else:
                dropped.append(label)
        return moved, dropped

    @transaction.atomic
    def handle(self, *args, **options):
        school = self._school(options["school_code"])
        school.name = SCHOOL_NAME
        school.majors = list(READY_MAJORS)
        school.save(update_fields=["name", "majors"])
        school.add_official_subjects()
        official = {name for groups in SUBJECTS.values() for names in groups.values() for name in names}
        old = SchoolSubject.objects.filter(school=school).exclude(name__in=official)
        old_names = list(old.values_list("name", flat=True))
        moved, dropped = self._move_assignments(school, old)
        old.delete()
        self.stdout.write(f"School: {school.name} ({school.code})")
        self.stdout.write(f"Official subjects: {len(official)}")
        self.stdout.write(f"Deleted subjects: {', '.join(old_names) or 'none'}")
        self.stdout.write(f"Moved assignments: {'; '.join(moved) or 'none'}")
        self.stdout.write(f"Deleted assignments without grades: {'; '.join(dropped) or 'none'}")
        if options["dry_run"]:
            transaction.set_rollback(True)
            self.stdout.write("Dry run: nothing was saved.")
