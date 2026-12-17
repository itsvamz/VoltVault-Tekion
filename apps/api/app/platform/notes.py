"""Names typed inside technician notes (FULL_PLAN step 12). On with STRIP_NOTE_NAMES=on.

apc.strip_pii already drops the customer fields of a record. A note is free text, so a name in it
is found in two ways:

- it is one of the names in the record's own customer fields; or
- it follows words that introduce a person ("Mr", "spoke with", "customer", "tech").

A word with a digit is never a name, so part numbers, VINs and fault codes stay. So do car makes,
tools and workshop words. Email addresses go, and phone numbers that follow "call" or "phone".
A name with nothing around it to show that it is one can remain: this lowers the risk, it does
not remove it.
"""

import re

MARK = "[name]"
NOTE_KEYS = ("note", "comment", "concern", "complaint", "remark", "correction", "cause", "description")

# Words that can follow a cue without being a person.
KEEP = set("""
 ac acura aps audi auto autel avg aviloo battery bev bmw bolt bms bmw buick cadillac capacity car cell cells charge charged charger check checked chevrolet chevy chrysler
 complaint concern concerned confirmed contactor coolant customer customers data dealer dealership declined diagnostic dodge drive electric equinox ev evs fca fdrs fiat fisker ford
 gds genesis gm gmc gds health high honda hummer hv hyundai hybrid id inspection ioniq jaguar jeep kds kia kona kwh lariat leaf leafspy level lexus lightning lincoln link lucid lyriq
 mach maxisys mazda mdi measured mercedes midtronics mini mitsubishi module motor mustang niro nissan no none note oem order pack parts performed polestar porsche pro range ram
 recall recommend replaced replacement report reported reports requested requests ro rivian said says scan service shop silverado smart soc soh software spy state stated states subaru
 system taycan technician tekion tesla test tested tester the this toyota tsb update updated vehicle volkswagen volt voltage volvo vw warranty work
 january february march april may june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec
 monday tuesday wednesday thursday friday saturday sunday mon tue wed thu fri sat sun today tomorrow yesterday
 a an and are at back be been before call called can for from has he her him his if in is it its new not of on or our out per she that their them they to was we were when will with
 advised approved asked authorized brought came complains did does dropped informed left needs noted picked please reports returned states thinks waiting wants was
""".split())

WORD = r"(?:[A-Z]['’])?(?:Mc|Mac)?[A-Z][a-z]+(?:['’-][A-Z]?[a-z]+)*"
CAPS = r"[A-Z]{2,}(?:['’-][A-Z]+)*"
INITIAL = r"[A-Z]\."
EDGE = r"(?![\w-])"
# Always about a person, so a note typed in capitals counts too.
TITLE = r"(?i:mr|mrs|ms|miss|dr)"
STRONG = r"(?i:spoke (?:with|to)|talked (?:with|to)|(?:customer|owner|driver|buyer)(?:'s)? name(?: is)?|signed(?: by)?|attn)"
WEAK = r"(?i:customer|owner|driver|buyer|technician|tech|advisor|adviser|manager|foreman|wife|husband|son|daughter|called|contacted|emailed|texted|informed|advised|told|per|by|for)"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"(?i)(\b(?:phone|ph|call(?:ed)?|cell|mobile|tel|text)\b[^\d\n]{0,20})\(?\d{3}\)?[-. ]?\d{3}[-. ]?\d{4}(?![\w-])")


def _cue(cue, word):
    part = rf"(?:{word}|{INITIAL})"
    return re.compile(rf"(?<![\w-])({cue}[.:,]?\s+)({part}(?:\s+{part}){{0,2}})(?![\w-])")


ANY = rf"(?:{WORD}|{CAPS})"
CUES = ((_cue(TITLE, ANY), 1), (_cue(STRONG, ANY), 0), (_cue(WEAK, WORD), 0))


def _after_cue(m, sure):
    """Take the words after the cue up to the first one that is not a name. The first `sure`
    words are names whatever they are: "Mr Ford" is a person, "Ford" alone may be the car."""
    words = re.split(r"(\s+)", m.group(2))
    n = 2 * sure
    while n < len(words) and words[n].strip(".").lower() not in KEEP:
        n += 2
    if n == 0 or all(re.fullmatch(INITIAL, w) for w in words[:n:2]):
        return m.group(0)
    return m.group(1) + MARK + "".join(words[n - 1:] if n <= len(words) else [])


def is_note(key):
    return any(k in key for k in NOTE_KEYS)


def names_in(value, is_pii_key, inside=False):
    """The names in a record's customer fields, longest first."""
    found = set()
    if isinstance(value, dict):
        for k, v in value.items():
            key = re.sub(r"[^a-z]", "", str(k).lower())
            if isinstance(v, (dict, list)):
                found |= names_in(v, is_pii_key, inside or is_pii_key(k))
            elif isinstance(v, str) and (key.endswith("name") and (inside or is_pii_key(k)) or key in ("customer", "buyer", "cobuyer", "owner", "contact")):
                found.add(" ".join(v.split()))
    elif isinstance(value, list):
        for v in value:
            found |= names_in(v, is_pii_key, inside)
    return {n for n in found if re.search(r"[^\W\d_]{2}", n)}


def clean(note, names=()):
    """The note without the names of people."""
    note = PHONE.sub(r"\1[phone]", EMAIL.sub("[email]", note))
    for name in sorted(names, key=len, reverse=True):
        parts = [p for p in re.split(r"[\s,]+", name) if re.fullmatch(r"[^\W\d_][^\W\d_.'’-]*(?:[.'’-][^\W\d_]*)*", p)]
        if len(parts) > 1:
            for order in (parts, parts[::-1], [parts[0], parts[-1]], [parts[-1], parts[0]]):
                note = re.sub(r"(?<![\w-])" + r",?\s+".join(map(re.escape, order)) + EDGE, MARK, note, flags=re.I)
        for p in parts:
            if p.lower() not in KEEP:
                note = re.sub(rf"(?<![\w-])(?:{re.escape(p.capitalize())}|{re.escape(p if p[0].isupper() else p.capitalize())}|{re.escape(p.upper())}){EDGE}", MARK, note)
    for cue, sure in CUES:
        note = cue.sub(lambda m, sure=sure: _after_cue(m, sure), note)
    return re.sub(rf"{re.escape(MARK)}(?:\s+{re.escape(MARK)})+", MARK, note)
