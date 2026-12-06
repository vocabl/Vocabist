"""User preferences: regional, display, learning and notification settings.

Pure (no I/O). Stored in one JSONB column, ``profiles.preferences`` (migration 011),
next to the existing profile fields. Fields that already have a column are NOT
duplicated here: the daily goal stays in ``profiles.daily_minutes``.

Country, interface language, explanation language and English variant are independent:
nothing here derives one from another.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# ISO 3166-1 alpha-2, all 249 officially assigned codes, plus XK (Kosovo, user-assigned
# but in common use, and supported by Unicode CLDR / Intl.DisplayNames).
ISO_COUNTRY_CODES = frozenset("""
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ
BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM
DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS
GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN
KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ
MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM
PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV
SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI
VN VU WF WS YE YT ZA ZM ZW
""".split())
COUNTRY_CODES = ISO_COUNTRY_CODES | {"XK"}

# Interface languages the app ships dictionaries for (coverage varies; see the app's
# src/i18n). English is complete and the fallback for every missing string.
INTERFACE_LOCALES = ("en", "es", "fr", "de", "pt", "it", "nl", "pl", "hi")
# Languages vocabulary explanations can be translated into (existing /translate).
# "en" means: explain in English (no translation).
EXPLANATION_LANGUAGES = ("en", "es", "fr", "de", "pt", "it", "nl", "pl", "hi", "ja", "zh", "ar")
LEARNING_LANGUAGES = ("en",)
ENGLISH_VARIANTS = ("international", "american", "british", "australian", "canadian")
LEARNING_GOALS = (
    "everyday", "speaking", "professional", "study_abroad", "academic",
    "reading", "writing", "proficiency_test", "career",
)
DAILY_MINUTES = (5, 10, 15, 20, 30)   # 30 kept for existing profiles that chose it
TIME_FORMATS = ("auto", "12h", "24h")
DATE_FORMATS = ("auto", "dmy", "mdy", "ymd")
WEEK_STARTS = ("auto", "monday", "sunday", "saturday")
APPEARANCES = ("system", "light", "dark")
DIFFICULTIES = ("gentle", "balanced", "challenging")
TIMEZONE_MODES = ("device", "manual")
NOTIFICATION_PERMISSION = ("unknown", "granted", "denied")

# Onboarding "reason" values (stored as display strings; see server.REASON_CHOICES)
# -> learning goal, for existing users. "Competitive exams" is a legacy label.
REASON_TO_GOAL = {
    "school": "academic", "english test": "proficiency_test", "competitive exams": "proficiency_test",
    "ielts": "proficiency_test", "toefl": "proficiency_test", "sat": "proficiency_test", "gre": "proficiency_test",
    "study abroad": "study_abroad", "career": "career", "everyday english": "everyday",
    "academic english": "academic",
}
# Learning goal -> reason value the existing profile/onboarding code understands.
GOAL_TO_REASON = {
    "everyday": "Everyday English", "speaking": "Everyday English", "professional": "Career",
    "study_abroad": "Study abroad", "academic": "Academic English", "reading": "Everyday English",
    "writing": "Academic English", "proficiency_test": "English test", "career": "Career",
}

_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_ZONE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-]*(?:/[A-Za-z0-9_+\-]+){0,2}$")


class PreferenceError(ValueError):
    def __init__(self, field: str, message: str):
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


def defaults() -> Dict[str, Any]:
    """Defaults for a user who has not chosen anything. International English, no dialect
    implied by country; English interface; the device decides the time zone."""
    return {
        "country_code": None,
        "interface_locale": "en",
        "learning_language": "en",
        "explanation_language": "en",
        "english_variant": "international",
        "timezone": None,              # last IANA zone used (device or manual)
        "timezone_mode": "device",
        "timezone_updated_at": None,
        "time_format": "auto",
        "date_format": "auto",
        "week_start": "auto",
        "appearance": "system",
        "difficulty": "balanced",
        "learning_goals": [],
        "notifications": {
            "daily_reminder": False,
            "review_reminder": False,
            "streak_reminder": False,
            "reminder_time": "19:00",
            "permission": "unknown",
        },
        "regional_confirmed": False,   # the user confirmed country/English/time zone
        "onboarding_version": None,
    }


def valid_timezone(name: Any) -> bool:
    if not isinstance(name, str) or len(name) > 64 or not _ZONE_NAME.match(name):
        return False
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False


def _choice(field: str, value: Any, allowed) -> Any:
    if value not in allowed:
        raise PreferenceError(field, f"must be one of {', '.join(map(str, allowed))}")
    return value


def validate_patch(patch: Dict[str, Any]) -> Dict[str, Any]:
    """Validate a partial update. Unknown keys are rejected (no free-form storage)."""
    if not isinstance(patch, dict):
        raise PreferenceError("preferences", "must be an object")
    out: Dict[str, Any] = {}
    for key, value in patch.items():
        if key == "country_code":
            if value is None:
                out[key] = None
            else:
                code = str(value).upper()
                if code not in COUNTRY_CODES:
                    raise PreferenceError(key, "must be an ISO 3166-1 alpha-2 code")
                out[key] = code
        elif key == "interface_locale":
            out[key] = _choice(key, value, INTERFACE_LOCALES)
        elif key == "explanation_language":
            out[key] = _choice(key, value, EXPLANATION_LANGUAGES)
        elif key == "learning_language":
            out[key] = _choice(key, value, LEARNING_LANGUAGES)
        elif key == "english_variant":
            out[key] = _choice(key, value, ENGLISH_VARIANTS)
        elif key == "timezone":
            if value is not None and not valid_timezone(value):
                raise PreferenceError(key, "must be an IANA time zone such as Europe/London")
            out[key] = value
        elif key == "timezone_mode":
            out[key] = _choice(key, value, TIMEZONE_MODES)
        elif key == "time_format":
            out[key] = _choice(key, value, TIME_FORMATS)
        elif key == "date_format":
            out[key] = _choice(key, value, DATE_FORMATS)
        elif key == "week_start":
            out[key] = _choice(key, value, WEEK_STARTS)
        elif key == "appearance":
            out[key] = _choice(key, value, APPEARANCES)
        elif key == "difficulty":
            out[key] = _choice(key, value, DIFFICULTIES)
        elif key == "learning_goals":
            if not isinstance(value, list) or len(value) > len(LEARNING_GOALS):
                raise PreferenceError(key, "must be a list of goals")
            goals: List[str] = []
            for g in value:
                _choice(key, g, LEARNING_GOALS)
                if g not in goals:
                    goals.append(g)
            out[key] = goals
        elif key == "notifications":
            if not isinstance(value, dict):
                raise PreferenceError(key, "must be an object")
            n: Dict[str, Any] = {}
            for nk, nv in value.items():
                if nk in ("daily_reminder", "review_reminder", "streak_reminder"):
                    if not isinstance(nv, bool):
                        raise PreferenceError(f"notifications.{nk}", "must be true or false")
                    n[nk] = nv
                elif nk == "reminder_time":
                    if not isinstance(nv, str) or not _TIME.match(nv):
                        raise PreferenceError("notifications.reminder_time", "must be HH:MM (24-hour)")
                    n[nk] = nv
                elif nk == "permission":
                    n[nk] = _choice("notifications.permission", nv, NOTIFICATION_PERMISSION)
                else:
                    raise PreferenceError(f"notifications.{nk}", "unknown setting")
            out[key] = n
        elif key == "regional_confirmed":
            if not isinstance(value, bool):
                raise PreferenceError(key, "must be true or false")
            out[key] = value
        elif key == "onboarding_version":
            if value is not None and (not isinstance(value, int) or not 0 < value < 1000):
                raise PreferenceError(key, "must be a small integer")
            out[key] = value
        else:
            raise PreferenceError(key, "unknown preference")
    if out.get("timezone_mode") == "manual" and "timezone" in out and out["timezone"] is None:
        raise PreferenceError("timezone", "a manual time zone needs a zone")
    return out


def merged(stored: Optional[Dict[str, Any]], patch: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Defaults <- stored <- patch. Nested notifications are merged key by key. Values that
    are no longer valid (for example a removed option) fall back to the default."""
    base = defaults()
    for src in (stored or {}, patch or {}):
        for k, v in src.items():
            if k not in base:
                continue
            if k == "notifications" and isinstance(v, dict):
                base[k] = {**base[k], **{nk: nv for nk, nv in v.items() if nk in base[k]}}
            else:
                base[k] = v
    try:
        validate_patch({k: v for k, v in base.items() if k != "timezone_updated_at"})
    except PreferenceError as e:
        base[e.field.split(".")[0]] = defaults()[e.field.split(".")[0]]
    return base


