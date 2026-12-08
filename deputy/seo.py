from xml.sax.saxutils import escape

from django.conf import settings
from django.urls import reverse
from django.utils.safestring import mark_safe

from .templatetags.jalali import fa, toman
from .utils import json_for_script
from .workflow_guides import GUIDES

SITE_NAME = "همیار مدرسه"
SOCIAL_IMAGE = "images/og-hamyar-madrese.png"
RIALS_PER_TOMAN = 10
CLASS_VIDEO_FILE = "videos/classroom/online-class-guide.mp4"
CLASS_VIDEO_POSTER = "videos/classroom/online-class-poster.webp"
CLASS_VIDEO_CAPTIONS = "videos/classroom/online-class-fa.vtt"
CLASS_VIDEO_TITLE = "راهنمای ویدیویی کلاس آنلاین همیار مدرسه"
CLASS_VIDEO_DESCRIPTION = (
    "مراحل فعال‌سازی کلاس آنلاین مدرسه، شروع جلسهٔ دبیر، ورود دانش‌آموز با کد و مدیریت میکروفن و دوربین در پنل."
)
# The original tutorial was already publicly live on this date; changing its audio does not reset it.
CLASS_VIDEO_FIRST_PUBLISHED = "2026-12-06"
CLASS_VIDEO_SECONDS = 48

PUBLIC_ROUTES = (
    "home", "attendance_guide", "online_class_guide", "catalog",
    "whats_new", "school_registration", "support", "workflow_guides_index",
)


def _public_metadata(request, route, title, description, image=SOCIAL_IMAGE):
    return {
        "title": f"{title} | {SITE_NAME}",
        "description": description,
        "url": request.build_absolute_uri(reverse(route)),
        "site_name": SITE_NAME,
        "image": request.build_absolute_uri(settings.STATIC_URL + image),
    }


def guide_seo(request, route, title, description, image):
    page = _public_metadata(request, route, title, description, image)
    home_url = request.build_absolute_uri(reverse("home"))
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebPage", "@id": page["url"], "url": page["url"],
                "name": title, "description": description, "inLanguage": "fa-IR",
                "isPartOf": {"@id": f"{home_url}#website"},
                "breadcrumb": {"@id": f'{page["url"]}#breadcrumb'},
            },
            {
                "@type": "BreadcrumbList", "@id": f'{page["url"]}#breadcrumb',
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": SITE_NAME, "item": home_url},
                    {"@type": "ListItem", "position": 2, "name": title, "item": page["url"]},
                ],
            },
        ],
    }
    if route == "online_class_guide":
        video = _class_video(request)
        graph["@graph"][0]["mainEntity"] = {"@id": video["@id"]}
        graph["@graph"].append(video)
    page["structured_data"] = _json_ld(graph)
    return page


def _class_video(request):
    absolute = lambda path: request.build_absolute_uri(settings.STATIC_URL + path)
    page_url = request.build_absolute_uri(reverse("online_class_guide"))
    return {
        "@type": "VideoObject",
        "@id": f"{page_url}#classroom-video",
        "name": CLASS_VIDEO_TITLE,
        "description": CLASS_VIDEO_DESCRIPTION,
        "thumbnailUrl": absolute(CLASS_VIDEO_POSTER),
        "contentUrl": absolute(CLASS_VIDEO_FILE),
        "uploadDate": CLASS_VIDEO_FIRST_PUBLISHED,
        "duration": f"PT{CLASS_VIDEO_SECONDS}S",
        "inLanguage": "fa-IR",
    }


def online_class_video_paths():
    return {
        "src": settings.STATIC_URL + CLASS_VIDEO_FILE,
        "poster": settings.STATIC_URL + CLASS_VIDEO_POSTER,
        "captions": settings.STATIC_URL + CLASS_VIDEO_CAPTIONS,
    }


def support_seo(request):
    return _public_metadata(
        request, "support", "پشتیبانی همیار مدرسه؛ پیام و تماس",
        "برای راه‌اندازی سامانهٔ حضور و غیاب، ورود اطلاعات مدرسه یا رفع مشکل، به پشتیبانی همیار مدرسه پیام بدهید یا تماس بگیرید.",
    )


