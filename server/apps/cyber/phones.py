"""Phone names as people write them, for the screen protectors: one spelling for each phone, and the search.

A phone is a brand and a model. Case, spaces, hyphens, slashes and other signs never matter, except "+", which is
another phone ("Spark 40 Pro+"). "4G" and "5G" are part of the name: the two versions are different phones.
"""
import re
import unicodedata
from difflib import SequenceMatcher

# The brands as written, and other ways each is written. The names before a "/" in speech (Galaxy, iPhone) count too.
BRANDS = {
    "Samsung": ["samsung", "samsung galaxy", "galaxy"], "Apple": ["apple", "iphone", "apple iphone"], "Tecno": ["tecno", "tecno mobile"],
    "Infinix": ["infinix"], "itel": ["itel"], "Xiaomi": ["xiaomi", "mi"], "Redmi": ["redmi", "xiaomi redmi"], "Poco": ["poco", "xiaomi poco", "pocophone"],
    "Oppo": ["oppo"], "Realme": ["realme"], "OnePlus": ["oneplus", "one plus"], "Vivo": ["vivo"], "iQOO": ["iqoo", "vivo iqoo"],
    "Huawei": ["huawei"], "Honor": ["honor", "huawei honor"], "Nokia": ["nokia"], "Motorola": ["motorola", "moto"], "Google": ["google"],
    "Lenovo": ["lenovo"], "Sony": ["sony"], "LG": ["lg"], "ZTE": ["zte"], "Safaricom": ["safaricom"], "Nothing": ["nothing"],
}
# A brand sold under another's name: typing Xiaomi also finds Redmi and Poco. Typing Redmi finds Redmi only: a Redmi 14
# and a Xiaomi 14 are different phones.
UNDER = {"Redmi": "Xiaomi", "Poco": "Xiaomi", "iQOO": "Vivo", "Honor": "Huawei"}
EITHER = re.compile(r"\w\s*/\s*\w")


def compact(text):
    """"Spark-8C" → "spark8c"; "Pro+" → "proplus"."""
    text = unicodedata.normalize("NFKD", str(text or "")).casefold().replace("+", "plus")
    return "".join(c for c in text if c.isalnum() and not unicodedata.combining(c))


def clean(text):
    return " ".join(str(text or "").split())


WRITTEN = {compact(way): brand for brand, ways in BRANDS.items() for way in ways}
WIDEST = max(len(way.split()) for ways in BRANDS.values() for way in ways)


def _leading_brand(words, known):
    """(brand, the words after it) when the words begin with a brand's name, the longest one; else (None, words)."""
    for size in range(min(WIDEST, len(words)), 0, -1):
        brand = known.get(compact("".join(words[:size])))
        if brand:
            return brand, words[size:]
    return None, words


def identify(brand, name, known=None):
    """The one way a phone is kept: ("Infinix Hot", "10 Play") → ("Infinix", "Hot 10 Play"), ("Xiaomi", "Redmi Note 11E") →
    ("Redmi", "Note 11E"), ("samsung", "Galaxy A03s") → ("Samsung", "A03s"). ``known``: the business's own brands too."""
    known = {**(known or {}), **WRITTEN}
    words = clean(name).split()
    own, series = _leading_brand(clean(brand).split(), known)
    if not own:
        own, series = clean(brand), []
    words = [*series, *words]
    while True:  # the brand said again in the name, or the brand sold under it
        inner, rest = _leading_brand(words, known)
        if not inner or not rest or inner != own and UNDER.get(inner) != own:
            break
        own, words = inner, rest
    if own == "Apple" and words and (words[0][0].isdigit() or compact(words[0]) in {"x", "xr", "xs", "se", "air"}):
        words = ["iPhone", *words]
    return own, " ".join(words)


def normalized(brand, name):
    key = compact(name)
    return key.removeprefix("iphone") or key if brand == "Apple" else key


def brand_key(brand):
    return compact(brand)


def understand(text, known=None):
    """What was typed as (brand or None, the model without signs): "tecno spark 8c", "spark8c", "a15 samsung", "tecnospark8c"."""
    known = {**(known or {}), **WRITTEN}
    words = re.findall(r"[^\s/\-_,.()]+", clean(text))
    brand, rest = _leading_brand(words, known)
    if not brand:
        for at in range(1, len(words)):  # said after the model
            found, after = _leading_brand(words[at:], known)
            if found:
                brand, rest = found, [*words[:at], *after]
                break
    if not brand and words:  # run together; short names ("mi", "lg") only count as words of their own
        whole = compact("".join(words))
        for way in sorted((w for w in known if len(w) >= 4), key=len, reverse=True):
            if whole.startswith(way) and len(whole) > len(way):
                brand, rest = known[way], [whole[len(way):]]
                break
    if brand:
        brand, name = identify(brand, " ".join(rest), known) if rest else (brand, "")
        return brand, normalized(brand, name)
    return None, compact("".join(words))


def same_brand(asked, brand):
    return asked is None or asked == brand or UNDER.get(brand) == asked


EXACT, BEGINS, INSIDE = 0, 1, 2


def match(key, phone):
    """How well a phone answers what was typed: EXACT (its name or another name of it), BEGINS, INSIDE at a word, or None."""
    own = phone.normalized_name
    others = [compact(alias) for alias in phone.aliases]
    if key == own or key in others:
        return EXACT
    if own.startswith(key) or any(alias.startswith(key) for alias in others):
        return BEGINS
    words = re.findall(r"[^\s/\-_,.()]+", phone.name)
    if any(compact("".join(words[at:])).startswith(key) for at in range(1, len(words))):
        return INSIDE
    return None


def _natural(name):
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.casefold()) for part in re.findall(r"\d+|\D+", name)]


def find(text, phones, known=None):
    """[(phone, how it matches)], the exact ones first, then by name. Never one of another brand than the one typed."""
    brand, key = understand(text, known)
    if not key and not brand:
        return []
    found = []
    for phone in phones:
        if not same_brand(brand, phone.brand):
            continue
        how = match(key, phone) if key else BEGINS
        if how is None and not brand and len(key) >= 3 and compact(phone.brand).startswith(key):
            how = BEGINS  # the brand still being typed
        if how is not None:
            found.append((phone, how))
    return sorted(found, key=lambda row: (row[1], brand is not None and row[0].brand != brand, _natural(row[0].name), row[0].brand.casefold()))


def similar(text, phones, known=None, most=6):
    """Phones with a name close to what was typed, the closest first: suggestions to look at, never fits."""
    brand, key = understand(text, known)
    if not key:
        return []
    scored = []
    for phone in phones:
        if same_brand(brand, phone.brand):
            score = max(SequenceMatcher(None, key, name).ratio() for name in [phone.normalized_name, *map(compact, phone.aliases)])
            if score >= 0.6:
                scored.append((-score, _natural(phone.name), phone))
    return [phone for *_, phone in sorted(scored, key=lambda row: row[:2])[:most]]
