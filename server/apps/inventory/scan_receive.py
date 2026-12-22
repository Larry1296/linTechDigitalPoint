"""Receiving stock by scanning the item's barcode (2026-12-11, owner: "when I scan a product barcode it opens a form to
fill in the details which are missing... what is already there is prefilled but can be edited... if not, it
automatically suggests correctly where the product is categorised").

look_up() finds the item with the barcode and lists what its details are missing; a barcode no item has gets
suggestions worked out from the shop's own products whose names are closest to the name typed: their category, the
brand named in it, the shelf that category is kept on, the price and stock levels of the closest one, and the items
it may already be (an item recorded without a barcode). receive() saves the details, the barcode and the shelf and
records the delivery, all at once.
"""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import F, Sum
from django.utils.text import slugify
from rest_framework.exceptions import ValidationError

from apps.catalog.models import Brand, Category, Product, ProductVariant, racked_categories
from apps.core.fuzzy import _word_score, _words
from apps.tenancy.transactions import lock_business

from .models import Shelf, StockBalance, StockReceipt, VariantPreferredLocation

ZERO = Decimal("0")
# What a product needs for its full details; each is listed as missing until it is filled in.
DETAILS = {
    "brand": "Brand",
    "selling_price": "Selling price",
    "minimum_price": "Lowest price",
    "minimum_stock": "Minimum stock",
    "target_stock": "Target stock",
    "shelf": "Shelf",
    "image": "Photo",
}


def _shelf_row(shelf):
    return {"id": shelf.id, "code": shelf.code, "display_name": shelf.display_name} if shelf else None


def _shelf_of(variant):
    preferred = getattr(variant, "preferred_location", None)
    if preferred and preferred.shelf.active:
        return preferred.shelf
    held = (StockBalance.objects.filter(lot__variant=variant, quantity__gt=0, shelf__active=True, shelf__is_virtual=False)
            .values("shelf_id").annotate(q=Sum("quantity")).order_by("-q").first())
    return Shelf.objects.filter(pk=held["shelf_id"]).first() if held else None


def _has_image(variant):
    return variant.product.images.exists()


def details(variant):
    """Everything recorded about the item, and what is missing for its full details."""
    from .api import last_purchase
    product = variant.product
    shelf = _shelf_of(variant)
    _, supplier, unit_cost = last_purchase(variant)
    on_hand = StockBalance.objects.filter(lot__variant=variant).aggregate(q=Sum(F("quantity") - F("reserved")))["q"] or ZERO
    row = {"product_id": product.id, "variant_id": variant.id, "name": product.name, "variant_name": variant.name, "sku": variant.sku,
           "barcode": variant.barcode or "", "category_id": product.category_id, "category": product.category.name,
           "brand_id": product.brand_id, "brand": product.brand.name if product.brand else "", "description": product.description,
           "selling_price": variant.selling_price, "minimum_price": variant.minimum_price, "minimum_stock": variant.minimum_stock,
           "target_stock": variant.target_stock, "pack_size": variant.pack_size, "piece_name": variant.piece_name,
           "shelf": _shelf_row(shelf), "has_image": _has_image(variant), "available": on_hand,
           "unit_cost": unit_cost, "supplier_name": supplier}
    blank = {"brand": not product.brand_id, "selling_price": variant.selling_price <= 0, "minimum_price": variant.minimum_price <= 0,
             "minimum_stock": variant.minimum_stock <= 0, "target_stock": variant.target_stock <= 0, "shelf": shelf is None,
             "image": not row["has_image"]}
    row["missing"] = [key for key, empty in blank.items() if empty]
    return row


def _similarity(typed, text):
    """0..1: how many of the words typed are found in the text, each allowing small misspellings."""
    words = _words(typed)
    if not words:
        return 0
    tokens = _words(text)
    joined = "".join(tokens)
    scores = [_word_score(word, tokens, joined) or 0 for word in words]
    return sum(scores) / len(words)


def _category_path(category, names):
    parts, seen = [], set()
    while category and category.id not in seen:
        seen.add(category.id)
        parts.append(category.name)
        category = names.get(category.parent_id)
    return " ".join(parts)