def landing_faqs(site):
    """Questions shown on the home page; also published as FAQPage structured data."""
    faqs = [
        (
            "برای استفاده از همیار مدرسه باید برنامه نصب کنیم؟",
            "خیر. همیار مدرسه تحت وب است و در مرورگر موبایل و رایانه باز می‌شود. "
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
            "همیار مدرسه حسابداری هم دارد؟",
            "بله. حسابداری جزو همهٔ پلن‌ها، از جمله پلن تست رایگان، است و هزینهٔ جدایی ندارد. "
            "دریافتی و هزینه، شهریه و بدهی دانش‌آموزان، فهرست بدهکاران و پروندهٔ مالی را پوشش می‌دهد.",
        ),
        (
            "ورود اطلاعات مدرسه را باید خودمان انجام دهیم؟",
            "لازم نیست. پشتیبانی به‌صورت رایگان اسامی کلاس‌ها، دانش‌آموزان و شمارهٔ اولیا و درس‌های هر پایه و "
            "رشته را وارد می‌کند. ساخت حساب دبیرها و تخصیص درس به آن‌ها با خود مدرسه است و از بخش "
            "«دبیران و تخصیص درس» در پنل انجام می‌شود.",
        ),
    ]
    if site.support_phone:
        faqs.append((
            "اگر جایی به مشکل خوردیم چطور پیگیری کنیم؟",
            f"از بخش پشتیبانی در سایت پیام بفرستید یا با شمارهٔ {fa(site.support_phone)} تماس بگیرید.",
        ))
    return [{"question": question, "answer": answer} for question, answer in faqs]


def _json_ld(data):
    return mark_safe(json_for_script(data))


def landing_seo(request, site, plans, faqs):
    url = request.build_absolute_uri(reverse("home"))
    title = "نرم‌افزار مدیریت مدرسه، حضور و غیاب و کارنامه"
    description = (
        "همیار مدرسه سامانه آنلاین حضور و غیاب، نمره، کارنامه، حسابداری و پیامک غیبت به اولیا برای مدارس ایران است."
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
        "featureList": [
            "مدیریت دسترسی معاونان در پنل مدیر مدرسه",
            "کارهای امروز معاون و پیگیری حضور و غیاب",
            "انتخاب دبیر جایگزین برای یک زنگ",
            "پنل جداگانه اولیا با دعوت مدرسه",
        ],
    }
    offers = []
    for plan in plans:
        offer = {
            "@type": "Offer",
            "name": plan.name,
            "price": str(plan.price * RIALS_PER_TOMAN),
            "priceCurrency": "IRR",
        }
        if plan.period_starts_on and plan.period_ends_on:
            offer["availabilityStarts"] = plan.period_starts_on.isoformat()
            offer["availabilityEnds"] = plan.period_ends_on.isoformat()
            offer["priceValidUntil"] = plan.period_ends_on.isoformat()
        offers.append(offer)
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
        "structured_data": _json_ld({"@context": "https://schema.org", "@graph": [
            {"@type": "WebSite", "@id": f"{url}#website", "name": SITE_NAME,
             "url": url, "inLanguage": "fa-IR", "publisher": {"@id": f"{url}#organization"}},
            {"@type": "Organization", "@id": f"{url}#organization", "name": SITE_NAME, "url": url},
            application, faq_page,
        ]}),
    }


def registration_seo(request, site):
    title = "ثبت‌نام مدرسه در سامانه حضور و غیاب"
    description = "فرم درخواست ثبت‌نام مدرسه در همیار مدرسه؛ سامانه حضور و غیاب، نمره، کارنامه و پیامک به اولیا."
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
    description = "کاتالوگ همیار مدرسه: حضور و غیاب، پنل مدیر و تعیین دسترسی معاون، دبیر جایگزین، پنل اولیا و راهنمای کلاس آنلاین."
    return {
        "title": f"کاتالوگ سامانه حضور و غیاب مدرسه | {SITE_NAME}",
        "description": description,
        "url": request.build_absolute_uri(reverse("catalog")),
        "site_name": SITE_NAME,
        "image": request.build_absolute_uri(settings.STATIC_URL + "images/catalog/video-poster.webp"),
    }


def whats_new_seo(request):
    return {
        "title": f"تازه‌های نسخه‌ها | {SITE_NAME}",
        "description": "قابلیت‌های تازهٔ هر نسخهٔ همیار مدرسه، با ویدیوی معرفی و تاریخ انتشار.",
        "url": request.build_absolute_uri(reverse("whats_new")),
        "site_name": SITE_NAME,
        "image": request.build_absolute_uri(settings.STATIC_URL + "images/catalog/video-poster.webp"),
    }


