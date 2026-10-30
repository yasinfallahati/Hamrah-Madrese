from django.urls import reverse
from django.core import mail
from django.test import TestCase, override_settings

from accounts.models import User


class AuthenticationAccessTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='admin_user', password='StrongPass123', role=User.ROLE_ADMIN, account_status=User.ACCOUNT_ACTIVE, is_active=True)
        self.deputy = User.objects.create_user(username='deputy_user', password='StrongPass123', role=User.ROLE_DEPUTY, account_status=User.ACCOUNT_ACTIVE, is_active=True)
        self.teacher = User.objects.create_user(username='teacher_user', email='teacher@example.test', password='StrongPass123', role=User.ROLE_TEACHER, account_status=User.ACCOUNT_ACTIVE, is_active=True)
        self.student = User.objects.create_user(username='student_user', password='StrongPass123', role=User.ROLE_STUDENT, account_status=User.ACCOUNT_ACTIVE, is_active=True)
        self.pending_teacher = User.objects.create_user(username='pending_teacher', password='StrongPass123', role=User.ROLE_TEACHER, account_status=User.ACCOUNT_PENDING, is_active=False)

    def test_anonymous_user_redirected_to_login(self):
        response = self.client.get('/accounts/dashboard/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    def test_pending_teacher_cannot_login(self):
        response = self.client.post(reverse('login'), {'username': 'pending_teacher', 'password': 'StrongPass123'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'حساب شما فعال نیست')

    def test_teacher_cannot_access_student_dashboard(self):
        self.client.force_login(self.teacher)
        response = self.client.get(reverse('student_dashboard'))
        self.assertEqual(response.status_code, 403)

    def test_student_may_access_student_dashboard(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse('student_dashboard'))
        self.assertEqual(response.status_code, 200)

    def test_authenticated_user_can_change_password(self):
        self.client.force_login(self.teacher)
        response = self.client.post(
            reverse("password_change"),
            {
                "old_password": "StrongPass123",
                "new_password1": "NewSecurePass123!",
                "new_password2": "NewSecurePass123!",
            },
        )
        self.assertRedirects(response, reverse("password_change_done"))
        self.teacher.refresh_from_db()
        self.assertTrue(self.teacher.check_password("NewSecurePass123!"))

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_password_reset_sends_email_for_registered_user(self):
        response = self.client.post(
            reverse("password_reset"),
            {"email": self.teacher.email},
        )
        self.assertRedirects(response, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("reset/", mail.outbox[0].body)