def needs_regional_setup(prefs: Dict[str, Any]) -> bool:
    """Existing users (and anyone who skipped it) get a short, optional confirmation."""
    return not prefs.get("regional_confirmed")


def goals_from_reason(reason: Optional[str]) -> List[str]:
    g = REASON_TO_GOAL.get((reason or "").lower())
    return [g] if g else []


def reason_from_goals(goals: List[str]) -> str:
    for g in goals or []:
        if g in GOAL_TO_REASON:
            return GOAL_TO_REASON[g]
    return "Everyday English"


# ---------------------------------------------------------------------------
# Which clock decides the learning day
# ---------------------------------------------------------------------------


def learning_clock(
    prefs: Dict[str, Any],
    request_tz: Optional[str],
    request_offset: Any,
) -> Tuple[str, Optional[str], Any, str]:
    """Decide the clock for this request.

    Returns (source, zone_name, offset, label_hint) where source is:
      "manual"  the user chose a zone in Settings; it applies on every device.
      "device"  the device's IANA zone sent with this request.
      "stored"  no usable zone in the request; the last known zone is used.
      "offset"  only a UTC offset is known (older apps).
      "utc"     nothing at all is known.
    The caller turns (zone_name, offset) into a LocalTZ with daily_plan.resolve_tz.
    """
    stored_zone = prefs.get("timezone") if valid_timezone(prefs.get("timezone")) else None
    if prefs.get("timezone_mode") == "manual" and stored_zone:
        return "manual", stored_zone, None, stored_zone
    if valid_timezone(request_tz):
        return "device", request_tz, request_offset, request_tz
    if stored_zone:
        return "stored", stored_zone, None, stored_zone
    if request_offset is not None:
        return "offset", None, request_offset, "offset"
    return "utc", None, None, "UTC"


def device_zone_update(prefs: Dict[str, Any], request_tz: Optional[str], now: datetime) -> Optional[Dict[str, Any]]:
    """In device mode, remember a new device zone (travel, DST rules, first use).
    Returns the patch to store, or None when nothing changed."""
    if prefs.get("timezone_mode") == "manual" or not valid_timezone(request_tz):
        return None
    if prefs.get("timezone") == request_tz:
        return None
    return {"timezone": request_tz, "timezone_updated_at": now.astimezone(timezone.utc).isoformat()}
