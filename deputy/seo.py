import json

from django.conf import settings
from django.urls import reverse
from django.utils.safestring import mark_safe

from .templatetags.jalali import fa, toman

SITE_NAME = "همراه مدرسه"
SOCIAL_IMAGE = "images/og-hamrah-madrese.png"
RIALS_PER_TOMAN = 10
# Same escapes as Django's json_script, which can't set type="application/ld+json".
_JSON_SCRIPT_ESCAPES = {ord(">"): "\\u003E", ord("<"): "\\u003C", ord("&"): "\\u0026"}


def landing_faqs(site):
    """Questions shown on the home page; also published as FAQPage structured data."""
    faqs = [
        (
            "برای استفاده از همراه مدرسه باید برنامه نصب کنیم؟",
            "خیر. همراه مدرسه تحت وب است و در مرورگر موبایل و رایانه باز می‌شود. "
            "اولیا هم برای دریافت پیامک به برنامه یا حساب کاربری نیاز ندارند.",
        ),
    ]
    faqs.append((
        "بعد از ارسال درخواست چه زمانی می‌توانیم وارد پنل شویم؟",
        "مدیر سامانه درخواست را بررسی می‌کند. پس از تأیید، به شمارهٔ موبایلی که وارد کرده‌اید پیامک می‌رسد "
        "و با همان نام کاربری و رمز وارد پنل می‌شوید.",
    ))
    if site.trial_days:
        faqs.append((
            "دورهٔ رایگان چند روز است؟",
            f"{fa(site.trial_days)} روز و بدون پرداخت. این دوره از روز تأیید ثبت‌نام شروع می‌شود. "
            "بعد از پایان آن، برای ادامهٔ کار یکی از پلن‌های اشتراک را می‌خرید.",
        ))
    faqs += [
        (
            "پیامک غیبت از چه زمانی برای اولیا ارسال می‌شود؟",
            "با تأیید ثبت‌نام، پیامک مدرسه فعال می‌شود. "
            "از آن پس با ثبت نهایی حضور و غیاب، پیامک غیبت به شمارهٔ ولی دانش‌آموز ارسال می‌شود.",
        ),
        (
            "هزینهٔ پیامک چطور حساب می‌شود؟",
            f"هر مدرسه، حتی در پلن تست رایگان، در هر ماه شمسی {toman(site.sms_monthly_included)} تومان شارژ پیامک دارد "
            "که به ماه بعد منتقل نمی‌شود. هزینهٔ هر پیامک بر اساس تعداد بخش‌های آن کم می‌شود. "
            "اگر شارژ بیشتری لازم باشد، مبلغ را در پنل می‌زنید، واریز می‌کنید و گزارش می‌دهید. "
            "بعد از تأیید مدیر سامانه شارژ اضافه می‌شود و این شارژ منقضی نمی‌شود.",
        ),
        (
            "اطلاعات مدرسه را چه کسانی می‌بینند؟",
            "اطلاعات هر مدرسه از مدارس دیگر جداست. "
            "دیدن و ویرایش نمره‌ها و کارنامه با معاون همان مدرسه است و مدیر سامانه به نمره‌ها دسترسی ندارد.",
        ),
        (
            "بعد از پایان اشتراک چه اتفاقی برای اطلاعات مدرسه می‌افتد؟",
            "اطلاعات مدرسه پاک نمی‌شود. پنل تا زمان تمدید بسته می‌ماند و بعد از تمدید، کار را از همان‌جا ادامه می‌دهید.",
        ),
        (
            "همراه مدرسه حسابداری هم دارد؟",
            "بله. حسابداری جزو همهٔ پلن‌ها، از جمله پلن تست رایگان، است و هزینهٔ جدایی ندارد. "
            "دریافتی و هزینه، شهریه و بدهی دانش‌آموزان، فهرست بدهکاران و پروندهٔ مالی را پوشش می‌دهد.",
        ),
        (
            "ورود اطلاعات مدرسه را باید خودمان انجام دهیم؟",
            "لازم نیست. پشتیبانی به‌صورت رایگان اسامی کلاس‌ها و دانش‌آموزان و درس‌ها را وارد می‌کند، "
            "برای دبیرها حساب می‌سازد و درس‌ها را به آن‌ها تخصیص می‌دهد.",
        ),
    ]
    if site.support_phone:
        faqs.append((
            "اگر جایی به مشکل خوردیم چطور پیگیری کنیم؟",
            f"از بخش پشتیبانی در سایت پیام بفرستید یا با شمارهٔ {fa(site.support_phone)} تماس بگیرید.",
        ))
    return [{"question": question, "answer": answer} for question, answer in faqs]


