from django.urls import path

from . import views

app_name = 'kitprogress'

urlpatterns = [
    path('', views.institution_list, name='institution_list'),
    path('<int:institution_id>/', views.board, name='board'),
    path('<int:institution_id>/start/', views.start_class, name='start_class'),
    path('class/<int:session_id>/cancel/', views.cancel_class, name='cancel_class'),
    path('student/<int:student_id>/', views.student_history, name='student_history'),
    path('student/<int:student_id>/complete/', views.complete, name='complete'),
    path('student/<int:student_id>/track/', views.set_track, name='set_track'),
    path('student/<int:student_id>/robot/', views.pick_robot, name='pick_robot'),
    path('student/<int:student_id>/past/', views.past_check, name='past_check'),
    path('student/<int:student_id>/levelup/', views.levelup, name='levelup'),
    path('student/<int:student_id>/absent/', views.toggle_absent, name='toggle_absent'),
    path('build/<int:build_id>/delete/', views.delete_build, name='delete_build'),
    path('build/<int:build_id>/score/', views.update_build, name='update_build'),
    path('ranking/', views.ranking, name='ranking'),
    path('curriculum/', views.curriculum, name='curriculum'),
]
