"""Screen protectors entered, edited or imported as JSON: checked and shown first, then saved all together or not at all.

The code (the product's SKU) says which protector a row is. A code not yet there makes a new stock item with opening
stock; one already there is updated, and whatever the row leaves out (or gives as null or empty) stays as it is. Stock, prices and
photos are the product's own (catalog, inventory), changed through the same services as everywhere else, so the till, the
books and the history agree. A fit found by trying a protector on (confirmed, does_not_fit) is never changed here, and a
phone missing from the row is never taken off. The format is in docs/screen-protectors.md.
"""
import hashlib
import json
import re
from collections import Counter
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.text import slugify
from rest_framework.exceptions import ValidationError

from apps.catalog.models import Brand, Category, PriceHistory, ProductVariant
from apps.core.models import AuditLog
from apps.inventory.models import Shelf, StockBalance, StockLot, VariantPreferredLocation
from apps.tenancy.transactions import lock_business

from .models import PhoneModel, ProtectorCompatibility, ProtectorFitChange, ScreenProtector
from .phones import EITHER, brand_key, clean, compact, identify, normalized

MOST_ROWS, MOST_PHONES, LARGEST = 500, 600, Decimal("9999999")
ZERO = Decimal("0")
ADD = "add_quantity"  # this many more than there are now (2026-12-18, owner: sorting a mixed-up pile, counted as they are found)
TEXTS = {"name": 180, "brand": 120, "type": 80, "notch_style": 80, "storage_location": 120, "notes": 2000}
NUMBERS = {"buying_price": 2, "selling_price": 2, "quantity": 0, "low_stock_level": 0, ADD: 0}
KEYS = {"code", "compatibility", "is_active", *TEXTS, *NUMBERS}
NEEDED = {"name": "name", "quantity": "quantity", "buying_price": "buying price", "selling_price": "selling price"}
STATUSES = dict(ProtectorCompatibility.STATUSES)
FENCE = re.compile(r"^\s*```\w*\s*|\s*```\s*$")


def read(data):
    """The rows in what was pasted: JSON text, or already an object or a list."""
    if isinstance(data, str):
        try:
            data = json.loads(FENCE.sub("", data), parse_float=Decimal)
        except (ValueError, RecursionError) as error:
            where = f" (line {error.lineno}, column {error.colno})" if isinstance(error, json.JSONDecodeError) else ""
            raise ValidationError({"detail": f"This is not complete JSON{where}. Copy all of it, from the first bracket to the last."}) from error
    rows = data if isinstance(data, list) else [data]
    if not rows or not all(isinstance(row, dict) for row in rows):
        raise ValidationError({"detail": "Paste one protector in { } or a list of them in [ ]."})
    if len(rows) > MOST_ROWS:
        raise ValidationError({"detail": f"Import {MOST_ROWS} protectors or fewer at a time."})
    return rows


def known_brands():
    return {brand_key(brand): brand for brand in PhoneModel.objects.order_by().values_list("brand", flat=True).distinct()}


class Phones:
    """The phones there are, and those the rows add, so the same phone written two ways is one."""

    def __init__(self):
        self.known = known_brands()
        self.by_name, self.by_alias = {}, {}
        for phone in PhoneModel.objects.all():
            self.keep(phone)

    def keep(self, phone):
        self.by_name[phone.brand, phone.normalized_name] = phone
        for alias in phone.aliases:
            self.by_alias[phone.brand, compact(alias)] = phone

    def resolve(self, brand, name, aliases=()):
        """(phone, its new aliases). A phone not there yet comes back unsaved."""
        if EITHER.search(name):
            raise ValueError(f'"{name}" looks like more than one phone. Write each phone separately.')
        brand, name = identify(brand, name, self.known)
        key = normalized(brand, name)
        if not brand or not key or len(brand) > 60 or len(name) > 120:
            raise ValueError("A phone needs a brand and a model name." if not brand or not key else f'"{name[:40]}…" is too long for a phone name.')
        phone = self.by_name.get((brand, key)) or self.by_alias.get((brand, key))
        if not phone:
            phone = PhoneModel(brand=brand, name=name, normalized_name=key, aliases=[])
            self.known.setdefault(brand_key(brand), brand)
            self.keep(phone)
        new = []
        for alias in aliases:
            _, alias = identify(brand, alias, self.known)
            other = normalized(brand, alias)
            if not other or other == phone.normalized_name or other in map(compact, [*phone.aliases, *new]):
                continue
            taken = self.by_name.get((brand, other)) or self.by_alias.get((brand, other))
            if taken:
                raise ValueError(f'"{alias}" cannot be another name for {phone}: it is already {taken}.')
            self.by_alias[brand, other] = phone
            new.append(alias[:60])
        return phone, new


