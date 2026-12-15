"""Input forms.

Field labels and choices are user-facing, so they stay Arabic.
"""

from decimal import Decimal

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.models import Group
from django.db import transaction

from .models import (
    DashboardSettings, Expense, Invoice, ManufacturingPhase,
    ManufacturingStage, Project, ProjectPayment, User, Worker, WorkHour,
)
from .permissions import ALL_CODENAMES, ALL_PERMISSIONS

BASE_INPUT = "input input-bordered w-full"
BASE_SELECT = "select select-bordered w-full"
BASE_TEXTAREA = "textarea textarea-bordered w-full"


def _style(fields, widget_map=None):
    """Apply consistent DaisyUI styling to a form's fields."""
    for name, field in fields.items():
        widget = field.widget
        if isinstance(widget, forms.CheckboxInput):
            widget.attrs.setdefault("class", "checkbox checkbox-primary")
        elif isinstance(widget, forms.Select):
            widget.attrs.setdefault("class", BASE_SELECT)
        elif isinstance(widget, forms.Textarea):
            widget.attrs.setdefault("class", BASE_TEXTAREA)
            widget.attrs.setdefault("rows", 3)
        else:
            widget.attrs.setdefault("class", BASE_INPUT)
        if isinstance(widget, forms.DateInput):
            widget.input_type = "date"


class ProjectSelect(forms.Select):
    """Project dropdown whose options carry the project code as ``data-code``.

    The searchable dropdown on the timesheet page shows the code next to each
    name and matches a query against it; a plain select simply ignores it.
    """

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        code = getattr(getattr(value, "instance", None), "code", None)
        if code:
            option["attrs"]["data-code"] = code
        return option


class StyledModelForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self.fields)


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        label="اسم المستخدم",
        widget=forms.TextInput(attrs={
            "class": BASE_INPUT, "placeholder": "أدخل اسم المستخدم",
            "autofocus": True, "autocomplete": "username",
        }),
    )
    password = forms.CharField(
        label="كلمة المرور",
        widget=forms.PasswordInput(attrs={
            "class": BASE_INPUT, "placeholder": "أدخل كلمة المرور",
            "autocomplete": "current-password",
        }),
    )
    error_messages = {
        "invalid_login": "اسم المستخدم أو كلمة المرور غير صحيحة",
        "inactive": "هذا الحساب غير نشط",
    }


