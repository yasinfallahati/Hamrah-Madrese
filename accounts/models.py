from __future__ import annotations

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, username, email=None, password=None, **extra_fields):
        if not username:
            raise ValueError("The username must be set")
        email = self.normalize_email(email)
        user = self.model(username=username, email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role", "admin")
        extra_fields.setdefault("account_status", "active")
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self.create_user(username, email, password, **extra_fields)


class User(AbstractUser):
    ROLE_ADMIN = "admin"
    ROLE_DEPUTY = "deputy"
    ROLE_TEACHER = "teacher"
    ROLE_STUDENT = "student"
    ROLE_CHOICES = [
        (ROLE_ADMIN, "مدیر سامانه"),
        (ROLE_DEPUTY, "معاون مدرسه"),
        (ROLE_TEACHER, "دبیر"),
        (ROLE_STUDENT, "دانش‌آموز"),
    ]

    ACCOUNT_PENDING = "pending"
    ACCOUNT_ACTIVE = "active"
    ACCOUNT_REJECTED = "rejected"
    ACCOUNT_INACTIVE = "inactive"
    ACCOUNT_STATUS_CHOICES = [
        (ACCOUNT_PENDING, "در انتظار تأیید"),
        (ACCOUNT_ACTIVE, "فعال"),
        (ACCOUNT_REJECTED, "رد شده"),
        (ACCOUNT_INACTIVE, "غیرفعال"),
    ]

    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_STUDENT)
    account_status = models.CharField(max_length=20, choices=ACCOUNT_STATUS_CHOICES, default=ACCOUNT_PENDING)
    phone_number = models.CharField(max_length=20, blank=True, default="")
    national_code = models.CharField(max_length=20, blank=True, default="")
    school = models.ForeignKey("academics.School", null=True, blank=True, on_delete=models.SET_NULL, related_name="users")
    objects = UserManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["username"], name="unique_username"),
        ]

    @property
    def role_label(self):
        return dict(self.ROLE_CHOICES).get(self.role, self.role)

    @property
    def status_label(self):
        return dict(self.ACCOUNT_STATUS_CHOICES).get(self.account_status, self.account_status)

    def clean(self):
        super().clean()
        if self.role == User.ROLE_TEACHER and self.account_status == User.ACCOUNT_ACTIVE and not self.is_active:
            raise ValidationError({"is_active": "حساب دبیر فعال باید در وضعیت فعال باشد."})

    def __str__(self):
        return f"{self.get_full_name() or self.username} ({self.role_label})"


class TeacherProfile(models.Model):
    user = models.OneToOneField("accounts.User", on_delete=models.CASCADE, related_name="teacher_profile")
    specialty = models.CharField(max_length=100, blank=True, default="")
    school = models.ForeignKey("academics.School", null=True, blank=True, on_delete=models.SET_NULL, related_name="teacher_profiles")
    approved_by = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="approved_teachers")
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        if self.user_id and self.user.role != User.ROLE_TEACHER:
            raise ValidationError({"user": "این حساب نقش دبیر ندارد."})
        if self.school_id and self.user_id and self.user.school_id and self.school_id != self.user.school_id:
            raise ValidationError({"school": "مدرسه پروفایل و حساب کاربری باید یکسان باشد."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"پروفایل دبیر: {self.user.get_full_name() or self.user.username}"


class StudentProfile(models.Model):
    user = models.OneToOneField("accounts.User", on_delete=models.CASCADE, related_name="student_profile")
    student_id = models.CharField(max_length=50, unique=True, blank=True, default="")
    guardian_phone = models.CharField(max_length=20, blank=True, default="")
    school = models.ForeignKey("academics.School", null=True, blank=True, on_delete=models.SET_NULL, related_name="student_profiles")
    school_class = models.ForeignKey("academics.SchoolClass", null=True, blank=True, on_delete=models.SET_NULL, related_name="students")
    birth_date = models.DateField(null=True, blank=True)

    def clean(self):
        if self.user_id and self.user.role != User.ROLE_STUDENT:
            raise ValidationError({"user": "این حساب نقش دانش‌آموز ندارد."})
        if self.school_class_id and self.school_id and self.school_class.school_id != self.school_id:
            raise ValidationError({"school_class": "کلاس باید متعلق به مدرسه پروفایل باشد."})
        if self.school_id and self.user_id and self.user.school_id and self.school_id != self.user.school_id:
            raise ValidationError({"school": "مدرسه پروفایل و حساب کاربری باید یکسان باشد."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"پروفایل دانش‌آموز: {self.user.get_full_name() or self.user.username}"


class DeputyProfile(models.Model):
    user = models.OneToOneField("accounts.User", on_delete=models.CASCADE, related_name="deputy_profile")
    school = models.ForeignKey("academics.School", on_delete=models.CASCADE, related_name="deputy_profiles")
    title = models.CharField(max_length=80, blank=True, default="")

    def clean(self):
        if self.user_id and self.user.role != User.ROLE_DEPUTY:
            raise ValidationError({"user": "این حساب نقش معاون ندارد."})
        if self.user_id and self.user.school_id and self.user.school_id != self.school_id:
            raise ValidationError({"school": "مدرسه پروفایل و حساب کاربری باید یکسان باشد."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"معاون: {self.user.get_full_name() or self.user.username}"
