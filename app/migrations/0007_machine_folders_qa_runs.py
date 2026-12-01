from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone

STATUS = [('Pass', 'Pass'), ('Review', 'Review'), ('Fail', 'Fail'), ('Error', 'Error')]


class Migration(migrations.Migration):
    """Add QA image folders to machines and replace the free-text machineQA
    table (empty when this was written) with QA runs linked to machine and QA type."""

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('app', '0006_machineqa_site_machine_qatype'),
    ]

    operations = [
        migrations.AddField(
            model_name='machine',
            name='image_folder',
            field=models.CharField(blank=True, max_length=500, help_text='Folder with the monthly QA portal images (.dcm), e.g. D:\\QA\\Edge_2024. The newest images are used.'),
        ),
        migrations.AddField(
            model_name='machine',
            name='ct_folder',
            field=models.CharField(blank=True, max_length=500, verbose_name='CBCT folder', help_text='Folder with one sub-folder per CBCT scan (e.g. Head, Pelvis, Pelvis Large). The newest series in each is used.'),
        ),
        migrations.DeleteModel(name='machineQA'),
        migrations.CreateModel(
            name='machineQA',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('qa_date', models.DateTimeField(default=django.utils.timezone.now, verbose_name='QA run')),
                ('image_date', models.DateField(blank=True, null=True, verbose_name='Images acquired')),
                ('status', models.CharField(choices=STATUS, max_length=10)),
                ('comments', models.TextField(blank=True)),
                ('signoff_name', models.CharField(blank=True, max_length=100, verbose_name='Signed off by')),
                ('report', models.FileField(blank=True, max_length=500, upload_to='', verbose_name='Report')),
                ('machine', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='qa_runs', to='app.machine')),
                ('performed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='qa_runs', to=settings.AUTH_USER_MODEL)),
                ('qatype', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='qa_runs', to='app.qatype', verbose_name='QA type')),
            ],
            options={
                'verbose_name': 'machine QA',
                'verbose_name_plural': 'machine QAs',
                'ordering': ['-qa_date'],
            },
        ),
        migrations.CreateModel(
            name='QAResult',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('test_name', models.CharField(max_length=200)),
                ('status', models.CharField(choices=STATUS, max_length=10)),
                ('summary', models.TextField(blank=True)),
                ('images', models.TextField(blank=True, verbose_name='Images used')),
                ('report', models.FileField(blank=True, max_length=500, upload_to='', verbose_name='Report')),
                ('run', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='results', to='app.machineqa')),
            ],
            options={
                'verbose_name': 'QA result',
                'ordering': ['id'],
            },
        ),
    ]