def _json_ld(data):
    return mark_safe(json.dumps(data, ensure_ascii=False).translate(_JSON_SCRIPT_ESCAPES))


def landing_seo(request, site, plans, faqs):
    url = request.build_absolute_uri(reverse("dashboard"))
    title = "سامانه حضور و غیاب مدرسه و پیامک به اولیا"
    description = (
        "همراه مدرسه سامانه آنلاین حضور و غیاب، نمره، کارنامه، حسابداری و پیامک غیبت به اولیا برای مدارس ایران است."
    )
    if site.trial_days:
        description += f" درخواست ثبت‌نام بفرستید و پس از تأیید، {fa(site.trial_days)} روز رایگان استفاده کنید."
    application = {
        "@type": "SoftwareApplication",
        "name": SITE_NAME,
        "url": url,
        "description": description,
        "applicationCategory": "EducationalApplication",
        "operatingSystem": "Web",
        "inLanguage": "fa",
    }
    offers = [
        {
            "@type": "Offer",
            "name": plan.name,
            "price": str(plan.price * RIALS_PER_TOMAN),
            "priceCurrency": "IRR",
        }
        for plan in plans
    ]
    if offers:
        application["offers"] = offers
    faq_page = {
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": faq["question"],
                "acceptedAnswer": {"@type": "Answer", "text": faq["answer"]},
            }
            for faq in faqs
        ],
    }
    return {
        "title": f"{title} | {SITE_NAME}",
        "social_title": f"{SITE_NAME}: {title}",
        "description": description,
        "url": url,
        "site_name": SITE_NAME,
        "image": request.build_absolute_uri(settings.STATIC_URL + SOCIAL_IMAGE),
        "structured_data": _json_ld({"@context": "https://schema.org", "@graph": [application, faq_page]}),
    }


def registration_seo(request, site):
    title = "ثبت‌نام مدرسه در سامانه حضور و غیاب"
    description = "فرم درخواست ثبت‌نام مدرسه در همراه مدرسه؛ سامانه حضور و غیاب، نمره، کارنامه و پیامک به اولیا."
    if site.trial_days:
        description += f" پس از تأیید، {fa(site.trial_days)} روز رایگان استفاده کنید."
    return {
        "title": f"{title} | {SITE_NAME}",
        "social_title": f"{title} | {SITE_NAME}",
        "description": description,
        "url": request.build_absolute_uri(reverse("school_registration")),
        "site_name": SITE_NAME,
        "image": request.build_absolute_uri(settings.STATIC_URL + SOCIAL_IMAGE),
    }


def catalog_seo(request, site):
    description = "کاتالوگ همراه مدرسه: ویدیوی معرفی، تصویر پنل، قابلیت‌ها و پلن‌های سامانه حضور و غیاب، نمره و پیامک به اولیا."
    return {
        "title": f"کاتالوگ سامانه حضور و غیاب مدرسه | {SITE_NAME}",
        "description": description,
        "url": request.build_absolute_uri(reverse("catalog")),
        "site_name": SITE_NAME,
        "image": request.build_absolute_uri(settings.STATIC_URL + "images/catalog/video-poster.webp"),
    }


def robots_lines(request):
    # Allow-list, so panel pages added later stay out of search by default.
    return [
        "User-agent: *",
        "Allow: /$",
        f"Allow: {reverse('school_registration')}",
        f"Allow: {reverse('support')}$",
        f"Allow: {reverse('catalog')}$",
        f"Allow: {reverse('login')}",
        f"Allow: {settings.STATIC_URL}",
        f"Allow: {reverse('sitemap_xml')}",
        "Disallow: /",
        "",
        f"Sitemap: {request.build_absolute_uri(reverse('sitemap_xml'))}",
    ]


def sitemap_document(request):
    urls = "".join(
        f"  <url><loc>{request.build_absolute_uri(reverse(name))}</loc></url>\n"
        for name in ("dashboard", "catalog", "school_registration", "support")
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}"
        "</urlset>\n"
    )