def _location(variant):
    preferred = VariantPreferredLocation.objects.filter(variant=variant, shelf__active=True).select_related("shelf").first()
    return (preferred.shelf.physical_label or preferred.shelf.code) if preferred else ""


def buying_prices(protectors):
    """{protector id: what its next units cost}: the latest delivery's price, or the one given here if that is newer."""
    lots = {lot.variant_id: lot for lot in StockLot.objects.filter(variant__in=[p.variant_id for p in protectors]).order_by("variant_id", "-received_at", "-pk").distinct("variant_id")}
    return {p.pk: _price(p, lots.get(p.variant_id)) for p in protectors}


def buying_price(protector):
    return buying_prices([protector])[protector.pk]


def _price(protector, lot):
    if protector.buying_price is not None and (not lot or protector.buying_price_at > lot.received_at):
        return protector.buying_price
    return lot.unit_cost if lot and lot.cost_status == StockLot.COSTED else protector.buying_price


def on_hand(variant):
    return StockBalance.objects.filter(lot__variant=variant).aggregate(q=Sum("quantity"))["q"] or ZERO


def _blank(value):
    return value is None or isinstance(value, str) and not value.strip()


class Row:
    """One protector: what it says, what it changes, and what is wrong with it."""

    def __init__(self, number, data, blank_clears):
        self.number, self.data, self.blank_clears = number, data, blank_clears
        self.errors, self.warnings, self.changes = [], [], []
        self.values, self.fits = {}, []
        self.protector = self.added = None
        self.code = clean(data.get("code")).upper() if isinstance(data.get("code"), (str, int)) and not isinstance(data.get("code"), bool) else ""

    @property
    def new(self):
        return self.protector is None

    def check(self, phones):
        if not self.code or len(self.code) > 64:
            self.errors.append('Give the code written on the packet, such as "SP-001".')
            return
        variant = ProductVariant.objects.select_related("product__brand").filter(sku__iexact=self.code).first()
        if variant:
            self.protector = ScreenProtector.objects.filter(variant=variant).first()
            if not self.protector:
                self.errors.append(f"The code {self.code} already belongs to {variant.product.name}, which is not a screen protector. Use another code; that product is not touched.")
                return
            self.protector.variant = variant
            self.code = variant.sku
        elif ProductVariant.objects.filter(barcode__iexact=self.code).exists():
            self.errors.append(f"{self.code} is already the barcode of another product. Use another code.")
            return
        unknown = sorted(str(key) for key in self.data if key not in KEYS)
        if unknown:
            self.warnings.append(f"Not understood and left out: {', '.join(unknown)[:200]}.")
        self.read_values()
        self.read_fits(phones)
        if self.new:
            for key, label in NEEDED.items():
                if _blank(self.data.get(key)) and not (key == "quantity" and self.added) or key == "name" and not self.values.get("name"):
                    self.errors.append(f"A new protector needs its {label}.")
        if not self.errors:
            self.compare()

    def read_values(self):
        for key, most in TEXTS.items():
            value = self.data.get(key)
            if value is None:
                continue
            if not isinstance(value, (str, int, Decimal)) or isinstance(value, bool):
                self.errors.append(f"{key} must be text.")
                continue
            value = str(value).strip() if key == "notes" else clean(value)
            if len(value) > most:
                self.errors.append(f"{key} is too long (at most {most} letters).")
            elif value or self.blank_clears and key not in ("name", "brand"):
                self.values[key] = value
        for key, places in NUMBERS.items():
            value = self.data.get(key)
            label = key.replace("_", " ")
            if _blank(value):
                if value is not None and self.blank_clears:  # a box emptied in the form: never taken as 0, nor passed over
                    self.errors.append(f"Enter the {label}. It cannot be left empty; type 0 if you mean zero.")
                continue
            try:
                if isinstance(value, (bool, list, dict)):
                    raise InvalidOperation
                number = Decimal(str(value).strip().replace(",", ""))
                if not number.is_finite():
                    raise InvalidOperation
            except InvalidOperation:
                self.errors.append(f"The {label} must be a number.")
                continue
            if number < 0 or number > LARGEST:
                self.errors.append(f"The {label} cannot be {'less than 0' if number < 0 else 'that large'}.")
            elif number != round(number, places):
                self.errors.append(f"The {label} must be a whole number." if not places else f"The {label} can have two decimals at most.")
            else:
                self.values[key] = round(number, places)
        self.added = self.values.pop(ADD, None)
        if self.added is not None:
            if not _blank(self.data.get("quantity")):
                self.errors.append("Give quantity (how many there are in all) or add_quantity (how many more), not both.")
            elif not self.added:
                self.errors.append("add_quantity must be 1 or more. Leave it out to add none.")
        active = self.data.get("is_active")
        if active is not None:
            if isinstance(active, bool):
                self.values["is_active"] = active
            else:
                self.errors.append("is_active must be true or false.")

    def read_fits(self, phones):
        groups = self.data.get("compatibility")
        if groups is None:
            return
        if not isinstance(groups, list):
            self.errors.append("compatibility must be a list.")
            return
        seen = {}
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("models"), list) or not isinstance(group.get("brand"), str):
                self.errors.append('Each part of compatibility needs a "brand" and a list of "models".')
                continue
            status = str(group.get("status") or "").strip().lower()
            if status not in STATUSES:
                self.errors.append(f'{clean(group["brand"])}: the status must be printed, unclear, confirmed or does_not_fit.')
                continue
            note = clean(group.get("note"))[:200]
            for model in group["models"]:
                brand, aliases = group["brand"], []
                if isinstance(model, dict):
                    brand, aliases = model.get("brand") or brand, model.get("aliases") or []
                    note_here, model = clean(model.get("note"))[:200] or note, model.get("name")
                else:
                    note_here = note
                if not isinstance(model, (str, int)) or isinstance(model, bool) or not isinstance(brand, str) or not isinstance(aliases, list) \
                        or not all(isinstance(alias, str) for alias in aliases):
                    self.errors.append(f'{clean(group["brand"])}: each model is a name, or {{"brand", "name", "aliases"}}.')
                    continue
                try:
                    phone, new_aliases = phones.resolve(brand, clean(model), aliases)
                except ValueError as error:
                    self.errors.append(str(error))
                    continue
                earlier = seen.get(id(phone))
                if earlier:
                    if earlier["status"] != status:
                        self.errors.append(f"{phone} is listed twice with a different status.")
                    earlier["aliases"] += new_aliases
                    continue
                seen[id(phone)] = fit = {"phone": phone, "aliases": new_aliases, "status": status, "note": note_here}
                self.fits.append(fit)
        if len(self.fits) > MOST_PHONES:
            self.errors.append(f"At most {MOST_PHONES} phones for one protector.")

    def now(self):
        """What is recorded at this moment, under the same names as the JSON."""
        if self.new:
            return {}
        variant, product = self.protector.variant, self.protector.variant.product
        return {"name": product.name, "brand": product.brand.name if product.brand else "", "type": self.protector.kind,
                "notch_style": self.protector.notch_style, "storage_location": self.protector.place or _location(variant), "notes": self.protector.notes,
                "buying_price": buying_price(self.protector), "selling_price": variant.selling_price, "quantity": on_hand(variant),
                "low_stock_level": variant.minimum_stock, "is_active": variant.active and product.active}

    def compare(self):
        now = self.now()
        if self.added:
            self.values["quantity"] = now.get("quantity", ZERO) + self.added
        for key, value in self.values.items():
            old = now.get(key)
            if self.new or old != value:
                self.changes.append({"field": key, "old": old, "new": value})
        changed = {change["field"] for change in self.changes}
        for key, label in (("quantity", "stock"), ("buying_price", "buying price"), ("selling_price", "selling price")):
            if key in changed and self.values[key] == 0:
                self.warnings.append(f"This sets the {label} to 0.")
        selling, buying = (self.values.get(key, now.get(key)) for key in ("selling_price", "buying_price"))
        if selling is not None and buying is not None and selling < buying and (self.new or changed & {"selling_price", "buying_price"}):
            self.warnings.append(f"The selling price ({selling:,.2f}) is below the buying price ({buying:,.2f}): each one sold is a loss.")
        if not self.new:
            variant = self.protector.variant
            if "quantity" in changed:
                less = now["quantity"] - self.values["quantity"]
                if not self.added:
                    self.warnings.append(f"Stock goes from {now['quantity']:,.0f} to {self.values['quantity']:,.0f}: the {abs(less):,.0f} "
                                         + ("missing are recorded as a loss." if less > 0 else "extra are added as found stock. For a new delivery, use Receive stock, so what you paid is recorded too."))
                if not self.values.get("is_active", now["is_active"]):
                    self.errors.append("It is deactivated, so its stock cannot change. Activate it first.")
            if "selling_price" in changed and variant.minimum_price > self.values["selling_price"]:
                self.warnings.append(f"The lowest price for bargaining ({variant.minimum_price:,.2f}) comes down to the new selling price.")
        rows = {} if self.new else {row.phone_model_id: row for row in self.protector.compatibility.all()}
        for fit in self.fits:
            row = rows.get(fit["phone"].pk) if fit["phone"].pk else None
            fit["row"] = row
            fit["action"] = ("new" if not row else "same" if row.status == fit["status"] and fit["note"] in ("", row.note)
                             else "kept" if row.status in ProtectorCompatibility.TESTED else "changed")

    def public(self):
        fits = Counter(fit.get("action") for fit in self.fits)
        action = "error" if self.errors else "new" if self.new else "updated" if self.changes or fits["new"] or fits["changed"] or any(f["aliases"] for f in self.fits) else "same"
        return {"number": self.number, "code": self.code, "name": self.values.get("name") or (self.protector.variant.product.name if self.protector else ""), "action": action,
                "errors": list(dict.fromkeys(self.errors)), "warnings": self.warnings, "added": str(self.added) if self.added else "",
                "changes": [{key: str(value) if isinstance(value, Decimal) else value for key, value in change.items()} for change in self.changes],
                "phones": {"new": fits["new"], "changed": fits["changed"], "same": fits["same"],
                           "kept": [f"{f['phone']} ({STATUSES[f['row'].status].lower()})" for f in self.fits if f.get("action") == "kept"],
                           "names": [{"phone": str(f["phone"]), "status": f["status"], "aliases": f["aliases"], "action": f.get("action", ""), "new_phone": f["phone"].pk is None} for f in self.fits]}}


