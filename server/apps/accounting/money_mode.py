"""How the owner keeps the money of the parts of the business (shop, cyber, M-Pesa agency), chosen when the business
is set up and changeable in Settings.

- ONE_DRAWER: all the cash sits in one drawer. Every amount is still labelled with the part that brought it in, so the
  dashboard and the money check show what each part produced.
- SEPARATE_CASH: each part keeps its own cash drawer, counted on its own; the Lipa na M-Pesa till and the bank stay
  shared, with each part's share shown.

Either way the M-Pesa agency's cash and float are its money in operation: the business's stock for the agency, like
goods on the shelves, counted on the M-Pesa desk rather than in the cash book. The commission it earns is its profit
(as a charger bought at 100 and sold at 200 makes 100), and it counts as the M-Pesa part's contribution.

Whether the business is made of parts at all is the owner's answer too (``structure``): a salon that also sells hair
products is one business, while a cyber with a shop and an M-Pesa agency is several under one name. Only a business
with parts sees each part's contribution and shares its running costs between them. Profit is always the whole
business's: the parts' contributions add up to it. The owner may name each part ("Salon", "Spares").
"""
from contextlib import contextmanager
from contextvars import ContextVar

ONE_DRAWER, SEPARATE_CASH = "ONE_DRAWER", "SEPARATE_CASH"
MODES = {ONE_DRAWER: "One drawer for everything, each part's money labelled",
         SEPARATE_CASH: "A separate cash drawer for each part of the business"}
# The parts of the business, in order, with the tool that turns each on and how its money is named.
# A hotel's menu runs its shop part (the restaurant and bar) and its rooms its services part.
PARTS = [("SHOP", ("inventory", "menu"), "Shop", "Shop sales"), ("CYBER", ("services", "rooms"), "Cyber", "Cyber and services"),
         ("MPESA", ("mpesa",), "M-Pesa", "M-Pesa commission"), ("MKOPA", ("mkopa",), "M-KOPA", "M-KOPA commission")]
NAMES = {key: name for key, _, name, _ in PARTS}
MONEY_NAMES = {key: money for key, _, _, money in PARTS}


# While one read-only request builds a big page (the dashboard), the business it is for is read once and remembered,
# instead of loaded again by each of the hundred questions about its parts and names.
_remembered = ContextVar("remembered_organization", default=None)


@contextmanager
def remembering(organization):
    token = _remembered.set(organization)
    try:
        yield
    finally:
        _remembered.reset(token)


def _organization(organization=None):
    if organization is not None:
        return organization
    from apps.tenancy.context import organization_id
    from apps.tenancy.models import Organization
    pk = organization_id()
    remembered = _remembered.get()
    if remembered is not None and pk and remembered.pk == pk:
        return remembered
    return Organization.objects.filter(pk=pk).first() if pk else None


ONE_BUSINESS, WITH_PARTS = "SINGLE", "PARTS"
STRUCTURES = {ONE_BUSINESS: "One business", WITH_PARTS: "Several businesses under one name"}


def money_mode(organization=None):
    organization = _organization(organization)
    mode = ((organization.settings or {}) if organization else {}).get("money_mode")
    return mode if mode in MODES else ONE_DRAWER


def business_parts(organization=None):
    """The parts this business runs, from the tools it chose: ["SHOP", "CYBER", "MPESA"] or fewer."""
    organization = _organization(organization)
    if not organization:
        return ["SHOP"]
    from apps.tenancy.middleware import effective_modules
    enabled = effective_modules(organization)
    parts = [key for key, modules, _, _ in PARTS if enabled & set(modules)]
    return parts or ["SHOP"]


def separate_cash(organization=None):
    """Separate drawers only mean something for a business made of more than one part."""
    return money_mode(organization) == SEPARATE_CASH and has_parts(organization)


def structure(organization=None):
    """SINGLE or PARTS. Businesses that never answered keep what they had: parts when more than one part earns."""
    organization = _organization(organization)
    if not organization:
        return ONE_BUSINESS
    chosen = (organization.settings or {}).get("structure")
    if chosen in STRUCTURES:
        return chosen
    return WITH_PARTS if len(business_parts(organization)) > 1 else ONE_BUSINESS


def has_parts(organization=None):
    organization = _organization(organization)
    return structure(organization) == WITH_PARTS and len(business_parts(organization)) > 1


HOTEL_SECTORS = {"hotel", "hotel_rooms", "lodging"}


def default_name(key, sector=""):
    """A part's usual name. The services part is "Cyber" only for a cyber; any other business calls it "Services"."""
    if sector in HOTEL_SECTORS:
        return {"SHOP": "Restaurant & bar", "CYBER": "Rooms"}.get(key, NAMES[key])
    if key == "CYBER" and "cyber" not in (sector or ""):
        return "Services"
    return NAMES[key]


def part_names(organization=None):
    """{key: name} for every part, with the owner's own names where given."""
    organization = _organization(organization)
    own = ((organization.settings or {}) if organization else {}).get("part_names") or {}
    sector = organization.sector if organization else ""
    return {key: (str(own.get(key) or "").strip() or default_name(key, sector)) for key, _, _, _ in PARTS}


def money_names(organization=None):
    """How each part's money is named on the money check and dashboard: "Shop sales", or the owner's part name."""
    organization = _organization(organization)
    own = ((organization.settings or {}) if organization else {}).get("part_names") or {}
    return {key: (str(own.get(key) or "").strip() or money) for key, _, _, money in PARTS}


def parts_data(organization=None):
    """The parts this business runs, named, for the browser."""
    names = part_names(organization)
    return [{"key": key, "name": names[key]} for key in business_parts(organization)]
