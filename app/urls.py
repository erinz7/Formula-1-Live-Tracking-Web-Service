from django.contrib.auth import views as auth_views
from django.urls import path
from django.views.generic import TemplateView
from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('about/', TemplateView.as_view(template_name='app/about.html'), name='about'),
    path('live/', views.live, name='live'),
    path('schedule/', views.schedule, name='schedule'),
    path('standings/', views.standings, name='standings'),
    path('results/', views.results, name='results'),
    path('join/', views.join, name='join'),
    path('login/', views.login, name='login'),
    path('logout/', auth_views.LogoutView.as_view(next_page='home'), name='logout'),
    path('drivers/', views.drivers, name='drivers'),
    path('drivers/<int:driver_number>/', views.driver_detail, name='driver_detail'),
    path('account/', views.account, name='account'),
    path('circuits/<slug:circuit_id>/', views.circuit_detail, name='circuit_detail'),
    path('live/replay/<int:session_key>/', views.replay_data, name='replay_data'),
    path('live/replay/<int:session_key>/map/<int:driver_number>/', views.replay_map, name='replay_map'),
]