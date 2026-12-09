import csv
from io import BytesIO
from datetime import timedelta
import openpyxl
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from django.contrib import messages
from django.db.models import Count, Case, When, Value, IntegerField
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_POST
from .models import *


# --- ROLE & PERMISSION HELPERS ---
def is_admin(user):
    return user.is_superuser


def is_gatekeeper(user):
    return hasattr(user, 'gatekeeperprofile') and not user.is_superuser


def is_authorized(user):
    return user.is_superuser or hasattr(user, 'gatekeeperprofile')


def can_access_dashboard(user):
    if user.is_superuser:
        return True
    gk = getattr(user, 'gatekeeperprofile', None)
    return bool(gk and gk.can_view_dashboard)


def can_access_departments(user):
    return user.is_superuser or bool(getattr(getattr(user, 'gatekeeperprofile', None), 'can_manage_departments', False))


def can_access_designations(user):
    return user.is_superuser or bool(getattr(getattr(user, 'gatekeeperprofile', None), 'can_manage_designations', False))


def can_access_employees(user):
    return user.is_superuser or bool(getattr(getattr(user, 'gatekeeperprofile', None), 'can_manage_employees', False))


def can_access_purposes(user):
    return user.is_superuser or bool(getattr(getattr(user, 'gatekeeperprofile', None), 'can_manage_purposes', False))


def can_access_gatekeepers(user):
    return user.is_superuser or bool(getattr(getattr(user, 'gatekeeperprofile', None), 'can_manage_gatekeepers', False))


def get_home_url(user):
    if user.is_superuser:
        return 'dashboard_overview'
    gk = getattr(user, 'gatekeeperprofile', None)
    return 'dashboard_overview' if (gk and gk.can_view_dashboard) else 'index'


def apply_date_filter(queryset, request):
    preset = request.GET.get('preset', 'all')
    start_str = request.GET.get('start_date', '').strip()
    end_str = request.GET.get('end_date', '').strip()
    today = timezone.localtime(timezone.now()).date()

    if preset == 'today':
        return queryset.filter(requested_at__date=today)
    elif preset == '7days':
        return queryset.filter(requested_at__date__gte=today - timedelta(days=6))
    elif preset == '30days':
        return queryset.filter(requested_at__date__gte=today - timedelta(days=29))
    elif preset == 'custom':
        if start_str:
            queryset = queryset.filter(requested_at__date__gte=start_str)
        if end_str:
            queryset = queryset.filter(requested_at__date__lte=end_str)
    return queryset


# --- 1. FIRST-TIME ADMIN SETUP ---
def admin_setup(request):
    if User.objects.filter(is_superuser=True).exists():
        return redirect('login')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        full_name = request.POST.get('full_name', '').strip()

        if username and password:
            User.objects.create_superuser(
                username=username,
                email='',
                password=password,
                first_name=full_name
            )
            messages.success(request, 'Admin account created successfully! Please log in.')
            return redirect('login')
        else:
            messages.error(request, 'Username and password are required!')

    return render(request, 'visitors/setup.html')


# --- 2. LOGIN & LOGOUT ---
def user_login(request):
    if not User.objects.filter(is_superuser=True).exists():
        return redirect('admin_setup')

    if request.user.is_authenticated:
        return redirect(get_home_url(request.user))

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        user = authenticate(request, username=username, password=password)

        if user is not None:
            if is_authorized(user):
                login(request, user)
                return redirect(get_home_url(user))
            else:
                messages.error(request, 'Access Denied! You do not have an assigned Gatekeeper or Admin role.')
        else:
            messages.error(request, 'Invalid username or password!')

    return render(request, 'visitors/login.html')


def user_logout(request):
    logout(request)
    return redirect('login')


