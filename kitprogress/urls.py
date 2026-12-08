from django.urls import path

from . import views

app_name = 'kitprogress'

urlpatterns = [
    path('', views.institution_list, name='institution_list'),
    path('<int:institution_id>/', views.board, name='board'),
    path('student/<int:student_id>/', views.student_history, name='student_history'),
    path('student/<int:student_id>/complete/', views.complete, name='complete'),
    path('student/<int:student_id>/track/', views.set_track, name='set_track'),
    path('student/<int:student_id>/robot/', views.pick_robot, name='pick_robot'),
    path('build/<int:build_id>/delete/', views.delete_build, name='delete_build'),
    path('ranking/', views.ranking, name='ranking'),
    path('curriculum/', views.curriculum, name='curriculum'),
]
