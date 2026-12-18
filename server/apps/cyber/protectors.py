"""Screen protectors: which ones fit a customer's phone, where they are, how many are left and the price.

Anyone serving customers may look, and say what trying one on showed. Adding, editing and importing protectors, their
buying price and profit are the owner's (and an admin's), refused here to everyone else. A broken one leaves the stock as
a stock adjustment ("Damaged item"), under that page's own permission.
"""
from collections import defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Prefetch, Sum
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.catalog.display_images import variant_images
from apps.catalog.models import ProductImage
from apps.core.permissions import HasLinTechPermission
from apps.inventory.models import StockAdjustment, StockBalance
from apps.tenancy.permissions import has_business_permission, membership_for
from apps.tenancy.transactions import lock_business

from .models import PhoneModel, ProtectorCompatibility, ProtectorFitChange, ScreenProtector
from .phones import EXACT, find, similar
from .protector_import import ZERO, buying_prices, import_protectors, known_brands

MOST_GROUPS = 30
FITS_FIRST = {"confirmed": 0, "printed": 1, "unclear": 2}


class CanView(HasLinTechPermission):
    permission_required = "cyber.view_screenprotector"


def manages(user):
    membership = membership_for(user)
    return bool(membership and membership.role in ("OWNER", "ADMIN"))


def _only_managers(user):
    if not manages(user):
        raise PermissionDenied("Only the business owner or an admin can do this.")


def _protectors():
    return ScreenProtector.objects.select_related("variant__product__brand", "variant__preferred_location__shelf").prefetch_related(
        Prefetch("variant__product__images", queryset=ProductImage.objects.all()))


def _stock(protectors):
    """By variant: how many are free to sell, how many there are with those set aside, and the shelves they are on."""
    free, held, shelves = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO), defaultdict(list)
    for row in (StockBalance.objects.filter(lot__variant__in=[p.variant_id for p in protectors], quantity__gt=0)
                .values("lot__variant_id", "shelf__code", "shelf__physical_label", "shelf__is_virtual").annotate(q=Sum("quantity"), r=Sum("reserved")).order_by("-q")):
        free[row["lot__variant_id"]] += row["q"] - row["r"]
        held[row["lot__variant_id"]] += row["q"]
        if not row["shelf__is_virtual"]:
            shelves[row["lot__variant_id"]].append(row["shelf__physical_label"] or row["shelf__code"])
    return free, held, shelves


def _rows(protectors, user):
    """{protector id: what is shown of it}. The buying price and profit are only in it for the owner or an admin."""
    protectors = list(protectors)
    costs = buying_prices(protectors) if manages(user) else None
    free, held, shelves = _stock(protectors)
    rows = {}
    for p in protectors:
        variant, product = p.variant, p.variant.product
        preferred = getattr(variant, "preferred_location", None)
        usual = [preferred.shelf.physical_label or preferred.shelf.code] if preferred else []
        places = list(dict.fromkeys([*([p.place] if p.place else []), *(shelves[variant.pk] or usual)]))
        images = variant_images(variant)
        rows[p.pk] = row = {
            "id": p.pk, "product": product.pk, "variant": variant.pk, "code": variant.sku, "name": product.name, "brand": product.brand.name if product.brand else "",
            "type": p.kind, "notch_style": p.notch_style, "place": " · ".join(places), "storage_location": p.place, "quantity": free[variant.pk], "on_hand": held[variant.pk], "low_stock_level": variant.minimum_stock,
            "low": ZERO < free[variant.pk] <= variant.minimum_stock, "selling_price": variant.selling_price, "photo": images[0]["url"] if images else "",
            "is_active": variant.active and product.active}
        if costs is not None:
            cost = costs[p.pk]
            row.update(buying_price=cost, profit=variant.selling_price - cost if cost is not None else None)
    return rows


def _phone(phone):
    return {"id": phone.pk, "brand": phone.brand, "name": phone.name, "aliases": phone.aliases}


