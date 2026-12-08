import json
import re
from xml.etree import ElementTree

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from deputy.models import Plan, PlatformSettings, School, SchoolAccount


class HomePageTests(TestCase):
    def page(self):
        return self.client.get(reverse("home"))

    def structured_data(self, response):
        match = re.search(
            r'<script type="application/ld\+json">(.*?)</script>',
            response.content.decode(),
            re.S,
        )
        self.assertIsNotNone(match)
        return json.loads(match.group(1))

    def test_visitors_read_about_the_platform_instead_of_the_login_form(self):
        response = self.page()
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "deputy/landing.html")
        self.assertContains(response, "همیار مدرسه چیست؟")
        self.assertContains(response, 'id="features"')
        self.assertContains(response, 'id="plans"')
        self.assertContains(response, reverse("login"))
        self.assertContains(response, reverse("school_registration"))

    def test_home_lists_support_and_the_data_entry_service(self):
        response = self.page()
        self.assertContains(response, "tel:09116721342")
        self.assertContains(response, "ورود اطلاعات مدرسه را به پشتیبانی بسپارید")
        self.assertContains(response, "ورود اسامی کلاس‌ها و دانش‌آموزان")
        self.assertContains(response, "تعریف درس‌های هر پایه و رشته")
        self.assertNotContains(response, "ساخت حساب برای دبیرها")
        self.assertNotContains(response, "تخصیص درس و کلاس به هر دبیر")
        self.assertContains(response, "ساخت حساب دبیرها و تخصیص درس و کلاس به آن‌ها با خود مدرسه است")
        self.assertContains(response, reverse("support"))

    def test_signed_in_user_goes_on_to_the_dashboard(self):
        user = get_user_model().objects.create_user("deputy-home", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=user, school=School.objects.create(name="مدرسه خانه"))
        self.client.force_login(user)
        self.assertRedirects(self.page(), reverse("dashboard"))

    def test_platform_admin_still_lands_on_management(self):
        self.client.force_login(get_user_model().objects.create_superuser("root-home", "r@example.test", "SafeSchoolPassword123!"))
        self.assertRedirects(self.page(), reverse("school_management"))

    def test_home_is_indexable_with_search_and_social_tags(self):
        response = self.page()
        self.assertContains(response, "<title>نرم‌افزار مدیریت مدرسه، حضور و غیاب و کارنامه | همیار مدرسه</title>", html=True)
        self.assertContains(response, '<meta name="robots" content="index,follow">')
        self.assertContains(response, '<meta name="description" content="')
        self.assertContains(response, '<link rel="canonical" href="http://testserver/">')
        self.assertContains(response, '<meta property="og:locale" content="fa_IR">')
        self.assertContains(response, 'content="http://testserver/static/images/og-hamyar-madrese.png"')
        self.assertContains(response, "<h1", count=1)

    def test_canonical_ignores_query_string(self):
        response = self.client.get(reverse("home") + "?utm_source=telegram")
        self.assertContains(response, '<link rel="canonical" href="http://testserver/">')

    def test_description_follows_trial_setting(self):
        site = PlatformSettings.get()
        site.trial_days = 14
        site.save()
        self.assertContains(self.page(), "۱۴ روز رایگان استفاده")
        site.trial_days = 0
        site.save()
        self.assertNotContains(self.page(), "روز رایگان استفاده")

    def test_closed_registration_hides_the_signup_button(self):
        site = PlatformSettings.get()
        site.registration_open = False
        site.save()
        response = self.page()
        self.assertContains(response, 'id="about"')
        self.assertNotContains(response, "ارسال درخواست ثبت‌نام")

    def test_structured_data_matches_visible_faq_and_plans(self):
        response = self.page()
        graph = self.structured_data(response)["@graph"]
        app = next(item for item in graph if item["@type"] == "SoftwareApplication")
        faq = next(item for item in graph if item["@type"] == "FAQPage")
        self.assertEqual(app["url"], "http://testserver/")
        monthly = Plan.objects.get(duration_days=30)
        offer = next(item for item in app["offers"] if item["name"] == monthly.name)
        self.assertEqual((offer["price"], offer["priceCurrency"]), (str(monthly.price * 10), "IRR"))
        self.assertTrue(faq["mainEntity"])
        for entry in faq["mainEntity"]:
            self.assertContains(response, entry["name"])
            self.assertContains(response, entry["acceptedAnswer"]["text"])

    def test_structured_data_cannot_break_out_of_its_script_tag(self):
        Plan.objects.create(name="</script><script>alert(1)</script>", duration_days=7, price=1000)
        response = self.page()
        self.assertEqual(response.content.decode().count("<script>alert(1)"), 0)
        names = [offer["name"] for item in self.structured_data(response)["@graph"] for offer in item.get("offers", [])]
        self.assertIn("</script><script>alert(1)</script>", names)


class RegistrationPageTests(TestCase):
    def page(self):
        return self.client.get(reverse("school_registration"))

    def test_page_has_its_own_search_tags(self):
        response = self.page()
        self.assertContains(response, '<meta name="robots" content="index,follow">')
        self.assertContains(response, '<link rel="canonical" href="http://testserver/school-registration/">')
        self.assertContains(response, "<h1", count=1)

    def test_page_links_back_to_the_introduction_and_support(self):
        response = self.page()
        self.assertContains(response, 'href="/"')
        self.assertContains(response, reverse("support"))

    def test_closed_registration_hides_the_form(self):
        site = PlatformSettings.get()
        site.registration_open = False
        site.save()
        self.assertNotContains(self.page(), 'id="signup"')

    def test_signed_in_user_is_still_redirected(self):
        user = get_user_model().objects.create_user("deputy-seo", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=user, school=School.objects.create(name="مدرسه سئو"))
        self.client.force_login(user)
        self.assertRedirects(self.page(), reverse("dashboard"))


