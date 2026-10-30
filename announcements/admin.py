from django.contrib import admin
from .models import Announcement, AnnouncementRead

admin.site.register(Announcement)
admin.site.register(AnnouncementRead)
