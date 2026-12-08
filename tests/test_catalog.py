from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from deputy.models import Plan, PlatformSettings, School, SchoolAccount


class CatalogTests(TestCase):
    def page(self):
        return self.client.get(reverse("catalog"))

    def test_public_page_with_search_tags(self):
        response = self.page()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<meta name="robots" content="index,follow">')
        self.assertContains(response, '<link rel="canonical" href="http://testserver/catalog/">')
        self.assertContains(response, '<meta name="description" content="')
        self.assertContains(response, "<h1", count=1)

    def test_video_and_every_image_exist_as_static_files(self):
        response = self.page()
        self.assertContains(response, "<video")
        self.assertContains(response, "/static/videos/hamyar-madrese.mp4")
        for path in response.context["catalog_files"]:
            self.assertIsNotNone(finders.find(path), path)
            self.assertContains(response, f"/static/{path}")

    def test_prices_come_from_active_plans_and_settings(self):
        site = PlatformSettings.get()
        site.trial_days = 45
        site.save()
        Plan.objects.create(name="پلن ویژهٔ مدارس", duration_days=90, price=2_500_000)
        Plan.objects.create(name="پلن پنهان", duration_days=90, price=1, is_active=False)
        response = self.page()
        self.assertContains(response, "پلن ویژهٔ مدارس")
        self.assertContains(response, "۲٬۵۰۰٬۰۰۰")
        self.assertContains(response, "۴۵ روز دسترسی")
        self.assertNotContains(response, "پلن پنهان")

    def test_support_and_free_data_entry_are_shown(self):
        response = self.page()
        self.assertContains(response, "tel:09116721342")
        self.assertContains(response, "به‌صورت رایگان")
        self.assertContains(response, reverse("support"))

    def test_shows_the_site_address_on_screen_and_on_paper(self):
        response = self.page()
        self.assertContains(response, 'href="https://schoolhelper.ir"')
        self.assertContains(response, "catalog-print-contact")

    def test_covers_the_main_features(self):
        response = self.page()
        for title in ("حضور و غیاب", "پیامک", "کارنامه", "حسابداری"):
            self.assertContains(response, title)

    def test_closed_registration_hides_the_signup_link(self):
        registration_link = f'href="{reverse("school_registration")}"'
        self.assertContains(self.page(), registration_link)
        site = PlatformSettings.get()
        site.registration_open = False
        site.save()
        self.assertNotContains(self.page(), registration_link)

    def test_signed_in_users_can_still_open_it(self):
        user = get_user_model().objects.create_user("deputy-catalog", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=user, school=School.objects.create(name="مدرسه کاتالوگ"))
        self.client.force_login(user)
        self.assertEqual(self.page().status_code, 200)

    def test_home_links_to_catalog_and_crawlers_can_reach_it(self):
        self.assertContains(self.client.get(reverse("home")), reverse("catalog"))
        self.assertIn("Allow: /catalog/$", self.client.get("/robots.txt").content.decode().splitlines())
        self.assertContains(self.client.get("/sitemap.xml"), "<loc>http://testserver/catalog/</loc>")

    def test_online_class_video_has_accessible_player_and_assets(self):
        response = self.page()
        self.assertContains(response, 'id="online-classes"')
        self.assertContains(response, '<video controls playsinline preload="none"', count=2)
        self.assertContains(response, 'kind="captions" srclang="fa"')
        self.assertNotContains(response, 'autoplay')
        for name in ("online-class-guide.mp4", "online-class-poster.webp", "online-class-fa.vtt"):
            path = f"videos/classroom/{name}"
            self.assertIsNotNone(finders.find(path), path)
            self.assertContains(response, settings.STATIC_URL + path)

    def test_online_class_guide_is_linked_from_home_and_staff_panels(self):
        anchor = reverse("catalog") + "#online-classes"
        self.assertContains(self.client.get(reverse("home")), f'href="{anchor}"')
        school = School.objects.create(name="مدرسهٔ آزمایشی راهنما", approval_status=School.APPROVED)
        for role in (SchoolAccount.DEPUTY, SchoolAccount.TEACHER):
            with self.subTest(role=role):
                user = get_user_model().objects.create_user(f"guide-{role}")
                SchoolAccount.objects.create(user=user, school=school, role=role)
                self.client.force_login(user)
                self.assertContains(self.client.get(reverse("dashboard")), f'href="{anchor}"')
                if role == SchoolAccount.DEPUTY:
                    self.assertContains(self.client.get(reverse("online_billing:plans")), f'href="{anchor}"')
