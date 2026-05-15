from django.contrib import messages
from django.contrib.auth.mixins import (LoginRequiredMixin,
                                        PermissionRequiredMixin,
                                        UserPassesTestMixin)
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.generic import (CreateView, DeleteView, DetailView, ListView,
                                  TemplateView, UpdateView)

from .forms import MailingForm
from .models import Mailing, MailingAttempt, Message, Recipient, User
from django.core.cache import cache


class MailingSendView(LoginRequiredMixin, View):
    def post(self, request, pk):
        mailing = get_object_or_404(Mailing, pk=pk, owner=request.user)

        if not mailing.can_send():
            messages.error(
                request,
                f"Рассылка не может быть запущена сейчас. Доступна с {mailing.start_time} до {mailing.end_time}",
            )
        else:
            result = mailing.send()
            messages.success(
                request,
                f'Рассылка завершена! Успешно: {result["success"]}, Ошибок: {result["failure"]}',
            )

        return redirect("messenger:mailing_detail", pk=pk)


class HomePageView(TemplateView):
    template_name = "messenger/home.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        user = self.request.user
        if user.is_authenticated:
            cache_key = f'home_stats_user_{user.id}'
        else:
            cache_key = 'home_stats_anonymous'

        stats = cache.get(cache_key)

        if stats is None:
            now = timezone.now()
            stats = {
                "total_mailings": Mailing.objects.count(),
                "active_mailings": Mailing.objects.filter(
                    Q(start_time__lte=now) & Q(end_time__gte=now),
                    status=Mailing.STATUS_STARTED
                ).count(),
                "unique_recipients": Recipient.objects.count(),
            }
            cache.set(cache_key, stats, 60 * 15)

        context.update(stats)
        return context


class OwnerStatisticsReportsViews(LoginRequiredMixin, TemplateView):
    template_name = "messenger/profile.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user

        cache_key = f'user_stats_{user.id}'
        stats = cache.get(cache_key)

        if stats is None:
            attempts = MailingAttempt.objects.filter(mailing__owner=user)
            stats = {
                "success_attempts": attempts.filter(status=MailingAttempt.STATUS_SUCCESS).count(),
                "failure_attempts": attempts.filter(status=MailingAttempt.STATUS_FAILURE).count(),
                "total_messages": Message.objects.filter(owner=user).count(),
            }
            cache.set(cache_key, stats, 60 * 5)

        context.update(stats)
        return context

