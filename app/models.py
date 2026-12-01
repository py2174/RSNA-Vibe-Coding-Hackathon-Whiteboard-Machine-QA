# -*- encoding: utf-8 -*-
"""
Copyright (c) 2019 - present AppSeed.us
"""

from django.db import models
import logging
import os

from django.contrib.auth.models import User
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone
from django.utils.text import slugify

from app.tolerances import TEST_CHOICES

logger = logging.getLogger(__name__)

class Site(models.Model):    
    site_id = models.AutoField(primary_key=True)
    site_name = models.CharField(max_length=100, unique=True)
    class Meta:
        db_table = 'Site'
        ordering = ['site_name']

    def __str__(self):
        return self.site_name
        
class Machine(models.Model):
    machine_id = models.AutoField(primary_key=True)
    # db_column keeps the existing "site_id" column name; m.site_id still works in templates.
    site = models.ForeignKey(Site, on_delete=models.PROTECT, db_column='site_id', related_name='machines')
    machine_name = models.CharField(max_length=100)
    image_folder = models.CharField(
        max_length=500, blank=True,
        help_text='Folder with the monthly QA portal images (.dcm), e.g. D:\\QA\\Edge_2024. The newest images are used.')
    ct_folder = models.CharField(
        'CBCT folder', max_length=500, blank=True,
        help_text='Folder with one sub-folder per CBCT scan (e.g. Head, Pelvis, Pelvis Large). The newest series in each is used.')
    class Meta:
        db_table = 'Machine'
        ordering = ['site__site_name', 'machine_name']
        unique_together = [('site', 'machine_name')]

    def __str__(self):
        return f"{self.machine_name} ({self.site.site_name})"
        
class QAType(models.Model):
    qatype_id = models.AutoField(primary_key=True)
    # db_column keeps the existing "machine_id" column name; t.machine_id still works in templates.
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, db_column='machine_id', related_name='qatypes')
    qatype_name = models.CharField(max_length=100)
    class Meta:
        db_table = 'QAType'
        verbose_name = 'QA type'
        ordering = ['machine__machine_name', 'qatype_name']
        unique_together = [('machine', 'qatype_name')]

    def __str__(self):
        return f"{self.qatype_name} - {self.machine.machine_name}"


QA_STATUS_CHOICES = [
    ('Pass', 'Pass'),
    ('Review', 'Review'),   # analysed, but no automatic tolerance; a physicist must review
    ('Warning', 'Warning'),  # beyond the warning limit of a tolerance template, within the fail limit
    ('Fail', 'Fail'),
    ('Error', 'Error'),     # images missing or the analysis could not run
]


class machineQA(models.Model):
    """One QA run on a machine: the overall result and the combined PDF report."""
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='qa_runs')
    qatype = models.ForeignKey(QAType, on_delete=models.PROTECT, related_name='qa_runs', verbose_name='QA type')
    qa_date = models.DateTimeField('QA run', default=timezone.now)
    image_date = models.DateField('Images acquired', null=True, blank=True)
    performed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='qa_runs')
    status = models.CharField(max_length=10, choices=QA_STATUS_CHOICES)
    comments = models.TextField(blank=True)
    signoff_name = models.CharField('Signed off by', max_length=100, blank=True)
    report = models.FileField('Report', max_length=500, blank=True)

    class Meta:
        verbose_name = 'machine QA'
        verbose_name_plural = 'machine QAs'
        ordering = ['-qa_date']

    def __str__(self):
        return f"{self.qatype.qatype_name} - {self.machine.machine_name} - {timezone.localtime(self.qa_date):%Y-%m-%d %H:%M}"


def machine_folder(machine):
    """Report sub-folder for a machine, e.g. "mmc-tile-cedge"."""
    return slugify(f"{machine.site.site_name}-{machine.machine_name}") or f"machine-{machine.pk}"


def _other_qa_upload_to(instance, filename):
    base, ext = os.path.splitext(os.path.basename(filename))
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S")
    return f"{machine_folder(instance.machine)}/other-qa/{stamp}-{slugify(base)[:80] or 'file'}{ext.lower()}"


class OtherQAFile(models.Model):
    """A QA document done outside the image analysis (e.g. output measurements), uploaded as PDF or image."""
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='other_qa_files')
    qatype = models.ForeignKey(QAType, on_delete=models.PROTECT, related_name='other_qa_files',
                               verbose_name='QA type')
    qa_date = models.DateField('QA date', default=timezone.localdate)
    description = models.CharField(max_length=200, blank=True)
    file = models.FileField(upload_to=_other_qa_upload_to, max_length=500)
    # PDF made from an Excel upload; used in combined reports. Empty for PDF and image uploads.
    pdf_file = models.FileField('PDF version', upload_to=_other_qa_upload_to, max_length=500, blank=True)
    original_name = models.CharField('File name', max_length=255)
    uploaded_at = models.DateTimeField(default=timezone.now)
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='other_qa_files')

    class Meta:
        verbose_name = 'QA file'
        ordering = ['-qa_date', '-uploaded_at']

    def __str__(self):
        return f"{self.original_name} - {self.machine.machine_name} - {self.qa_date}"


