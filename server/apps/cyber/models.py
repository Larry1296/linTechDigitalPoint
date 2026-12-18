from apps.tenancy.base import TenantModel
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.catalog.models import ProductVariant
from apps.core.models import TimeStamped


class CyberServiceProfile(TimeStamped):
    BILLING_UNITS = [
        (value, value.replace("_", " ").title())
        for value in ["PER_PAGE", "PER_COPY", "PER_SHEET", "PER_DOCUMENT", "PER_HOUR", "PER_ITEM", "PER_KG", "FIXED"]
    ]
    variant = models.OneToOneField(ProductVariant, related_name="cyber_profile", on_delete=models.PROTECT)
    billing_unit = models.CharField(max_length=20, choices=BILLING_UNITS)
    default_turnaround = models.DurationField(null=True, blank=True)
    requires_job = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    publicly_advertised = models.BooleanField(default=True)
    online_orderable = models.BooleanField(default=False)
    notes = models.TextField(blank=True)
    # A price option whose amount differs every time (e.g. "Other online service"): staff type the amount received.
    price_varies = models.BooleanField(default=False)
    # Deleted after income was recorded for it: gone from every list, its past income kept in the books and totals.
    removed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.variant} ({self.get_billing_unit_display()})"
    class Meta:
        base_manager_name = "objects"
        default_manager_name = "objects"


class ServiceMaterialRequirement(TimeStamped):
    service_variant = models.ForeignKey(
        ProductVariant, related_name="material_requirements", on_delete=models.PROTECT
    )
    material_variant = models.ForeignKey(
        ProductVariant, related_name="service_material_uses", on_delete=models.PROTECT
    )
    quantity_per_service_unit = models.DecimalField(max_digits=14, decimal_places=3)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["service_variant", "material_variant"], name="unique_cyber_material_requirement"
            ),
            models.CheckConstraint(
                condition=Q(quantity_per_service_unit__gt=0), name="positive_cyber_material_quantity"
            ),
        ]
        base_manager_name = "objects"
        default_manager_name = "objects"


class ServiceWorker(TimeStamped):
    """A barber, stylist or anyone else who does the services, whether or not they sign in. ``pay_share`` is the part of
    what their services bring in that is theirs (a kinyozi's usual 40% or 50%); 0 for someone on a salary. Each job keeps
    the share it was done at, so changing it later never changes what was already earned."""
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=30, blank=True)
    pay_share = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        base_manager_name = "objects"
        default_manager_name = "objects"
        constraints = [models.UniqueConstraint(fields=["organization", "name"], name="cybe_serviceworker_name_org"),
                       models.CheckConstraint(condition=Q(pay_share__gte=0) & Q(pay_share__lte=100), name="cybe_serviceworker_share_0_100")]

    def __str__(self):
        return self.name


class WorkerPayment(TimeStamped):
    """Pay given to a worker: recorded as a paid expense (Staff pay), so profit counts it; cancelling that expense in
    Money spent takes it off what the worker was paid."""
    worker = models.ForeignKey(ServiceWorker, related_name="payments", on_delete=models.PROTECT)
    expense = models.OneToOneField("accounting.Expense", related_name="worker_payment", on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    paid_on = models.DateField()

    class Meta:
        ordering = ["-paid_on", "-pk"]
        base_manager_name = "objects"
        default_manager_name = "objects"


class CyberJob(TimeStamped):
    branch = models.ForeignKey("core.Store", null=True, blank=True, on_delete=models.PROTECT, editable=False)
    STATUSES = [
        (value, value.replace("_", " ").title())
        for value in ["DRAFT", "QUEUED", "IN_PROGRESS", "WAITING_CUSTOMER", "READY", "COMPLETED", "CANCELLED"]
    ]
    number = models.CharField(max_length=40)
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, related_name="cyber_jobs", on_delete=models.SET_NULL
    )
    walk_in_customer_name = models.CharField(max_length=160, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    status = models.CharField(max_length=24, choices=STATUSES, default="DRAFT")
    operator = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, related_name="cyber_jobs_operated", on_delete=models.SET_NULL
    )
    # Who did it, and the share of the total that was theirs when it was done (see ServiceWorker).
    worker = models.ForeignKey(ServiceWorker, null=True, blank=True, related_name="jobs", on_delete=models.PROTECT)
    worker_share = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    notes = models.TextField(blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    discount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    total = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0"))
    sale = models.OneToOneField(
        "commerce.Sale", null=True, blank=True, related_name="cyber_job", on_delete=models.PROTECT
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        permissions = [("complete_cyber_job", "Can complete and take payment for Cyber jobs")]
        base_manager_name = "objects"
        default_manager_name = "objects"
        constraints = [models.UniqueConstraint(fields=["organization", "number"], name="cybe_cyberjob_number_org")]


class CyberJobLine(TenantModel):
    job = models.ForeignKey(CyberJob, related_name="lines", on_delete=models.PROTECT)
    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT)
    service_name = models.CharField(max_length=220)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    billing_unit = models.CharField(max_length=20, choices=CyberServiceProfile.BILLING_UNITS)
    unit_price = models.DecimalField(max_digits=14, decimal_places=2)
    line_total = models.DecimalField(max_digits=14, decimal_places=2)
    service_details = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(quantity__gt=0), name="positive_cyber_line_quantity")]
        base_manager_name = "objects"
        default_manager_name = "objects"


