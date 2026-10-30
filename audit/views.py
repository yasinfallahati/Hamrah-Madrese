from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from accounts.permissions import is_admin, is_deputy, school_for_user
from .models import AuditLog


@login_required
def audit_log_view(request):
    if is_admin(request.user):
        logs = AuditLog.objects.select_related('actor', 'school').all()
    elif is_deputy(request.user):
        logs = AuditLog.objects.select_related('actor', 'school').filter(school=school_for_user(request.user))
    else:
        return render(request, "errors/403.html", status=403)
    logs = logs.order_by('-created_at')[:100]
    return render(request, 'audit/logs.html', {'logs': logs})
