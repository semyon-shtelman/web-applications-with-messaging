from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    email = models.EmailField(unique=True, verbose_name="Email")
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["username"]

    def __str__(self):
        return self.email

    class Meta:
        verbose_name = "Пользователь"
        verbose_name_plural = "Пользователи"
        permissions = [
            ("can_view_all_mailings", "Может просматривать все рассылки"),
            ("can_view_all_recipients", "Может просматривать всех получателей"),
            ("can_view_users", "Может просматривать список пользователей"),
            ("can_block_users", "Может блокировать пользователей"),
            ("can_disable_mailings", "Может отключать рассылки"),
        ]