@api_view(["GET"])
@permission_classes([CanView])
def search(request):
    text = str(request.query_params.get("q") or "")[:100].strip()
    known = known_brands()
    phones = list(PhoneModel.objects.filter(compatibility__isnull=False).distinct())
    found = find(text, phones, known)
    fits = defaultdict(list)
    for row in (ProtectorCompatibility.objects.filter(protector__variant__active=True, protector__variant__product__active=True)
                .exclude(status=ProtectorCompatibility.DOES_NOT_FIT)):
        fits[row.phone_model_id].append(row)
    # Another model than the one typed is only worth showing when something fits it; the very phone typed always answers.
    shown = [(phone, how) for phone, how in found if how == EXACT or fits[phone.pk]][:MOST_GROUPS]
    wanted = {row.protector_id for phone, _ in shown for row in fits[phone.pk]}
    rows = _rows(_protectors().filter(pk__in=wanted), request.user)
    groups = []
    for phone, how in shown:
        offers = [{**rows[row.protector_id], "fit": row.status, "note": row.note} for row in fits[phone.pk] if row.protector_id in rows]
        offers.sort(key=lambda o: (o["quantity"] <= 0, FITS_FIRST[o["fit"]], o["code"]))
        groups.append({**_phone(phone), "exact": how == EXACT, "protectors": offers})
    exact = any(group["exact"] and group["protectors"] for group in groups)
    suggestions = []
    if text and not exact:
        seen = {phone.pk for phone, _ in shown}
        suggestions = [_phone(p) for p in similar(text, [p for p in phones if p.pk not in seen and fits[p.pk]], known)]
    return Response({"query": text, "found": exact, "groups": groups, "suggestions": suggestions})


@api_view(["GET"])
@permission_classes([CanView])
def protector_list(request):
    protectors = list(_protectors().order_by("variant__sku"))
    phones = defaultdict(int)
    for pk in ProtectorCompatibility.objects.exclude(status=ProtectorCompatibility.DOES_NOT_FIT).values_list("protector_id", flat=True):
        phones[pk] += 1
    rows = _rows(protectors, request.user)
    shown = [{**row, "phones": phones[pk]} for pk, row in rows.items() if row["is_active"] or manages(request.user)]
    return Response({"protectors": shown, "manages": manages(request.user)})


def _change(change, user):
    latest = not ProtectorFitChange.objects.filter(protector_id=change.protector_id, phone_model_id=change.phone_model_id, pk__gt=change.pk).exists()
    by = change.changed_by
    return {"id": change.pk, "protector": change.protector_id, "code": change.protector.variant.sku, "protector_name": change.protector.variant.product.name,
            "phone": str(change.phone_model), "kind": change.kind, "old_status": change.old_status, "new_status": change.new_status,
            "by": (by.get_full_name() or by.get_username()) if by else "", "at": change.created_at,
            "can_undo": latest and change.kind == ProtectorFitChange.TEST and (change.changed_by_id == user.pk or manages(user))}


def _changes(**where):
    return ProtectorFitChange.objects.filter(**where).select_related("protector__variant__product", "phone_model", "changed_by")


@api_view(["GET"])
@permission_classes([CanView])
def detail(request, pk):
    protector = get_object_or_404(_protectors(), pk=pk)
    row = _rows([protector], request.user)[protector.pk]
    brands = defaultdict(list)
    for fit_row in protector.compatibility.select_related("phone_model").order_by("phone_model__brand", "phone_model__name"):
        brands[fit_row.phone_model.brand].append({**_phone(fit_row.phone_model), "fit": fit_row.status, "note": fit_row.note})
    history = _changes(protector=protector) if manages(request.user) else _changes(protector=protector, changed_by=request.user)
    return Response({**row, "notes": protector.notes, "manages": manages(request.user), "can_damage": has_business_permission(request.user, "inventory.adjust_stock"),
                     "brands": [{"brand": brand, "phones": phones} for brand, phones in sorted(brands.items(), key=lambda b: b[0].casefold())],
                     "history": [_change(change, request.user) for change in history[:50]]})


@api_view(["GET"])
@permission_classes([CanView])
def changes(request):
    """The owner's view of every fit staff changed, newest first. What was imported is left out."""
    _only_managers(request.user)
    return Response({"changes": [_change(change, request.user) for change in _changes().exclude(kind=ProtectorFitChange.IMPORT)[:200]]})


class CanTest(HasLinTechPermission):
    permission_required = "cyber.change_protectorcompatibility"


class FitInput(serializers.Serializer):
    phone = serializers.IntegerField(min_value=1)
    fits = serializers.BooleanField()


