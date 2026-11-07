from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse

from deputy.models import PlatformSettings, School, SchoolAccount, SupportMessage, SupportThread


class Fixture(TestCase):
    def setUp(self):
        cache.clear()
        users = get_user_model().objects
        self.admin = users.create_superuser("root", "r@example.test", "SafeSchoolPassword123!")
        self.school = School.objects.create(name="مدرسه یک")
        self.deputy = users.create_user("deputy-secret-name", password="SafeSchoolPassword123!", first_name="مینا")
        SchoolAccount.objects.create(user=self.deputy, school=self.school)
        self.other_deputy = users.create_user("deputy-two", password="SafeSchoolPassword123!")
        SchoolAccount.objects.create(user=self.other_deputy, school=School.objects.create(name="مدرسه دو"))
        self.url = reverse("support")

    def guest_message(self, client=None, **changes):
        data = {"guest_name": "آقای رضایی", "guest_mobile": "۰۹۱۲۳۴۵۶۷۸۹", "text": "سلام، سؤال دارم", **changes}
        return (client or self.client).post(self.url, data)

    def thread_for(self, user):
        self.client.force_login(user)
        self.client.post(self.url, {"text": "سلام پشتیبانی"})
        self.client.logout()
        return SupportThread.objects.get(user=user)


class PublicSupportTests(Fixture):
    def test_page_shows_phone_chat_form_and_services(self):
        response = self.client.get(self.url)
        self.assertContains(response, "tel:09116721342")
        self.assertContains(response, 'name="text"')
        self.assertContains(response, 'name="guest_mobile"')
        self.assertContains(response, "تعریف درس‌های هر پایه و رشته")
        # Teacher accounts and assignments are the school's own job, not part of the free service.
        self.assertNotContains(response, "ساخت حساب برای دبیرها")
        self.assertContains(response, "ساخت حساب دبیرها و تخصیص درس و کلاس به آن‌ها با خود مدرسه است")

    def test_default_support_phone(self):
        self.assertEqual(PlatformSettings.get().support_phone, "09116721342")

    def test_guest_starts_a_conversation_and_sees_it_again(self):
        self.assertRedirects(self.guest_message(), self.url)
        thread = SupportThread.objects.get()
        self.assertEqual((thread.guest_name, thread.guest_mobile, thread.unread_by_staff), ("آقای رضایی", "09123456789", True))
        response = self.client.get(self.url)
        self.assertContains(response, "سلام، سؤال دارم")
        self.assertNotContains(response, 'name="guest_mobile"')

    def test_guest_must_give_a_valid_mobile_and_a_message(self):
        response = self.guest_message(guest_mobile="123", text="")
        self.assertContains(response, "شمارهٔ موبایل معتبر نیست")
        self.assertFalse(SupportThread.objects.exists())

    def test_one_guest_cannot_read_another_guests_conversation(self):
        self.guest_message(text="پیام خصوصی")
        other = Client()
        self.assertNotContains(other.get(self.url), "پیام خصوصی")
        self.assertEqual(other.get(reverse("support_messages")).json(), {"messages": []})

    def test_new_guest_conversations_are_rate_limited(self):
        for index in range(5):
            self.guest_message(client=Client(), text=f"پیام {index}")
        response = self.guest_message(client=Client(), text="پیام اضافه")
        self.assertContains(response, "پیام زیادی")
        self.assertEqual(SupportThread.objects.count(), 5)

    def test_messages_are_escaped(self):
        self.guest_message(text="<script>alert(1)</script>")
        self.assertNotContains(self.client.get(self.url), "<script>alert(1)</script>")


