from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('detection', '0003_fire_model')]

    operations = [
        migrations.AddField(
            model_name='firemodel',
            name='threshold_percent',
            field=models.PositiveSmallIntegerField('置信度阈值（%）', default=30),
        ),
        migrations.AddConstraint(
            model_name='firemodel',
            constraint=models.CheckConstraint(
                condition=models.Q(threshold_percent__range=(23, 35)), name='fire_threshold_range',
            ),
        ),
    ]
