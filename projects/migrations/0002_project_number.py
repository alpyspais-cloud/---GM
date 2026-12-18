from django.db import migrations, models
from django.utils import timezone


def fill_project_numbers(apps, schema_editor):
    Project = apps.get_model('projects', 'Project')
    counters = {}
    for project in Project.objects.order_by('created_at', 'pk'):
        created = project.created_at or timezone.now()
        year = created.year
        counters[year] = counters.get(year, 0) + 1
        project.number = f'П-{year}-{counters[year]:04d}'
        project.save(update_fields=['number'])


class Migration(migrations.Migration):

    dependencies = [
        ('projects', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='project',
            name='number',
            field=models.CharField(
                blank=True,
                default='',
                editable=False,
                max_length=32,
                verbose_name='Номер проекта',
            ),
            preserve_default=False,
        ),
        migrations.RunPython(fill_project_numbers, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='project',
            name='number',
            field=models.CharField(
                blank=True,
                editable=False,
                help_text='Присваивается автоматически: П-<год>-<порядковый номер>.',
                max_length=32,
                unique=True,
                verbose_name='Номер проекта',
            ),
        ),
    ]