@api_view(["POST"])
@permission_classes([CanTest])
@transaction.atomic
def fit(request, pk):
    """Tried on a phone: it fits, or it does not."""
    given = FitInput(data=request.data)
    given.is_valid(raise_exception=True)
    row = get_object_or_404(ProtectorCompatibility.objects.select_for_update(), protector_id=pk, phone_model_id=given.validated_data["phone"])
    status = ProtectorCompatibility.CONFIRMED if given.validated_data["fits"] else ProtectorCompatibility.DOES_NOT_FIT
    if row.status == status:
        return Response({"status": status, "change": None})
    change = ProtectorFitChange.objects.create(protector_id=pk, phone_model_id=row.phone_model_id, kind=ProtectorFitChange.TEST, old_status=row.status, new_status=status, changed_by=request.user)
    row.status = status
    row.save(update_fields=["status", "updated_at"])
    return Response({"status": status, "change": _change(change, request.user)})


@api_view(["POST"])
@permission_classes([CanTest])
@transaction.atomic
def undo(request, pk):
    """Takes back a mistaken tap: the fit is again what it was. Only the latest change of that phone, by who made it or the owner."""
    change = get_object_or_404(_changes(), pk=pk)
    row = ProtectorCompatibility.objects.select_for_update().filter(protector_id=change.protector_id, phone_model_id=change.phone_model_id).first()
    if not row or not _change(change, request.user)["can_undo"]:
        raise ValidationError({"detail": "This can no longer be undone: it was changed again since, or someone else made it."})
    ProtectorFitChange.objects.create(protector_id=change.protector_id, phone_model_id=change.phone_model_id, kind=ProtectorFitChange.UNDO,
                                      old_status=row.status, new_status=change.old_status, changed_by=request.user)
    row.status = change.old_status
    row.save(update_fields=["status", "updated_at"])
    return Response({"status": row.status})


@api_view(["DELETE"])
@permission_classes([CanView])
@transaction.atomic
def remove_phone(request, pk, phone):
    _only_managers(request.user)
    row = get_object_or_404(ProtectorCompatibility.objects.select_for_update(), protector_id=pk, phone_model_id=phone)
    ProtectorFitChange.objects.create(protector_id=pk, phone_model_id=phone, kind=ProtectorFitChange.REMOVED, old_status=row.status, changed_by=request.user)
    row.delete()
    return Response(status=204)


class DamagedInput(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=1, max_value=1000)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)
    idempotency_key = serializers.RegexField(r"^[\w-]{8,60}$")


@api_view(["POST"])
@permission_classes([CanView])
@transaction.atomic
def damaged(request, pk):
    """Broken while fitting: off the stock as a "Damaged item" adjustment, never as a sale."""
    from apps.inventory.adjustments import adjust_stock, authorize
    authorize(request.user)
    given = DamagedInput(data=request.data)
    given.is_valid(raise_exception=True)
    values = given.validated_data
    lock_business()
    protector = get_object_or_404(_protectors(), pk=pk)
    key, need = f"protector-{protector.pk}-{values['idempotency_key']}", Decimal(values["quantity"])
    if not StockAdjustment.objects.filter(idempotency_key__startswith=f"{key}-").exists():  # a double tap takes one off once
        for n, shelf in enumerate(StockBalance.objects.filter(lot__variant=protector.variant, quantity__gt=0).values("shelf_id").annotate(q=Sum("quantity"), r=Sum("reserved")).order_by("-q")):
            take = min(need, shelf["q"] - shelf["r"])
            if take > 0:
                adjust_stock(user=request.user, variant_id=protector.variant_id, shelf_id=shelf["shelf_id"], expected_quantity=shelf["q"], counted_quantity=shelf["q"] - take,
                             reason="Damaged item", idempotency_key=f"{key}-{n}", confirmed=True, notes=values.get("note") or "Broken during fitting", reference="Screen protector")
                need -= take
        if need:
            raise ValidationError({"detail": f"Only {values['quantity'] - need:,.0f} of these are in stock."})
    return Response({"quantity": _stock([protector])[0][protector.variant_id]})


@api_view(["POST"])
@permission_classes([CanView])
def import_view(request):
    """Adding, editing and importing protectors: checked first, saved on ``commit``."""
    _only_managers(request.user)
    commit = request.data.get("commit") is True
    return Response(import_protectors(request.data.get("data"), request.user, commit=commit, seen=str(request.data.get("seen") or ""),
                                      blank_clears=request.data.get("form") is True), status=201 if commit else 200)
