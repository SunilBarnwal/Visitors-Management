from django.contrib import admin
from .models import GatekeeperProfile, Department, Designation, Employee, GuestVisitor, VisitPurpose

admin.site.register(GatekeeperProfile)
admin.site.register(Department)
admin.site.register(Designation)
admin.site.register(Employee)
admin.site.register(GuestVisitor)
admin.site.register(VisitPurpose)