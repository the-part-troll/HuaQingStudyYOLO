from django.db import migrations, models


def select_best(apps, schema_editor):
    config = apps.get_model('detection', 'FireModel')
    config.objects.using(schema_editor.connection.alias).create(pk=1, code='best')


class Migration(migrations.Migration):
    dependencies = [('detection', '0002_video_queue')]

    operations = [
        migrations.AlterModelOptions(
            name='detectionrecord',
            options={'ordering': ['-started_at', '-id'], 'verbose_name': '检测记录', 'verbose_name_plural': '检测记录'},
        ),
        migrations.CreateModel(
            name='FireModel',
            fields=[
                ('id', models.PositiveSmallIntegerField(default=1, editable=False, primary_key=True, serialize=False)),
                ('code', models.CharField('火灾模型', choices=[('best', 'best.pt'), ('last', 'last.pt')], default='best', max_length=4)),
                ('sha256', models.CharField(blank=True, editable=False, max_length=64)),
            ],
            options={
                'verbose_name': '火灾模型',
                'verbose_name_plural': '火灾模型',
                'constraints': [
                    models.CheckConstraint(condition=models.Q(id=1, code__in=['best', 'last']), name='one_fire_model'),
                ],
            },
        ),
        migrations.RunPython(select_best, migrations.RunPython.noop),
    ]
