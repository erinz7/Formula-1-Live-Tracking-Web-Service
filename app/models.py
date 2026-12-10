from django.conf import settings
from django.db import models

class Team(models.Model):
    team_name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.team_name

class Driver(models.Model):
    full_name = models.CharField(max_length=100)
    number = models.PositiveSmallIntegerField(unique=True)
    team = models.ForeignKey(Team, on_delete=models.SET_NULL, null=True, related_name="drivers")

    def __str__(self):
        return self.full_name

class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    favorite_teams = models.ManyToManyField(Team, blank=True)
    favorite_drivers = models.ManyToManyField(Driver, blank=True)

    def __str__(self):
        return f"{self.user.username}'s profile"

class Preferences(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    favorite_drivers = models.JSONField(default=list, blank=True)
    favorite_teams = models.JSONField(default=list, blank=True)
    email_notifications = models.BooleanField(default=False)


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    message = models.CharField(max_length=255)
    created = models.DateTimeField(auto_now_add=True)