# --- 3. VISUAL OVERVIEW DASHBOARD & GATE REGISTER ---
@login_required
def dashboard_overview(request):
    if not is_authorized(request.user):
        logout(request)
        return redirect('login')

    if not can_access_dashboard(request.user):
        return redirect('index')

    today = timezone.localtime(timezone.now()).date()
    is_admin_user = request.user.is_superuser
    gk_profile = getattr(request.user, 'gatekeeperprofile', None)

    # KPI Counts
    pending_count = GuestVisitor.objects.filter(status='PENDING').count()
    approved_count = GuestVisitor.objects.filter(status='APPROVED').count()
    guests_in_count = GuestVisitor.objects.filter(status='IN').count()
    today_guests_count = GuestVisitor.objects.filter(requested_at__date=today).count()

    # Last 7 Days Visitor Trend (Approved/Entered vs Rejected)
    trend_labels = []
    trend_entered = []
    trend_rejected = []
    for i in range(6, -1, -1):
        day = today - timedelta(days=i)
        trend_labels.append(day.strftime('%d %b'))
        trend_entered.append(
            GuestVisitor.objects.filter(requested_at__date=day, status__in=['APPROVED', 'IN', 'OUT']).count()
        )
        trend_rejected.append(
            GuestVisitor.objects.filter(requested_at__date=day, status='REJECTED').count()
        )

    # Purpose Breakdown
    purpose_qs = GuestVisitor.objects.filter(
        requested_at__date__gte=(today - timedelta(days=29)) if is_admin_user else today
    )
    purpose_data = list(
        purpose_qs.values('purpose').annotate(total=Count('id')).order_by('-total')[:6]
    )
    purpose_labels = [item['purpose'] for item in purpose_data] or ['No Entries']
    purpose_counts = [item['total'] for item in purpose_data] or [0]

    dept_labels = []
    dept_counts = []
    total_employees = 0
    total_gatekeepers = 0
    total_departments = 0
    my_today_requests = 0
    hourly_labels = []
    hourly_counts = []

    if is_admin_user:
        total_employees = Employee.objects.filter(is_active=True).count()
        total_gatekeepers = GatekeeperProfile.objects.count()
        total_departments = Department.objects.count()

        dept_data = list(
            Employee.objects.filter(is_active=True)
            .values('department')
            .annotate(total=Count('id'))
            .order_by('-total')
        )
        dept_labels = [d['department'] for d in dept_data] or ['No Data']
        dept_counts = [d['total'] for d in dept_data] or [0]
    else:
        my_today_requests = GuestVisitor.objects.filter(
            requested_at__date=today, added_by=request.user
        ).count()

        today_guests_qs = GuestVisitor.objects.filter(requested_at__date=today)
        for hr in range(8, 21):
            label = f"{hr if hr <= 12 else hr - 12} {'AM' if hr < 12 else 'PM'}"
            hourly_labels.append(label)
            hourly_counts.append(
                sum(1 for g in today_guests_qs if timezone.localtime(g.requested_at).hour == hr)
            )

    pending_visitors = GuestVisitor.objects.filter(status='PENDING').select_related('added_by')
    recent_guests = GuestVisitor.objects.select_related('added_by', 'approved_by').all()[:6]

    return render(request, 'visitors/dashboard.html', {
        'gk_profile': gk_profile,
        'pending_count': pending_count,
        'approved_count': approved_count,
        'guests_in_count': guests_in_count,
        'today_guests_count': today_guests_count,
        'total_employees': total_employees,
        'total_gatekeepers': total_gatekeepers,
        'total_departments': total_departments,
        'my_today_requests': my_today_requests,
        'trend_labels': trend_labels,
        'trend_entered': trend_entered,
        'trend_rejected': trend_rejected,
        'purpose_labels': purpose_labels,
        'purpose_counts': purpose_counts,
        'dept_labels': dept_labels,
        'dept_counts': dept_counts,
        'hourly_labels': hourly_labels,
        'hourly_counts': hourly_counts,
        'pending_visitors': pending_visitors,
        'recent_guests': recent_guests,
    })


@login_required
def index(request):
    if not is_authorized(request.user):
        logout(request)
        return redirect('login')

    # Seed default purposes if table is completely empty
    if not VisitPurpose.objects.exists():
        defaults = [
            ('Official Meeting', True),
            ('Job Interview', True),
            ('Client Visit', True),
            ('Vendor / Maintenance', True),
            ('Delivery / Courier', False),
            ('Personal Visit', True),
        ]
        for p_name, req_app in defaults:
            VisitPurpose.objects.create(name=p_name, requires_approval=req_app)

    employees = Employee.objects.filter(is_active=True).order_by('name')
    departments = Department.objects.all().order_by('name')
    purposes = VisitPurpose.objects.filter(is_active=True).order_by('name')
    gk_profile = getattr(request.user, 'gatekeeperprofile', None)

    return render(request, 'visitors/index.html', {
        'employees': employees,
        'departments': departments,
        'purposes': purposes,
        'gk_profile': gk_profile
    })


# --- 4. EMPLOYEE MANAGEMENT (Employees, Departments, Designations) ---
@login_required
@user_passes_test(can_access_employees, login_url='index')
def manage_employees(request):
    if request.method == 'POST':
        emp_id = request.POST.get('emp_id', '').strip().upper()
        dept_name = request.POST.get('department', '').strip()
        desig_name = request.POST.get('designation', '').strip()

        if Employee.objects.filter(emp_id=emp_id).exists():
            messages.error(request, f'Employee ID {emp_id} already exists!')
        elif not dept_name or not desig_name:
            messages.error(request, 'Please select both Department and Designation!')
        else:
            Employee.objects.create(
                emp_id=emp_id,
                name=request.POST.get('name', '').strip(),
                gender=request.POST.get('gender', 'Male').strip() or 'Male',
                department=dept_name,
                designation=desig_name,
                mobile=request.POST.get('mobile', '').strip(),
                email=request.POST.get('email', '').strip().lower()
            )
            messages.success(request, 'Employee added successfully!')
        return redirect('manage_employees')

    employees = Employee.objects.all().order_by('-id')
    departments = Department.objects.all()
    designations = Designation.objects.select_related('department').all()
    return render(request, 'visitors/employee.html', {
        'employees': employees,
        'departments': departments,
        'designations': designations,
        'active_sub': 'emp_list'
    })


@login_required
@user_passes_test(can_access_employees, login_url='index')
@require_POST
def edit_employee(request, pk):
    emp = get_object_or_404(Employee, pk=pk)
    new_emp_id = request.POST.get('emp_id', '').strip().upper()
    dept_name = request.POST.get('department', '').strip()
    desig_name = request.POST.get('designation', '').strip()

    if Employee.objects.filter(emp_id=new_emp_id).exclude(pk=pk).exists():
        messages.error(request, f'Employee ID {new_emp_id} is already assigned to another employee!')
    elif not dept_name or not desig_name:
        messages.error(request, 'Department and Designation are required!')
    else:
        emp.emp_id = new_emp_id
        emp.name = request.POST.get('name', '').strip()
        emp.gender = request.POST.get('gender', '').strip() or 'Male'
        emp.department = dept_name
        emp.designation = desig_name
        emp.mobile = request.POST.get('mobile', '').strip()
        emp.email = request.POST.get('email', '').strip().lower()
        emp.is_active = request.POST.get('is_active') == 'on'
        emp.save()
        messages.success(request, f'Employee {emp.name} ({emp.emp_id}) updated successfully!')

    return redirect('manage_employees')