def _category():
    """Screen protectors' own category, beside the phone accessories where the business has them."""
    found = Category.objects.filter(name__iexact="screen protectors").first()
    if found:
        return found
    parent = next((c for name in ("phone accessories", "mobile accessories", "accessories") if (c := Category.objects.filter(name__iexact=name, active=True).first())), None)
    name = "SCREEN PROTECTORS" if parent and parent.name.isupper() else "Screen protectors"
    slug, n = slugify(name), 1
    while Category.objects.filter(slug=slug).exists():
        n += 1
        slug = f"screen-protectors-{n}"
    return Category.objects.create(name=name, slug=slug, parent=parent)


def _brand(name):
    return (Brand.objects.filter(name__iexact=name).first() or Brand.objects.create(name=name)) if name else None


def _shelf(place):
    """The shop's own shelf when the place is one's code or label; any other words stay words."""
    if not place:
        return None
    found = [s for s in Shelf.objects.filter(active=True, is_virtual=False, zone__active=True, level__active=True, level__stack__active=True)
             if compact(place) in {compact(s.code), compact(s.physical_label)}]
    return found[0] if len(found) == 1 else None


def _create(row, user):
    from apps.inventory.services import create_product_with_opening_stock
    values = row.values
    _, variant = create_product_with_opening_stock(
        user=user,
        # Stock of the shop only: never shown or ordered online unless the owner decides so under Products.
        product_data={"name": values["name"], "category": _category(), "brand": _brand(values.get("brand")), "product_type": "STOCK_ITEM",
                      "ecommerce_visible": False, "online_orderable": False, "active": values.get("is_active", True)},
        variant_data={"name": "Standard", "sku": row.code, "selling_price": values["selling_price"], "minimum_stock": values.get("low_stock_level", ZERO),
                      "active": values.get("is_active", True)},
        preferred_shelf=_shelf(values.get("storage_location")), opening_quantity=values["quantity"], opening_unit_cost=values["buying_price"],
        opening_reference="SCREEN PROTECTORS")
    at = timezone.now()
    lot = StockLot.objects.filter(variant=variant).first()
    row.protector = ScreenProtector.objects.create(
        variant=variant, kind=values.get("type", ""), notch_style=values.get("notch_style", ""), place=values.get("storage_location", ""), notes=values.get("notes", ""),
        buying_price=values["buying_price"], buying_price_at=lot.received_at if lot else at)


