# ساختار پروژهٔ همیار مدرسه

این سند می‌گوید هر بخش پروژه کجاست و با چه زبان یا فریم‌ورکی نوشته شده است.

## خلاصه

| لایه | زبان یا ابزار |
|---|---|
| بک‌اند | Python 3.12 و Django 5.2 |
| فرانت‌اند | قالب‌های Django، HTML، CSS و JavaScript ساده، بدون فریم‌ورک فرانت‌اند |
| دیتابیس | PostgreSQL روی سرور و SQLite برای توسعهٔ محلی |
| اجرا روی سرور | Gunicorn، Nginx و systemd روی اوبونتو |
| تست | pytest و pytest-django |
| اسکریپت‌های نصب و به‌روزرسانی | Bash |
| مستندات | Markdown |

## ساختار پوشه‌ها

```text
config/          تنظیمات Django، مسیرهای اصلی، WSGI و ASGI
deputy/          اپ اصلی: مدل‌ها، ویوها، فرم‌ها و منطق سامانه
templates/       قالب‌های HTML؛ قالب‌های نسخهٔ فعال در templates/deputy/ هستند
static/          فایل‌های اصلی CSS، JavaScript، فونت و تصویر
staticfiles/     خروجی collectstatic؛ این فایل‌ها را دستی ویرایش نکنید
tests/           تست‌های نسخهٔ فعال
deploy/          اسکریپت‌های نصب، به‌روزرسانی و پشتیبان‌گیری
docs/            مستندات و اسکرین‌شات‌ها
marketing/       سورس ویدیوی معرفی با Remotion
```

## بک‌اند

بخش اصلی برنامه در اپ `deputy` است. همهٔ این فایل‌ها Python هستند و با Django کار می‌کنند.

| فایل یا پوشه | کار |
|---|---|
| `deputy/models.py` | مدل‌های داده با Django ORM |
| `deputy/views.py` | صفحه‌های عمومی، پنل معاون و پنل دبیر |
| `deputy/platform_admin.py` | پنل سوپرادمین |
| `deputy/forms.py` | فرم‌ها و اعتبارسنجی با Django Forms |
| `deputy/urls.py` | مسیرهای برنامه |
| `deputy/context_processors.py` | داده‌های مشترک منو، نوار کناری و تقویم |
| `deputy/school_day.py` | محاسبهٔ وضعیت یک روز مدرسه برای داشبورد |
| `deputy/seo.py` | تگ‌های سئو، داده‌های ساخت‌یافته، `robots.txt` و `sitemap.xml` |
| `deputy/sms.py` | ارسال پیامک و محاسبهٔ اعتبار |
| `deputy/excel.py` | ورود و خروج فایل Excel |
| `deputy/word.py` | ساخت کارنامهٔ Word |
| `deputy/fields.py` | رمزنگاری کلید پنل پیامکی در دیتابیس |
| `deputy/subject_catalog.py` | ترتیب درس‌ها در کارنامه و درس‌های پیشنهادی |
| `deputy/vocational_subjects.py` | فهرست رشته‌ها و درس‌های رسمی |
| `deputy/migrations/` | تغییرات ساختار دیتابیس با Django Migrations |
| `deputy/management/commands/` | دستورهای مدیریتی، مثل `setup_bahrami_school` |
| `deputy/templatetags/` | فیلترهای قالب، مثل تاریخ شمسی و اعداد فارسی |

### کتابخانه‌های Python

نسخه‌ها در `requirements.txt` و `requirements-dev.txt` هستند.

| کتابخانه | کاربرد |
|---|---|
| `Django` | فریم‌ورک اصلی وب |
| `psycopg` | اتصال به PostgreSQL |
| `python-dotenv` | خواندن تنظیمات از فایل `.env` |
| `jdatetime` | تقویم شمسی |
| `openpyxl` | خواندن و ساختن فایل Excel |
| `python-docx` | ساختن فایل Word |
| `cryptography` | رمزنگاری کلید پنل پیامکی با Fernet |
| `gunicorn` | اجرای برنامه روی سرور |
| `whitenoise` | سرو کردن فایل‌های استاتیک از خود برنامه |
| `pytest` و `pytest-django` | اجرای تست‌ها |

