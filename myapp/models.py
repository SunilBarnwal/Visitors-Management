from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone


# 1. Gatekeeper Profile (Linked to Django User for Login & Permissions)
class GatekeeperProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    mobile = models.CharField(max_length=15)
    gate_number = models.CharField(max_length=50, default="Main Gate")
    shift = models.CharField(max_length=50, default="Day Shift")
    gender = models.CharField(
        max_length=10,
        choices=[('Male', 'Male'), ('Female', 'Female'), ('Other', 'Other')],
        default='Male'
    )
    email = models.EmailField(unique=True, max_length=150, null=True, blank=True, default=None)

    # Sidebar & Menu Permissions (Controlled by Super Admin in Settings)
    can_view_dashboard = models.BooleanField(default=True)
    can_manage_departments = models.BooleanField(default=False)
    can_manage_designations = models.BooleanField(default=False)
    can_manage_employees = models.BooleanField(default=False)
    can_manage_purposes = models.BooleanField(default=False)
    can_manage_gatekeepers = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user.username} ({self.gate_number})"


# 2. Department & Designation Masters (Managed by Admin / Permitted Gatekeepers)
class Department(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Designation(models.Model):
    department = models.ForeignKey(
        Department,
        on_delete=models.CASCADE,
        related_name='designations',
        null=True,
        blank=True
    )
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['department__name', 'name']
        unique_together = ('department', 'name')

    def __str__(self):
        dept_name = self.department.name if self.department else "General"
        return f"{self.name} ({dept_name})"


class VisitPurpose(models.Model):
    name = models.CharField(max_length=120, unique=True)
    requires_approval = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


# 3. Employee Master Table (Used for "Person to Visit")
class Employee(models.Model):
    emp_id = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=150)
    gender = models.CharField(
        max_length=10,
        choices=[('Male', 'Male'), ('Female', 'Female'), ('Other', 'Other')],
        default='Male'
    )
    department = models.CharField(max_length=100)
    designation = models.CharField(max_length=100, blank=True, default='')
    mobile = models.CharField(max_length=15)
    email = models.EmailField(max_length=150, blank=True, default='')
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.emp_id} - {self.name}"


# 4. Guest Visitor Table (Request -> Admin Approval -> Mark IN -> Mark OUT)
class GuestVisitor(models.Model):
    STATUS_CHOICES = [
        ('PENDING', 'Pending Admin Approval'),
        ('APPROVED', 'Approved (Ready for IN)'),
        ('REJECTED', 'Rejected by Admin'),
        ('IN', 'Inside Campus'),
        ('OUT', 'Checked Out'),
    ]

    name = models.CharField(max_length=150)
    mobile = models.CharField(max_length=15)
    address = models.TextField()
    gender = models.CharField(
        max_length=10,
        choices=[('Male', 'Male'), ('Female', 'Female'), ('Other', 'Other')],
        default='Male'
    )
    to_visit = models.CharField(max_length=150)
    purpose = models.CharField(max_length=200)
    has_vehicle = models.BooleanField(default=False)
    vehicle_number = models.CharField(max_length=30, blank=True, null=True)

    requested_at = models.DateTimeField(default=timezone.now)
    in_time = models.DateTimeField(blank=True, null=True)
    out_time = models.DateTimeField(blank=True, null=True)

    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='PENDING')
    admin_remark = models.CharField(max_length=200, blank=True, default='')
    added_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='requested_visitors')
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_visitors')

    class Meta:
        ordering = ['-requested_at']

    def __str__(self):
        return f"{self.name} ({self.status})"