@receiver(post_delete, sender=OtherQAFile)
def _delete_other_qa_file(sender, instance, **kwargs):
    # Remove the stored files when the record is deleted (also for bulk deletes in the admin).
    for field_file in (instance.file, instance.pdf_file):
        if field_file:
            try:
                field_file.delete(save=False)
            except OSError:
                # On Windows a file being downloaded right now can't be removed; keep the delete going.
                logger.warning("Could not remove %s; delete it by hand later.", field_file.name)


REPORT_STATUS_CHOICES = [('Unapproved', 'Unapproved'), ('Approved', 'Approved')]


class FinalizedReport(models.Model):
    """A month's QA for one machine and QA type, combined into one PDF and then approved (or not)."""
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='finalized_reports')
    qatype = models.ForeignKey(QAType, on_delete=models.PROTECT, related_name='finalized_reports',
                               verbose_name='QA type')
    month = models.DateField(help_text='First day of the month the report covers.')
    report = models.FileField('Report', max_length=500)
    contents = models.TextField(blank=True, help_text='The documents in the report, one per line.')
    document_count = models.PositiveIntegerField(default=0)
    comments = models.TextField(blank=True, help_text='Comments shown on the first page of the report.')
    cover_data = models.JSONField(default=dict, blank=True, editable=False,
                                  help_text='What the first page shows, so it can be redrawn on approval.')
    finalized_at = models.DateTimeField(default=timezone.now)
    finalized_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='finalized_reports')
    status = models.CharField(max_length=12, choices=REPORT_STATUS_CHOICES, default='Unapproved')
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='approved_reports', verbose_name='Approver')
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'finalized QA report'
        ordering = ['-month', 'machine__site__site_name', 'machine__machine_name', 'qatype__qatype_name']
        constraints = [models.UniqueConstraint(fields=['machine', 'qatype', 'month'],
                                               name='one_finalized_report_per_month')]
        permissions = [('approve_finalizedreport', 'Can approve QA reports')]

    def __str__(self):
        return f"{self.qatype.qatype_name} - {self.machine.machine_name} - {self.month:%B %Y}"


@receiver(post_delete, sender=FinalizedReport)
def _delete_finalized_file(sender, instance, **kwargs):
    if instance.report:
        try:
            instance.report.delete(save=False)
        except OSError:
            logger.warning("Could not remove %s; delete it by hand later.", instance.report.name)


class ToleranceTemplate(models.Model):
    """The tolerances for one test (e.g. kV imaging) of one QA type on one machine. Edited by superusers only."""
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='tolerance_templates')
    qatype = models.ForeignKey(QAType, on_delete=models.PROTECT, related_name='tolerance_templates',
                               verbose_name='QA type')
    test = models.CharField(max_length=30, choices=TEST_CHOICES)
    name = models.CharField('Template name', max_length=100)
    description = models.TextField(blank=True)
    updated_at = models.DateTimeField('Last changed', auto_now=True)
    updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='tolerance_templates', verbose_name='Changed by')

    class Meta:
        db_table = 'ToleranceTemplate'
        verbose_name = 'tolerance template'
        ordering = ['machine__site__site_name', 'machine__machine_name', 'qatype__qatype_name', 'test']
        constraints = [models.UniqueConstraint(fields=['machine', 'qatype', 'test'],
                                               name='one_tolerance_template_per_test')]

    def __str__(self):
        return f"{self.name} - {self.machine.machine_name} / {self.qatype.qatype_name}"


class ToleranceItem(models.Model):
    """One tolerance row: baseline, then pass within +/- warn, warning up to +/- fail, fail beyond."""
    template = models.ForeignKey(ToleranceTemplate, on_delete=models.CASCADE, related_name='items')
    order = models.PositiveIntegerField(default=0)
    parameter = models.CharField(max_length=100)
    unit = models.CharField(max_length=20, blank=True)
    baseline = models.FloatField(null=True, blank=True)
    warn = models.FloatField('Warn (+/-)', null=True, blank=True)
    fail = models.FloatField('Fail (+/-)', null=True, blank=True)
    enabled = models.BooleanField(default=True, help_text='Use this tolerance when grading results.')
    display = models.BooleanField(default=True, help_text='Show this value in reports.')

    class Meta:
        db_table = 'ToleranceItem'
        verbose_name = 'tolerance'
        ordering = ['order', 'id']

    def __str__(self):
        return self.parameter


class QAResult(models.Model):
    """The result of one test (e.g. Picket fence G90) within a QA run."""
    run = models.ForeignKey(machineQA, on_delete=models.CASCADE, related_name='results')
    test_name = models.CharField(max_length=200)
    status = models.CharField(max_length=10, choices=QA_STATUS_CHOICES)
    summary = models.TextField(blank=True)
    images = models.TextField('Images used', blank=True)
    report = models.FileField('Report', max_length=500, blank=True)

    class Meta:
        verbose_name = 'QA result'
        ordering = ['id']

    def __str__(self):
        return f"{self.test_name}: {self.status}"