def suggest(name):
    """For a new item named ``name``: the category, brand, shelf, price and stock levels to start from, and the
    shop's items it is closest to (it may be one of them, recorded without a barcode)."""
    name = str(name or "").strip()
    if len(name) < 2:
        return {"suggestion": None, "similar": []}
    categories = {c.id: c for c in Category.objects.filter(active=True)}
    usable = {c.id for c, _, _ in racked_categories()}
    variants = (ProductVariant.objects.filter(active=True, product__active=True, product__product_type=Product.STOCK_ITEM)
                .select_related("product__category", "product__brand", "preferred_location__shelf"))
    scored, every = [], []
    for v in variants:
        text = f"{v.product.name} {v.name} {v.product.brand.name if v.product.brand else ''} {_category_path(categories.get(v.product.category_id), categories)}"
        score = _similarity(name, text)
        every.append((score, v))
        if score >= 0.25:
            scored.append((score, v))
    scored.sort(key=lambda pair: (-pair[0], pair[1].id))
    # Category: the one the closest items share, each weighted by how close it is.
    votes = defaultdict(float)
    for score, v in scored[:12]:
        if v.product.category_id in usable or not usable:
            votes[v.product.category_id] += score
    # A category whose own name is in what was typed counts too ("charger" points to Chargers).
    for category in categories.values():
        if (category.id in usable or not usable) and _similarity(category.name, name) >= 0.8:
            votes[category.id] += 0.75
    category_id = max(votes, key=votes.get) if votes else None
    # Brand: only one named in what was typed; never guessed from neighbours.
    typed = set(_words(name))
    brand = next((b for b in Brand.objects.filter(active=True) if _words(b.name) and set(_words(b.name)) <= typed), None)
    # The closest item in that category gives the price and stock levels to start from.
    same = sorted(((score, v) for score, v in every if v.product.category_id == category_id), key=lambda pair: (-pair[0], pair[1].id))
    closest = same[0][1] if same else None
    # Shelf: where that category's items are usually kept.
    shelves = Counter(v.preferred_location.shelf_id for v in variants.filter(product__category_id=category_id)
                      if getattr(v, "preferred_location", None) and v.preferred_location.shelf.active) if category_id else Counter()
    shelf = Shelf.objects.filter(pk=shelves.most_common(1)[0][0]).first() if shelves else None
    from apps.catalog.product_import import suggested_sku
    suggestion = {"category_id": category_id, "category": categories[category_id].name if category_id else "",
                  "brand_id": brand.id if brand else None, "brand": brand.name if brand else "",
                  "shelf": _shelf_row(shelf), "sku": suggested_sku(name, brand.name if brand else ""),
                  "selling_price": closest.selling_price if closest else None, "minimum_price": closest.minimum_price if closest else None,
                  "minimum_stock": closest.minimum_stock if closest else None, "target_stock": closest.target_stock if closest else None,
                  "like": f"{closest.product.name} {closest.name}".replace(" Standard", "") if closest else ""}
    # Equally close items: the ones in the suggested category first, always in the same order.
    close = sorted(scored, key=lambda pair: (-pair[0], pair[1].product.category_id != category_id, pair[1].id))
    similar = [{"variant_id": v.id, "name": v.product.name, "variant_name": v.name, "category": v.product.category.name,
                "barcode": v.barcode or "", "selling_price": v.selling_price, "score": round(score, 2)} for score, v in close[:5]]
    return {"suggestion": suggestion, "similar": similar}


def habit(variant=None):
    """How the shop usually receives: the document and payment of the item's last purchase, else of its last purchase
    of anything (as Receive stock does)."""
    from .api import last_purchase
    line = last_purchase(variant)[0] if variant else None
    last = line.receipt if line else StockReceipt.objects.exclude(document_status=StockReceipt.OPENING_BALANCE).order_by("-received_at", "-id").first()
    method = ""
    purchase = getattr(last, "purchase", None) if last else None
    if purchase:
        paid = purchase.payments.select_related("entry__account").first()
        from apps.accounting.supplier_settlement import _source
        method = _source(paid.entry) if paid else ""
    return {"document_status": last.document_status if last else StockReceipt.NO_DOCUMENT,
            "payment_method": method if method in ("CASH", "MPESA", "BANK", "OWNER") else ""}


def look_up(barcode, name="", variant_id=None):
    """The item with the barcode and its details; an item chosen by hand (``variant_id``, one recorded without a
    barcode) gives its details too; otherwise suggestions for the name typed."""
    from apps.catalog.barcodes import clean
    code = clean(barcode)
    if variant_id:
        chosen = ProductVariant.objects.select_related("product__category", "product__brand").filter(pk=variant_id, active=True).first()
        if chosen:
            return {"barcode": code, "found": details(chosen), "habit": habit(chosen)}
    from apps.catalog.barcodes import same_codes
    variant = (ProductVariant.objects.select_related("product__category", "product__brand").filter(barcode__in=same_codes(code)).first()
               if code else None)
    if variant:
        return {"barcode": code, "found": details(variant), "habit": habit(variant)}
    return {"barcode": code, "found": None, "habit": habit(), **suggest(name)}


