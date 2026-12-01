# -*- encoding: utf-8 -*-
"""
Copyright (c) 2019 - present AppSeed.us
"""

from django import forms
from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from app.models import (Site, Machine, QAType, machineQA, QAResult, OtherQAFile, ToleranceTemplate, ToleranceItem,
                        FinalizedReport)

# Users and Groups are registered automatically by django.contrib.auth.


class EditLinkMixin:
    """Adds an "Edit" column that opens the record's change page."""

    @admin.display(description='Edit')
    def edit_link(self, obj):
        opts = obj._meta
        url = reverse(f'admin:{opts.app_label}_{opts.model_name}_change', args=[obj.pk])
        return format_html('<a href="{}">Edit</a>', url)


class MachineSelect(forms.Select):
    """Machine dropdown whose options carry their site id, used to filter by site."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        instance = getattr(value, 'instance', None)
        if instance is not None:
            option['attrs']['data-site'] = instance.site_id
        return option


class QATypeForm(forms.ModelForm):
    # Not stored on QAType; it only narrows the Machine dropdown.
    site = forms.ModelChoiceField(
        queryset=Site.objects.all(),
        required=False,
        help_text='Choose a site to show only its machines.',
    )

    class Meta:
        model = QAType
        fields = ['site', 'machine', 'qatype_name']
        widgets = {'machine': MachineSelect}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['machine'].queryset = Machine.objects.select_related('site')
        if self.instance.pk:
            self.fields['site'].initial = self.instance.machine.site_id

    def clean(self):
        cleaned = super().clean()
        site, machine = cleaned.get('site'), cleaned.get('machine')
        if site and machine and machine.site_id != site.pk:
            self.add_error('machine', 'This machine is not at the selected site.')
        return cleaned

    class Media:
        js = ('app/qatype_admin.js',)


class MachineInline(admin.TabularInline):
    model = Machine
    extra = 0
    show_change_link = True
    fields = ('machine_name',)


class QATypeInline(admin.TabularInline):
    model = QAType
    extra = 0
    show_change_link = True


@admin.register(Site)
class SiteAdmin(EditLinkMixin, admin.ModelAdmin):
    list_display = ('site_id', 'site_name', 'edit_link')
    list_display_links = ('site_id', 'site_name')
    search_fields = ('site_name',)
    inlines = [MachineInline]


@admin.register(Machine)
class MachineAdmin(EditLinkMixin, admin.ModelAdmin):
    list_display = ('machine_id', 'machine_name', 'site', 'image_folder', 'ct_folder', 'edit_link')
    list_display_links = ('machine_id', 'machine_name')
    list_filter = ('site',)
    search_fields = ('machine_name', 'site__site_name')
    list_select_related = ('site',)
    fields = ('site', 'machine_name', 'image_folder', 'ct_folder')
    inlines = [QATypeInline]


@admin.register(QAType)
class QATypeAdmin(EditLinkMixin, admin.ModelAdmin):
    form = QATypeForm
    list_display = ('qatype_id', 'qatype_name', 'machine', 'site_name', 'edit_link')
    list_display_links = ('qatype_id', 'qatype_name')
    list_filter = ('machine__site', 'machine')
    search_fields = ('qatype_name', 'machine__machine_name')
    list_select_related = ('machine__site',)

    @admin.display(description='Site', ordering='machine__site__site_name')
    def site_name(self, obj):
        return obj.machine.site.site_name


def _report_link(url_name, obj):
    if not obj.report:
        return '-'
    return format_html('<a href="{}" target="_blank">PDF</a>', reverse(url_name, args=[obj.pk]))


class QAResultInline(admin.TabularInline):
    model = QAResult
    extra = 0
    can_delete = False
    fields = ('test_name', 'status', 'summary', 'images', 'report_link')
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description='Report')
    def report_link(self, obj):
        return _report_link('qa_result_report', obj)


@admin.register(machineQA)
class MachineQAAdmin(EditLinkMixin, admin.ModelAdmin):
    list_display = ('qa_date', 'machine', 'qatype', 'status', 'image_date', 'performed_by', 'signoff_name',
                    'report_link', 'edit_link')
    list_display_links = ('qa_date',)
    list_filter = ('status', 'machine__site', 'machine', 'qatype')
    search_fields = ('machine__machine_name', 'qatype__qatype_name', 'comments', 'signoff_name')
    list_select_related = ('machine__site', 'qatype', 'performed_by')
    date_hierarchy = 'qa_date'
    # Runs are created by the Run QA button; only review fields are editable here.
    fields = ('machine', 'qatype', 'qa_date', 'image_date', 'performed_by', 'status', 'report_link',
              'comments', 'signoff_name')
    readonly_fields = ('machine', 'qatype', 'qa_date', 'image_date', 'performed_by', 'status', 'report_link')
    inlines = [QAResultInline]

    def has_add_permission(self, request):
        return False

    @admin.display(description='Report')
    def report_link(self, obj):
        return _report_link('qa_report', obj)


class SuperuserEditMixin:
    """Others with admin access may look, but only superusers can add, change or delete."""

    def has_add_permission(self, request, *args):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


class ToleranceItemInline(SuperuserEditMixin, admin.TabularInline):
    model = ToleranceItem
    extra = 0
    fields = ('order', 'parameter', 'unit', 'baseline', 'warn', 'fail', 'enabled', 'display')


@admin.register(ToleranceTemplate)
class ToleranceTemplateAdmin(SuperuserEditMixin, EditLinkMixin, admin.ModelAdmin):
    list_display = ('name', 'test', 'machine', 'qatype', 'updated_at', 'updated_by', 'edit_link')
    list_filter = ('machine__site', 'machine', 'qatype', 'test')
    search_fields = ('name', 'machine__machine_name')
    list_select_related = ('machine__site', 'qatype', 'updated_by')
    fields = ('machine', 'qatype', 'test', 'name', 'description', 'updated_at', 'updated_by')
    readonly_fields = ('updated_at', 'updated_by')
    inlines = [ToleranceItemInline]

    def save_model(self, request, obj, form, change):
        obj.updated_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(FinalizedReport)
class FinalizedReportAdmin(EditLinkMixin, admin.ModelAdmin):
    list_display = ('month_label', 'machine', 'qatype', 'document_count', 'finalized_at', 'finalized_by',
                    'status', 'approved_by', 'approved_at', 'report_link')
    list_display_links = ('month_label',)
    list_filter = ('status', 'machine__site', 'machine', 'qatype')
    list_select_related = ('machine__site', 'qatype', 'finalized_by', 'approved_by')
    date_hierarchy = 'month'
    # Reports are made on the Finalize page and approved on the Review page; here they can only be looked at or deleted.
    readonly_fields = ('machine', 'qatype', 'month', 'report_link', 'contents', 'document_count',
                       'finalized_at', 'finalized_by', 'status', 'approved_by', 'approved_at')
    fields = readonly_fields

    def has_add_permission(self, request):
        return False

    @admin.display(description='Month', ordering='month')
    def month_label(self, obj):
        return obj.month.strftime('%B %Y')

    @admin.display(description='Report')
    def report_link(self, obj):
        if not obj.report:
            return '-'
        return format_html('<a href="{}" target="_blank">PDF</a>', reverse('finalized_report_file', args=[obj.pk]))


@admin.register(OtherQAFile)
class OtherQAFileAdmin(EditLinkMixin, admin.ModelAdmin):
    list_display = ('qa_date', 'machine', 'qatype', 'description', 'original_name', 'uploaded_by', 'uploaded_at',
                    'file_link', 'edit_link')
    list_display_links = ('qa_date',)
    list_filter = ('machine__site', 'machine', 'qatype')
    search_fields = ('description', 'original_name', 'machine__machine_name')
    list_select_related = ('machine__site', 'qatype', 'uploaded_by')
    date_hierarchy = 'qa_date'
    # Files are uploaded on the Machine QA page (which checks the file); only the details are editable here.
    fields = ('machine', 'qatype', 'qa_date', 'description', 'original_name', 'file_link', 'uploaded_by', 'uploaded_at')
    readonly_fields = ('machine', 'qatype', 'original_name', 'file_link', 'uploaded_by', 'uploaded_at')

    def has_add_permission(self, request):
        return False

    @admin.display(description='File')
    def file_link(self, obj):
        if not obj.file:
            return '-'
        link = format_html('<a href="{}" target="_blank">Open</a>', reverse('other_qa_file', args=[obj.pk]))
        if obj.pdf_file:
            link = format_html('{} | <a href="{}" target="_blank">PDF</a>', link,
                               reverse('other_qa_pdf', args=[obj.pk]))
        return link