برای اتصال به پنل‌های پیامکی (کاوه‌نگار، SMS.ir، پارس‌گرین و هر وب‌سرویس HTTP) کتابخانهٔ جدایی نصب نشده است و این کار با ماژول‌های استاندارد Python انجام می‌شود.

## فرانت‌اند

صفحه‌ها در سرور با قالب‌های Django ساخته می‌شوند و فریم‌ورکی مثل React یا Vue در پروژه نیست.

| بخش | زبان یا ابزار | محل |
|---|---|---|
| صفحه‌ها | Django Templates و HTML | `templates/deputy/` |
| استایل | CSS ساده، راست‌به‌چپ و ریسپانسیو | `static/css/deputy.css` |
| رفتار صفحه‌ها | JavaScript ساده، داخل همان قالب‌ها | مثل `templates/deputy/_support_chat.html` |
| نمودارهای داشبورد | Chart.js | `static/vendor/chart.umd.min.js` |
| فونت | Vazirmatn | `static/fonts/` |
| آیکون‌ها | SVG داخل قالب | `templates/deputy/icons.html` |

چت پشتیبانی هر چند ثانیه با `fetch` پیام‌های تازه را از سرور می‌گیرد و از WebSocket استفاده نمی‌کند.

## ویدیوی معرفی

ویدیوی صفحهٔ کاتالوگ با TypeScript، React و Remotion ساخته شده و سورس آن در `marketing/promo-video/` است. این بخش جدا از برنامهٔ Django اجرا می‌شود و روی سرور لازم نیست. خروجی آن فقط فایل `static/videos/hamyar-madrese.mp4` است.

برای ساختن دوبارهٔ ویدیو، Node.js و Chrome لازم است:

```bash
cd marketing/promo-video
npm i
npx remotion render HamyarPromo out/hamyar-madrese.mp4 --browser-executable=/usr/bin/google-chrome --chrome-mode=chrome-for-testing --codec=h264 --crf=24 --muted
```

## دیتابیس

| محیط | دیتابیس |
|---|---|
| سرور | PostgreSQL |
| توسعهٔ محلی | SQLite، در فایل `db.sqlite3` |

توضیح مدل‌ها در [DATABASE.md](DATABASE.md) است.

## استقرار روی سرور

| ابزار | کاربرد |
|---|---|
| Bash | اسکریپت‌های `deploy/install.sh`، `deploy/update.sh`، `deploy/backup.sh` و `deploy/schedule.sh` (cron صف پیامک و بکاپ شبانه) |
| Gunicorn | اجرای برنامهٔ Django |
| Nginx | دریافت درخواست‌ها و ارسال آن‌ها به Gunicorn |
| systemd | اجرا و راه‌اندازی دوبارهٔ سرویس `hamrah` |
| Certbot | گواهی HTTPS از Let's Encrypt |
| Procfile و `vercel.json` | تنظیمات جایگزین برای اجرا روی سرویس‌های دیگر |

## تست

تست‌ها با Python نوشته شده‌اند و در پوشهٔ `tests/` هستند. تنظیمات آن‌ها در `pytest.ini` است.

```bash
python -m pytest
```

## کدهای قدیمی

این پوشه‌ها از نسخهٔ قدیمی پروژه مانده‌اند. آن‌ها هم با Python و Django نوشته شده‌اند، ولی در `INSTALLED_APPS` نیستند و در نسخهٔ فعال اجرا نمی‌شوند:

`accounts`، `academics`، `announcements`، `attendance`، `audit`، `gradebook`، `homework`، `messaging` و `reports`

فایل‌های `static/css/main.css` و `static/js/main.js` و قالب `templates/base.html` هم از همان نسخه مانده‌اند. کار روی نسخهٔ فعال فقط در `deputy` و `templates/deputy` انجام می‌شود.