def _update(row, user):
    from apps.inventory.purchase_returns import correct_lot_cost
    from apps.inventory.stock_check import record_difference
    protector, values = row.protector, {change["field"]: change["new"] for change in row.changes}
    variant = ProductVariant.objects.select_for_update().get(pk=protector.variant_id)
    product = variant.product
    if "name" in values:
        product.name = values["name"]
    if "brand" in values:
        product.brand = _brand(values["brand"])
    if "is_active" in values:
        product.active = variant.active = values["is_active"]
    if {"name", "brand", "is_active"} & set(values):
        product.save()
    if "low_stock_level" in values:
        variant.minimum_stock = values["low_stock_level"]
    if "selling_price" in values:
        old, variant.selling_price = variant.selling_price, values["selling_price"]
        variant.minimum_price = min(variant.minimum_price, variant.selling_price)
        PriceHistory.objects.create(variant=variant, price=variant.selling_price, changed_by=user)
        AuditLog.objects.create(action="PRICE_CHANGED", object_type="ProductVariant", object_id=str(variant.pk), user=user,
                                before={"price": str(old)}, after={"price": str(variant.selling_price)})
    variant.save()
    for key, field in (("type", "kind"), ("notch_style", "notch_style"), ("storage_location", "place"), ("notes", "notes")):
        if key in values:
            setattr(protector, field, values[key])
    price = values.get("buying_price")
    if price is not None:
        protector.buying_price, protector.buying_price_at = price, timezone.now()
    protector.save()
    if price:  # stock that came in without a buying price gets this one; stock with one keeps it
        for lot in StockLot.objects.filter(variant=variant, cost_status=StockLot.UNCOSTED, remaining_quantity__gt=0):
            correct_lot_cost(lot=lot, unit_cost=price, reason="Buying price given with the screen protector", user=user)
    if row.added:
        # More of what the business already owned, found while sorting: opening stock, like a new protector's, never a gain.
        from apps.inventory.services import add_opening_stock
        add_opening_stock(variant=variant, user=user, quantity=row.added, unit_cost=buying_price(protector) or ZERO, reference="SCREEN PROTECTORS", shelf=_shelf(protector.place))
    elif "quantity" in values:
        difference = values["quantity"] - on_hand(variant)
        if difference:
            # Extra ones cost what the latest did; with no price known they wait for one.
            cost = buying_price(protector) if difference > 0 else None
            made = record_difference(user=user, variant_id=variant.pk, quantity=difference, reason="Found stock" if difference > 0 else "Physical count variance",
                                     unit_cost=(cost or ZERO) if difference > 0 else None, note="Counted on the Screen protectors page")
            if difference > 0 and not cost:
                StockLot.objects.filter(pk__in=made[0].movements.values("lot_id")).update(cost_status=StockLot.UNCOSTED)


