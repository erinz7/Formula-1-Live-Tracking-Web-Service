from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('live.html', views.live, name='live'),
    path('schedule.html', views.schedule, name='schedule'),
]