@login_required
@user_passes_test(can_access_employees, login_url='index')
@require_POST
def toggle_employee_status(request, pk):
    emp = get_object_or_404(Employee, pk=pk)
    emp.is_active = not emp.is_active
    emp.save()
    status_label = "Present (Active — Visible to Gatekeeper)" if emp.is_active else "Absent (Inactive — Hidden from Gatekeeper)"
    messages.info(request, f'Employee {emp.name} ({emp.emp_id}) marked as {status_label}.')
    return redirect('manage_employees')


@login_required
@user_passes_test(can_access_employees, login_url='index')
@require_POST
def delete_employee(request, pk):
    emp = get_object_or_404(Employee, pk=pk)
    emp.delete()
    messages.warning(request, f'Employee {emp.name} has been deleted.')
    return redirect('manage_employees')


# --- DEPARTMENT MASTER ---
@login_required
@user_passes_test(can_access_departments, login_url='index')
def manage_departments(request):
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()

        if not name:
            messages.error(request, 'Department name cannot be empty!')
        elif Department.objects.filter(name__iexact=name).exists():
            messages.error(request, f'Department "{name}" already exists!')
        else:
            Department.objects.create(name=name, description=description)
            messages.success(request, f'Department "{name}" added successfully!')
        return redirect('manage_departments')

    departments = Department.objects.all()
    return render(request, 'visitors/department.html', {
        'departments': departments,
        'active_sub': 'dept'
    })


@login_required
@user_passes_test(can_access_departments, login_url='index')
@require_POST
def edit_department(request, pk):
    dept = get_object_or_404(Department, pk=pk)
    new_name = request.POST.get('name', '').strip()
    new_desc = request.POST.get('description', '').strip()
    old_name = dept.name

    if not new_name:
        messages.error(request, 'Department name cannot be empty!')
    elif Department.objects.filter(name__iexact=new_name).exclude(pk=pk).exists():
        messages.error(request, f'Department "{new_name}" already exists!')
    else:
        dept.name = new_name
        dept.description = new_desc
        dept.save()
        Employee.objects.filter(department=old_name).update(department=new_name)
        messages.success(request, f'Department updated to "{new_name}"!')
    return redirect('manage_departments')


@login_required
@user_passes_test(can_access_departments, login_url='index')
@require_POST
def delete_department(request, pk):
    dept = get_object_or_404(Department, pk=pk)
    if Employee.objects.filter(department=dept.name).exists():
        messages.error(request, f'Cannot delete "{dept.name}" because employees are assigned to it!')
    else:
        dept.delete()
        messages.warning(request, f'Department "{dept.name}" deleted.')
    return redirect('manage_departments')


# --- DESIGNATION MASTER ---
@login_required
@user_passes_test(can_access_designations, login_url='index')
def manage_designations(request):
    if request.method == 'POST':
        dept_id = request.POST.get('department_id')
        name = request.POST.get('name', '').strip()
        description = request.POST.get('description', '').strip()

        dept = get_object_or_404(Department, pk=dept_id) if dept_id else None

        if not dept or not name:
            messages.error(request, 'Department and Designation title are required!')
        elif Designation.objects.filter(department=dept, name__iexact=name).exists():
            messages.error(request, f'Designation "{name}" already exists in {dept.name}!')
        else:
            Designation.objects.create(department=dept, name=name, description=description)
            messages.success(request, f'Designation "{name}" added under {dept.name}!')
        return redirect('manage_designations')

    designations = Designation.objects.select_related('department').all()
    departments = Department.objects.all()
    return render(request, 'visitors/designation.html', {
        'designations': designations,
        'departments': departments,
        'active_sub': 'desig'
    })


@login_required
@user_passes_test(can_access_designations, login_url='index')
@require_POST
def edit_designation(request, pk):
    desig = get_object_or_404(Designation, pk=pk)
    dept_id = request.POST.get('department_id')
    new_name = request.POST.get('name', '').strip()
    new_desc = request.POST.get('description', '').strip()
    old_name = desig.name
    old_dept_name = desig.department.name if desig.department else ''

    dept = get_object_or_404(Department, pk=dept_id) if dept_id else None

    if not dept or not new_name:
        messages.error(request, 'Department and Designation title are required!')
    elif Designation.objects.filter(department=dept, name__iexact=new_name).exclude(pk=pk).exists():
        messages.error(request, f'Designation "{new_name}" already exists in {dept.name}!')
    else:
        desig.department = dept
        desig.name = new_name
        desig.description = new_desc
        desig.save()
        if old_dept_name:
            Employee.objects.filter(department=old_dept_name, designation=old_name).update(
                department=dept.name,
                designation=new_name
            )
        else:
            Employee.objects.filter(designation=old_name).update(
                department=dept.name,
                designation=new_name
            )
        messages.success(request, f'Designation updated to "{new_name}" ({dept.name})!')
    return redirect('manage_designations')


@login_required
@user_passes_test(can_access_designations, login_url='index')
@require_POST
def delete_designation(request, pk):
    desig = get_object_or_404(Designation, pk=pk)
    dept_name = desig.department.name if desig.department else ''
    has_employees = (
        Employee.objects.filter(department=dept_name, designation=desig.name).exists()
        if dept_name else Employee.objects.filter(designation=desig.name).exists()
    )
    if has_employees:
        messages.error(request, f'Cannot delete "{desig.name}" because employees hold this designation!')
    else:
        desig.delete()
        messages.warning(request, f'Designation "{desig.name}" deleted.')
    return redirect('manage_designations')


