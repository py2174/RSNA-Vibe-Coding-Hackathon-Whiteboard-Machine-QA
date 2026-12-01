# -*- encoding: utf-8 -*-
"""
Copyright (c) 2019 - present AppSeed.us
"""

from django.urls import path
from app import views
from app import qa_views
from app import tolerance_views
from app import report_views

urlpatterns = [

    # The home page
    path('', views.home, name='home'),

    # Machine QA page and the lookups behind its Site -> Machine -> QA type dropdowns.
    path('machine_qa.html', views.machine_qa, name='machine_qa'),
    path('get-machines/', views.get_machines, name='get_machines'),
    path('get-qatypes/', views.get_qatypes, name='get_qatypes'),
    path('run-qa/', qa_views.run_qa, name='run_qa'),
    path('delete-qa-runs/', qa_views.delete_qa_runs, name='delete_qa_runs'),
    path('qa-report/<int:pk>/', qa_views.qa_report, name='qa_report'),
    path('qa-result-report/<int:pk>/', qa_views.qa_result_report, name='qa_result_report'),
    path('upload-other-qa/', qa_views.upload_other_qa, name='upload_other_qa'),
    path('qa-documents/', qa_views.qa_documents, name='qa_documents'),
    path('other-qa-file/<int:pk>/', qa_views.other_qa_file, name='other_qa_file'),
    path('other-qa-file/<int:pk>/pdf/', qa_views.other_qa_pdf, name='other_qa_pdf'),
    path('finalize-candidates/', report_views.finalize_candidates, name='finalize_candidates'),
    path('finalize-qa-report/', report_views.finalize_qa_report, name='finalize_qa_report'),
    path('finalized-reports/', report_views.finalized_reports, name='finalized_reports'),
    path('finalized-reports/status/', report_views.set_report_status, name='set_report_status'),
    path('finalized-report/<int:pk>/', report_views.finalized_report_file, name='finalized_report_file'),
    path('tolerances/', tolerance_views.tolerance_list, name='tolerance_list'),
    path('tolerances/save/', tolerance_views.tolerance_save, name='tolerance_save'),
    path('tolerances/delete/', tolerance_views.tolerance_delete, name='tolerance_delete'),

]
