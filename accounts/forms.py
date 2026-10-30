from zipfile import BadZipFile
import unicodedata

from django import forms
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

User = get_user_model()


class CustomLoginForm(AuthenticationForm):
    username = forms.CharField(label="نام کاربری", widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "نام کاربری"}))
    password = forms.CharField(label="رمز عبور", widget=forms.PasswordInput(attrs={"class": "form-control", "placeholder": "رمز عبور"}))

    def clean(self):
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")

        if username and password:
            try:
                user = User.objects.get(username=username)
            except User.DoesNotExist:
                user = None

            if user is not None and user.check_password(password):
                if user.account_status != User.ACCOUNT_ACTIVE or not user.is_active:
                    raise forms.ValidationError("حساب شما فعال نیست. لطفاً با مدیر مدرسه تماس بگیرید.", code="inactive_account")
                self.user_cache = user
                return self.cleaned_data

            raise forms.ValidationError(
                self.error_messages["invalid_login"],
                code="invalid_login",
                params={"username": self.username_field.verbose_name},
            )

        return self.cleaned_data


class DeputyPasswordLoginForm(forms.Form):
    password = forms.CharField(
        label="رمز عبور معاون",
        widget=forms.PasswordInput(
            attrs={
                "class": "form-control",
                "placeholder": "رمز عبور معاون",
                "autocomplete": "current-password",
            }
        ),
    )

    def clean_password(self):
        password = self.cleaned_data["password"]
        deputies = User.objects.filter(
            role=User.ROLE_DEPUTY,
            account_status=User.ACCOUNT_ACTIVE,
            is_active=True,
        ).only("password")
        matching_deputies = [
            deputy
            for deputy in deputies
            if deputy.check_password(password)
        ]
        if len(matching_deputies) != 1:
            raise forms.ValidationError("رمز معاون معتبر نیست.")
        self.user_cache = matching_deputies[0]
        return password

    def get_user(self):
        return getattr(self, "user_cache", None)