# --- 5. MANAGE GATEKEEPERS ---
@login_required
@user_passes_test(can_access_gatekeepers, login_url='index')
def manage_gatekeepers(request):
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '').strip()
        full_name = request.POST.get('full_name', '').strip()
        gender = request.POST.get('gender', 'Male').strip() or 'Male'
        mobile = request.POST.get('mobile', '').strip()
        email = request.POST.get('email', '').strip().lower()
        gate_number = request.POST.get('gate_number', 'Main Gate').strip() or 'Main Gate'
        shift = request.POST.get('shift', 'Day Shift').strip()

        if not username or not password or not full_name:
            messages.error(request, 'Name, Username, and Password are required!')
        elif User.objects.filter(username__iexact=username).exists():
            messages.error(request, f'Username "{username}" is already taken!')
        else:
            user = User.objects.create_user(
                username=username,
                password=password,
                first_name=full_name,
                is_staff=False,
                is_superuser=False
            )
            GatekeeperProfile.objects.create(
                user=user,
                gender=gender,
                mobile=mobile,
                gate_number=gate_number,
                shift=shift,
                email=email
            )
            messages.success(request, f'Gatekeeper account "{username}" created successfully!')
        return redirect('manage_gatekeepers')

    gatekeepers = GatekeeperProfile.objects.select_related('user').all().order_by('-id')
    return render(request, 'visitors/gatekeeper.html', {'gatekeepers': gatekeepers})


@login_required
@user_passes_test(can_access_gatekeepers, login_url='index')
@require_POST
def edit_gatekeeper(request, pk):
    gk = get_object_or_404(GatekeeperProfile, pk=pk)
    user = gk.user

    full_name = request.POST.get('full_name', '').strip()
    gender = request.POST.get('gender', 'Male').strip() or 'Male'
    new_username = request.POST.get('username', '').strip()
    mobile = request.POST.get('mobile', '').strip()
    email = request.POST.get('email', '').strip().lower()
    gate_number = request.POST.get('gate_number', 'Main Gate').strip() or 'Main Gate'
    shift = request.POST.get('shift', 'Day Shift').strip()
    new_password = request.POST.get('new_password', '').strip()

    if not full_name or not new_username or not email:
        messages.error(request, 'Gatekeeper Name, Username, and Email are required!')
    elif User.objects.filter(username__iexact=new_username).exclude(pk=user.pk).exists():
        messages.error(request, f'Username "{new_username}" is already in use!')
    else:
        user.first_name = full_name
        user.username = new_username
        if new_password:
            user.set_password(new_password)
        user.save()

        gk.gender = gender
        gk.mobile = mobile
        gk.gate_number = gate_number
        gk.shift = shift
        gk.email = email
        gk.save()

        pwd_msg = ' (Password also updated!)' if new_password else ''
        messages.success(request, f'Gatekeeper "{full_name}" updated successfully!{pwd_msg}')

    return redirect('manage_gatekeepers')


@login_required
@user_passes_test(can_access_gatekeepers, login_url='index')
@require_POST
def toggle_gatekeeper_status(request, pk):
    gk = get_object_or_404(GatekeeperProfile, pk=pk)
    user = gk.user
    user.is_active = not user.is_active
    user.save()
    state = "Activated" if user.is_active else "Deactivated (Login Blocked)"
    messages.info(request, f'Gatekeeper "{user.first_name or user.username}" {state}.')
    return redirect('manage_gatekeepers')


@login_required
@user_passes_test(can_access_gatekeepers, login_url='index')
@require_POST
def delete_gatekeeper(request, pk):
    gk = get_object_or_404(GatekeeperProfile, pk=pk)
    username = gk.user.username
    gk.user.delete()
    messages.warning(request, f'Gatekeeper "{username}" has been deleted.')
    return redirect('manage_gatekeepers')


# --- 6. AJAX APIS, APPROVAL FLOW & MULTI-FORMAT EXPORT (/vms/...) ---
OVERSTAY_MINUTES = 180  # 3 Hours limit


def format_duration(minutes):
    hrs = minutes // 60
    mins = minutes % 60
    return f"{hrs}h {mins}m" if hrs > 0 else f"{mins}m"


