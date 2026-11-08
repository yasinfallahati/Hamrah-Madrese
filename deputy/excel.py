from collections import Counter, defaultdict
from io import BytesIO
from itertools import islice
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .models import Attendance, SchoolClass, SMSLog, Student, StudentNote
from .utils import fa_number, jalali, jalali_month_label, normalize_mobile, to_en_digits

HEAD_FILL = PatternFill("solid", fgColor="4F46E5")
IMPORT_MAX_ROWS = 5000
IMPORT_MAX_UNZIPPED_BYTES = 50 * 1024 * 1024
HEAD_FONT = Font(bold=True, color="FFFFFF", name="Tahoma", size=11)
BODY_FONT = Font(name="Tahoma", size=10)
ZEBRA = PatternFill("solid", fgColor="EEF2FF")
THIN = Side(style="thin", color="C7D2FE")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)

TEMPLATE_HEADERS = ["کلاس", "نام", "نام خانوادگی", "موبایل ولی"]


def _sheet(wb, title, headers, rows, widths):
    ws = wb.create_sheet(title)
    ws.sheet_view.rightToLeft = True
    ws.append(headers)
    for r in rows:
        ws.append([
            "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value
            for value in r
        ])
    for c, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    for i, row in enumerate(ws.iter_rows(), 1):
        for cell in row:
            cell.border = BORDER
            cell.alignment = CENTER
            if i == 1:
                cell.fill, cell.font = HEAD_FILL, HEAD_FONT
            else:
                cell.font = BODY_FONT
                if i % 2 == 0:
                    cell.fill = ZEBRA
    ws.row_dimensions[1].height = 26
    ws.freeze_panes = "A2"
    if ws.max_row > 1:
        ws.auto_filter.ref = ws.dimensions
    return ws


def _bytes(wb):
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def template_xlsx():
    wb = Workbook()
    wb.remove(wb.active)
    _sheet(wb, "دانش‌آموزان", TEMPLATE_HEADERS,
           [["هفتم الف", "علی", "محمدی", "09120000000"], ["هفتم ب", "سارا", "رضایی", "09350000000"]],
           [16, 18, 22, 18])
    return _bytes(wb)


