from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError
from messenger.models import Mailing

class Command(BaseCommand):
    help = 'Ручной запуск рассылки по ID'

    def add_arguments(self, parser):
        parser.add_argument(
            'mailing_id',
            type=int,
            help='ID рассылки для отправки'
        )

    def handle(self, *args, **options):
        mailing_id = options['mailing_id']

        try:
            mailing = Mailing.objects.get(id=mailing_id)
        except Mailing.DoesNotExist:
            raise CommandError(f'Рассылка с ID {mailing_id} не найдена')

        self.stdout.write(f'Запуск рассылки #{mailing_id}...')
        self.stdout.write(f'Тема: {mailing.message.subject}')
        self.stdout.write(f'Получателей: {mailing.recipients.count()}')
        self.stdout.write(f'Период: {mailing.start_time} - {mailing.end_time}')

        try:
            result = mailing.send()

            self.stdout.write(
                self.style.SUCCESS(
                    f'\nРассылка завершена!\n'
                    f'Статистика:\n'
                    f'Всего: {result["total"]}\n'
                    f'Успешно: {result["success"]}\n'
                    f'Ошибок: {result["failure"]}'
                )
            )
        except ValidationError as e:
            self.stdout.write(self.style.ERROR(f'\n Ошибка: {str(e)}'))

        except Exception as e:
            self.stdout.write(self.style.ERROR(f'\nНеожиданная ошибка: {str(e)}'))