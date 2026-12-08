<div align="center">

<img src="docs/screenshots/11-home.png" alt="Hamyar Madrese home page" width="100%">

# Hamyar Madrese · همیار مدرسه

**A multi-school attendance, grading and parent-SMS platform for Iranian schools — fully Persian, RTL and Jalali-calendar native.**

**سامانهٔ چندمدرسه‌ای حضور و غیاب، نمره و پیامک اولیا — کاملاً فارسی، راست‌به‌چپ و با تقویم شمسی**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django-5.2-092E20?logo=django&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-ready-4169E1?logo=postgresql&logoColor=white)
![RTL](https://img.shields.io/badge/UI-RTL%20%C2%B7%20Persian-1f9e8f)
![Calendar](https://img.shields.io/badge/Calendar-Jalali-0f766e)
![SMS](https://img.shields.io/badge/SMS-Kavenegar%20%C2%B7%20SMS.ir%20%C2%B7%20Any%20HTTP-14b8a6)

[**schoolhelper.ir**](https://schoolhelper.ir)

[**English**](#english) · [**فارسی**](#فارسی)

</div>

---

<a id="english"></a>

## English

### Overview

Hamyar Madrese gives every school its own isolated panel. A **deputy (معاون)** records daily absences and late arrivals, approves attendance sheets submitted by teachers, and the system automatically texts the student's parent. The domain root is a public page about the platform, and the school panel lives at `/dashboard/`. Schools request an account at `/school-registration/`. A **platform super-admin** approves each request, which starts the free trial and texts the school from the central SMS panel, and oversees every school and payment from one dashboard.

The super-admin connects one central SMS panel (Kavenegar, SMS.ir, ParsGreen or any HTTP web service) and chooses which schools use it — **no code or server change needed**.

### Features

| Area | What you get |
|---|---|
| 🏫 **Multi-school** | Strict per-school data isolation, public school registration with super-admin approval, a seven-day free trial from the approval day, enable/disable schools and accounts |
| ✅ **Attendance** | One-tap present / absent / late per class, Jalali date navigation, teacher submissions with deputy approval before any SMS goes out |
| 📲 **Parent SMS** | Editable absence template with `{name}`, `{klass}`, `{date}`, delivery log with status and errors, announcements to everyone or selected classes |
| ⚙️ **Central SMS panel** | Super-admin only: Kavenegar, SMS.ir, ParsGreen or a custom URL with `{to}`, `{message}`, `{sender}`, `{api_key}` placeholders, per-school on/off and monthly limit, usage, credit and a one-click test SMS |
| 💰 **Plans** | Free 30-day test plan after approval, accounting in every plan (income, expenses, student fees, debtors, follow-up notes), 50,000 toman of SMS credit each month even on the test plan, and paid SMS recharges approved by the super-admin |
| 👩‍🏫 **Teachers & grades** | Teacher accounts, class/subject assignments, assessments out of 20, printable report cards |
| 📊 **Dashboard** | Today's absences and lateness, 7-day trend, per-class charts, daily to-do list |
| 🎧 **Support** | Phone number and on-site chat for visitors and school users, replies from the super-admin panel, and free data entry by support (classes, students, subjects, teacher accounts, assignments) |
| 📥 **Excel** | Import students from `.xlsx` (Persian digits and `+98` numbers normalised), full Excel backup per school |
| 🔐 **Security** | HTTPS-only cookies, HSTS, CSRF, SSRF-safe custom SMS URLs, masked API keys, deputy usernames never shown in the UI |

### Screenshots

> All screenshots use generated demo data — no real students or phone numbers.

| Deputy dashboard | Daily attendance |
|---|---|
| ![Dashboard](docs/screenshots/02-dashboard.png) | ![Attendance](docs/screenshots/03-attendance.png) |
| **Teacher sheet approval** | **SMS log & templates** |
| ![Approvals](docs/screenshots/04-approvals.png) | ![SMS panel](docs/screenshots/06-sms-panel.png) |
| **Students & report cards** | **Central SMS panel** |
| ![Students](docs/screenshots/05-students.png) | ![Central SMS panel](docs/screenshots/07-sms-gateway.png) |
| **Teachers & assignments** | **Super-admin console** |
| ![Teachers](docs/screenshots/08-teachers.png) | ![Super-admin](docs/screenshots/09-superadmin.png) |
| **Support chat** | **Sign-in** |
| ![Support](docs/screenshots/12-support.png) | ![Sign-in](docs/screenshots/01-login.png) |

<p align="center"><img src="docs/screenshots/10-mobile-dashboard.png" alt="Mobile" width="280"><br><em>Fully responsive on phones</em></p>

### Online classes

See the [online-class deployment and acceptance checklist](docs/ONLINE_CLASSES.md) for LiveKit, teacher moderation, and approved school plans.

### Tech stack

Django 5.2 · PostgreSQL (SQLite for local development) · Gunicorn · WhiteNoise · Nginx · Let's Encrypt · openpyxl · jdatetime · Chart.js · Vazirmatn font

#**School staff and families:** New school sign-ups create a school manager account that becomes usable only after platform approval. Each deputy can receive just the features they need. The deputy inbox, one-bell teacher substitutions, and an invitation-only guardian portal are available from the school workspace. Existing account roles do not change unless explicitly updated.

## Quick start (local)

```bash
git clone https://github.com/yasinfallahati/salam.git
cd salam
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open <http://127.0.0.1:8000/login/> and log in as the super-admin to reach `/management/`. To add a school, send a request at <http://127.0.0.1:8000/school-registration/> and approve it at `/management/`.

### Roles

| Role | Lands on | Can do |
|---|---|---|
| Super-admin | `/management/` | Approve school sign-ups and payments, set plans and SMS, view any school's students (not grades), enable/disable schools and accounts |
| Deputy | `/dashboard/` | Everything inside one school: students, classes, attendance, approvals, SMS, announcements, teachers, viewing and editing grades, report cards, backups |
| Teacher | `/dashboard/` | Submit attendance for assigned classes and enter grades |

### Versioning

The current version is in `VERSION`, is shown at the bottom of every user's menu, and each release has a `vX.Y.Z` git tag. See [CHANGELOG.md](CHANGELOG.md) for changes and deployment notes.

Release routine:

1. Bump `VERSION` and add its section to `CHANGELOG.md`, with a one-line `> ` summary under the heading.
2. Run `bash marketing/promo-video/scripts/release-video.sh` (needs Node, Chrome and ffmpeg). It renders a motion-graphics video from that section and puts a light copy in `static/videos/releases/`.
3. Commit and push, then deploy. After a successful restart, `deploy/update.sh` runs `announce_release --confirm-deployed`. If enabled, it sends one version notice per saved manager number at approved, active schools with access. Use `announce_release --dry-run` to preview without sending; repository pushes alone do not send SMS.

The public page `/whats-new/` shows each version's features and video straight from `CHANGELOG.md`; deploy notes and bug-fix details stay out of it.

### Super-admin alerts

New school requests, payment and SMS recharge requests, support messages and low panel credit are texted to the number in the platform settings (default `09116721342`), at most 30 messages an hour. A support conversation sends one text until the super-admin reads it.

### SMS configuration

SMS is configured only by the super-admin; deputies edit the absence text and send announcements.

1. Sign in as the super-admin and open **پنل پیامکی مدارس** (`/management/sms/`).
2. Pick a provider and paste the API key and sender line from your SMS panel. For any other provider, enter its HTTPS send URL, for example:
   ```
   https://panel.example.ir/send?apikey={api_key}&to={to}&text={message}&from={sender}
   ```
3. Tick the schools that use the panel, save, and send a test SMS.

Schools that are not ticked send no real SMS. Approving a sign-up ticks the school automatically, and you can untick it here. The approval text itself always goes through the central panel and is not charged to the school. Credentials are never shown to schools. The same page shows each school's usage this month and, for ParsGreen, the remaining credit. Each school's page sets its monthly limit and whether absences and late arrivals are texted.

Stored API keys are encrypted with `SMS_ENCRYPTION_KEY` (or `SECRET_KEY` when it is empty). If that secret changes, the keys must be entered again. Announcements are sent in batches while the page stays open; if it closes, sending resumes from the same page without repeating messages.

Until a central panel is entered, ticked schools use the server-wide `SMS_PROVIDER`, `SMS_API_KEY` and `SMS_LINE_NUMBER` from `.env`. Without any key, messages are only simulated and logged.

### Production deployment (Ubuntu VPS + domain)

**1. Point your domain.** Create a DNS `A` record for your domain pointing to the server's IP.

**2. Export your current data** on the machine that holds it:

```bash
python manage.py dumpdata --natural-foreign --natural-primary \
  -e contenttypes -e auth.permission -e sessions -e admin.logentry \
  --indent 1 -o data.json
scp data.json root@SERVER_IP:/root/
```

**3. Install on the server** (Ubuntu 22.04 / 24.04):

```bash
ssh root@SERVER_IP
git clone https://github.com/yasinfallahati/salam.git /tmp/salam
sudo DOMAIN=school.example.ir EMAIL=you@example.com bash /tmp/salam/deploy/install.sh /root/data.json
```

The script installs PostgreSQL, Nginx, Gunicorn (systemd) and a Let's Encrypt certificate, generates a fresh `SECRET_KEY` and database password, and restores every account, school, student and log from `data.json` into the empty database. All existing usernames and passwords keep working.

| Variable | Default | Purpose |
|---|---|---|
| `DOMAIN` | — (required) | Public domain name |
| `EMAIL` | empty | Let's Encrypt expiry notices |
| `WITH_WWW` | `0` | `1` also serves `www.DOMAIN` |
| `APP_DIR` | `/srv/hamrah` | Install location |
| `WORKERS` | `3` | Gunicorn workers |

**Updates and backups**

```bash
sudo bash /srv/hamrah/deploy/update.sh   # backup, pull, migrate, schedule jobs, restart
sudo bash /srv/hamrah/deploy/backup.sh   # JSON backup to /srv/hamrah/backups (keeps 30)
sudo bash /srv/hamrah/deploy/schedule.sh # (re)write the cron jobs below
```

`install.sh` and `update.sh` write `/etc/cron.d/hamrah`: every minute it sends SMS messages left in the queue
(`manage.py send_queued_sms`), after 13:00 it texts each principal the daily report (`send_principal_reports`), and every night at 02:00 it takes a backup. Logs: `journalctl -t hamrah-sms -t hamrah-backup`.
App errors with tracebacks: `journalctl -u hamrah`. Backups stay on the server, so copy `/srv/hamrah/backups` elsewhere too.

### Tests

```bash
python manage.py test tests.test_deputy_multischool tests.test_sms_gateway
```

### Project layout

```
config/        Django settings, URLs, WSGI
deputy/        Active app: models, views, forms, SMS gateway, Excel import/export
templates/     RTL templates (deputy/ is the active UI)
static/        CSS, fonts, images, Chart.js
deploy/        install.sh · update.sh · backup.sh · schedule.sh for Ubuntu servers
tests/         Test suites for the active app
```

Legacy apps (`accounts`, `academics`, `gradebook`, …) remain in the repository but are disabled in `INSTALLED_APPS`.

---

<a id="فارسی"></a>

<div dir="rtl">

## فارسی

### معرفی

کسی که وارد دامنه می‌شود اول صفحهٔ معرفی پلتفرم را می‌بیند. «همیار مدرسه» برای هر مدرسه یک پنل مستقل می‌سازد. **معاون** غیبت و تأخیر روزانه را ثبت می‌کند و برگه‌های حضور و غیابی را که دبیران می‌فرستند تأیید می‌کند. بعد از ثبت، سامانه خودکار به ولی دانش‌آموز پیامک می‌دهد. مدرسه‌ها از `/school-registration/` درخواست ثبت‌نام می‌فرستند. **سوپرادمین** هر درخواست را تأیید می‌کند؛ با این کار حساب مدیر مدرسه و دورهٔ رایگان فعال می‌شوند و پیامک تأیید بدون رمز عبور می‌رود. او همهٔ مدرسه‌ها و پرداخت‌ها را هم از یک پیشخوان می‌بیند.

سوپرادمین یک پنل پیامکی مرکزی، مثل کاوه‌نگار، SMS.ir، پارس‌گرین یا هر وب‌سرویس دیگر، وصل می‌کند و مشخص می‌کند کدام مدرسه‌ها از آن استفاده کنند. **نیازی به تغییر کد یا سرور نیست.**

### امکانات

| بخش | امکانات |
|---|---|
| 🏫 **چندمدرسه‌ای** | جداسازی کامل داده‌های هر مدرسه، ثبت‌نام عمومی مدرسه با تأیید سوپرادمین، دورهٔ رایگان از روز تأیید، فعال و غیرفعال کردن مدرسه و حساب |
| ✅ **حضور و غیاب** | ثبت حاضر، غایب و تأخیر با یک کلیک، جابه‌جایی بین روزها با تاریخ شمسی، ارسال برگه توسط دبیر و تأیید معاون پیش از ارسال پیامک |
| 📲 **پیامک اولیا** | متن قابل ویرایش برای غیبت، گزارش ارسال با وضعیت و خطا، اطلاع‌رسانی برای همه یا کلاس‌های انتخابی |
| ⚙️ **پنل پیامکی مرکزی** | فقط برای سوپرادمین: کاوه‌نگار، SMS.ir، پارس‌گرین یا هر نشانی دلخواه، روشن و خاموش کردن و سقف ماهانهٔ هر مدرسه، گزارش مصرف، اعتبار و پیامک آزمایشی |
| 💰 **پلن‌ها** | پلن تست رایگان ۷ روزه پس از تأیید، حسابداری در همهٔ پلن‌ها (دریافتی، هزینه، شهریه، بدهکاران و یادداشت پیگیری)، ۵۰٬۰۰۰ تومان شارژ پیامک ماهانه حتی در پلن تست و خرید شارژ اضافه با تأیید سوپرادمین |
| 👩‍🏫 **دبیران و نمره** | حساب دبیر، تخصیص کلاس و درس، ارزیابی از ۲۰ و کارنامهٔ قابل چاپ |
| 📊 **داشبورد** | غیبت و تأخیر امروز، روند هفت روز اخیر، نمودار کلاس‌ها و فهرست کارهای روز |
| 🎧 **پشتیبانی** | شمارهٔ تماس و چت در سایت برای مهمان‌ها و کاربران مدرسه، پاسخ‌گویی از پنل سوپرادمین و ورود رایگان اطلاعات توسط پشتیبانی (کلاس، دانش‌آموز و درس؛ حساب دبیر و تخصیص درس با خود مدرسه است) |
| 📥 **اکسل** | ورود دانش‌آموزان از فایل اکسل و پشتیبان کامل اکسل برای هر مدرسه |
| 🔐 **امنیت** | کوکی فقط روی HTTPS، محافظت CSRF، مسدود کردن نشانی‌های داخلی در پیامک، پنهان ماندن کلید API و نام کاربری معاون |

### تصاویر

> همهٔ تصاویر با داده‌های نمایشی ساخته شده‌اند و اطلاعات واقعی دانش‌آموزان در آن‌ها نیست. تصاویر در بخش انگلیسی بالا قرار دارند.

### کلاس آنلاین

برای اتصال LiveKit و فعال‌سازی پلن کلاس آنلاین از [راهنمای نصب و تست کلاس آنلاین](docs/ONLINE_CLASSES.md) استفاده کنید.

### اجرا روی سیستم شخصی

<div dir="ltr">

```bash
git clone https://github.com/yasinfallahati/salam.git
cd salam
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

</div>

سپس نشانی `http://127.0.0.1:8000/login/` را باز کنید و با حساب سوپرادمین وارد شوید. برای افزودن مدرسه، از `http://127.0.0.1:8000/school-registration/` درخواست بفرستید و آن را در پیشخوان سوپرادمین تأیید کنید.

### نقش‌ها

| نقش | صفحهٔ اول | دسترسی |
|---|---|---|
| سوپرادمین | پیشخوان سوپرادمین | تأیید ثبت‌نام مدرسه‌ها و پرداخت‌ها، تنظیم پلن‌ها و پیامک، دیدن دانش‌آموزان همهٔ مدرسه‌ها (بدون نمره)، فعال و غیرفعال کردن مدرسه‌ها و حساب‌ها |
| معاون | داشبورد مدرسه | همهٔ بخش‌های یک مدرسه: دانش‌آموزان، حضور و غیاب، تأیید، پیامک، اطلاع‌رسانی، دبیران، دیدن و ویرایش نمره‌ها، کارنامه و پشتیبان |
| دبیر | داشبورد دبیر | ثبت حضور و غیاب کلاس‌های خودش و ثبت نمره |

### نسخه‌ها

نسخهٔ فعلی در فایل `VERSION` است و پایین منوی همهٔ کاربران نمایش داده می‌شود. هر انتشار هم یک تگ گیت به شکل `vX.Y.Z` دارد. تغییرات و نکته‌های دیپلوی هر نسخه در [CHANGELOG.md](CHANGELOG.md) آمده است.

روال انتشار:

۱. شمارهٔ `VERSION` را بالا ببرید و بخش آن را در `CHANGELOG.md` با یک خط خلاصهٔ `> ` زیر عنوان بنویسید.
۲. `bash marketing/promo-video/scripts/release-video.sh` را اجرا کنید (Node، Chrome و ffmpeg لازم است). از همان بخش ویدیوی موشن‌گرافیک می‌سازد و نسخهٔ سبکش را در `static/videos/releases/` می‌گذارد.
۳. کامیت و پوش و سپس روی سرور منتشر کنید. پس از راه‌اندازی موفق، `deploy/update.sh` دستور `announce_release --confirm-deployed` را اجرا می‌کند. اگر ارسال فعال باشد، خلاصهٔ نسخه یک بار به شمارهٔ ذخیره‌شدهٔ مدیر مدارس تأییدشده و دارای دسترسی می‌رود. پیش‌نمایش بدون ارسال: `announce_release --dry-run`.

صفحهٔ عمومی `/whats-new/` قابلیت‌ها و ویدیوی هر نسخه را مستقیم از `CHANGELOG.md` نشان می‌دهد؛ نکته‌های دیپلوی و جزئیات رفع باگ در آن نمی‌آید.

### پیامک اعلان به سوپرادمین

درخواست ثبت‌نام مدرسه، درخواست پرداخت و شارژ پیامک، پیام پشتیبانی و کم شدن اعتبار پنل به شمارهٔ تنظیمات سامانه (پیش‌فرض `09116721342`) پیامک می‌شود؛ حداکثر ۳۰ پیامک در ساعت. هر گفت‌وگوی پشتیبانی تا وقتی سوپرادمین آن را نخوانده فقط یک پیامک می‌فرستد.

### راه‌اندازی پنل پیامکی

تنظیم پیامک فقط با سوپرادمین است؛ معاون متن پیامک غیبت را ویرایش می‌کند و اطلاعیه می‌فرستد.

1. با حساب سوپرادمین وارد شوید و **پنل پیامکی مدارس** (`/management/sms/`) را باز کنید.
2. سرویس‌دهنده را انتخاب کنید و کلید API و شماره خط را از پنل پیامکی خود وارد کنید. برای سرویس‌های دیگر، نشانی ارسال را بنویسید و به‌جای شماره گیرنده `{to}` و به‌جای متن `{message}` بگذارید.
3. مدارسی را که از این پنل استفاده می‌کنند تیک بزنید، ذخیره کنید و یک پیامک آزمایشی بفرستید.

مدرسهٔ بدون تیک پیامک واقعی نمی‌فرستد. با تأیید ثبت‌نام، تیک مدرسه خودکار زده می‌شود و می‌توانید آن را همین‌جا بردارید. خود پیامک تأیید همیشه از پنل مرکزی می‌رود و هزینه‌اش از شارژ مدرسه کم نمی‌شود. اطلاعات پنل به مدرسه نشان داده نمی‌شود. مصرف این ماه هر مدرسه و برای پارس‌گرین اعتبار باقی‌مانده هم در همین صفحه دیده می‌شود. سقف ماهانه و ارسال پیامک برای غیبت و تأخیر از صفحهٔ خود هر مدرسه تنظیم می‌شود.

کلیدهای API با `SMS_ENCRYPTION_KEY` (یا اگر خالی باشد با `SECRET_KEY`) رمز می‌شوند و اگر این مقدار عوض شود باید کلیدها را دوباره وارد کنید. اطلاعیه‌ها تا وقتی صفحه باز است مرحله‌به‌مرحله ارسال می‌شوند؛ اگر صفحه بسته شود، ارسال از همان صفحه بدون پیامک تکراری ادامه پیدا می‌کند.

تا وقتی پنل مرکزی وارد نشده باشد، مدارس تیک‌خورده از تنظیمات پیامک فایل `.env` سرور استفاده می‌کنند. بدون هیچ کلیدی، پیامک‌ها فقط شبیه‌سازی و در گزارش ثبت می‌شوند.

### انتشار روی سرور و دامنه

**۱. دامنه را به سرور وصل کنید.** در پنل دامنه یک رکورد `A` بسازید که به IP سرور اشاره کند.

**۲. از داده‌های فعلی خروجی بگیرید.** این کار را روی سیستمی انجام دهید که داده‌ها روی آن است، سپس فایل را به سرور بفرستید:

<div dir="ltr">

```bash
python manage.py dumpdata --natural-foreign --natural-primary \
  -e contenttypes -e auth.permission -e sessions -e admin.logentry \
  --indent 1 -o data.json
scp data.json root@SERVER_IP:/root/
```

</div>

**۳. روی سرور نصب کنید.** سرور باید اوبونتو ۲۲.۰۴ یا ۲۴.۰۴ باشد:

<div dir="ltr">

```bash
ssh root@SERVER_IP
git clone https://github.com/yasinfallahati/salam.git /tmp/salam
sudo DOMAIN=school.example.ir EMAIL=you@example.com bash /tmp/salam/deploy/install.sh /root/data.json
```

</div>

این اسکریپت PostgreSQL، Nginx، Gunicorn و گواهی رایگان HTTPS را نصب می‌کند. کلید امنیتی و رمز دیتابیس را هم تازه می‌سازد. سپس همهٔ حساب‌ها، مدرسه‌ها، دانش‌آموزان و گزارش‌ها را از `data.json` به دیتابیس خالی برمی‌گرداند. همهٔ نام‌های کاربری و رمزهای فعلی بعد از انتقال کار می‌کنند.

**به‌روزرسانی و پشتیبان‌گیری**

<div dir="ltr">

```bash
sudo bash /srv/hamrah/deploy/update.sh   # پشتیبان، دریافت کد جدید، migrate، زمان‌بندی، راه‌اندازی دوباره
sudo bash /srv/hamrah/deploy/backup.sh   # پشتیبان JSON در /srv/hamrah/backups
sudo bash /srv/hamrah/deploy/schedule.sh # نوشتن دوبارهٔ کارهای زمان‌بندی‌شده
```

</div>

`install.sh` و `update.sh` فایل `/etc/cron.d/hamrah` را می‌نویسند: هر دقیقه پیامک‌های ماندهٔ صف ارسال می‌شوند (`manage.py send_queued_sms`)، بعد از ساعت ۱۳ گزارش روزانه برای مدیر هر مدرسه می‌رود (`send_principal_reports`) و هر شب ساعت ۲ پشتیبان گرفته می‌شود. گزارش این کارها با `journalctl -t hamrah-sms -t hamrah-backup` و خطاهای برنامه با `journalctl -u hamrah` دیده می‌شود. پشتیبان‌ها روی همان سرور می‌مانند؛ پوشهٔ `/srv/hamrah/backups` را جای دیگری هم کپی کنید.

### اجرای تست‌ها

<div dir="ltr">

```bash
python manage.py test tests.test_deputy_multischool tests.test_sms_gateway
```

</div>

</div>
