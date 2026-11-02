# Report card order of the general subjects, as words found in a school's own subject
# names. The first match wins, so "عربی" must stay above "زبان" ("عربی، زبان قرآن").
# Anything else (the vocational subjects) follows them alphabetically.
SUBJECT_ORDER = (
    ("فارسی",),
    ("نگارش",),
    ("دین",),
    ("عربی",),
    ("قرآن", "قران"),
    ("زبان",),
    ("تربیت بدنی", "ورزش"),
    ("الزامات",),
    ("ریاضی",),
    ("فیزیک",),
    ("شیمی",),
    ("جغرافی",),
    ("آمادگی",),
    ("تاریخ",),
    ("محیط زیست",),
    ("سلامت",),
    ("مدیریت خانواده",),
    ("اخلاق",),
)

SUGGESTED_SUBJECTS = {
    "10": {
        "label": "پایه دهم",
        "subjects": [
            "فارسی ۱",
            "نگارش ۱",
            "دین و زندگی ۱",
            "عربی، زبان قرآن ۱",
            "زبان انگلیسی ۱",
            "تربیت بدنی ۱",
            "الزامات محیط کار",
            "ریاضی ۱",
            "فیزیک",
            "شیمی",
            "جغرافیای ایران",
            "آمادگی دفاعی",
            "دانش فنی پایه",
            "نگهداری سیستم‌های رایانه‌ای",
            "ارائه‌دهنده خدمات رایانه‌ای",
        ],
        "optional": ["هوش مصنوعی"],
    },
    "11": {
        "label": "پایه یازدهم",
        "subjects": [
            "فارسی ۲",
            "نگارش ۲",
            "دین و زندگی ۲",
            "عربی، زبان قرآن ۲",
            "زبان انگلیسی ۲",
            "تربیت بدنی ۲",
            "انسان و محیط زیست",
            "ریاضی ۲",
            "تاریخ معاصر ایران",
            "کاربرد فناوری‌های نوین",
            "اخلاق حرفه‌ای",
            "تولید محتوای رایانه‌ای",
            "طراح سایت",
            "شیمی (طبق برنامه درسی مربوط به رشته و سال چاپ)",
        ],
        "optional": [],
    },
    "12": {
        "label": "پایه دوازدهم",
        "subjects": [
            "فارسی ۳",
            "نگارش ۳",
            "دین و زندگی ۳",
            "عربی، زبان قرآن ۳",
            "زبان انگلیسی ۳",
            "تربیت بدنی ۳",
            "سلامت و بهداشت",
            "ریاضی ۳",
            "مدیریت خانواده و سبک زندگی",
            "دانش فنی تخصصی",
            "نصب و نگهداری تجهیزات شبکه و سخت‌افزار",
            "تجارت الکترونیک و امنیت شبکه",
        ],
        "optional": [],
    },
}


def subject_sort_key(name):
    """Sort key placing a subject in report card order, whatever spelling the school uses."""
    text = name.replace("ي", "ی").replace("ك", "ک")
    for rank, words in enumerate(SUBJECT_ORDER):
        if any(word in text for word in words):
            return rank, text
    return len(SUBJECT_ORDER), text