def import_students(fileobj, school):
    """Returns (created, updated, errors)."""
    # An .xlsx is a zip, so a tiny upload could unpack to gigabytes; check before reading it.
    with ZipFile(fileobj) as archive:
        if sum(item.file_size for item in archive.infolist()) > IMPORT_MAX_UNZIPPED_BYTES:
            raise ValueError("The workbook unpacks to too much data.")
    fileobj.seek(0)
    wb = load_workbook(fileobj, read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        # One extra row beyond the limit, to tell a full file from an oversized one.
        rows = list(islice(ws.iter_rows(values_only=True), IMPORT_MAX_ROWS + 2))
    finally:
        wb.close()
    if not rows:
        return 0, 0, ["فایل خالی است."]
    if len(rows) > IMPORT_MAX_ROWS + 1:
        return 0, 0, [f"این فایل بیش از {fa_number(IMPORT_MAX_ROWS)} ردیف دارد؛ آن را به چند فایل تقسیم کنید."]
    header = [str(h or "").strip() for h in rows[0]]
    try:
        idx = {h: header.index(h) for h in TEMPLATE_HEADERS}
    except ValueError:
        return 0, 0, ["ستون‌ها باید دقیقاً این‌ها باشند: " + "، ".join(TEMPLATE_HEADERS)]
    created = updated = 0
    errors = []
    for n, row in enumerate(rows[1:], 2):
        get = lambda k: str(row[idx[k]] or "").strip() if idx[k] < len(row) else ""
        cname, first, last = get("کلاس"), get("نام"), get("نام خانوادگی")
        raw_mobile = to_en_digits(get("موبایل ولی")).replace(".0", "")
        if not (cname or first or last):
            continue
        if not (cname and first and last):
            errors.append(f"ردیف {n}: کلاس، نام و نام خانوادگی لازم است.")
            continue
        if len(cname) > 60 or len(first) > 80 or len(last) > 80:
            errors.append(f"ردیف {n}: کلاس، نام یا نام خانوادگی بیش از حد طولانی است.")
            continue
        mobile = normalize_mobile(raw_mobile)
        if raw_mobile and not mobile:
            errors.append(f"ردیف {n}: شماره موبایل «{raw_mobile}» نامعتبر است (بدون شماره ذخیره شد).")
        klass, _ = SchoolClass.objects.get_or_create(school=school, name=cname)
        st, was_created = Student.objects.update_or_create(
            school=school, first_name=first, last_name=last, school_class=klass,
            defaults={"parent_mobile": mobile, "is_active": True})
        created += was_created
        updated += not was_created
    return created, updated, errors


def backup_xlsx(school):
    wb = Workbook()
    wb.remove(wb.active)
    students = list(Student.objects.filter(school=school).select_related("school_class"))
    records = list(Attendance.objects.filter(school=school, approved=True).select_related("student__school_class", "bell").order_by("date", "bell__number"))

    _sheet(wb, "دانش‌آموزان", ["ردیف", "کلاس", "نام", "نام خانوادگی", "موبایل ولی", "فعال"],
           [[i, s.school_class.name, s.first_name, s.last_name, s.parent_mobile, "بله" if s.is_active else "خیر"]
            for i, s in enumerate(students, 1)], [8, 16, 18, 22, 16, 8])

    _sheet(wb, "همه غیبت و تأخیرها", ["ردیف", "تاریخ", "روز هفته", "کلاس", "دانش‌آموز", "وضعیت", "توضیح", "زنگ"],
           [[i, jalali(r.date), jalali(r.date, "%A"), r.student.school_class.name, r.student.full_name,
             r.get_status_display(), r.note, r.bell.number if r.bell else ""] for i, r in enumerate(records, 1)],
           [8, 14, 12, 16, 26, 10, 30, 8])

    notes = StudentNote.objects.filter(school=school).select_related("student__school_class").order_by("date", "pk")
    _sheet(wb, "یادداشت‌های دانش‌آموزان", ["ردیف", "تاریخ", "کلاس", "دانش‌آموز", "یادداشت"],
           [[i, jalali(n.date), n.student.school_class.name, n.student.full_name, n.text] for i, n in enumerate(notes, 1)],
           [8, 14, 16, 26, 60])

    per_student = defaultdict(lambda: [0, 0])
    for r in records:
        per_student[r.student][0 if r.status == "absent" else 1] += 1
    ps_rows = sorted(([s.school_class.name, s.full_name, a, l, a + l] for s, (a, l) in per_student.items()),
                     key=lambda x: -x[2])
    ws_ps = _sheet(wb, "خلاصه هر دانش‌آموز", ["کلاس", "دانش‌آموز", "غیبت", "تأخیر", "جمع"], ps_rows, [16, 26, 10, 10, 10])

    classes = list(SchoolClass.objects.filter(school=school))
    per_class = {c.name: [0, 0, 0] for c in classes}
    for c in classes:
        per_class[c.name][2] = sum(1 for s in students if s.school_class_id == c.id)
    for r in records:
        per_class[r.student.school_class.name][0 if r.status == "absent" else 1] += 1
    ws_pc = _sheet(wb, "خلاصه کلاس‌ها", ["کلاس", "غیبت", "تأخیر", "تعداد دانش‌آموز"],
                   [[k, *v] for k, v in per_class.items()], [16, 10, 10, 16])

    days = Counter()
    months = {}
    for r in records:
        key = jalali(r.date, "%Y/%m")
        months.setdefault(key, [0, 0])[0 if r.status == "absent" else 1] += 1
        if r.status == "absent":
            days[jalali(r.date)] += 1
    ws_tr = _sheet(wb, "روند ماهانه", ["ماه", "غیبت", "تأخیر"], [[k, *v] for k, v in sorted(months.items())], [14, 10, 10])
    ws_day = _sheet(wb, "روند روزانه", ["تاریخ", "تعداد غیبت"], sorted(days.items()), [14, 14])

    _sheet(wb, "گزارش پیامک‌ها", ["زمان", "شماره", "نوع", "وضعیت", "متن", "خطا"],
           [[jalali(s.created_at.date()) + " " + s.created_at.astimezone().strftime("%H:%M"), s.phone,
             s.get_kind_display(), s.get_status_display(), s.message, s.error]
            for s in SMSLog.objects.filter(school=school)],
           [18, 14, 12, 12, 60, 30])

    # ---- charts sheet
    ch = wb.create_sheet("نمودارها", 0)
    ch.sheet_view.rightToLeft = True
    ch["A1"] = "گزارش تصویری غیبت‌ها — همیار مدرسه"
    ch["A1"].font = Font(bold=True, size=16, name="Tahoma", color="4F46E5")

    def bar(ws, title, cols, rows_n, anchor, ytitle="تعداد"):
        c = BarChart()
        c.title, c.y_axis.title, c.height, c.width = title, ytitle, 8, 16
        c.add_data(Reference(ws, min_col=cols[0], max_col=cols[1], min_row=1, max_row=rows_n + 1), titles_from_data=True)
        c.set_categories(Reference(ws, min_col=1 if ws is not ws_ps else 2, min_row=2, max_row=rows_n + 1))
        ch.add_chart(c, anchor)

    if per_class:
        bar(ws_pc, "غیبت و تأخیر به تفکیک کلاس", (2, 3), len(per_class), "A3")
    if months:
        lc = LineChart()
        lc.title, lc.height, lc.width = "روند ماهانه غیبت و تأخیر", 8, 16
        lc.add_data(Reference(ws_tr, min_col=2, max_col=3, min_row=1, max_row=len(months) + 1), titles_from_data=True)
        lc.set_categories(Reference(ws_tr, min_col=1, min_row=2, max_row=len(months) + 1))
        ch.add_chart(lc, "K3")
    if ps_rows:
        bar(ws_ps, "پرغیبت‌ترین دانش‌آموزان", (3, 3), min(10, len(ps_rows)), "A20")
    if days:
        lc2 = LineChart()
        lc2.title, lc2.height, lc2.width = "روند روزانه غیبت", 8, 16
        lc2.add_data(Reference(ws_day, min_col=2, min_row=1, max_row=len(days) + 1), titles_from_data=True)
        lc2.set_categories(Reference(ws_day, min_col=1, min_row=2, max_row=len(days) + 1))
        ch.add_chart(lc2, "K20")
    if records:
        ws_pie = _sheet(wb, "نسبت وضعیت", ["وضعیت", "تعداد"],
                        [["غیبت", sum(1 for r in records if r.status == "absent")],
                         ["تأخیر", sum(1 for r in records if r.status == "late")]], [12, 10])
        pc = PieChart()
        pc.title, pc.height, pc.width = "نسبت غیبت به تأخیر", 8, 12
        pc.add_data(Reference(ws_pie, min_col=2, min_row=1, max_row=3), titles_from_data=True)
        pc.set_categories(Reference(ws_pie, min_col=1, min_row=2, max_row=3))
        ch.add_chart(pc, "A37")
    return _bytes(wb)