@login_required
def get_dashboard_data(request):
    now = timezone.now()
    today = timezone.localtime(now).date()

    guests = apply_date_filter(
        GuestVisitor.objects.select_related('added_by', 'approved_by').annotate(
            priority=Case(
                When(status='PENDING', then=Value(1)),
                When(status='APPROVED', then=Value(2)),
                When(status='IN', then=Value(3)),
                default=Value(4),
                output_field=IntegerField(),
            )
        ).order_by('priority', '-requested_at'),
        request
    )

    guest_list = []
    overstay_count = 0

    for g in guests:
        is_overstay = False
        stay_duration = ''

        if g.status == 'IN' and g.in_time:
            elapsed_mins = int((now - g.in_time).total_seconds() // 60)
            stay_duration = format_duration(max(elapsed_mins, 0))
            if elapsed_mins >= OVERSTAY_MINUTES:
                is_overstay = True
                overstay_count += 1

        guest_list.append({
            'id': g.id,
            'name': g.name,
            'gender': g.gender,
            'mobile': g.mobile,
            'address': g.address,
            'to_visit': g.to_visit,
            'purpose': g.purpose,
            'vehicle': g.vehicle_number if g.has_vehicle and g.vehicle_number else 'No Vehicle',
            'requested_at': timezone.localtime(g.requested_at).strftime('%d %b %Y, %I:%M %p'),
            'in_time': timezone.localtime(g.in_time).strftime('%d %b %Y, %I:%M %p') if g.in_time else '-',
            'out_time': timezone.localtime(g.out_time).strftime('%d %b %Y, %I:%M %p') if g.out_time else '-',
            'status': g.status,
            'is_overstay': is_overstay,
            'stay_duration': stay_duration,
            'admin_remark': g.admin_remark or '',
            'added_by': (g.added_by.first_name or g.added_by.username) if g.added_by else 'Gatekeeper',
            'approved_by': (g.approved_by.first_name or g.approved_by.username) if g.approved_by else '-',
        })

    return JsonResponse({
        'guests': guest_list,
        'stats': {
            'pending_count': GuestVisitor.objects.filter(status='PENDING').count(),
            'approved_count': GuestVisitor.objects.filter(status='APPROVED').count(),
            'guests_in': GuestVisitor.objects.filter(status='IN').count(),
            'overstay_count': overstay_count,
            'today_guests': GuestVisitor.objects.filter(requested_at__date=today).count(),
        }
    })


@login_required
def get_overview_sync_data(request):
    now = timezone.now()
    today = timezone.localtime(now).date()
    is_admin_user = request.user.is_superuser

    pending_count = GuestVisitor.objects.filter(status='PENDING').count()
    approved_count = GuestVisitor.objects.filter(status='APPROVED').count()
    guests_in_qs = GuestVisitor.objects.filter(status='IN')
    guests_in = guests_in_qs.count()
    today_guests = GuestVisitor.objects.filter(requested_at__date=today).count()

    overstay_list = []
    for g in guests_in_qs:
        if g.in_time:
            elapsed_mins = int((now - g.in_time).total_seconds() // 60)
            if elapsed_mins >= OVERSTAY_MINUTES:
                overstay_list.append({
                    'id': g.id,
                    'name': g.name,
                    'mobile': g.mobile,
                    'to_visit': g.to_visit,
                    'duration': format_duration(elapsed_mins),
                })

    my_today_requests = 0
    if not is_admin_user:
        my_today_requests = GuestVisitor.objects.filter(
            requested_at__date=today, added_by=request.user
        ).count()

    pending_list = []
    for g in GuestVisitor.objects.filter(status='PENDING').select_related('added_by'):
        pending_list.append({
            'id': g.id,
            'name': g.name,
            'mobile': g.mobile,
            'to_visit': g.to_visit,
            'purpose': g.purpose,
            'vehicle': g.vehicle_number if g.has_vehicle and g.vehicle_number else 'No Vehicle',
            'requested_at': timezone.localtime(g.requested_at).strftime('%I:%M %p'),
            'added_by': (g.added_by.first_name or g.added_by.username) if g.added_by else 'Gatekeeper',
        })

    recent_guests = []
    for g in GuestVisitor.objects.all()[:6]:
        recent_guests.append({
            'name': g.name,
            'mobile': g.mobile,
            'to_visit': g.to_visit,
            'purpose': g.purpose,
            'status': g.status,
            'admin_remark': g.admin_remark or ''
        })

    purpose_qs = GuestVisitor.objects.filter(
        requested_at__date__gte=(today - timedelta(days=29)) if is_admin_user else today
    )
    purpose_data = list(purpose_qs.values('purpose').annotate(total=Count('id')).order_by('-total')[:6])

    return JsonResponse({
        'pending_count': pending_count,
        'approved_count': approved_count,
        'guests_in': guests_in,
        'overstay_count': len(overstay_list),
        'overstay_visitors': overstay_list,
        'today_guests': today_guests,
        'my_today_requests': my_today_requests,
        'pending_visitors': pending_list,
        'recent_guests': recent_guests,
        'purpose_labels': [p['purpose'] for p in purpose_data] or ['No Entries'],
        'purpose_counts': [p['total'] for p in purpose_data] or [0],
    })


@login_required
@require_POST
def add_guest(request):
    if not is_gatekeeper(request.user):
        return JsonResponse({'success': False, 'error': 'Only Gatekeepers can submit visitor requests.'}, status=403)

    to_visit_select = request.POST.get('to_visit_select', '').strip()
    custom_to_visit = request.POST.get('custom_to_visit', '').strip()
    final_to_visit = custom_to_visit if to_visit_select == 'OTHER' else to_visit_select

    purpose_select = request.POST.get('purpose_select', '').strip()
    custom_purpose = request.POST.get('custom_purpose', '').strip()
    final_purpose = custom_purpose if purpose_select == 'OTHER' else purpose_select

    initial_status = 'PENDING'
    auto_remark = ''
    if purpose_select != 'OTHER':
        purpose_obj = VisitPurpose.objects.filter(name__iexact=final_purpose, is_active=True).first()
        if purpose_obj and not purpose_obj.requires_approval:
            initial_status = 'APPROVED'
            auto_remark = 'Auto-Approved (Preset Purpose)'

    has_vehicle = request.POST.get('has_vehicle') == 'yes'
    vehicle_no = request.POST.get('vehicle_number', '').strip().upper() if has_vehicle else ''

    GuestVisitor.objects.create(
        name=request.POST.get('name', '').strip(),
        gender=request.POST.get('gender', 'Male').strip() or 'Male',
        mobile=request.POST.get('mobile', '').strip(),
        address=request.POST.get('address', '').strip(),
        to_visit=final_to_visit,
        purpose=final_purpose,
        has_vehicle=has_vehicle,
        vehicle_number=vehicle_no,
        status=initial_status,
        admin_remark=auto_remark,
        added_by=request.user
    )
    return JsonResponse({'success': True, 'auto_approved': initial_status == 'APPROVED'})


@login_required
@require_POST
def approve_guest(request, pk):
    if not is_admin(request.user):
        return JsonResponse({'success': False, 'error': 'Only Admin can approve visitor requests.'}, status=403)

    guest = get_object_or_404(GuestVisitor, pk=pk)
    if guest.status != 'PENDING':
        return JsonResponse({'success': False, 'error': f'Request is already {guest.status}!'}, status=400)

    guest.status = 'APPROVED'
    guest.approved_by = request.user
    guest.admin_remark = request.POST.get('remark', '').strip()
    guest.save()
    return JsonResponse({'success': True})


@login_required
@require_POST
def reject_guest(request, pk):
    if not is_admin(request.user):
        return JsonResponse({'success': False, 'error': 'Only Admin can reject visitor requests.'}, status=403)

    guest = get_object_or_404(GuestVisitor, pk=pk)
    if guest.status != 'PENDING':
        return JsonResponse({'success': False, 'error': f'Request is already {guest.status}!'}, status=400)

    guest.status = 'REJECTED'
    guest.approved_by = request.user
    guest.admin_remark = request.POST.get('remark', '').strip() or 'Entry Denied by Admin'
    guest.save()
    return JsonResponse({'success': True})


@login_required
@require_POST
def checkin_guest(request, pk):
    if not is_gatekeeper(request.user):
        return JsonResponse({'success': False, 'error': 'Only Gatekeepers can mark visitors IN.'}, status=403)

    guest = get_object_or_404(GuestVisitor, pk=pk)
    if guest.status != 'APPROVED':
        return JsonResponse({'success': False, 'error': 'Admin permission is required before marking IN!'}, status=400)

    guest.status = 'IN'
    guest.in_time = timezone.now()
    guest.save()
    return JsonResponse({'success': True})


@login_required
@require_POST
def checkout_guest(request, pk):
    if not is_gatekeeper(request.user):
        return JsonResponse({'success': False, 'error': 'Only Gatekeepers can check out guests.'}, status=403)

    guest = get_object_or_404(GuestVisitor, pk=pk)
    if guest.status != 'IN':
        return JsonResponse({'success': False, 'error': 'Visitor is not currently inside!'}, status=400)

    guest.status = 'OUT'
    guest.out_time = timezone.now()
    guest.save()
    return JsonResponse({'success': True})


# --- EXPORT VISITOR REPORT ---
@login_required
def export_report(request):
    file_format = request.GET.get('format', 'csv')
    preset = request.GET.get('preset', 'all')
    date_stamp = timezone.localtime(timezone.now()).strftime('%Y%m%d')
    base_filename = f"visitor_logs_{preset}_{date_stamp}"

    title = "Visitor Entry, Approval & Exit Report"
    headers = ['Visitor Name', 'Mobile', 'Address', 'To Visit', 'Purpose', 'Vehicle', 'Status', 'Admin Remark', 'Requested By', 'Approved By', 'IN Time', 'OUT Time']
    rows = []

    guests = apply_date_filter(GuestVisitor.objects.select_related('added_by', 'approved_by').all(), request)
    for g in guests:
        rows.append([
            g.name, g.mobile, g.address, g.to_visit, g.purpose,
            g.vehicle_number if g.has_vehicle and g.vehicle_number else 'No Vehicle',
            g.status,
            g.admin_remark or '-',
            (g.added_by.first_name or g.added_by.username) if g.added_by else 'Gatekeeper',
            (g.approved_by.first_name or g.approved_by.username) if g.approved_by else '-',
            timezone.localtime(g.in_time).strftime('%d-%b-%Y %I:%M %p') if g.in_time else '-',
            timezone.localtime(g.out_time).strftime('%d-%b-%Y %I:%M %p') if g.out_time else '-',
        ])

    return build_multi_format_response(file_format, base_filename, "Visitor Logs", f"{title} ({preset.upper()})", headers, rows)


def build_multi_format_response(file_format, base_filename, sheet_title, doc_title, headers, rows):
    if file_format == 'excel':
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = sheet_title[:31]
        ws.append(headers)
        header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font

        for r in rows:
            ws.append(r)

        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 40)

        output = BytesIO()
        wb.save(output)
        output.seek(0)
        response = HttpResponse(
            output.read(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = f'attachment; filename="{base_filename}.xlsx"'
        return response

    elif file_format == 'pdf':
        buffer = BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=landscape(A4),
            rightMargin=18,
            leftMargin=18,
            topMargin=22,
            bottomMargin=22
        )
        elements = []
        styles = getSampleStyleSheet()

        elements.append(Paragraph(f"<b>{doc_title}</b>", styles['Title']))
        elements.append(Spacer(1, 10))

        table_data = [headers] + (rows if rows else [['No records found'] + [''] * (len(headers) - 1)])
        pdf_table = Table(table_data, repeatRows=1)
        pdf_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0f172a')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 7),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f8fafc')]),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('PADDING', (0, 0), (-1, -1), 4),
        ]))
        elements.append(pdf_table)
        doc.build(elements)

        buffer.seek(0)
        response = HttpResponse(buffer.read(), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{base_filename}.pdf"'
        return response

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="{base_filename}.csv"'
    writer = csv.writer(response)
    writer.writerow(headers)
    writer.writerows(rows)
    return response


# --- 7. MASTER DATA EXPORT (Admin & Permitted Gatekeepers) ---
@login_required
def export_master_data(request, target):
    perm_map = {
        'employees': can_access_employees,
        'gatekeepers': can_access_gatekeepers,
        'departments': can_access_departments,
        'designations': can_access_designations,
    }
    checker = perm_map.get(target)
    if not checker:
        return HttpResponse("Invalid export target", status=400)
    if not checker(request.user):
        return redirect('index')

    file_format = request.GET.get('format', 'csv').lower()
    date_stamp = timezone.localtime(timezone.now()).strftime('%Y%m%d')

    if target == 'employees':
        base_filename = f"employee_master_{date_stamp}"
        sheet_title = "Employees"
        doc_title = "Employee Master Directory Report"
        headers = ['Emp ID', 'Full Name', 'Gender', 'Department', 'Designation', 'Mobile', 'Gmail / Email', 'Status']
        rows = [
            [
                e.emp_id,
                e.name,
                e.gender,
                e.department,
                e.designation or '-',
                e.mobile,
                e.email or '-',
                'Active' if e.is_active else 'Inactive',
            ]
            for e in Employee.objects.all().order_by('emp_id')
        ]

    elif target == 'gatekeepers':
        base_filename = f"gatekeeper_accounts_{date_stamp}"
        sheet_title = "Gatekeepers"
        doc_title = "Gatekeeper Accounts & Shift Roster"
        headers = ['Gatekeeper Name', 'Username', 'Gender', 'Mobile', 'Assigned Gate', 'Shift', 'Account Status']
        rows = [
            [
                gk.user.first_name or gk.user.username,
                gk.user.username,
                gk.gender,
                gk.mobile,
                gk.gate_number,
                gk.shift,
                'Active' if gk.user.is_active else 'Blocked',
            ]
            for gk in GatekeeperProfile.objects.select_related('user').all().order_by('id')
        ]

    elif target == 'departments':
        base_filename = f"departments_{date_stamp}"
        sheet_title = "Departments"
        doc_title = "Company Departments Master List"
        headers = ['#', 'Department Name', 'Description', 'Created On']
        rows = [
            [
                idx,
                d.name,
                d.description or '-',
                timezone.localtime(d.created_at).strftime('%d-%b-%Y'),
            ]
            for idx, d in enumerate(Department.objects.all(), start=1)
        ]

    else:  # designations
        base_filename = f"designations_{date_stamp}"
        sheet_title = "Designations"
        doc_title = "Department-Wise Designations Master List"
        headers = ['#', 'Department', 'Designation Title', 'Description', 'Created On']
        rows = [
            [
                idx,
                dg.department.name if dg.department else 'General',
                dg.name,
                dg.description or '-',
                timezone.localtime(dg.created_at).strftime('%d-%b-%Y'),
            ]
            for idx, dg in enumerate(Designation.objects.select_related('department').all(), start=1)
        ]

    return build_multi_format_response(file_format, base_filename, sheet_title, doc_title, headers, rows)


# --- 8. VISIT PURPOSE MASTER ---
@login_required
@user_passes_test(can_access_purposes, login_url='index')
def manage_purposes(request):
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        requires_approval = request.POST.get('requires_approval') == 'on'
        is_active = request.POST.get('is_active') == 'on'

        if not name:
            messages.error(request, 'Visit purpose name cannot be empty!')
        elif VisitPurpose.objects.filter(name__iexact=name).exists():
            messages.error(request, f'Visit purpose "{name}" already exists!')
        else:
            VisitPurpose.objects.create(
                name=name,
                requires_approval=requires_approval,
                is_active=is_active
            )
            messages.success(request, f'Visit purpose "{name}" added successfully!')
        return redirect('manage_purposes')

    purposes = VisitPurpose.objects.all()
    return render(request, 'visitors/purpose.html', {'purposes': purposes})


@login_required
@user_passes_test(can_access_purposes, login_url='index')
@require_POST
def edit_purpose(request, pk):
    purpose = get_object_or_404(VisitPurpose, pk=pk)
    new_name = request.POST.get('name', '').strip()
    requires_approval = request.POST.get('requires_approval') == 'on'
    is_active = request.POST.get('is_active') == 'on'

    if not new_name:
        messages.error(request, 'Purpose name cannot be empty!')
    elif VisitPurpose.objects.filter(name__iexact=new_name).exclude(pk=pk).exists():
        messages.error(request, f'Purpose "{new_name}" already exists!')
    else:
        purpose.name = new_name
        purpose.requires_approval = requires_approval
        purpose.is_active = is_active
        purpose.save()
        messages.success(request, f'Visit purpose updated to "{new_name}"!')
    return redirect('manage_purposes')


@login_required
@user_passes_test(can_access_purposes, login_url='index')
@require_POST
def toggle_purpose_status(request, pk):
    purpose = get_object_or_404(VisitPurpose, pk=pk)
    purpose.is_active = not purpose.is_active
    purpose.save()
    state = "Activated" if purpose.is_active else "Hidden from Gatekeeper dropdown"
    messages.info(request, f'Purpose "{purpose.name}" {state}.')
    return redirect('manage_purposes')


@login_required
@user_passes_test(can_access_purposes, login_url='index')
@require_POST
def delete_purpose(request, pk):
    purpose = get_object_or_404(VisitPurpose, pk=pk)
    name = purpose.name
    purpose.delete()
    messages.warning(request, f'Visit purpose "{name}" deleted.')
    return redirect('manage_purposes')


# --- 9. ACCOUNT SETTINGS & PERMISSIONS ---
@login_required
def account_settings(request):
    if not is_authorized(request.user):
        logout(request)
        return redirect('login')

    user = request.user
    gk_profile = getattr(user, 'gatekeeperprofile', None)

    if request.method == 'POST':
        form_type = request.POST.get('form_type')

        if form_type == 'profile':
            full_name = request.POST.get('full_name', '').strip()
            if not full_name:
                messages.error(request, 'Full Name cannot be empty!')
                return redirect('account_settings')

            if user.is_superuser:
                new_username = request.POST.get('username', '').strip()
                email = request.POST.get('email', '').strip().lower()
                if not new_username:
                    messages.error(request, 'Username cannot be empty!')
                    return redirect('account_settings')
                if User.objects.filter(username__iexact=new_username).exclude(pk=user.pk).exists():
                    messages.error(request, f'Username "{new_username}" is already taken!')
                    return redirect('account_settings')

                user.first_name = full_name
                user.username = new_username
                user.email = email
                user.save()
                messages.success(request, 'Admin profile updated successfully!')
            else:
                mobile = request.POST.get('mobile', '').strip()
                gender = request.POST.get('gender', 'Male').strip() or 'Male'
                user.first_name = full_name
                user.save()

                if gk_profile:
                    gk_profile.mobile = mobile
                    gk_profile.gender = gender
                    gk_profile.save()
                messages.success(request, 'Your profile details have been updated!')

        elif form_type == 'gk_permissions' and user.is_superuser:
            gk_id = request.POST.get('gk_id')
            target_gk = get_object_or_404(GatekeeperProfile, pk=gk_id)
            target_gk.can_view_dashboard = request.POST.get('can_view_dashboard') == 'on'
            target_gk.can_manage_departments = request.POST.get('can_manage_departments') == 'on'
            target_gk.can_manage_designations = request.POST.get('can_manage_designations') == 'on'
            target_gk.can_manage_employees = request.POST.get('can_manage_employees') == 'on'
            target_gk.can_manage_purposes = request.POST.get('can_manage_purposes') == 'on'
            target_gk.can_manage_gatekeepers = request.POST.get('can_manage_gatekeepers') == 'on'
            target_gk.save()
            gk_name = target_gk.user.first_name or target_gk.user.username
            messages.success(request, f'Permissions updated for Gatekeeper "{gk_name}"!')

        elif form_type == 'password':
            current_pwd = request.POST.get('current_password', '')
            new_pwd = request.POST.get('new_password', '').strip()
            confirm_pwd = request.POST.get('confirm_password', '').strip()

            if not user.check_password(current_pwd):
                messages.error(request, 'Current password is incorrect!')
            elif len(new_pwd) < 4:
                messages.error(request, 'New password must be at least 4 characters long!')
            elif new_pwd != confirm_pwd:
                messages.error(request, 'New password and Confirm password do not match!')
            else:
                user.set_password(new_pwd)
                user.save()
                update_session_auth_hash(request, user)
                messages.success(request, 'Password changed successfully!')

        return redirect('account_settings')

    all_gatekeepers = GatekeeperProfile.objects.select_related('user').all().order_by('id') if user.is_superuser else None

    return render(request, 'visitors/settings.html', {
        'gk_profile': gk_profile,
        'all_gatekeepers': all_gatekeepers,
    })


# --- FORGOT PASSWORD (BEFORE LOGIN - UNIFIED GMAIL VERIFICATION) ---
def forgot_password(request):
    if request.user.is_authenticated:
        return redirect(get_home_url(request.user))

    step = request.session.get('reset_step', 1)
    reset_user_id = request.session.get('reset_user_id')
    verified_user = User.objects.filter(pk=reset_user_id).first() if reset_user_id else None

    if step == 2 and not verified_user:
        request.session.pop('reset_step', None)
        request.session.pop('reset_user_id', None)
        step = 1

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'cancel_reset':
            request.session.pop('reset_step', None)
            request.session.pop('reset_user_id', None)
            return redirect('forgot_password')

        elif action == 'verify_identity':
            username = request.POST.get('username', '').strip()
            email_input = request.POST.get('email', '').strip().lower()

            user = User.objects.filter(username__iexact=username).first()

            if not user or not is_authorized(user):
                messages.error(request, 'No account found with this username!')
                return redirect('forgot_password')

            if not user.is_active:
                messages.error(request, 'This account is deactivated. Contact Super Admin.')
                return redirect('forgot_password')

            # Fetch saved email (Admin -> User.email, Gatekeeper -> GatekeeperProfile.email or User.email)
            if user.is_superuser:
                saved_email = (user.email or '').strip().lower()
            else:
                gk = getattr(user, 'gatekeeperprofile', None)
                saved_email = ((gk.email if gk else '') or user.email or '').strip().lower()

            if not saved_email:
                messages.error(request, 'No Gmail is linked to this account yet. Please contact Super Admin.')
                return redirect('forgot_password')

            if email_input != saved_email:
                messages.error(request, 'Verification failed! Registered Gmail address does not match.')
                return redirect('forgot_password')

            request.session['reset_user_id'] = user.pk
            request.session['reset_step'] = 2
            messages.success(request, f'Account "@{user.username}" verified! Create your new password below.')
            return redirect('forgot_password')

        elif action == 'reset_password' and verified_user:
            new_pwd = request.POST.get('new_password', '').strip()
            confirm_pwd = request.POST.get('confirm_password', '').strip()

            if len(new_pwd) < 4:
                messages.error(request, 'Password must be at least 4 characters long!')
                return redirect('forgot_password')
            if new_pwd != confirm_pwd:
                messages.error(request, 'New Password and Confirm Password do not match!')
                return redirect('forgot_password')

            verified_user.set_password(new_pwd)
            verified_user.save()

            request.session.pop('reset_step', None)
            request.session.pop('reset_user_id', None)

            messages.success(request, f'Password reset successful for "@{verified_user.username}"! Please log in.')
            return redirect('login')

    return render(request, 'visitors/forgot_password.html', {
        'step': step,
        'verified_user': verified_user,
    })




    