def _money(value, field, label):
    try:
        number = Decimal(str(value if value not in (None, "") else 0))
    except InvalidOperation:
        raise ValidationError({field: f"Enter the {label} as a number."})
    if number < 0:
        raise ValidationError({field: f"The {label} cannot be below zero."})
    return number


@transaction.atomic
def receive(*, data, user):
    """Save the item's details (a new product, or the existing one, corrected), its barcode and shelf, and record the
    delivery. ``data``: barcode, variant_id (the item it is, or none for a new one), name, variant_name, category_id,
    brand_id or brand_name, sku, selling_price, minimum_price, minimum_stock, target_stock, shelf_id, quantity,
    unit_cost, opening, receipt (supplier_name, external_reference, document_status, payment, landed_costs),
    idempotency_key."""
    from apps.catalog.barcodes import clean, same_codes
    from apps.catalog.models import check_code_free, check_price_range
    from .services import complete_stock_receipt
    lock_business()
    key = str(data.get("idempotency_key") or "")
    if key:
        done = StockReceipt.objects.filter(idempotency_key=key).first()
        if done:
            line = done.lines.first()
            return done, line.variant if line else None
    code = clean(data.get("barcode"))
    # The same printed barcode read as UPC-A or EAN-13 belongs to one item only.
    twin = (ProductVariant.objects.filter(barcode__in=same_codes(code) - {code}).exclude(pk=data.get("variant_id") or None)
            .select_related("product").first() if code else None)
    if twin:
        raise ValidationError({"barcode": f"The barcode {code} is the same as {twin.barcode}, which already belongs to {twin.product.name}."})
    name = str(data.get("name") or "").strip()
    if not name:
        raise ValidationError({"name": "Enter the product's name."})
    category = Category.objects.filter(pk=data.get("category_id"), active=True).first()
    if not category:
        raise ValidationError({"category_id": "Choose the category."})
    usable = {c.id for c, _, _ in racked_categories()}
    if usable and category.id not in usable:
        raise ValidationError({"category_id": "Choose a category kept on one of your racks."})
    brand = None
    if data.get("brand_id"):
        brand = Brand.objects.filter(pk=data["brand_id"]).first()
    elif str(data.get("brand_name") or "").strip():
        wanted = str(data["brand_name"]).strip()
        brand = Brand.objects.filter(name__iexact=wanted).first() or Brand.objects.create(name=wanted)
    selling = _money(data.get("selling_price"), "selling_price", "selling price")
    if selling <= 0:
        raise ValidationError({"selling_price": "Enter the selling price."})
    lowest = _money(data.get("minimum_price"), "minimum_price", "lowest price")
    check_price_range(selling, lowest)
    levels = {f: _money(data.get(f), f, words) for f, words in (("minimum_stock", "minimum stock"), ("target_stock", "target stock"))}
    variant_name = str(data.get("variant_name") or "").strip() or "Standard"
    variant = None
    if data.get("variant_id"):
        variant = ProductVariant.objects.select_for_update().select_related("product").filter(pk=data["variant_id"], active=True).first()
        if not variant:
            raise ValidationError({"variant_id": "That item is no longer available."})
    if variant:
        product = variant.product
        if code and variant.barcode != code:
            check_code_free(None, code, exclude_pk=variant.pk)
        Product.objects.filter(pk=product.pk).update(name=name, category=category, brand=brand)
        old_price = variant.selling_price
        ProductVariant.objects.filter(pk=variant.pk).update(name=variant_name, selling_price=selling, minimum_price=lowest,
                                                            barcode=code or variant.barcode, **levels)
        variant.refresh_from_db()
        if old_price != selling:
            from apps.catalog.models import PriceHistory
            PriceHistory.objects.create(variant=variant, price=selling, changed_by=user)
    else:
        sku = str(data.get("sku") or "").strip()
        if not sku:
            from apps.catalog.product_import import suggested_sku
            sku = suggested_sku(name, brand.name if brand else "", variant_name)
        if not str(data.get("sku") or "").strip():
            base_sku, n = sku, 2
            while ProductVariant.objects.filter(sku=sku).exists():
                sku, n = f"{base_sku}-{n}", n + 1
        check_code_free(sku, code or None)
        base = slugify(name) or "product"
        slug, n = base, 2
        while Product.objects.filter(slug=slug).exists():
            slug, n = f"{base}-{n}", n + 1
        product = Product.objects.create(name=name, slug=slug, category=category, brand=brand, product_type=Product.STOCK_ITEM)
        variant = ProductVariant.objects.create(product=product, name=variant_name, sku=sku, barcode=code or None, selling_price=selling,
                                                minimum_price=lowest, **levels)
    shelf = Shelf.objects.filter(pk=data.get("shelf_id"), active=True).first() if data.get("shelf_id") else None
    if shelf:
        VariantPreferredLocation.objects.update_or_create(variant=variant, defaults={"shelf": shelf, "updated_by": user})
    if data.get("details_only"):
        # Confirmed details only (Receive several items): the delivery is recorded with the rest of the receipt.
        return None, variant
    quantity = _money(data.get("quantity"), "quantity", "quantity")
    if quantity <= 0:
        raise ValidationError({"quantity": "Enter how many arrived."})
    opening = bool(data.get("opening"))
    cost = data.get("unit_cost")
    line = {"variant_id": variant.pk, "received_quantity": str(quantity),
            "placements": [{"shelf_id": shelf.pk, "quantity": str(quantity)}] if shelf and not opening else []}
    if opening and cost in (None, "", 0, "0"):
        line["uncosted"] = True
    else:
        line["unit_cost"] = str(_money(cost, "unit_cost", "buying price"))
    extra = data.get("receipt") or {}
    receipt = complete_stock_receipt(
        supplier_name="" if opening else extra.get("supplier_name", ""), external_reference="" if opening else extra.get("external_reference", ""),
        notes="Stock already in the shop" if opening else "", lines=[line], user=user, idempotency_key=key or None,
        document_status=StockReceipt.OPENING_BALANCE if opening else (extra.get("document_status") or "SUPPLIER_DOCUMENT"),
        landed_costs=[] if opening else (extra.get("landed_costs") or []), payment=None if opening else (extra.get("payment") or None),
        require_documents=True)
    return receipt, variant


