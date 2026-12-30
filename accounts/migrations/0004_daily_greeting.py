from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('accounts', '0003_session_version')]

    operations = [
        migrations.AddField(
            model_name='user',
            name='greeting_enabled',
            field=models.BooleanField('接收智能问候', default=False),
        ),
        migrations.CreateModel(
            name='DailyGreeting',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('user', models.ForeignKey(on_delete=models.CASCADE, to=settings.AUTH_USER_MODEL)),
                ('day', models.DateField()),
                ('status', models.CharField(max_length=12, choices=[
                    ('skipped', '已跳过'),
                    ('pending', '等待处理'),
                    ('deciding', '判断中'),
                    ('declined', '今日不发送'),
                    ('unavailable', '服务不可用'),
                    ('invalid', '内容不合规'),
                    ('uncertain', '投递未确认'),
                    ('sent', '已发送'),
                ])),
            ],
            options={
                'constraints': [
                    models.UniqueConstraint(fields=('user', 'day'), name='one_greeting_per_user_day'),
                ],
            },
        ),
    ]