class CrawlerFilesTests(TestCase):
    def test_robots_allows_public_pages_only_and_lists_sitemap(self):
        response = self.client.get("/robots.txt")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/plain; charset=utf-8")
        lines = response.content.decode().splitlines()
        for line in ("Allow: /$", "Allow: /school-registration/$", "Allow: /support/$", "Allow: /login/", "Allow: /static/", "Disallow: /"):
            self.assertIn(line, lines)
        self.assertIn("Sitemap: http://testserver/sitemap.xml", lines)

    def test_sitemap_lists_public_pages(self):
        response = self.client.get("/sitemap.xml")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/xml; charset=utf-8")
        for url in ("http://testserver/", "http://testserver/school-registration/", "http://testserver/support/"):
            self.assertContains(response, f"<loc>{url}</loc>")


class SignupCopyTests(TestCase):
    def test_public_pages_describe_signup_as_a_request(self):
        self.assertContains(self.client.get(reverse("login")), "درخواست ثبت‌نام بفرستید")
        response = self.client.get(reverse("school_registration"))
        self.assertContains(response, "ارسال درخواست ثبت‌نام")
        self.assertNotContains(response, "همین حالا وارد پنل")
        self.assertNotContains(response, "ساخت حساب و شروع")

    def test_trial_does_not_promise_paid_add_ons(self):
        response = self.client.get(reverse("school_registration"))
        self.assertContains(response, "دسترسی کامل به امکانات اصلی سامانه")
        self.assertNotContains(response, "با همهٔ امکانات")

    def test_login_links_to_support(self):
        self.assertContains(self.client.get(reverse("login")), reverse("support"))


class PanelIndexingTests(TestCase):
    def test_login_is_indexable_but_panel_is_not(self):
        self.assertContains(self.client.get(reverse("login")), '<meta name="robots" content="index,follow">')
        user = get_user_model().objects.create_user("deputy-panel", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=user, school=School.objects.create(name="مدرسه پنل"))
        self.client.force_login(user)
        self.assertContains(self.client.get(reverse("account_settings")), '<meta name="robots" content="noindex,nofollow">')


class FeatureGuideTests(TestCase):
    def test_feature_guides_have_distinct_canonical_pages_with_breadcrumbs(self):
        titles = set()
        for route in ("attendance_guide", "online_class_guide"):
            with self.subTest(route=route):
                path = reverse(route)
                page = self.client.get(f"{path}?utm_source=test", secure=True)
                self.assertContains(page, f'<link rel="canonical" href="https://testserver{path}">')
                self.assertContains(page, '<meta name="robots" content="index,follow">')
                self.assertContains(page, "<h1", count=1)
                html = page.content.decode()
                titles.add(re.search(r"<title>(.*?)</title>", html).group(1))
                graph = json.loads(re.search(
                    r'<script type="application/ld\+json">(.*?)</script>', html, re.S,
                ).group(1))["@graph"]
                self.assertEqual(graph[1]["itemListElement"][1]["item"], f"https://testserver{path}")
        self.assertEqual(len(titles), 2)

    def test_guides_are_linked_from_home_and_sitemap_without_adding_private_pages(self):
        home = self.client.get(reverse("home"))
        xml = ElementTree.fromstring(self.client.get(reverse("sitemap_xml"), secure=True).content)
        urls = {node.text for node in xml.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}loc")}
        robots = self.client.get(reverse("robots_txt"), secure=True).content.decode().splitlines()
        for route in ("attendance_guide", "online_class_guide"):
            path = reverse(route)
            self.assertContains(home, f'href="{path}"')
            self.assertIn(f"https://testserver{path}", urls)
            self.assertIn(f"Allow: {path}$", robots)
        for route in ("login", "dashboard", "school_registration_done", "support_messages"):
            self.assertNotIn(f"https://testserver{reverse(route)}", urls)

    def test_classroom_guide_contains_an_accessible_video_and_support_is_canonical(self):
        response = self.client.get(reverse("online_class_guide"))
        self.assertContains(response, "<video")
        self.assertContains(response, 'kind="captions"')
        self.assertContains(response, 'srclang="fa"')
        self.assertContains(self.client.get(reverse("support") + "?utm_source=test"),
                            '<link rel="canonical" href="http://testserver/support/">')


    def test_video_watch_page_and_sitemap_point_to_the_same_crawlable_assets(self):
        path = reverse("online_class_guide")
        response = self.client.get(path, secure=True)
        graph = json.loads(re.search(
            r'<script type="application/ld\+json">(.*?)</script>',
            response.content.decode(), re.S,
        ).group(1))["@graph"]
        video = next(node for node in graph if node["@type"] == "VideoObject")
        self.assertEqual(graph[0]["mainEntity"]["@id"], video["@id"])
        self.assertContains(response, f'src="{video["contentUrl"].removeprefix("https://testserver")}"')
        self.assertContains(response, 'label="فارسی" default')
        xml = ElementTree.fromstring(self.client.get(reverse("sitemap_xml"), secure=True).content)
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9",
              "v": "http://www.google.com/schemas/sitemap-video/1.1"}
        entries = [
            row for row in xml
            if row.find("v:video", ns) is not None
            and row.findtext("s:loc", namespaces=ns) == f"https://testserver{path}"
        ]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].findtext("s:loc", namespaces=ns), f"https://testserver{path}")
        self.assertEqual(entries[0].findtext("v:video/v:content_loc", namespaces=ns), video["contentUrl"])
        self.assertEqual(entries[0].findtext("v:video/v:thumbnail_loc", namespaces=ns), video["thumbnailUrl"])