def _save_fits(row, user):
    for fit in row.fits:
        phone = fit["phone"]
        if fit["aliases"]:
            phone.aliases = [*phone.aliases, *(a for a in fit["aliases"] if a not in phone.aliases)]
        if phone.pk is None or fit["aliases"]:
            phone.save()
        old = fit.get("row")
        if fit["action"] in ("kept", "same"):
            continue
        before = old.status if old else ""
        if old:
            old.status, old.note = fit["status"], fit["note"] or old.note
            old.save()
        else:
            ProtectorCompatibility.objects.create(protector=row.protector, phone_model=phone, status=fit["status"], note=fit["note"])
        if before != fit["status"]:
            ProtectorFitChange.objects.create(protector=row.protector, phone_model=phone, kind=ProtectorFitChange.IMPORT, old_status=before, new_status=fit["status"], changed_by=user)


def _words(detail):
    if isinstance(detail, dict):
        detail = list(detail.values())
    return " ".join(_words(part) for part in detail) if isinstance(detail, (list, tuple)) else str(detail)


def import_protectors(data, user, commit=False, seen="", blank_clears=False):
    """Checks the rows and, on ``commit``, saves them all. ``seen`` is the checked result the person agreed to: if anything
    has changed since (an item sold, a price), nothing is saved and it has to be looked at again."""
    rows = [Row(n, row, blank_clears) for n, row in enumerate(read(data), 1)]
    with transaction.atomic():
        lock_business()
        phones = Phones()
        for row in rows:
            row.check(phones)
        for code, times in Counter(row.code for row in rows if row.code).items():
            if times > 1:
                for row in rows:
                    if row.code == code:
                        row.errors.append(f"{code} is there {times} times. Put them together in one.")
        same_list = hashlib.sha256(json.dumps([row.data for row in rows], sort_keys=True, default=str).encode()).hexdigest()
        adding = [row for row in rows if row.added and not row.new and not row.errors]
        before = AuditLog.objects.filter(action="SCREEN_PROTECTORS_SAVED", after__list=same_list).order_by("-created_at").first() if adding else None
        if before:
            adding[0].warnings.insert(0, f"This same list was already saved on {timezone.localtime(before.created_at):%-d %b %Y at %H:%M}. Saving it again adds the same protectors a second time.")
        public = [row.public() for row in rows]
        counts = Counter(row["action"] for row in public)
        result = {"rows": public, "summary": {key: counts[key] for key in ("new", "updated", "same", "error")}, "committed": False,
                  "new_phones": len({id(f["phone"]) for row in rows for f in row.fits if f["phone"].pk is None})}
        result["seen"] = hashlib.sha256(json.dumps(public, sort_keys=True, default=str).encode()).hexdigest()
        if not commit:
            return result
        if counts["error"]:
            raise ValidationError({"detail": "Nothing was saved. " + " ".join(f"{row['code'] or 'Row ' + str(row['number'])}: {row['errors'][0]}" for row in public if row["errors"])[:600]})
        if seen != result["seen"]:
            raise ValidationError({"detail": "Something changed since this was checked, so nothing was saved. Check it again.", "code": "changed"})
        for row in rows:
            created = row.new
            try:
                if created:
                    _create(row, user)
                elif row.changes:
                    _update(row, user)
                _save_fits(row, user)
            except (ValidationError, DjangoValidationError) as error:
                raise ValidationError({"detail": f"{row.code}: {_words(getattr(error, 'detail', None) or error.messages)} Nothing was saved."}) from error
            for public_row in public:
                if public_row["number"] == row.number:
                    public_row["id"] = row.protector.pk
        AuditLog.objects.create(action="SCREEN_PROTECTORS_SAVED", object_type="ScreenProtector", object_id=str(rows[0].protector.pk) if len(rows) == 1 else "", user=user,
                                after={**result["summary"], "codes": [row.code for row in rows][:200], "list": same_list})
        result["committed"] = True
        return result
