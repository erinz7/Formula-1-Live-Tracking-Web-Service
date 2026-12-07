from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('live.html', views.live, name='live'),
    path('schedule.html', views.schedule, name='schedule'),
    path('drivers.html', views.drivers, name='drivers'),
    path('standings.html', views.standings, name='standings'),
    path('results.html', views.results, name='results'),
    path('account.html', views.account, name='account'),
    path('join/', views.join, name='join'),
    path('login/', views.login, name='login'),
    path('drivers/', views.drivers, name='drivers'),
    path('drivers/<int:driver_number>/', views.driver_detail, name='driver_detail'),
    path('account/', views.account, name='account'),
]