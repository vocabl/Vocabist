"""Regional English: spelling variants and US/UK vocabulary differences.

A small curated reference, used to add a "Regional English" note to a word and to
choose the spelling shown for a user's English variant. Pure data and lookups.

Rules followed:
* Spelling variants are the SAME word ("colour" / "color"): kind "spelling".
* Vocabulary pairs are different words for the same thing that speakers of the other
  variety usually understand ("lift" / "elevator"): kind "vocabulary". They are labelled
  as regional preferences, not as errors.
* Canadian and Australian forms are given only where the usage is well established;
  otherwise the entry has no form for that variety and the app shows the US/UK note only.
* Nothing here is generated; extend the lists by review, with a source if in doubt.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

VARIANTS = ("american", "british", "canadian", "australian")
# Pronunciation recordings/IPA exist for US and UK only (words.phonetic_us / phonetic_uk).
ACCENT_FOR_VARIANT = {"american": "us", "british": "uk"}

# (american, british, canadian, australian, note)
SPELLING: List[tuple] = [
    ("color", "colour", "colour", "colour", None),
    ("favorite", "favourite", "favourite", "favourite", None),
    ("honor", "honour", "honour", "honour", None),
    ("humor", "humour", "humour", "humour", None),
    ("labor", "labour", "labour", "labour", None),
    ("neighbor", "neighbour", "neighbour", "neighbour", None),
    ("behavior", "behaviour", "behaviour", "behaviour", None),
    ("center", "centre", "centre", "centre", None),
    ("theater", "theatre", "theatre", "theatre", None),
    ("meter", "metre", "metre", "metre", "For the unit of length. A measuring device is a 'meter' everywhere."),
    ("liter", "litre", "litre", "litre", None),
    ("defense", "defence", "defence", "defence", None),
    ("offense", "offence", "offence", "offence", None),
    ("license", "licence", "licence", "licence",
     "Outside the US, 'licence' is the noun and 'license' the verb."),
    ("traveler", "traveller", "traveller", "traveller", None),
    ("canceled", "cancelled", "cancelled", "cancelled", None),
    ("jewelry", "jewellery", "jewellery", "jewellery", None),
    ("catalog", "catalogue", "catalogue", "catalogue", None),
    ("analyze", "analyse", "analyze", "analyse", None),
    ("organize", "organise", "organize", "organise", "British English also accepts 'organize' (Oxford spelling)."),
    ("realize", "realise", "realize", "realise", "British English also accepts 'realize' (Oxford spelling)."),
    ("apologize", "apologise", "apologize", "apologise", "British English also accepts 'apologize' (Oxford spelling)."),
    ("gray", "grey", "grey", "grey", None),
    ("tire", "tyre", "tire", "tyre", "For a wheel. 'Tire' as in 'become tired' is the same everywhere."),
    ("check", "cheque", "cheque", "cheque", "For the bank payment only."),
    ("aluminum", "aluminium", "aluminum", "aluminium", "Pronounced differently too: a-LOO-mi-num / al-yoo-MIN-ee-um."),
    ("program", "programme", "program", "program", "British English uses 'program' for computer programs."),
    ("pajamas", "pyjamas", "pyjamas", "pyjamas", None),
    ("mold", "mould", "mould", "mould", None),
    ("cozy", "cosy", "cozy", "cosy", None),
    ("skeptical", "sceptical", "skeptical", "sceptical", None),
    ("practice", "practise", "practise", "practise",
     "Outside the US, 'practise' is the verb and 'practice' the noun. In the US 'practice' is both."),
    ("curb", "kerb", "curb", "kerb", "For the edge of the pavement. 'Curb' (to limit) is the same everywhere."),
    ("mom", "mum", "mom", "mum", None),
    ("fiber", "fibre", "fibre", "fibre", None),
    ("tumor", "tumour", "tumour", "tumour", None),
    ("mustache", "moustache", "moustache", "moustache", None),
    ("maneuver", "manoeuvre", "manoeuvre", "manoeuvre", None),
    ("enrollment", "enrolment", "enrolment", "enrolment", None),
    ("pediatric", "paediatric", "pediatric", "paediatric", None),
    ("plow", "plough", "plow", "plough", None),
    ("dialog", "dialogue", "dialogue", "dialogue",
     "'Dialog' is used everywhere for a dialog box on a computer."),
]

# (american, british, note)
VOCABULARY: List[tuple] = [
    ("apartment", "flat", None),
    ("elevator", "lift", None),
    ("vacation", "holiday", "In the US, 'holiday' usually means a public holiday."),
    ("truck", "lorry", "'Truck' is also widely used in the UK."),
    ("sidewalk", "pavement", "In the US, 'pavement' means the road surface."),
    ("cookie", "biscuit", "In the US, a 'biscuit' is a soft bread roll."),
    ("fall", "autumn", "'Autumn' is also used in American English."),
    ("gas", "petrol", "Short for 'gasoline' in the US."),
    ("garbage", "rubbish", None),
    ("trash can", "bin", None),
    ("line", "queue", None),
    ("subway", "underground", "In London, usually 'the Tube'."),
    ("pants", "trousers", "In the UK, 'pants' usually means underwear."),
    ("french fries", "chips", None),
    ("chips", "crisps", "Thin, crunchy potato slices sold in bags."),
    ("cell phone", "mobile phone", None),
    ("zip code", "postcode", None),
    ("soccer", "football", "In the US, 'football' means American football."),
    ("movie", "film", "'Film' is also understood in the US."),
    ("eraser", "rubber", "In the US, 'rubber' can mean a condom."),
    ("diaper", "nappy", None),
    ("faucet", "tap", "'Tap' is also used in the US."),
    ("flashlight", "torch", None),
    ("parking lot", "car park", None),
    ("highway", "motorway", None),
    ("drugstore", "chemist's", "'Pharmacy' is understood everywhere."),
    ("check", "bill", "For a restaurant bill. 'Bill' is also used in the US."),
    ("mail", "post", None),
    ("round-trip ticket", "return ticket", None),
    ("one-way ticket", "single ticket", None),
    ("closet", "wardrobe", None),
    ("candy", "sweets", None),
    ("first floor", "ground floor", "The US 'second floor' is the UK 'first floor'."),
    ("hood", "bonnet", "Of a car."),
    ("trunk", "boot", "Of a car."),
    ("windshield", "windscreen", None),
    ("stroller", "pushchair", None),
    ("restroom", "toilet", "'Bathroom' is common in the US; 'loo' is informal British."),
    ("takeout", "takeaway", None),
    ("sneakers", "trainers", None),
    ("sweater", "jumper", "'Sweater' is also used in the UK."),
    ("period", "full stop", "The punctuation mark."),
    ("math", "maths", None),
    ("eggplant", "aubergine", None),
    ("zucchini", "courgette", None),
    ("cilantro", "coriander", "For the leaves."),
    ("appetizer", "starter", None),
    ("band-aid", "plaster", "'Band-Aid' is a brand name."),
    ("principal", "head teacher", "Of a school. 'Headmaster' / 'headmistress' are older British terms."),
    ("resume", "CV", "For a job application. In the US a 'CV' is a longer academic record."),
    ("schedule", "timetable", "For trains, buses and school lessons. 'Schedule' is also used in the UK."),
]

_BY_FORM: Dict[str, Dict[str, Any]] = {}


def _index() -> None:
    for us, uk, ca, au, note in SPELLING:
        entry = {"kind": "spelling", "forms": {"american": us, "british": uk, "canadian": ca, "australian": au},
                 "note": note}
        for f in {us, uk, ca, au}:
            _BY_FORM.setdefault(f.lower(), entry)
    for us, uk, note in VOCABULARY:
        entry = {"kind": "vocabulary", "forms": {"american": us, "british": uk}, "note": note}
        for f in (us, uk):
            # A spelling entry wins for the same form ("check" as cheque vs restaurant bill):
            # vocabulary entries are added under a separate key so both can be shown.
            _BY_FORM.setdefault(f"vocab:{f.lower()}", entry)


_index()


def regional_info(headword: Optional[str]) -> Optional[Dict[str, Any]]:
    """Regional notes for a headword, or None. Lists every matching entry (a word can have
    both a spelling variant and a vocabulary difference, e.g. 'check')."""
    if not headword:
        return None
    key = headword.strip().lower()
    entries = [e for e in (_BY_FORM.get(key), _BY_FORM.get(f"vocab:{key}")) if e]
    if not entries:
        return None
    return {"entries": [{**e, "forms": {k: v for k, v in e["forms"].items() if v}} for e in entries]}


def spelling_for(headword: str, variant: str) -> str:
    """Spelling of `headword` in `variant` (american/british/canadian/australian).
    International English and unknown words keep the headword as stored."""
    e = _BY_FORM.get((headword or "").strip().lower())
    if not e or e["kind"] != "spelling" or variant not in VARIANTS:
        return headword
    return e["forms"].get(variant) or headword


def accent_for(variant: str) -> Optional[str]:
    """Pronunciation recording to prefer, or None when there is no recording for that
    variety (international, Australian, Canadian: the user's own accent choice applies)."""
    return ACCENT_FOR_VARIANT.get(variant)


# --------------------------------------------------------------------------- recordings
def recording_accent(url: Optional[str]) -> Optional[str]:
    """'us' / 'uk' only when the dictionary source names the file that way
    (…-us.mp3 / …-uk.mp3); any other recording has no verified accent."""
    u = (url or "").lower().split("?")[0]
    if u.endswith("-us.mp3"):
        return "us"
    if u.endswith("-uk.mp3"):
        return "uk"
    return None


def classify_recordings(urls) -> Dict[str, Optional[str]]:
    """First US, first UK and first other recording. 'Other' (e.g. -au.mp3 or no suffix)
    is served as `url` and is never labelled with an accent."""
    out: Dict[str, Optional[str]] = {"us_url": None, "uk_url": None, "url": None}
    for u in urls:
        if not u:
            continue
        key = {"us": "us_url", "uk": "uk_url"}.get(recording_accent(u), "url")
        out[key] = out[key] or u
    return out
