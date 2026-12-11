from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('live/', views.live, name='live'),
    path('schedule/', views.schedule, name='schedule'),
    path('standings/', views.standings, name='standings'),
    path('results/', views.results, name='results'),
    path('join/', views.join, name='join'),
    path('login/', views.login, name='login'),
    path('drivers/', views.drivers, name='drivers'),
    path('drivers/<int:driver_number>/', views.driver_detail, name='driver_detail'),
    path('account/', views.account, name='account'),
    path('circuits/<slug:circuit_id>/', views.circuit_detail, name='circuit_detail'),
]