class ScreenProtector(TimeStamped):
    """What makes a stock item a screen protector. Its code is the product's SKU, and its name, brand, prices, stock, low
    stock level, photo and whether it is sold stay on the product alone, so the till, the stock pages and this one agree."""
    variant = models.OneToOneField(ProductVariant, related_name="screen_protector", on_delete=models.CASCADE)
    kind = models.CharField(max_length=80, blank=True)  # "11D full glue"
    notch_style = models.CharField(max_length=80, blank=True)
    place = models.CharField(max_length=120, blank=True)  # where the packet is: "Drawer 2, box 3"
    notes = models.TextField(blank=True)
    # The buying price last given here: what units added from then on cost. Stock already in keeps the price it was bought at.
    buying_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    buying_price_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        base_manager_name = "objects"
        default_manager_name = "objects"

    def __str__(self):
        return self.variant.sku


class PhoneModel(TimeStamped):
    """A phone as customers name it. ``normalized_name`` is the name without case, spaces or signs (phones.py): "Spark 8C"
    and "spark-8c" are one phone, "A03" and "A03s" are two."""
    brand = models.CharField(max_length=60)
    name = models.CharField(max_length=120)
    normalized_name = models.CharField(max_length=120)
    aliases = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["brand", "name"]
        base_manager_name = "objects"
        default_manager_name = "objects"
        constraints = [models.UniqueConstraint(fields=["organization", "brand", "normalized_name"], name="cybe_phonemodel_brand_name_org")]

    def __str__(self):
        return f"{self.brand} {self.name}"


class ProtectorCompatibility(TimeStamped):
    """Whether a protector fits a phone: as printed on the packet, or as found by trying it on."""
    PRINTED, UNCLEAR, CONFIRMED, DOES_NOT_FIT = "printed", "unclear", "confirmed", "does_not_fit"
    STATUSES = [(PRINTED, "Printed on the packet"), (UNCLEAR, "Unclear"), (CONFIRMED, "Confirmed"), (DOES_NOT_FIT, "Does not fit")]
    TESTED = (CONFIRMED, DOES_NOT_FIT)
    protector = models.ForeignKey(ScreenProtector, related_name="compatibility", on_delete=models.CASCADE)
    phone_model = models.ForeignKey(PhoneModel, related_name="compatibility", on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=STATUSES)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        base_manager_name = "objects"
        default_manager_name = "objects"
        constraints = [models.UniqueConstraint(fields=["protector", "phone_model"], name="cybe_protector_phone_once")]


class ProtectorFitChange(TenantModel):
    """Every change of a fit: who made it, when, and what it was before. Never edited; an undo is a change of its own."""
    TEST, UNDO, IMPORT, REMOVED = "test", "undo", "import", "removed"
    KINDS = [(TEST, "Tested"), (UNDO, "Undone"), (IMPORT, "Entered or imported"), (REMOVED, "Phone removed")]
    protector = models.ForeignKey(ScreenProtector, related_name="fit_changes", on_delete=models.CASCADE)
    phone_model = models.ForeignKey(PhoneModel, related_name="fit_changes", on_delete=models.PROTECT)
    kind = models.CharField(max_length=10, choices=KINDS)
    old_status = models.CharField(max_length=12, blank=True)
    new_status = models.CharField(max_length=12, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, related_name="+", on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]
        base_manager_name = "objects"
        default_manager_name = "objects"