# The two endpoints: GET scan/?barcode=&name= and POST scan/receive/.
from rest_framework.decorators import api_view, permission_classes  # noqa: E402
from rest_framework.response import Response  # noqa: E402
from apps.core.permissions import HasLinTechPermission  # noqa: E402
from apps.tenancy.permissions import has_business_permission  # noqa: E402


@api_view(["GET"])
@permission_classes([HasLinTechPermission])
def scan_look_up(request):
    receives = has_business_permission(request.user, "inventory.add_stockreceipt")
    sells = has_business_permission(request.user, "commerce.add_sale")
    if not (receives or sells):
        return Response({"detail": "Selling or receiving permission required."}, status=403)
    if not receives:
        # Someone who only sells sees what the till shows: never buying prices, suppliers or suggestions for new items.
        body = look_up(request.query_params.get("barcode"))
        if body.get("found"):
            body["found"] = {k: v for k, v in body["found"].items() if k not in ("unit_cost", "supplier_name")}
        body.pop("habit", None)
        return Response({**body, "suggestion": None, "similar": []})
    return Response(look_up(request.query_params.get("barcode"), request.query_params.get("name", ""), request.query_params.get("variant")))


@api_view(["POST"])
@permission_classes([HasLinTechPermission])
def scan_receive(request):
    can = lambda perm: has_business_permission(request.user, perm)  # noqa: E731
    if not can("inventory.add_stockreceipt"):
        return Response({"detail": "Receiving permission required."}, status=403)
    new = not request.data.get("variant_id")
    if new and not (can("catalog.add_product") and can("catalog.add_productvariant")):
        return Response({"detail": "Adding products needs permission. Ask the owner to add it first."}, status=403)
    if not new and not (can("catalog.change_product") and can("catalog.change_productvariant")):
        return Response({"detail": "Changing product details needs permission."}, status=403)
    receipt, variant = receive(data=request.data, user=request.user)
    return Response({"receipt_id": receipt.id if receipt else None, "receipt_number": receipt.receipt_number if receipt else "", "variant_id": variant.id if variant else None,
                     "product_id": variant.product_id if variant else None}, status=201)
