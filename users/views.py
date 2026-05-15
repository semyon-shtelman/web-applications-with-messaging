from django.core.cache import cache

from django.contrib.auth.mixins import (LoginRequiredMixin,
                                        PermissionRequiredMixin)
from django.shortcuts import get_object_or_404, redirect
from django.views import View
from django.views.generic import ListView

from users.models import User


class UserListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    """Список пользователей (только с правом)"""

    model = User
    template_name = "users/user_list.html"
    context_object_name = "users"
    permission_required = "users.can_view_users"

    def handle_no_permission(self):

        return redirect("messenger:home")

    def get_queryset(self):
        cache_key = 'user_list'
        queryset = cache.get(cache_key)
        if queryset is None:
            queryset = User.objects.all().order_by('-date_joined')
            cache.set(cache_key,queryset, 60 * 10)
        return queryset


class UserBlockView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Блокировка пользователя"""

    permission_required = "users.can_block_users"

    def post(self, request, pk):
        user = get_object_or_404(User, pk=pk)

        user.is_active = not user.is_active
        user.save()
        cache.delete('user_list')
        return redirect("users:user_list")
