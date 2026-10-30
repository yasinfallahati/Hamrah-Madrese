from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import is_admin, is_deputy, school_for_user
from .services import dispatch_sms_log
from .models import SMSLog


@login_required
def sms_log_view(request):
    if is_admin(request.user):
        logs = SMSLog.objects.all()
    elif is_deputy(request.user):
        logs = SMSLog.objects.filter(school=school_for_user(request.user))
    else:
        return render(request, "errors/403.html", status=403)
    logs = logs.order_by('-sent_at')[:100]
    return render(request, 'messaging/logs.html', {'logs': logs})


@login_required
@require_POST
def retry_sms(request, log_id):
    if is_admin(request.user):
        queryset = SMSLog.objects.all()
    elif is_deputy(request.user):
        queryset = SMSLog.objects.filter(school=school_for_user(request.user))
    else:
        return render(request, "errors/403.html", status=403)
    log = get_object_or_404(queryset, pk=log_id)
    if log.status not in {"failed", "disabled"}:
        messages.error(request, "فقط پیامک‌های ناموفق یا غیرفعال قابل تلاش مجدد هستند.")
        return redirect("sms_log_view")
    error = dispatch_sms_log(log)
    if error:
        messages.error(request, f"ارسال مجدد ناموفق بود: {error}")
    else:
        messages.success(request, "تلاش مجدد انجام شد؛ وضعیت ارسال را بررسی کنید.")
    return redirect("sms_log_view")