# ----- Рассылка ------------
class MailingCreateView(LoginRequiredMixin, CreateView):
    model = Mailing
    form_class = MailingForm

    template_name = "messenger/mailing_form.html"
    success_url = reverse_lazy("messenger:mailing_list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["users"] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.instance.owner = self.request.user
        cache.delete('home_stats')
        cache.delete(f'mailings_list{self.request.user.id}_all')
        cache.delete(f'user_stats_{self.request.user.id}')
        return super().form_valid(form)

class MailingListView(LoginRequiredMixin, ListView):
    model = Mailing
    template_name = "messenger/mailing_list.html"
    context_object_name = "mailings"

    def get_queryset(self):
        user = self.request.user
        user_id = self.request.GET.get("user_id")

        cache_key = f'mailings_list_{user.id}_{user_id or "all"}'
        queryset = cache.get(cache_key)

        if queryset is None:
            if user_id and user.has_perm("users.can_view_all_mailings"):
                queryset = Mailing.objects.filter(owner_id=user_id).order_by("-start_time")
            elif user.has_perm("users.can_view_all_mailings"):
                queryset = Mailing.objects.all().order_by("-start_time")
            else:
                queryset = Mailing.objects.filter(owner=user).order_by("-start_time")
            cache.set(cache_key, queryset, 60 * 10)

        return queryset

class MailingUpdateView(LoginRequiredMixin, UserPassesTestMixin, UpdateView):
    model = Mailing
    form_class = MailingForm
    template_name = "messenger/mailing_form.html"
    success_url = reverse_lazy("messenger:mailing_list")

    def test_func(self):
        mailing = self.get_object()
        user = self.request.user

        return user == mailing.owner

    def form_valid(self, form):
        cache.delete(f'mailings_list_{self.request.user.id}_all')
        cache.delete(f'mailings_list_{self.request.user.id}_{form.instance.id}')
        return super().form_valid(form)

class MailingDetailView(LoginRequiredMixin, UserPassesTestMixin, DetailView):
    model = Mailing
    template_name = "messenger/mailing_detail.html"
    context_object_name = "mailing"

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        obj.update_status()
        return obj

    def test_func(self):
        mailing = self.get_object()
        user = self.request.user
        if user.has_perm("users.can_view_all_mailings"):
            return True
        return user == mailing.owner


class MailingDeleteView(LoginRequiredMixin, UserPassesTestMixin, DeleteView):
    model = Mailing
    template_name = "messenger/mailing_confirm_delete.html"
    success_url = reverse_lazy("messenger:mailing_list")

    def test_func(self):
        mailing = self.get_object()
        return self.request.user == mailing.owner

    def delete(self, request, *args, **kwargs):
        cache.delete(f'mailings_list_{request.user.id}_all')
        return super().delete(request, *args, **kwargs)


class MailingDisableView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Отключение рассылки"""

    permission_required = "users.can_disable_mailings"

    def post(self, request, pk):
        mailing = get_object_or_404(Mailing, pk=pk)
        mailing.is_active = not mailing.is_active
        mailing.save()
        cache.delete(f'mailings_list_{request.user.id}_all')
        return redirect("messenger:mailing_list")


# --------- Сообщения -----------
class MessageCreateView(LoginRequiredMixin, CreateView):
    """Создание сообщения"""

    model = Message
    fields = ["subject", "body"]
    template_name = "messenger/message_form.html"
    success_url = reverse_lazy("messenger:mailing_create")

    def form_valid(self, form):
        form.instance.owner = self.request.user
        cache.delete(f'messages_{self.request.user.id}')
        cache.delete(f'user_stats_{self.request.user.id}')
        return super().form_valid(form)

class MessageListView(LoginRequiredMixin, ListView):
    """Список сообщений"""

    model = Message
    template_name = "messenger/message_list.html"
    context_object_name = "message_list"

    def get_queryset(self):
        user = self.request.user
        cache_key = f'messages_{user.id}'
        queryset = cache.get(cache_key)

        if queryset is None:
            queryset = Message.objects.filter(owner=user)
            cache.set(cache_key, queryset, 60 * 5)
        return queryset


class MessageUpdateView(LoginRequiredMixin, UpdateView):
    model = Message
    fields = ("subject", "body")
    template_name = "messenger/message_form.html"
    success_url = reverse_lazy("messanger/message_list.html")

    def test_func(self):
        message = self.get_object()
        user = self.request.user
        return user == message.owner

    def form_valid(self, form):
        cache.delete(f'messages_{self.request.user.id}')
        return super().form_valid(form)


class MessageDeleteView(LoginRequiredMixin, DeleteView):
    """Удаление сообщения"""

    model = Message
    template_name = "messenger/message_confirm_delete.html"
    success_url = reverse_lazy("messenger:message_list")

    def delete(self, request, *args, **kwargs):
        cache.delete(f'messages_{request.user.id}')
        return super().delete(request, *args, **kwargs)

# ----- Получатель ----------------------
class RecipientListView(LoginRequiredMixin, ListView):
    """Список получателей"""

    model = Recipient
    template_name = "messenger/recipient_list.html"
    context_object_name = "recipients"

    def get_queryset(self):
        user = self.request.user
        cache_key = f'recipients_{user.id}'
        queryset = cache.get(cache_key)

        if queryset is None:
            if user.has_perm("users.can_view_all_recipients"):
                queryset = Recipient.objects.all().order_by("-id")
            else:
                queryset = Recipient.objects.filter(owner=user).order_by("-id")
            cache.set(cache_key, queryset, 60 * 5)

        return queryset

class RecipientCreateView(LoginRequiredMixin, CreateView):
    """Создание получателя"""

    model = Recipient
    fields = ["email", "last_name", "first_name", "patronymic", "comment"]
    template_name = "messenger/recipient_form.html"
    success_url = reverse_lazy("messenger:recipient_list")

    def form_valid(self, form):
        form.instance.owner = self.request.user
        cache.delete(f'recipients_{self.request.user.id}')
        return super().form_valid(form)


class RecipientUpdateView(LoginRequiredMixin, UserPassesTestMixin, UpdateView):
    """Редактирование получателя"""

    model = Recipient
    fields = ["email", "last_name", "first_name", "patronymic", "comment"]
    template_name = "messenger/recipient_form.html"
    success_url = reverse_lazy("messenger:recipient_list")

    def test_func(self):
        recipient = self.get_object()
        user = self.request.user

        return user == recipient.owner

    def form_valid(self, form):
        cache.delete(f'recipients_{self.request.user.id}')
        return super().form_valid(form)


class RecipientDeleteView(LoginRequiredMixin, DeleteView):
    """Удаление получателя"""

    model = Recipient
    template_name = "messenger/recipient_confirm_delete.html"
    success_url = reverse_lazy("messenger:recipient_list")

    def delete(self, request, *args, **kwargs):
        cache.delete(f'recipients_{request.user.id}')
        return super().delete(request, *args, **kwargs)