class TeacherRegistrationForm(forms.ModelForm):
    school = forms.ModelChoiceField(
        queryset=None,
        label="مدرسه",
        widget=forms.Select(attrs={"class": "form-control"}),
    )
    password1 = forms.CharField(label="رمز عبور", widget=forms.PasswordInput(attrs={"class": "form-control"}))
    password2 = forms.CharField(label="تأیید رمز عبور", widget=forms.PasswordInput(attrs={"class": "form-control"}))

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email", "phone_number", "national_code", "school"]
        widgets = {
            "username": forms.TextInput(attrs={"class": "form-control"}),
            "first_name": forms.TextInput(attrs={"class": "form-control"}),
            "last_name": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "phone_number": forms.TextInput(attrs={"class": "form-control"}),
            "national_code": forms.TextInput(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        from academics.models import School

        super().__init__(*args, **kwargs)
        self.fields["school"].queryset = School.objects.order_by("name")

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            raise forms.ValidationError("رمز عبور و تأیید آن یکسان نیستند.")
        if password1:
            candidate = User(
                username=self.cleaned_data.get("username", ""),
                first_name=self.cleaned_data.get("first_name", ""),
                last_name=self.cleaned_data.get("last_name", ""),
                email=self.cleaned_data.get("email", ""),
            )
            validate_password(password1, candidate)
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        user.role = User.ROLE_TEACHER
        user.account_status = User.ACCOUNT_ACTIVE
        user.is_active = True
        if commit:
            user.save()
        return user


class StudentRegistrationForm(forms.Form):
    username = forms.CharField(label="نام کاربری", max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    first_name = forms.CharField(label="نام", max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    last_name = forms.CharField(label="نام خانوادگی", max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    email = forms.EmailField(label="ایمیل", required=False, widget=forms.EmailInput(attrs={"class": "form-control"}))
    student_id = forms.CharField(label="شناسه دانش‌آموزی", max_length=50, widget=forms.TextInput(attrs={"class": "form-control"}))
    guardian_phone = forms.CharField(label="شماره همراه خانواده", max_length=20, required=False, widget=forms.TextInput(attrs={"class": "form-control"}))
    school = forms.ModelChoiceField(queryset=None, label="مدرسه", widget=forms.Select(attrs={"class": "form-control"}))
    school_class = forms.ModelChoiceField(queryset=None, label="کلاس", widget=forms.Select(attrs={"class": "form-control"}))
    password1 = forms.CharField(label="رمز عبور", widget=forms.PasswordInput(attrs={"class": "form-control"}))
    password2 = forms.CharField(label="تأیید رمز عبور", widget=forms.PasswordInput(attrs={"class": "form-control"}))

    def __init__(self, *args, **kwargs):
        from academics.models import School, SchoolClass

        super().__init__(*args, **kwargs)
        self.fields["school"].queryset = School.objects.order_by("name")
        self.fields["school_class"].queryset = SchoolClass.objects.filter(
            school_year__is_active=True
        ).select_related("school", "school_year").order_by("school__name", "name")

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username=username).exists():
            raise forms.ValidationError("این نام کاربری قبلاً ثبت شده است.")
        return username

    def clean_student_id(self):
        from .models import StudentProfile

        student_id = self.cleaned_data["student_id"]
        if StudentProfile.objects.filter(student_id=student_id).exists():
            raise forms.ValidationError("این شناسه دانش‌آموزی قبلاً ثبت شده است.")
        return student_id

    def clean(self):
        cleaned_data = super().clean()
        school = cleaned_data.get("school")
        school_class = cleaned_data.get("school_class")
        if school and school_class and school_class.school_id != school.pk:
            self.add_error("school_class", "کلاس باید متعلق به مدرسه انتخاب‌شده باشد.")

        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "رمز عبور و تأیید آن یکسان نیستند.")
        if password1:
            candidate = User(
                username=cleaned_data.get("username", ""),
                first_name=cleaned_data.get("first_name", ""),
                last_name=cleaned_data.get("last_name", ""),
                email=cleaned_data.get("email", ""),
            )
            validate_password(password1, candidate)
        return cleaned_data


class StudentEnrollmentForm(forms.Form):
    username = forms.CharField(label="نام کاربری", max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    first_name = forms.CharField(label="نام", max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    last_name = forms.CharField(label="نام خانوادگی", max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    email = forms.EmailField(label="ایمیل", required=False, widget=forms.EmailInput(attrs={"class": "form-control"}))
    student_id = forms.CharField(label="شناسه دانش‌آموزی", max_length=50, widget=forms.TextInput(attrs={"class": "form-control"}))
    guardian_phone = forms.CharField(label="شماره همراه خانواده", max_length=20, required=False, widget=forms.TextInput(attrs={"class": "form-control"}))
    school_class = forms.ModelChoiceField(queryset=None, label="کلاس", widget=forms.Select(attrs={"class": "form-control"}))
    password = forms.CharField(label="رمز عبور اولیه", widget=forms.PasswordInput(attrs={"class": "form-control"}))

    def __init__(self, *args, school, **kwargs):
        from academics.models import SchoolClass

        super().__init__(*args, **kwargs)
        self.fields["school_class"].queryset = SchoolClass.objects.filter(school=school).select_related("school_year")

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username=username).exists():
            raise forms.ValidationError("این نام کاربری قبلاً ثبت شده است.")
        return username

    def clean_student_id(self):
        from .models import StudentProfile

        student_id = self.cleaned_data["student_id"]
        if StudentProfile.objects.filter(student_id=student_id).exists():
            raise forms.ValidationError("این شناسه دانش‌آموزی قبلاً ثبت شده است.")
        return student_id

    def clean_password(self):
        password = self.cleaned_data["password"]
        candidate = User(
            username=self.cleaned_data.get("username", ""),
            first_name=self.cleaned_data.get("first_name", ""),
            last_name=self.cleaned_data.get("last_name", ""),
            email=self.cleaned_data.get("email", ""),
        )
        validate_password(password, candidate)
        return password


class StudentExcelImportForm(forms.Form):
    file = forms.FileField(
        label="فایل اکسل",
        widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".xlsx"}),
    )
    max_file_size = 5 * 1024 * 1024
    max_rows = 2000

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if not upload.name.lower().endswith(".xlsx"):
            raise forms.ValidationError("فقط فایل اکسل با پسوند xlsx پذیرفته می‌شود.")
        if upload.size > self.max_file_size:
            raise forms.ValidationError("حجم فایل باید حداکثر ۵ مگابایت باشد.")
        return upload

    @staticmethod
    def _normalize_header(value):
        header = unicodedata.normalize("NFKC", str(value or ""))
        header = header.replace("ي", "ی").replace("ك", "ک")
        return "".join(header.split()).replace("\u200c", "")

    def read_students(self):
        upload = self.cleaned_data["file"]
        try:
            workbook = load_workbook(upload, read_only=True, data_only=True)
        except (BadZipFile, InvalidFileException, OSError, ValueError) as error:
            raise ValidationError("فایل اکسل قابل خواندن نیست. فایل xlsx سالم انتخاب کنید.") from error

        try:
            worksheet = workbook.active
            if worksheet.max_row > self.max_rows + 1:
                raise ValidationError(f"حداکثر {self.max_rows} دانش‌آموز را در هر بار بارگذاری وارد کنید.")

            rows = worksheet.iter_rows(values_only=True)
            headers = next(rows, None)
            if not headers:
                raise ValidationError("ردیف اول فایل باید عنوان ستون‌ها را داشته باشد.")

            header_indexes = {
                self._normalize_header(header): index
                for index, header in enumerate(headers)
            }
            aliases = {
                "first_name": {"نام"},
                "last_name": {"نامخانوادگی"},
                "student_id": {"شناسه دانش‌آموزی", "کد دانش‌آموزی", "شناسه"},
            }
            indexes = {}
            for field_name, field_aliases in aliases.items():
                normalized_aliases = {
                    self._normalize_header(alias)
                    for alias in field_aliases
                }
                index = next(
                    (header_indexes[alias] for alias in normalized_aliases if alias in header_indexes),
                    None,
                )
                if index is None:
                    labels = "، ".join(
                        ("نام", "نام خانوادگی", "شناسه دانش‌آموزی")
                    )
                    raise ValidationError(f"ستون‌های ضروری فایل: {labels}")
                indexes[field_name] = index

            students = []
            errors = []
            seen_ids = set()
            for row_number, row in enumerate(rows, start=2):
                if not any(value is not None and str(value).strip() for value in row):
                    continue

                values = {}
                for field_name, index in indexes.items():
                    raw_value = row[index] if index < len(row) else None
                    if isinstance(raw_value, float) and raw_value.is_integer():
                        raw_value = int(raw_value)
                    values[field_name] = str(raw_value).strip() if raw_value is not None else ""

                missing_fields = [
                    label
                    for field_name, label in (
                        ("first_name", "نام"),
                        ("last_name", "نام خانوادگی"),
                        ("student_id", "شناسه دانش‌آموزی"),
                    )
                    if not values[field_name]
                ]
                if missing_fields:
                    errors.append(f"ردیف {row_number}: {', '.join(missing_fields)} وارد نشده است.")
                    continue
                if len(values["first_name"]) > 150 or len(values["last_name"]) > 150:
                    errors.append(f"ردیف {row_number}: نام و نام خانوادگی حداکثر ۱۵۰ نویسه باشند.")
                    continue
                if len(values["student_id"]) > 50:
                    errors.append(f"ردیف {row_number}: شناسه دانش‌آموزی بیش از ۵۰ نویسه است.")
                    continue
                if values["student_id"] in seen_ids:
                    errors.append(f"ردیف {row_number}: شناسه دانش‌آموزی در فایل تکراری است.")
                    continue
                seen_ids.add(values["student_id"])
                values["row_number"] = row_number
                students.append(values)

            if not students and not errors:
                errors.append("فایل هیچ ردیف دانش‌آموزی ندارد.")
            if errors:
                raise ValidationError(errors)
            return students
        finally:
            workbook.close()


class StudentInitialPasswordForm(forms.Form):
    password1 = forms.CharField(
        label="رمز اولیه",
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label="تکرار رمز اولیه",
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
    )

    def __init__(self, *args, student, **kwargs):
        self.student = student
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        password1 = cleaned_data.get("password1")
        password2 = cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "رمزها با هم یکسان نیستند.")
        if password1:
            validate_password(password1, self.student)
        return cleaned_data


class StudentEditForm(forms.Form):
    first_name = forms.CharField(label="نام", max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    last_name = forms.CharField(label="نام خانوادگی", max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    email = forms.EmailField(label="ایمیل", required=False, widget=forms.EmailInput(attrs={"class": "form-control"}))
    phone_number = forms.CharField(label="شماره تماس دانش‌آموز", max_length=20, required=False, widget=forms.TextInput(attrs={"class": "form-control"}))
    guardian_phone = forms.CharField(label="شماره همراه خانواده", max_length=20, required=False, widget=forms.TextInput(attrs={"class": "form-control"}))
    school_class = forms.ModelChoiceField(
        queryset=None,
        label="کلاس سال تحصیلی جاری",
        required=False,
        widget=forms.Select(attrs={"class": "form-control"}),
    )

    def __init__(self, *args, school, **kwargs):
        from academics.models import SchoolClass, SchoolYear

        super().__init__(*args, **kwargs)
        active_years = SchoolYear.objects.filter(school=school, is_active=True)
        self.fields["school_class"].queryset = SchoolClass.objects.filter(
            school=school,
            school_year__in=active_years,
        ).select_related("school_year").order_by("name")
