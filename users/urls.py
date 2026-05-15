from django.urls import path

from users import views

app_name = "users"

urlpatterns = [
    path("", views.UserListView.as_view(), name="user_list"),
    path("<int:pk>/block/", views.UserBlockView.as_view(), name="user_block"),
]
