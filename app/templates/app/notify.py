from django.core.mail import send_mail
from .models import Preferences, Notification


def notify_fans(message, driver_number=None, team=None):
    for p in Preferences.objects.select_related('user'):
        if str(driver_number) in p.favorite_drivers or team in p.favorite_teams:
            Notification.objects.create(user=p.user, message=message)
            if p.email_notifications and p.user.email:
                send_mail('F1 Tracking', message, None, [p.user.email])