class SchoolUserSupportTests(Fixture):
    def test_school_user_does_not_need_contact_fields_and_keeps_one_thread(self):
        self.client.force_login(self.deputy)
        self.assertNotContains(self.client.get(self.url), 'name="guest_mobile"')
        self.client.post(self.url, {"text": "اول"})
        self.client.post(self.url, {"text": "دوم"})
        thread = SupportThread.objects.get()
        self.assertEqual((thread.user, thread.school, thread.messages.count()), (self.deputy, self.school, 2))

    def test_menu_links_to_support_and_shows_unread_replies(self):
        thread = self.thread_for(self.deputy)
        thread.add_message("پاسخ", True)
        self.client.force_login(self.deputy)
        response = self.client.get(reverse("account_settings"))
        self.assertContains(response, self.url)
        self.assertEqual(response.context["panel_sidebar_support_unread"], 1)
        self.client.get(self.url)
        self.assertEqual(self.client.get(reverse("account_settings")).context["panel_sidebar_support_unread"], 0)

    def test_user_only_sees_their_own_thread(self):
        self.thread_for(self.deputy)
        self.client.force_login(self.other_deputy)
        self.assertNotContains(self.client.get(self.url), "سلام پشتیبانی")
        self.assertEqual(self.client.get(reverse("support_messages")).json(), {"messages": []})

    def test_polling_returns_only_new_messages(self):
        thread = self.thread_for(self.deputy)
        first = thread.messages.get()
        reply = thread.add_message("پاسخ پشتیبانی", True)
        self.client.force_login(self.deputy)
        data = self.client.get(reverse("support_messages"), {"after": first.pk}).json()["messages"]
        self.assertEqual([(item["id"], item["text"], item["from_staff"]) for item in data], [(reply.pk, "پاسخ پشتیبانی", True)])


class PlatformSupportTests(Fixture):
    def test_platform_admin_sees_threads_and_unread_count(self):
        self.guest_message()
        thread = self.thread_for(self.deputy)
        self.client.force_login(self.admin)
        response = self.client.get(reverse("platform_support"))
        self.assertContains(response, "آقای رضایی")
        self.assertContains(response, "09123456789")
        self.assertContains(response, "مدرسه یک")
        self.assertContains(response, reverse("platform_support_thread", args=[thread.pk]))
        self.assertEqual(response.context["panel_sidebar_support_unread"], 2)

    def test_platform_admin_does_not_see_school_account_names(self):
        thread = self.thread_for(self.deputy)
        self.client.force_login(self.admin)
        for url in (reverse("platform_support"), reverse("platform_support_thread", args=[thread.pk])):
            response = self.client.get(url)
            self.assertNotContains(response, "deputy-secret-name")
            self.assertNotContains(response, "مینا")

    def test_reply_reaches_the_user_and_clears_unread(self):
        thread = self.thread_for(self.deputy)
        url = reverse("platform_support_thread", args=[thread.pk])
        self.client.force_login(self.admin)
        self.client.get(url)
        thread.refresh_from_db()
        self.assertFalse(thread.unread_by_staff)
        self.assertRedirects(self.client.post(url, {"text": "در حال بررسی است"}), url)
        thread.refresh_from_db()
        self.assertTrue(thread.unread_by_user)
        self.assertTrue(SupportMessage.objects.filter(thread=thread, from_staff=True, text="در حال بررسی است").exists())
        self.client.force_login(self.deputy)
        self.assertContains(self.client.get(self.url), "در حال بررسی است")

    def test_close_and_new_message_reopens(self):
        thread = self.thread_for(self.deputy)
        url = reverse("platform_support_thread", args=[thread.pk])
        self.client.force_login(self.admin)
        self.client.post(url, {"action": SupportThread.CLOSED})
        thread.refresh_from_db()
        self.assertEqual(thread.status, SupportThread.CLOSED)
        self.client.force_login(self.deputy)
        self.client.post(self.url, {"text": "هنوز مشکل دارم"})
        thread.refresh_from_db()
        self.assertEqual(thread.status, SupportThread.OPEN)

    def test_school_user_and_guest_cannot_use_admin_pages(self):
        thread = self.thread_for(self.deputy)
        self.assertEqual(self.client.get(reverse("platform_support")).status_code, 302)
        self.client.force_login(self.deputy)
        for url in (
            reverse("platform_support"),
            reverse("platform_support_thread", args=[thread.pk]),
            reverse("platform_support_messages", args=[thread.pk]),
        ):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.post(reverse("platform_support_thread", args=[thread.pk]), {"text": "جعلی"})
        self.assertFalse(thread.messages.filter(from_staff=True).exists())

    def test_platform_admin_is_sent_from_public_support_to_the_panel(self):
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.get(self.url), reverse("platform_support"))
