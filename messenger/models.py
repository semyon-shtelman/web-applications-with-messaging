from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import models
from django.utils import timezone

from users.models import User


class Recipient(models.Model):
    """Получатель рассылки"""

    email = models.CharField(unique=True, verbose_name="Email")
    last_name = models.CharField(max_length=100, verbose_name="Фамилия")
    first_name = models.CharField(max_length=100, verbose_name="Имя")
    patronymic = models.CharField(max_length=100, blank=True, verbose_name="Отчество")
    comment = models.TextField(blank=True, verbose_name="Комментарий")

    owner = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        verbose_name="Владелец",
        related_name="recipients",
    )
    permissions = [
        ("can_view_all_recipients", "Может просматривать всех получателей"),
    ]

    def __str__(self):
        return f"{self.last_name} {self.first_name} {self.email}"

    class Meta:
        verbose_name = "Получатель"
        verbose_name_plural = "Получатели"
        ordering = ["last_name", "first_name"]


class Message(models.Model):
    """Модель сообщения для рассылки"""

    subject = models.CharField(max_length=100, verbose_name="Тема письма")
    body = models.TextField(verbose_name="Тело письма")

    owner = models.ForeignKey(
        User, on_delete=models.CASCADE, verbose_name="Владелец", related_name="messages"
    )

    def __str__(self):
        return self.subject

    class Meta:
        verbose_name = "Сообщение"
        verbose_name_plural = "Сообщения"
        ordering = ["-id"]


class Mailing(models.Model):
    """Модель рассылки"""

    STATUS_CREATED = "created"
    STATUS_STARTED = "started"
    STATUS_COMPLETED = "completed"

    STATUS_CHOICES = [
        (STATUS_CREATED, "Создана"),
        (STATUS_STARTED, "Запущена"),
        (STATUS_COMPLETED, "Завершена"),
    ]

    start_time = models.DateTimeField(
        verbose_name="Дата и время первой отправки",
        help_text="С какого момента рассылка может быть запущена",
    )

    end_time = models.DateTimeField(
        verbose_name="Дата и время окончания отправки",
        help_text="До какого момента разрешено выполнять отправку",
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_CREATED,
        verbose_name="Статус",
    )

    message = models.ForeignKey(
        Message,
        on_delete=models.PROTECT,
        verbose_name="Сообщение",
        related_name="mailings",
    )

    recipients = models.ManyToManyField(
        Recipient, verbose_name="Получатели", related_name="mailings", blank=True
    )
    owner = models.ForeignKey(
        User, on_delete=models.CASCADE, verbose_name="Владелец", related_name="mailings"
    )

    is_active = models.BooleanField(default=True, verbose_name="Активна")

    def __str__(self):
        return f"Рассылка {self.id} {self.message.subject}"

    def _compute_status(self):
        """
        Вычисляет статус на основе текущего времени.
        Возвращает одно из значений STATUS_*.
        """
        now = timezone.now()

        if now < self.start_time:
            return self.STATUS_CREATED
        elif now <= self.end_time:
            return self.STATUS_STARTED
        else:
            return self.STATUS_COMPLETED

    def update_status(self):
        """
        Обновляет статус в базе данных, если он изменился.
        Возвращает True, если статус был обновлён, иначе False.
        """
        new_status = self._compute_status()
        if self.status != new_status:
            self.status = new_status
            self.save(update_fields=["status"])
            return True
        return False

    def clean(self):
        """Валидация модели"""
        if not self.pk and self.start_time < timezone.now():
            raise ValidationError("Дата и время начала не могут быть в прошлом")
        if self.start_time >= self.end_time:
            raise ValidationError(
                "Дата и время окончания должны быть позже даты и времени начала"
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def can_send(self):
        """Можно ли отправлять рассылку прямо сейчас"""
        now = timezone.now()
        return self.start_time <= now <= self.end_time

    def send(self):
        """
        Ручной запуск рассылки.
        Возвращает словарь со статистикой отправки.
        """
        now = timezone.now()
        if not self.can_send():
            raise ValidationError(
                f"Отправка невозможна. Рассылка может быть отправлена "
                f'с {self.start_time.strftime("%d.%m.%Y %H:%M")} '
                f'по {self.end_time.strftime("%d.%m.%Y %H:%M")}. '
                f'Текущее время: {now.strftime("%d.%m.%Y %H:%M")}'
            )
        recipients_list = self.recipients.all()

        if not recipients_list.exists():
            raise ValidationError("Нет получателей для этой рассылки")

        success_count = 0
        failure_count = 0

        attempts_to_create = []

        for recipient in recipients_list:
            try:
                send_mail(
                    subject=self.message.subject,
                    message=self.message.body,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[recipient.email],
                    fail_silently=False,
                )
                attempts_to_create.append(
                    MailingAttempt(
                        status=MailingAttempt.STATUS_SUCCESS,
                        server_response=f"Письмо успешно отправлено на {recipient.email}",
                        mailing=self,
                        recipient=recipient,
                    )
                )
                success_count += 1
            except Exception as e:
                attempts_to_create.append(
                    MailingAttempt(
                        status=MailingAttempt.STATUS_FAILURE,
                        server_response=str(e),
                        mailing=self,
                        recipient=recipient,
                    )
                )
                failure_count += 1
        if attempts_to_create:
            MailingAttempt.objects.bulk_create(attempts_to_create)

        self.update_status()

        return {
            "total": recipients_list.count(),
            "success": success_count,
            "failure": failure_count,
            "mailing_id": self.id,
        }

    class Meta:
        verbose_name = "Рассылка"
        verbose_name_plural = "Рассылки"
        ordering = ["-start_time"]
        indexes = [
            models.Index(fields=["status", "start_time"]),
        ]
        permissions = [
            ("can_disable_mailing", "Может отключать рассылки"),
        ]


class MailingAttempt(models.Model):
    """Модель попытки рассылки (лог отправки)"""

    STATUS_SUCCESS = "success"
    STATUS_FAILURE = "failure"

    STATUS_CHOICES = [(STATUS_SUCCESS, "Успешно"), (STATUS_FAILURE, "Не успешно")]

    attempt_datetime = models.DateTimeField(
        auto_now_add=True, verbose_name="Дата и время попытки"
    )

    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, verbose_name="Статус"
    )

    server_response = models.TextField(
        verbose_name="Ответ почтового сервера",
        help_text="Текст ответа от SMTP-сервера или ошибка",
    )

    mailing = models.ForeignKey(
        Mailing,
        on_delete=models.CASCADE,
        verbose_name="Рассылка",
        related_name="attempts",
    )

    recipient = models.ForeignKey(
        "Recipient",
        on_delete=models.CASCADE,
        verbose_name="Получатель",
        related_name="attempts",
    )

    def __str__(self):
        return f"Попытка {self.id} — {self.mailing} — {self.status} — {self.attempt_datetime}"

    class Meta:
        verbose_name = ""
        verbose_name_plural = ""
        ordering = ["-attempt_datetime"]
        indexes = [
            models.Index(fields=["mailing", "status"]),
            models.Index(fields=["attempt_datetime"]),
        ]
