"""Server-side grants for the school's deputy accounts.

A legacy null grant retains existing privileges. An explicit list is a deny-by-
default allowlist. It never gives a deputy a manager or platform-admin role.
"""
from .models import SchoolAccount

FEATURE_CHOICES = (
    ("attendance", "ثبت و تأیید حضور و غیاب"),
    ("records", "سوابق غیبت و پروندهٔ دانش‌آموز"),
    ("students", "دانش‌آموزان و کلاس‌ها"),
    ("grades", "نمره و کارنامه"),
    ("teachers", "حساب دبیر و تخصیص درس"),
    ("timetable", "برنامهٔ هفتگی و زنگ‌ها"),
    ("substitutions", "دبیر جایگزین"),
    ("access", "درخواست‌های دسترسی دبیران"),
    ("work_inbox", "کارهای امروز معاون"),
    ("parent_portal", "دعوت و درخواست‌های اولیا"),
    ("sms", "پنل پیامک"),
    ("announcements", "اطلاع‌رسانی"),
    ("progress", "گزارش دوره‌ای اولیا"),
    ("accounting", "حسابداری"),
    ("subscription", "اشتراک و پرداخت"),
    ("online_class", "اشتراک کلاس آنلاین"),
)
_FEATURES = dict(FEATURE_CHOICES)
ROUTE_FEATURES = {
    "attendance": ("attendance", "attendance_approvals", "attendance_approve_all", "attendance_approval_action"),
    "records": ("records", "student_files", "student_file", "note_delete"),
    "students": ("students", "student_add", "student_edit", "student_import", "student_template", "class_add", "class_delete"),
    "grades": ("school_grades", "grade_edit", "report_item_edit", "report_card_issue", "report_card_print", "report_card_docx"),
    "teachers": ("teachers", "toggle_teacher_account"),
    "timetable": ("timetable",),
    "substitutions": ("teacher_substitutions",),
    "access": ("access_requests", "access_decide"),
    "work_inbox": ("deputy_work_inbox",),
    "parent_portal": ("parent_portal:school",),
    "sms": ("sms", "sms_charge", "sms_exit", "sms_principal_report", "sms_teacher_mobiles", "sms_teacher_announcement"),
    "announcements": ("announcements", "announcement_send"),
    "progress": ("progress_reports", "progress_settings", "progress_decide"),
    "accounting": ("accounting", "accounting_entry_add", "accounting_entry_delete", "accounting_bulk_charge", "accounting_student", "accounting_debt_sms", "accounting_sms_settings"),
    "subscription": ("subscription", "cancel_payment_request"),
    "online_class": ("online_billing:plans",),
}
_BY_ROUTE = {route: key for key, routes in ROUTE_FEATURES.items() for route in routes}
_SAFE_SHELL = {"dashboard", "account_settings"}


def is_scoped_deputy(account):
    return account is not None and account.role == SchoolAccount.DEPUTY and account.feature_flags is not None


def has_school_feature(account, feature):
    if account is None or account.role not in (SchoolAccount.MANAGER, SchoolAccount.DEPUTY):
        return False
    if feature == "backup":
        return not is_scoped_deputy(account)
    if feature not in _FEATURES:
        return False
    if not is_scoped_deputy(account):
        return True
    # Malformed stored values must fail closed instead of being treated as full access.
    return isinstance(account.feature_flags, list) and feature in account.feature_flags


def school_route_allowed(account, view_name):
    if not is_scoped_deputy(account):
        return True
    if view_name in _SAFE_SHELL:
        return True
    return has_school_feature(account, _BY_ROUTE.get(view_name))


def visible_school_features(account):
    return {key: has_school_feature(account, key) for key in (*_FEATURES, "backup")}