# Date this edition was first distributed. Keep stable when redeploying it.
WORKFLOW_VIDEO_FIRST_PUBLISHED = "2026-12-08"


def _workflow_video(request, guide):
    page_url = request.build_absolute_uri(reverse("workflow_guide_detail", args=[guide.slug]))
    return {
        "@type": "VideoObject",
        "@id": f"{page_url}#tutorial",
        "url": page_url,
        "name": guide.title,
        "description": guide.summary,
        "thumbnailUrl": request.build_absolute_uri(settings.STATIC_URL + guide.poster),
        "contentUrl": request.build_absolute_uri(settings.STATIC_URL + guide.video),
        "uploadDate": WORKFLOW_VIDEO_FIRST_PUBLISHED,
        "duration": f"PT{guide.duration}S",
        "inLanguage": "fa-IR",
    }


def workflow_index_seo(request):
    return _public_metadata(
        request, "workflow_guides_index", "آموزش تصویری پنل مدیر، معاون و اولیا",
        "ویدیو و مراحل ثبت‌نام مدرسه، ساخت حساب معاون، کارهای روزانه، تعیین دبیر جایگزین و دعوت اولیا در همیار مدرسه.",
        GUIDES[0].poster,
    )


def workflow_video_seo(request, guide):
    video = _workflow_video(request, guide)
    url = video["url"]
    hub = request.build_absolute_uri(reverse("workflow_guides_index"))
    home = request.build_absolute_uri(reverse("home"))
    return {
        "title": f"{guide.title} | آموزش همیار مدرسه",
        "description": guide.summary,
        "url": url,
        "site_name": SITE_NAME,
        "image": video["thumbnailUrl"],
        "structured_data": _json_ld({
            "@context": "https://schema.org",
            "@graph": [
                {"@type": "WebPage", "@id": url, "url": url, "name": guide.title,
                 "inLanguage": "fa-IR", "mainEntity": {"@id": video["@id"]},
                 "breadcrumb": {"@id": f"{url}#breadcrumb"}},
                video,
                {"@type": "BreadcrumbList", "@id": f"{url}#breadcrumb",
                 "itemListElement": [
                     {"@type": "ListItem", "position": 1, "name": SITE_NAME, "item": home},
                     {"@type": "ListItem", "position": 2, "name": "مرکز آموزش", "item": hub},
                     {"@type": "ListItem", "position": 3, "name": guide.title, "item": url},
                 ]},
            ],
        }),
    }


def _video_sitemap_xml(video, duration):
    return (
        "<video:video>"
        f'<video:thumbnail_loc>{escape(video["thumbnailUrl"])}</video:thumbnail_loc>'
        f'<video:title>{escape(video["name"])}</video:title>'
        f'<video:description>{escape(video["description"])}</video:description>'
        f'<video:content_loc>{escape(video["contentUrl"])}</video:content_loc>'
        f'<video:duration>{duration}</video:duration>'
        "</video:video>"
    )


def robots_lines(request):
    # Allow-list, so panel pages added later stay out of search by default.
    return [
        "User-agent: *",
        *(f"Allow: {reverse(name)}$" for name in PUBLIC_ROUTES),
        *(f"Allow: {reverse('workflow_guide_detail', args=[guide.slug])}$" for guide in GUIDES),
        f"Allow: {reverse('login')}",
        f"Allow: {settings.STATIC_URL}",
        f"Allow: {reverse('sitemap_xml')}",
        "Disallow: /",
        "",
        f"Sitemap: {request.build_absolute_uri(reverse('sitemap_xml'))}",
    ]


def sitemap_document(request):
    rows = []
    video = _class_video(request)
    for name in PUBLIC_ROUTES:
        loc = escape(request.build_absolute_uri(reverse(name)))
        row = f"  <url><loc>{loc}</loc>"
        if name == "online_class_guide":
            row += _video_sitemap_xml(video, CLASS_VIDEO_SECONDS)
        rows.append(row + "</url>")
    for guide in GUIDES:
        tutorial = _workflow_video(request, guide)
        rows.append(f'  <url><loc>{escape(tutorial["url"])}</loc>'
                    + _video_sitemap_xml(tutorial, guide.duration) + "</url>")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:video="http://www.google.com/schemas/sitemap-video/1.1">\n'
        + "\n".join(rows) + "\n</urlset>\n"
    )