class ProjectForm(StyledModelForm):
    class Meta:
        model = Project
        fields = [
            "name", "code", "client_name", "client_phone", "client_email",
            "address", "type", "status", "budget", "start_date",
            "estimated_end_date", "description",
        ]
        widgets = {
            "start_date": forms.DateInput(),
            "estimated_end_date": forms.DateInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["type"].empty_label = "بدون نوع"
        self.fields["type"].required = False


class WorkerForm(StyledModelForm):
    class Meta:
        model = Worker
        fields = [
            "name", "employee_number", "id_number", "nationality", "phone",
            "position", "base_salary", "hourly_rate", "overtime_rate",
            "insurance_amount", "hire_date", "is_active",
        ]
        widgets = {"hire_date": forms.DateInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Derived from the salary in the browser, still editable by hand
        self.fields["hourly_rate"].widget.attrs.update({"step": "0.0001", "data-rate": "hourly"})
        self.fields["overtime_rate"].widget.attrs.update({"step": "0.0001", "data-rate": "overtime"})
        self.fields["base_salary"].widget.attrs.update({"step": "0.01", "data-rate": "salary"})
        self.fields["overtime_rate"].required = False


class WorkHourForm(StyledModelForm):
    class Meta:
        model = WorkHour
        fields = ["worker", "project", "date", "regular_hours", "overtime_hours", "notes"]
        widgets = {"date": forms.DateInput(), "project": ProjectSelect()}

    def __init__(self, *args, **kwargs):
        lock_worker = kwargs.pop("lock_worker", None)
        super().__init__(*args, **kwargs)
        self.fields["worker"].queryset = Worker.objects.filter(is_active=True).order_by("name")
        self.fields["project"].queryset = Project.objects.exclude(
            status="CLOSED"
        ).order_by("-id")
        # Every hour is charged to a project — there is no "no project" entry
        self.fields["project"].empty_label = "اختر المشروع"
        self.fields["project"].required = True
        self.fields["project"].error_messages["required"] = "اختر المشروع"
        self.fields["regular_hours"].widget.attrs.update({"step": "0.5", "min": "0"})
        self.fields["overtime_hours"].widget.attrs.update({"step": "0.5", "min": "0"})
        if lock_worker is not None:
            self.fields["worker"].queryset = Worker.objects.filter(pk=lock_worker.pk)
            self.fields["worker"].initial = lock_worker

    def clean(self):
        cleaned = super().clean()
        regular = cleaned.get("regular_hours") or Decimal("0")
        overtime = cleaned.get("overtime_hours") or Decimal("0")
        if regular <= 0 and overtime <= 0:
            raise forms.ValidationError("أدخل ساعات عادية أو إضافية")
        if regular > 24 or overtime > 24:
            raise forms.ValidationError("عدد الساعات في اليوم لا يتجاوز 24")
        return cleaned


class GroupWorkHourForm(forms.Form):
    """Group timesheet: one set of hours recorded for several workers at once."""

    workers = forms.ModelMultipleChoiceField(
        label="الموظفون", queryset=Worker.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "اختر موظفاً واحداً على الأقل"},
    )
    project = forms.ModelChoiceField(
        label="المشروع", queryset=Project.objects.none(),
        empty_label="اختر المشروع", widget=ProjectSelect,
        error_messages={"required": "اختر المشروع"},
    )
    date = forms.DateField(label="التاريخ", widget=forms.DateInput())
    regular_hours = forms.DecimalField(
        label="ساعات عادية", initial=Decimal("0"), required=False,
        max_digits=7, decimal_places=2, min_value=0,
    )
    overtime_hours = forms.DecimalField(
        label="ساعات إضافية", initial=Decimal("0"), required=False,
        max_digits=7, decimal_places=2, min_value=0,
    )
    notes = forms.CharField(label="ملاحظات", required=False, widget=forms.Textarea)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style({k: v for k, v in self.fields.items() if k != "workers"})
        self.fields["workers"].queryset = Worker.objects.filter(is_active=True).order_by("name")
        self.fields["workers"].widget.attrs["class"] = "checkbox checkbox-primary checkbox-sm"
        self.fields["project"].queryset = Project.objects.exclude(
            status="CLOSED"
        ).order_by("-id")
        self.fields["regular_hours"].widget.attrs.update({"step": "0.5", "min": "0"})
        self.fields["overtime_hours"].widget.attrs.update({"step": "0.5", "min": "0"})

    def clean(self):
        cleaned = super().clean()
        regular = cleaned.get("regular_hours") or Decimal("0")
        overtime = cleaned.get("overtime_hours") or Decimal("0")
        if regular <= 0 and overtime <= 0:
            raise forms.ValidationError("أدخل ساعات عادية أو إضافية")
        if regular > 24 or overtime > 24:
            raise forms.ValidationError("عدد الساعات في اليوم لا يتجاوز 24")
        cleaned["regular_hours"] = regular
        cleaned["overtime_hours"] = overtime
        return cleaned

    def save(self):
        """Create one WorkHour per selected worker, all or nothing."""
        data = self.cleaned_data
        with transaction.atomic():
            return [
                WorkHour.objects.create(
                    worker=worker, project=data["project"], date=data["date"],
                    regular_hours=data["regular_hours"],
                    overtime_hours=data["overtime_hours"],
                    notes=data["notes"] or None,
                )
                for worker in data["workers"]
            ]


class InvoiceForm(StyledModelForm):
    class Meta:
        model = Invoice
        fields = [
            "project", "title", "description", "issue_date", "due_date",
            "total_amount", "paid_amount", "tax_percentage", "status", "notes",
        ]
        widgets = {
            "issue_date": forms.DateInput(),
            "due_date": forms.DateInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["project"].queryset = Project.objects.order_by("-id")
        self.fields["project"].empty_label = "بدون مشروع"

    def clean(self):
        cleaned = super().clean()
        total = cleaned.get("total_amount") or Decimal("0")
        paid = cleaned.get("paid_amount") or Decimal("0")
        if paid > total:
            raise forms.ValidationError("المبلغ المدفوع أكبر من إجمالي الفاتورة")
        return cleaned


class ProjectPaymentForm(StyledModelForm):
    class Meta:
        model = ProjectPayment
        fields = [
            "amount", "payment_date", "payment_method", "reference_number",
            "receipt_number", "description",
        ]
        widgets = {"payment_date": forms.DateInput()}

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError("المبلغ يجب أن يكون أكبر من صفر")
        return amount


class ExpenseForm(StyledModelForm):
    class Meta:
        model = Expense
        fields = ["title", "amount", "expense_date", "category", "description"]
        widgets = {"expense_date": forms.DateInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].empty_label = "بدون تصنيف"
        self.fields["category"].required = False

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError("المبلغ يجب أن يكون أكبر من صفر")
        return amount


class UserCreateForm(StyledModelForm):
    group = forms.ModelChoiceField(
        label="المجموعة", queryset=Group.objects.order_by("name"),
        empty_label=None,
        help_text="يرث المستخدم كل صلاحيات المجموعة تلقائياً",
    )
    password = forms.CharField(
        label="كلمة المرور", min_length=6,
        widget=forms.PasswordInput(attrs={"class": BASE_INPUT, "autocomplete": "new-password"}),
    )

    class Meta:
        model = User
        fields = ["username", "full_name"]

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("اسم المستخدم موجود مسبقاً")
        if len(username) < 3:
            raise forms.ValidationError("اسم المستخدم قصير جداً")
        return username

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
            user.groups.set([self.cleaned_data["group"]])
        return user


class UserEditForm(StyledModelForm):
    group = forms.ModelChoiceField(
        label="المجموعة", queryset=Group.objects.order_by("name"),
        empty_label=None,
        help_text="يرث المستخدم كل صلاحيات المجموعة تلقائياً",
    )
    password = forms.CharField(
        label="كلمة مرور جديدة (اختياري)", required=False, min_length=6,
        widget=forms.PasswordInput(attrs={"class": BASE_INPUT, "autocomplete": "new-password"}),
    )

    class Meta:
        model = User
        fields = ["full_name", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["group"].initial = self.instance.groups.first()

    def save(self, commit=True):
        user = super().save(commit=False)
        password = self.cleaned_data.get("password")
        if password:
            user.set_password(password)
        if commit:
            user.save()
            user.groups.set([self.cleaned_data["group"]])
        return user


class GroupForm(StyledModelForm):
    """A permission group — its name plus a free choice of module permissions."""

    permissions = forms.MultipleChoiceField(
        label="الصلاحيات", required=False,
        choices=ALL_PERMISSIONS,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Group
        fields = ["name"]
        labels = {"name": "اسم المجموعة"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["permissions"].initial = list(
                self.instance.permissions.values_list("codename", flat=True)
            )

    def save(self, commit=True):
        from django.contrib.auth.models import Permission

        group = super().save(commit)
        if commit:
            selected = set(self.cleaned_data["permissions"])
            group.permissions.set(
                Permission.objects.filter(
                    content_type__app_label="core",
                    content_type__model="apppermission",
                    codename__in=[c for c in ALL_CODENAMES if c in selected],
                )
            )
        return group


class DashboardSettingsForm(StyledModelForm):
    """One user's dashboard scope.

    The row counts are bounded on both sides: a dashboard with no rows says
    nothing, and one with hundreds is the whole-system view these settings
    exist to avoid.
    """

    LIMITS = {
        "top_projects_count": (1, 20),
        "active_projects_count": (1, 50),
        "activity_count": (1, 50),
    }
    # Settings for the activity card, which only a user who may read the
    # activity log ever sees
    ACTIVITY_FIELDS = ("activity_count", "only_own_activity")

    class Meta:
        model = DashboardSettings
        fields = [
            "period", "include_closed_projects", "top_projects_count",
            "active_projects_count", "activity_count", "only_own_activity",
        ]

    def __init__(self, *args, **kwargs):
        """`user` decides which fields the form carries.

        A user who cannot read the activity log never sees its card, so its two
        settings are dropped rather than rendered — otherwise submitting the
        form would post them as empty and quietly overwrite what is stored.
        """
        user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        if user is not None and not user.has_perm("core.view_activity"):
            for name in self.ACTIVITY_FIELDS:
                self.fields.pop(name)
        for name, (low, high) in self.LIMITS.items():
            if name in self.fields:
                self.fields[name].widget.attrs.update({"min": low, "max": high, "step": 1})

    def clean(self):
        cleaned = super().clean()
        for name, (low, high) in self.LIMITS.items():
            value = cleaned.get(name)
            if value is not None and not low <= value <= high:
                self.add_error(name, f"اختر رقماً بين {low} و{high}")
        return cleaned


class ManufacturingCreateForm(forms.Form):
    """Start a manufacturing tracker — only projects without one are listed."""

    project = forms.ModelChoiceField(
        label="المشروع",
        queryset=Project.objects.filter(manufacturing__isnull=True).order_by("-id"),
        widget=forms.Select(attrs={"class": BASE_SELECT}),
    )


class ManufacturingPhaseForm(StyledModelForm):
    class Meta:
        model = ManufacturingPhase
        fields = ["name", "description"]

    def save(self, commit=True):
        phase = super().save(commit=False)
        if phase.pk is None:
            last = ManufacturingPhase.objects.order_by("-order").first()
            phase.order = (last.order if last else 0) + 1
        if commit:
            phase.save()
        return phase


class ManufacturingStageForm(StyledModelForm):
    """A manufacturing stage — changing the phase field moves the stage safely
    between phases (historical records stay attached to the same stage)."""

    class Meta:
        model = ManufacturingStage
        fields = ["phase", "name", "description"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["phase"].queryset = ManufacturingPhase.objects.order_by("order", "id")
        self.fields["phase"].empty_label = None

    def save(self, commit=True):
        stage = super().save(commit=False)
        moved = "phase" in self.changed_data
        if stage.pk is None or moved:
            last = (
                ManufacturingStage.objects.filter(phase=stage.phase)
                .exclude(pk=stage.pk).order_by("-order").first()
            )
            stage.order = (last.order if last else 0) + 1
        if commit:
            stage.save()
        return stage
