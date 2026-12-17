from django.urls import path, re_path
from . import views
from django.conf import settings
from django.views.static import serve

urlpatterns = [
    path('setup/', views.admin_setup, name='admin_setup'),
    path('login/', views.user_login, name='login'),
    path('logout/', views.user_logout, name='logout'),
    path('settings/', views.account_settings, name='account_settings'),
    path('forgot-password/', views.forgot_password, name='forgot_password'),

    # Visual Overview Dashboard, HOD Dashboard & Visitor Gate Register
    path('dashboard/', views.dashboard_overview, name='dashboard_overview'),
    path('hod/dashboard/', views.hod_dashboard, name='hod_dashboard'),
    path('', views.index, name='index'),

    # Employee Management (Employees, Departments, Designations)
    path('employees/', views.manage_employees, name='manage_employees'),
    path('employees/edit/<int:pk>/', views.edit_employee, name='edit_employee'),
    path('employees/toggle/<int:pk>/', views.toggle_employee_status, name='toggle_employee_status'),
    path('employees/delete/<int:pk>/', views.delete_employee, name='delete_employee'),

    path('departments/', views.manage_departments, name='manage_departments'),
    path('departments/edit/<int:pk>/', views.edit_department, name='edit_department'),
    path('departments/delete/<int:pk>/', views.delete_department, name='delete_department'),

    path('designations/', views.manage_designations, name='manage_designations'),
    path('designations/edit/<int:pk>/', views.edit_designation, name='edit_designation'),
    path('designations/delete/<int:pk>/', views.delete_designation, name='delete_designation'),

    # Gatekeepers Management (Legacy Redirects)
    path('gatekeepers/', views.manage_gatekeepers, name='manage_gatekeepers'),
    path('gatekeepers/edit/<int:pk>/', views.edit_gatekeeper, name='edit_gatekeeper'),
    path('gatekeepers/toggle/<int:pk>/', views.toggle_gatekeeper_status, name='toggle_gatekeeper_status'),
    path('gatekeepers/delete/<int:pk>/', views.delete_gatekeeper, name='delete_gatekeeper'),

    # Visit Purpose Master
    path('purposes/', views.manage_purposes, name='manage_purposes'),
    path('purposes/edit/<int:pk>/', views.edit_purpose, name='edit_purpose'),
    path('purposes/toggle/<int:pk>/', views.toggle_purpose_status, name='toggle_purpose_status'),
    path('purposes/delete/<int:pk>/', views.delete_purpose, name='delete_purpose'),

    # AJAX & Export URLs (/vms/...)
    path('vms/data/', views.get_dashboard_data, name='get_dashboard_data'),
    path('vms/overview-sync/', views.get_overview_sync_data, name='get_overview_sync_data'),
    path('vms/export/', views.export_report, name='export_report'),
    path('export/master/<str:target>/', views.export_master_data, name='export_master_data'),

    # Visitor Approval & Gate Lifecycle
    path('vms/guest/add/', views.add_guest, name='add_guest'),
    path('vms/guest/approve/<int:pk>/', views.approve_guest, name='approve_guest'),
    path('vms/guest/reject/<int:pk>/', views.reject_guest, name='reject_guest'),
    path('vms/guest/in/<int:pk>/', views.checkin_guest, name='checkin_guest'),
    path('vms/guest/out/<int:pk>/', views.checkout_guest, name='checkout_guest'),

    # Gate Pass System (30-Day / Custom Passes & Renewal)
    path('passes/', views.manage_passes, name='manage_passes'),
    path('passes/edit/<int:pass_id>/', views.edit_gate_pass, name='edit_gate_pass'),
    path('passes/renew/<int:pk>/', views.renew_gate_pass, name='renew_gate_pass'),
    path('passes/toggle/<int:pk>/', views.toggle_pass_status, name='toggle_pass_status'),
    path('passes/delete/<int:pk>/', views.delete_gate_pass, name='delete_gate_pass'),
    path('passes/export/', views.export_passes, name='export_passes'),

    # Serve Uploaded Employee & Gate Pass Photos (Works in both DEBUG=True and Production)
    re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
]