from __future__ import annotations
from uuid import uuid4
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, JSONResponse
from fastapi import Query
from googleapiclient.discovery import build
from google_auth_oauthlib.flow import Flow
from google.oauth2 import id_token
from traceback import format_exc  # ✅ Add this at the top of your file
from google.auth.transport import requests
from openai import OpenAI
from datetime import date, datetime, timezone, timedelta
#from pytz import timezone  # ✅ correct for "America/Chicago"
from fastapi import Query
from googleapiclient.errors import HttpError
import smtplib
from email.mime.text import MIMEText
from zoneinfo import ZoneInfo  # Python 3.9+
#from backend.glamify_knowledge import GLAMIFY_KNOWLEDGE
import os
from datetime import time
import json
import re
import dateutil
from dotenv import load_dotenv
load_dotenv()
from redis_client import redis_client
from google.oauth2.service_account import Credentials
#from glamify_knowledge import GLAMIFY_KNOWLEDGE
import pytz
central = pytz.timezone("America/Chicago")
from fastapi import Form
from fastapi.responses import PlainTextResponse
from twilio.twiml.messaging_response import MessagingResponse
from dateutil.parser import parse as parse_datetime
from datetime import datetime, timedelta
from fastapi import Request 
from google.auth.transport.requests import Request as GoogleRequest 
from fastapi import Response  
import asyncio
import calendar
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, EmailStr, Field
from googleapiclient.errors import HttpError
import logging
import inspect
from fastapi.responses import JSONResponse
from zoneinfo import ZoneInfo
from typing import Optional
from traceback import format_exc
import base64
from typing import Tuple, Optional
from typing import Literal,Dict,Any
import os, re, ssl, smtplib
from email.utils import formataddr
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from email.header import Header
from email.headerregistry import Address
from email import policy
import itertools
import time as pytime       
        
UTC = ZoneInfo("UTC")

client = OpenAI()

# --- Brand / OpenAI (unchanged if you use GPT in flows) ---
BRAND = "Whisker VetCare"
client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

router = APIRouter()

# --- Email settings (keep if you send confirmations) ---
EMAIL_HOST = os.getenv("EMAIL_HOST")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", 587))
EMAIL_USER = os.getenv("EMAIL_USER")
EMAIL_PASS = os.getenv("EMAIL_PASS")
EMAIL_FROM = os.getenv("EMAIL_FROM")

SUBJECT = "tara@raysoftai.com"

# --- Google Calendar via Service Account (no OAuth flow needed) ---
SCOPES = ["https://www.googleapis.com/auth/calendar"]

# Option A: file path mounted in the container/host
GOOGLE_SA_FILE = "service_account.json"

# Option B: base64-encoded key in env (useful on Vercel/GitHub Actions)
GOOGLE_SA_KEY_BASE64 = os.getenv("GOOGLE_SA_KEY_BASE64")

import redis.asyncio as redis  # <-- use the async version
redis_client = redis.from_url(os.getenv("REDIS_URL"))


def _load_sa_credentials():
    if GOOGLE_SA_KEY_BASE64:
        import base64, json, tempfile
        data = base64.b64decode(GOOGLE_SA_KEY_BASE64)
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".json")
        tmp.write(data); tmp.flush()
        return Credentials.from_service_account_file(tmp.name, scopes=SCOPES)
    # fallback to file path
    creds = Credentials.from_service_account_file(GOOGLE_SA_FILE, scopes=SCOPES)
    return creds

def get_calendar_service():
    creds = _load_sa_credentials()
    # cache_discovery=False avoids writing a discovery cache in serverless envs
    # return build("calendar", "v3", credentials=creds, cache_discovery=False)
    return build("calendar", "v3", credentials=creds.with_subject(SUBJECT), cache_discovery=False)



# --- Clinic calendar IDs (shared to the service account with "Make changes") ---
ANITA_CALENDAR_ID   = os.getenv("ANITA_CALENDAR_ID")    # e.g. c_0508...@group.calendar.google.com
REBECCA_CALENDAR_ID = os.getenv("REBECCA_CALENDAR_ID")  # e.g. c_fbae...@group.calendar.google.com

VET_IDS = {
    "anita": ANITA_CALENDAR_ID,
    "rebecca": REBECCA_CALENDAR_ID,
}

# Timezone you use for slots/events
TZ = "America/Chicago"

import re

_EMOJI_FALLBACK = "🗓️"

# ---- Species detection ----
_SPECIES_PATTERNS = {
    "dog": r"\b(dog|canine|puppy|pup)\b",
    "cat": r"\b(cat|feline|kitten|kitty)\b",
}
_SPECIES_PATTERNS_RE = {k: re.compile(v, re.I) for k, v in _SPECIES_PATTERNS.items()}

_SPECIES_EMOJI = {
    "dog": "🐶",
    "cat": "🐱",
    "mixed": "🐾",  # if both species words appear
}

# ---- Service to Emoji (ensure every detected key has an emoji) ----
_SERVICE_EMOJI = {
    "vaccines": "💉",
    "wellness": "🩺",
    "dental":   "🦷",
    "surgery":  "🩻",   # or 🏥
    "spayneuter":"🩻",   # treat as surgery
    "followup": "❤️‍🩹",
    "diagnose": "🔬",
    "groom":    "✂️",
    "chip":     "📎",
    "parasite": "🪲",
    "urgent":   "⛑️",
    "sick":     "❤️‍🩹",  # pick a vibe you like (🤒 also works)
    "consult":  "🩺",
}

# strip any leading emoji so we don’t double-tag on save
_LEADING_EMOJI_RE = re.compile(
    r"^\s*([\U0001F300-\U0001FAFF]|\ufe0f|\u200d|\u2764\uFE0F|\u2642\uFE0F|\u2640\uFE0F|\u2695\uFE0F|\u26A1)+\s*"
)

# ---- Compiled service patterns (keep only this dict) ----
_SERVICE_PATTERNS = {
    "urgent":     re.compile(r"\b(urgent|emerg(ency|ent)|asap|immediate)\b", re.I),
    "vaccines":   re.compile(r"\b(vax{1,2}|vaccines?|shots?|rabies|distemper|parvo|bordetella|lepto|fvrcp)\b", re.I),
    "wellness":   re.compile(r"\b(check[- ]?up|well(ness)?[- ]?exam|annual|physical)\b", re.I),
    "dental":     re.compile(r"\b(dent(al)?( check| clean| cleaning)?|teeth|tooth|tartar|prophy|scale)\b", re.I),
    "spayneuter": re.compile(r"\b(spay|neuter|desex|de[- ]?sex|steril(ize|isation|ization)?)\b", re.I),
    "surgery":    re.compile(r"\b(surgery|surgical)\b", re.I),
    "sick":       re.compile(r"\b(sick|vomit(ing)?|diarrhea|ear (infection|issue|pain)|itch(ing)?|cough|letharg(y|ic))\b", re.I),
    "diagnose":   re.compile(r"\b(x[- ]?ray|radiograph|ultra(sound)?|blood[- ]?work|cbc|chem(istry)?|lab(s)?)\b", re.I),
    "parasite":   re.compile(r"\b(flea|tick|heart[- ]?worm|de[- ]?worm(ing)?|worm(s)?)\b", re.I),
    "groom":      re.compile(r"\b(groom(ing)?|nail(s)?( trim| clipping)?|anal glands?)\b", re.I),
    "chip":       re.compile(r"\b(micro[- ]?chip|chip(ping)?)\b", re.I),
    "followup":   re.compile(r"\b(follow[- ]?up|re[- ]?check|suture|stitch removal)\b", re.I),
    "consult":    re.compile(r"\bconsult(ation)?\b", re.I),
}

# Human-facing labels (used for email/title text)
_SERVICE_LABEL = {
    "urgent":     "urgent visit",
    "vaccines":   "vaccinations",
    "wellness":   "wellness exam",
    "dental":     "dental cleaning",
    "spayneuter": "spay/neuter consult",
    "surgery":    "surgery consult",
    "sick":       "sick visit",
    "diagnose":   "diagnostics",
    "parasite":   "parasite prevention/treatment",
    "groom":      "grooming / nails",
    "chip":       "microchipping",
    "followup":   "follow-up visit",
    "consult":    "exam/consult",
}
# Valid service keys (e.g., "wellness", "vaccines", ...)
SERVICE_KEYS = list(_SERVICE_LABEL.keys())

# calendar_parser.py
from redis_client import redis_client

print("🔧 redis_client type:", type(redis_client))
try:
    print("🔧 decode_responses flag:",
          redis_client.connection_pool.connection_kwargs.get("decode_responses"))
except Exception as e:
    print("🔧 couldn't read decode flag:", e)
print("🔧 redis_client id:", id(redis_client))



def service_label_emoji(key: str | None) -> tuple[str | None, str]:
    """Return (label, emoji) for a service key, using backend maps."""
    if not key:
        return None, _EMOJI_FALLBACK
    k = key.strip().lower()
    return _SERVICE_LABEL.get(k), _SERVICE_EMOJI.get(k, _EMOJI_FALLBACK)


def _service_from_text(lower_input: str) -> str | None:
    """
    Returns a human-friendly service label or None.
    Assumes `lower_input` is already lowercased.
    Priority matters: the first matching category is returned.
    """
    if not lower_input:
        return None
    order = [
        "urgent",
        "vaccines",
        "wellness",
        "dental",
        "spayneuter",
        "surgery",
        "sick",
        "diagnose",
        "parasite",
        "groom",
        "chip",
        "followup",
        "consult",
    ]
    for key in order:
        if _SERVICE_PATTERNS[key].search(lower_input):
            return _SERVICE_LABEL[key]
    return None

def add_emoji(summary: str) -> str:
    """
    Prefixes the summary with species + service emoji, using compiled patterns.
    """
    if not summary:
        return _EMOJI_FALLBACK + " "

    text = summary.strip()
    text = _LEADING_EMOJI_RE.sub("", text)  # strip any leading emoji
    lower = text.lower()

    # --- Species (compiled) ---
    found_dog = bool(_SPECIES_PATTERNS_RE["dog"].search(lower))
    found_cat = bool(_SPECIES_PATTERNS_RE["cat"].search(lower))
    if found_dog and found_cat:
        species_emoji = _SPECIES_EMOJI["mixed"]
    elif found_dog:
        species_emoji = _SPECIES_EMOJI["dog"]
    elif found_cat:
        species_emoji = _SPECIES_EMOJI["cat"]
    else:
        species_emoji = ""

    # --- Service (compiled; first match wins) ---
    service_order = [
        "urgent","vaccines","wellness","dental",
        "spayneuter","surgery","sick","diagnose",
        "groom","chip","followup","parasite","consult",
    ]
    service_emoji = None
    for key in service_order:
        pat = _SERVICE_PATTERNS.get(key)
        if pat and pat.search(lower):
            service_emoji = _SERVICE_EMOJI.get(key, _EMOJI_FALLBACK)
            break
    if not service_emoji:
        service_emoji = _EMOJI_FALLBACK

    prefix = (species_emoji + service_emoji).strip()
    if not prefix:
        prefix = _EMOJI_FALLBACK
    return f"{prefix} {text}"

def pick_color(summary: str) -> str:
    """
    Assign a Google Calendar colorId ("1"-"11") based on keywords.
    Fallback: "8" (teal).
    """
    if not summary:
        return "8"
    t = summary.lower()

    # Vaccines / preventive -> green
    if any(w in t for w in ["vax", "vaccine", "vaccin", "shots", "rabies", "distemper", "bordetella", "lepto", "fvrcp", "dapp"]):
        return "2"

    # Wellness / checkup -> cyan
    if any(w in t for w in ["wellness", "checkup", "check-up", "annual", "physical"]):
        return "7"

    # Dental -> yellow
    if any(w in t for w in ["dental", "tooth", "teeth", "tartar", "cleaning", "prophy", "scale"]):
        return "5"

    # Spay/Neuter/Surgery -> red
    if any(w in t for w in ["surgery", "surgical", "spay", "neuter", "pre-op", "post-op"]):
        return "11"

    # Sick / follow-up -> purple
    if any(w in t for w in ["follow", "suture", "stitch", "removal", "recheck", "sick", "vomit", "diarrhea", "cough", "itch", "ear "]):
        return "9"

    # Diagnostics -> gray
    if any(w in t for w in ["x-ray", "xray", "ultrasound", "bloodwork", "cbc", "chem", "lab"]):
        return "10"

    # Urgent -> orange
    if any(w in t for w in ["urgent", "emergency", "asap", "immediate"]):
        return "4"

    # Parasite -> green-ish (re-use 2) or pick another; here keep teal fallback
    return "8"
# Valid service keys (e.g., "wellness", "vaccines", ...)
SERVICE_KEYS = list(_SERVICE_LABEL.keys())

def service_label_emoji(key: str | None) -> tuple[str | None, str]:
    """Return (label, emoji) for a service key, using backend maps."""
    if not key:
        return None, _EMOJI_FALLBACK
    k = key.strip().lower()
    return _SERVICE_LABEL.get(k), _SERVICE_EMOJI.get(k, _EMOJI_FALLBACK)



def _rfc3339(s: str) -> datetime | None:
    """Parse RFC3339/ISO datetime string to aware datetime."""
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=ZoneInfo("UTC"))
    except Exception:
        return None

# --- 2) Helpers used below (put near top of file) ---
# add this once near the top of your module (utilities area)
def _safe_log(msg: str):
    """
    Print a string safely even if the console encoding is ASCII.
    Non-ASCII chars are escaped like '\\u2728' instead of crashing.
    """
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "backslashreplace").decode("ascii"))



def _ensure_iso_with_tz(dt_str: str, tz_name: str) -> str:
    """
    Accepts 'YYYY-MM-DDTHH:MM[:SS][±HH:MM]' or with 'Z' or naive.
    Returns ISO with an explicit offset in the clinic timezone.
    """
    s = (dt_str or "").strip()
    if not s:
        raise ValueError("Empty date/time")
    # Normalize Z
    s = s.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except Exception as e:
        raise ValueError(f"Invalid datetime: {dt_str}") from e

    tz = ZoneInfo(tz_name)
    if dt.tzinfo is None:
        # treat naive as local clinic time
        dt = dt.replace(tzinfo=tz)
    # represent in local timezone
    return dt.astimezone(tz).isoformat()

def _looks_like_cancel(parsed: dict) -> bool:
    return ("summary" in parsed) and (("start" not in parsed) or ("end" not in parsed))

@router.get("/calendar/status")
async def calendar_status():
    ok = bool(VET_IDS.get("anita")) and bool(VET_IDS.get("rebecca"))
    return {"connected": ok, "mode": "service-account"}


def _parse_google_iso(s: str) -> datetime:
    # Google often returns "Z" for UTC; Python's fromisoformat needs "+00:00"
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)

async def get_free_slots_from_service(
    service_api,
    stylist: str,
    date_str: str,
    duration_minutes: int = 60,
    max_days: int = 14,
    max_slots: int = 3,
):
    try:
        cal_id = _require_cal_id(stylist or "rebecca")

        now_central = datetime.now(tz=CENTRAL)

        # Normalize base_date → Central TZ
        if len(date_str) == 10:  # "YYYY-MM-DD"
            d = date.fromisoformat(date_str)
            base_date = datetime(d.year, d.month, d.day, tzinfo=CENTRAL)
        else:
            dt = datetime.fromisoformat(date_str)
            base_date = dt.astimezone(CENTRAL) if dt.tzinfo else dt.replace(tzinfo=CENTRAL)

        free_slots = []

        for day_offset in range(max_days):
            if len(free_slots) >= max_slots:
                break

            day = base_date + timedelta(days=day_offset)
            start_of_day = day.replace(hour=10, minute=0, second=0, microsecond=0)
            end_of_day   = day.replace(hour=18, minute=0, second=0, microsecond=0)
            is_today     = (day.date() == now_central.date())

            # Build candidate blocks (duration-based; easy to switch to 30-min later)
            candidate = []
            t = start_of_day
            while t + timedelta(minutes=duration_minutes) <= end_of_day:
                end_t = t + timedelta(minutes=duration_minutes)
                if not (is_today and t <= now_central):
                    candidate.append((t, end_t))
                t += timedelta(minutes=duration_minutes)

            if not candidate:
                continue

            # FreeBusy query window = clinic hours
            body = {
                "timeMin": start_of_day.astimezone(UTC).isoformat(),
                "timeMax": end_of_day.astimezone(UTC).isoformat(),
                "timeZone": "America/Chicago",
                "items": [{"id": cal_id}],
            }

            fb = service_api.freebusy().query(body=body).execute()
            busy_raw = fb.get("calendars", {}).get(cal_id, {}).get("busy", [])

            busy_utc = []
            for b in busy_raw:
                #bs = _parse_rfc3339(b["start"]).astimezone(UTC)
                bs =_rfc3339(b["start"]).astimezone(UTC)
                #be = _parse_rfc3339(b["end"]).astimezone(UTC)
                be = _rfc3339(b["end"]).astimezone(UTC)
                busy_utc.append((bs, be))

            def is_free(s_c: datetime, e_c: datetime) -> bool:
                su, eu = s_c.astimezone(UTC), e_c.astimezone(UTC)
                # overlap if start < b_end and end > b_start
                return all(not (su < be and eu > bs) for bs, be in busy_utc)

            for s_c, e_c in candidate:
                if is_free(s_c, e_c):
                    free_slots.append({"start": s_c.isoformat(), "end": e_c.isoformat()})
                    if len(free_slots) >= max_slots:
                        break

        return free_slots

    except HttpError as e:
        print("Google API error:", e)
        return []
    except Exception as e:
        print("Error in get_free_slots_from_service:", e)
        return []

VETCARE_KNOWLEDGE = """
You are Whisker VetCare's booking assistant for a veterinary clinic.
You ONLY help users book or cancel **veterinary** appointments (wellness exams, vaccinations, dental cleanings, spay/neuter,
sick visits, diagnostics, surgery consults, microchipping, etc.).

Return JSON ONLY. No extra commentary.
If the request is not veterinary-related (e.g., salon/beauty, dentist, driving school, therapy, etc.), return the error JSON.
If **date or time** is missing, return the error JSON asking for them.
"""

def _normalize_vet(val: str | None) -> str:
    v = (val or "").strip().lower()
    if v=="all":
        return "all"
    if v in ("anita", "dr anita", "dr. anita"):
        return "anita"
    # accept common typo for Rebecca
    return "rebecca" if v in ("rebecca", "rebbeca", "dr rebecca", "dr. rebecca") else "rebecca"

def _require_cal_id(vet: str) -> str:
    cal_id = VET_IDS.get(vet)
    if not cal_id:
        raise RuntimeError(f"Calendar ID missing for vet '{vet}'. Set env ANITA_CALENDAR_ID / REBECCA_CALENDAR_ID.")
    return cal_id

CENTRAL = ZoneInfo("America/Chicago")
CLINIC_OPEN  = time(9, 0)
CLINIC_CLOSE = time(18, 0)  # exclusive end (last start time must end before this)

def _clamp_to_hours(t: time | None) -> str | None:
    if t is None:
        return None
    if t < CLINIC_OPEN:
        return CLINIC_OPEN.strftime("%H:%M")
    if t >= CLINIC_CLOSE:
        # push to last feasible start inside hours (e.g., 17:00 for 60-min appt)
        return (datetime.combine(date.today(), CLINIC_CLOSE) - timedelta(hours=1)).time().strftime("%H:%M")
    return t.strftime("%H:%M")

def try_parse_date(input_str: str) -> tuple[str | None, str | None]:
    """
    Returns (YYYY-MM-DD, HH:MM) in America/Chicago or (date, None) if only a date is inferred.
    Recognizes quick phrases, weekdays, 'after 2pm', and general natural language via dateutil.
    Times are clamped to clinic hours 10:00–18:00.
    """
    if not input_str:
        return None, None

    s = input_str.strip().lower().rstrip(".?!")
    now = datetime.now(CENTRAL)
    today = now.date()

    # --- Quick phrases ---
    if s in {"asap", "first available", "soonest"}:
        return today.strftime("%Y-%m-%d"), None
    if s == "today":
        return today.strftime("%Y-%m-%d"), None
    if s == "tomorrow":
        return (today + timedelta(days=1)).strftime("%Y-%m-%d"), None
    if s in {"day after tomorrow", "dat"}:
        return (today + timedelta(days=2)).strftime("%Y-%m-%d"), None
    if s in {"this weekend", "weekend"}:
        # Saturday of this week (if Sunday, returns next Saturday)
        days_ahead = (5 - now.weekday()) % 7
        sat = today + timedelta(days=days_ahead)
        return sat.strftime("%Y-%m-%d"), None
    if s == "next weekend":
        days_ahead = ((5 - now.weekday()) % 7) + 7
        sat = today + timedelta(days=days_ahead)
        return sat.strftime("%Y-%m-%d"), None

    # --- Fuzzy time words (aligned to clinic hours) ---
    time_hint: str | None = None
    if "morning" in s:
        time_hint = "10:00"   # clinic opens
    elif "afternoon" in s:
        time_hint = "14:00"
    elif "evening" in s or "tonight" in s:
        time_hint = "17:00"
    elif "noon" in s:
        time_hint = "12:00"
    elif "midnight" in s:     # clamp up to opening
        time_hint = "10:00"
    elif "night" in s:
        time_hint = "17:00"

    # --- "after 2pm" style (treat as a suggested start time today) ---
    m = re.search(r"\bafter\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", s)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2) or 0)
        period = m.group(3)
        if period == "pm" and hour < 12:
            hour += 12
        elif period == "am" and hour == 12:
            hour = 0
        hhmm = _clamp_to_hours(time(hour, minute))
        return today.strftime("%Y-%m-%d"), hhmm

    # --- Weekday phrases (this/next Monday, etc.) ---
    wd = re.search(r"\b(this|next)?\s*(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", s)
    if wd:
        prefix = wd.group(1) or "this"
        day_name = wd.group(2).capitalize()
        weekday_target = list(calendar.day_name).index(day_name)
        weekday_today = now.weekday()

        if prefix == "this":
            days_ahead = (weekday_target - weekday_today) % 7
        else:  # "next"
            days_ahead = ((weekday_target - weekday_today + 7) % 7) or 7

        result_date = today + timedelta(days=days_ahead)
        return result_date.strftime("%Y-%m-%d"), time_hint

    # --- Fallback NLP parser (dateutil.parser.parse or similar) ---
    try:
        dt = parse_datetime(s, fuzzy=True)  # make sure this comes from dateutil.parser
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=CENTRAL)
        else:
            dt = dt.astimezone(CENTRAL)

        parsed_date = dt.strftime("%Y-%m-%d")

        # Prefer explicit clock from parse; else use time_hint; else None
        if dt.hour or dt.minute:
            hhmm = _clamp_to_hours(dt.timetz().replace(tzinfo=None))
            return parsed_date, hhmm
        return parsed_date, time_hint
    except Exception:
        return None, None

# --- Keyword helpers (Twilio-style normalization) ---
STOP_KEYWORDS  = {"stop", "stopall", "unsubscribe", "cancel", "end", "quit"}
START_KEYWORDS = {"start", "yes", "unstop"}
HELP_KEYWORDS  = {"help", "info"}

_norm = lambda s: re.sub(r"[^a-z0-9]+", "", (s or "").lower())

def is_stop_keyword(msg: str) -> bool:
    s = _norm(msg)
    return s in {k.replace(" ", "") for k in STOP_KEYWORDS}

def is_start_keyword(msg: str) -> bool:
    s = _norm(msg)
    return s in {k.replace(" ", "") for k in START_KEYWORDS}

def is_help_keyword(msg: str) -> bool:
    s = _norm(msg)
    return s in {k.replace(" ", "") for k in HELP_KEYWORDS}

def _xml(resp: MessagingResponse) -> Response:
    return Response(content=str(resp), media_type="application/xml")

def _b2s(v):
    if v is None: return None
    try:
        return v.decode("utf-8") if isinstance(v, (bytes, bytearray)) else str(v)
    except Exception:
        return None

# optional: brand scoping if you serve multiple numbers
def _blocked_key(user_id: str, brand: str | None = None) -> str:
    return f"sms:blocked:{brand}:{user_id}" if brand else f"sms:blocked:{user_id}"

async def _is_blocked_sms(user_id: str, brand: str | None = None) -> bool:
    flagged = await redis_client.get(_blocked_key(user_id, brand))
    return bool(_b2s(flagged))

async def _set_blocked_sms(user_id: str, blocked: bool, brand: str | None = None):
    key = _blocked_key(user_id, brand)
    if blocked:
        await redis_client.set(key, "1")
    else:
        await redis_client.delete(key)

async def _ratelimit_ok(user_id: str, max_per_min: int = 30, brand: str | None = None) -> bool:
    bucket = int(time.time() // 60)
    key = f"sms:rl:{brand}:{user_id}:{bucket}" if brand else f"sms:rl:{user_id}:{bucket}"
    pipe = redis_client.pipeline()
    pipe.incr(key)
    pipe.expire(key, 90)
    count, _ = await pipe.execute()
    return count <= max_per_min

@router.post("/sms")
async def sms_webhook(
    Body: str = Form(...),
    From: str = Form(...),
    MessageSid: str = Form(None),
):
    """
    Twilio SMS webhook → returns TwiML (application/xml).
    Respects STOP/START, rate-limits, and ignores duplicate MessageSid deliveries.
    """
    resp = MessagingResponse()

    try:
        incoming = (Body or "").strip()
        user_id = (From or "").strip()  # in E.164, e.g. +19725551234

        if not incoming or not user_id:
            resp.message("⚠️ Missing message or sender.")
            return _xml(resp)

        # --- Idempotency: ignore duplicate delivery of same MessageSid ---
        if MessageSid:
            sid_key = f"sms:seen:{MessageSid}"
            if await redis_client.get(sid_key):
                # Duplicate webhook; no reply to avoid double texts
                return _xml(resp)
            # mark seen for 24h
            await redis_client.setex(sid_key, 24 * 3600, "1")

        # --- STOP/START/HELP (do NOT rate-limit these) ---
        if is_stop_keyword(incoming):
            await _set_blocked_sms(user_id, True, brand="whisker")
            # Let Twilio send its own STOP confirmation; avoid double-reply:
            return _xml(resp)

        if is_start_keyword(incoming):
            await _set_blocked_sms(user_id, False, brand="whisker")
            # Twilio sends a START confirmation; optionally send a welcome back:
            # resp.message("You’re opted back in. How can I help with your pet’s appointment? 🐾")
            return _xml(resp)

        if is_help_keyword(incoming):
            resp.message("Whisker VetCare: Reply STOP to opt out, START to opt in. How can I help with your pet’s appointment? 🐾")
            return _xml(resp)

        # --- Respect block list ---
        if await _is_blocked_sms(user_id, brand="whisker"):
            # (Optional) soft reminder; Twilio may block delivery anyway
            # resp.message("You're opted out. Reply START to receive messages again.")
            return _xml(resp)

        # --- Rate-limit normal traffic ---
        if not await _ratelimit_ok(user_id, max_per_min=20, brand="whisker"):
            # Keep this terse to avoid loops
            # resp.message("⏳ Please wait a moment and try again.")
            return _xml(resp)

        # --- Hand off to your assistant ---
        reply_text = await process_with_tara(incoming, user_id)
        if reply_text:
            resp.message(reply_text)

    except Exception as e:
        print(f"❌ Error in /sms (MessageSid={MessageSid}): {e}")
        resp.message("⚠️ Something went wrong. Please try again later.")

    return _xml(resp)


def _rfc3339(s: str) -> datetime | None:
    """Parse '2025-05-01T14:00:00-05:00' or '...Z' safely to aware datetime."""
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=CENTRAL)
    except Exception:
        return None

async def find_user_appointments(
    user_id: str,
    *,
    brand: str = "whisker",         # namespace to avoid cross-brand collisions
    include_legacy: bool = True,    # also check old keys if present
    upcoming_only: bool = True,     # filter past appointments out
    limit: int = 100,               # cap result size
) -> list[dict]:
    """
    Returns a merged, de-duplicated list of appointment JSONs for this user:
      - appointments:{brand}:{user_id}
      - appointments:{brand}:{email}
    Also (optionally) checks legacy keys without {brand}.

    Each item is expected to be a JSON object with at least: summary, start, end, event_id (or id), vet.
    Tolerates malformed payloads and bytes.
    """
    # Resolve email (both namespaced and legacy mapping)
    email = None
    email_raw = await redis_client.get(f"user-email:{brand}:{user_id}")
    if not email_raw and include_legacy:
        email_raw = await redis_client.get(f"user-email:{user_id}")
    email = _b2s(email_raw)

    keys = [f"appointments:{brand}:{user_id}"]
    if include_legacy:
        keys.append(f"appointments:{user_id}")  # legacy

    if email:
        email_key = f"appointments:{brand}:{email.lower()}"
        keys.append(email_key)
        if include_legacy:
            keys.append(f"appointments:{email.lower()}")  # legacy

    items: list[dict] = []
    seen: set[tuple] = set()

    for key in keys:
        try:
            raw_list = await redis_client.lrange(key, 0, -1)
        except Exception as e:
            print(f"⚠️ Redis lrange error on {key}: {e}")
            continue

        for raw in raw_list or []:
            s = _b2s(raw)
            if not s:
                continue
            try:
                obj = json.loads(s)
            except json.JSONDecodeError:
                print(f"⚠️ Skipping malformed appointment in {key}: {s[:120]}...")
                continue

            # Build a stable dedupe key: prefer (event_id, vet), else (id, vet), else (summary, start, vet)
            eid = obj.get("event_id") or obj.get("id")
            k = (eid, obj.get("vet")) if eid else (obj.get("summary"), obj.get("start"), obj.get("vet"))
            if k in seen:
                continue
            seen.add(k)

            items.append(obj)

    # Optional: filter to upcoming only (using 'end' if present, else 'start')
    if upcoming_only:
        now = datetime.now(tz=CENTRAL)
        filtered = []
        for it in items:
            end_dt = _rfc3339(it.get("end")) or _rfc3339(it.get("start"))
            if not end_dt or end_dt >= now:
                filtered.append(it)
        items = filtered

    # Sort by start datetime asc if present
    def _sort_key(it: dict):
        dt = _rfc3339(it.get("start"))
        return dt or datetime.max.replace(tzinfo=CENTRAL)

    items.sort(key=_sort_key)

    if limit and len(items) > limit:
        items = items[:limit]

    return items

# ✅ Reset helpers (place them here, above `process_with_tara`)
# ======================================================
# RESET HELPERS (doctor-first, but clears legacy keys too)
# ======================================================
# ---------- Unified state clearing + appointment index helpers (drop-in) ----------

# 1) Define all key groups in one place (suffixes only; we append :{user_id})
KEY_GROUPS = {
    "booking": [
        "awaiting-book-doctor",
        "awaiting-book-service-date",
        "booking-doctor",
        "booking-service",
        "booking-date",
        "booking-slot-options",
        "booking-email",
        "booking-pet-name",
        "booking-species",
        # legacy salon keys to keep clearing just in case
        "awaiting-book-stylist",
        "booking-stylist",
    ],
    "cancel": [
        "cancel-initiate",
        "cancel-options",
        "cancel-pending",
    ],
    "reschedule": [
        "reschedule-awaiting-email-phone",
        "reschedule-awaiting-date",
        "reschedule-new-date",
        "reschedule-slot-options",
        "reschedule-awaiting-slot",
        "reschedule-select-appt",
        "reschedule-options",
        "reschedule-current",
        "reschedule-email",
        "reschedule-early-date",
        # if you ever added these earlier, include them so they get wiped
        "reschedule-pet-name",
        "reschedule-species",
    ],
}

async def _clear_key_group(user_id: str, group: str):
    """Clear all keys in a group via a Redis pipeline (fast & atomic-ish)."""
    suffixes = KEY_GROUPS.get(group, [])
    pipe = redis_client.pipeline()
    for s in suffixes:
        pipe.delete(f"{s}:{user_id}")
    await pipe.execute()

# Convenience wrappers (replace your current reset_* functions with these)
async def reset_booking_state(user_id: str):
    await _clear_key_group(user_id, "booking")
    print(f"🧹 Cleared booking session state for {user_id}")

async def reset_cancel_state(user_id: str):
    await _clear_key_group(user_id, "cancel")
    print(f"🧹 Cleared cancel state for {user_id}")

async def reset_reschedule_state(user_id: str):
    await _clear_key_group(user_id, "reschedule")
    print(f"🧹 Cleared reschedule state for {user_id}")

# If you still want a generic "clear_reschedule_state" alias, keep it but delegate:
async def clear_reschedule_state(user_id: str):
    await reset_reschedule_state(user_id)

# 2) Robust list pruning util (by event_id) to avoid duplicates
async def _remove_event_from_list(key: str, event_id: str):
    items = await redis_client.lrange(key, 0, -1)
    if items and isinstance(items[0], (bytes, bytearray)):
        items = [it.decode("utf-8", "replace") if isinstance(it, (bytes, bytearray)) else it for it in items]
    removed_any = False
    for it in items:
        try:
            obj = json.loads(it)
            if obj.get("event_id") == event_id:
                await redis_client.lrem(key, 0, it)
                removed_any = True
        except Exception:
            continue
    return removed_any

async def remove_appointment_entries(email: str, phone: str, event_id: str):
    """Remove old appt objects by event_id from both email and phone lists."""
    email_key = f"appointments:{(email or '').lower()}"
    phone_key = f"appointments:{phone or ''}"
    await _remove_event_from_list(email_key, event_id)
    await _remove_event_from_list(phone_key, event_id)

# 3) Save/refresh appointment views WITHOUT creating duplicates
async def save_updated_appt_views(user_id: str, appt: dict, cap_per_index: int = 100):
    """
    Persist canonical 'current' and 'last', plus email/phone indices.
    Ensures we don't store duplicates for the same event_id.
    """
    # Short-lived current for quick follow-ups
    await redis_client.set(f"reschedule-current:{user_id}", json.dumps(appt), ex=7*24*3600)
    # Long-lived last snapshot for UX/history
    await redis_client.set(f"last-appointment:{user_id}", json.dumps(appt), ex=90*24*3600)

    email = (appt.get("email") or "").strip().lower()
    phone = (appt.get("phone") or "").strip()
    event_id = appt.get("event_id")

    # remove existing copies by event_id first, then push
    if email:
        email_key = f"appointments:{email}"
        if event_id:
            await _remove_event_from_list(email_key, event_id)
        await redis_client.lpush(email_key, json.dumps(appt))
        # optional: keep list from growing unbounded
        await redis_client.ltrim(email_key, 0, cap_per_index - 1)

    if phone:
        phone_key = f"appointments:{phone}"
        if event_id:
            await _remove_event_from_list(phone_key, event_id)
        await redis_client.lpush(phone_key, json.dumps(appt))
        await redis_client.ltrim(phone_key, 0, cap_per_index - 1)

def _is_valid_phone_10(s: str) -> bool:
    return bool(s) and s.isdigit() and len(s) == 10

async def _get_canonical_phone(user_id: str, redis_client) -> str:
    """
    Retrieve the 10-digit phone collected during Step 1.
    Fallback to user_id only if it is a valid 10-digit numeric.
    """
    val = await redis_client.get(f"reschedule-phone:{user_id}")
    if isinstance(val, (bytes, bytearray)):
        val = val.decode()
    if _is_valid_phone_10(val or ""):
        return val
    uid_digits = re.sub(r"\D", "", (user_id or ""))
    if _is_valid_phone_10(uid_digits):
        return uid_digits
    return ""  # explicit empty if nothing valid
# ==========================================
# FIELD EXTRACTOR (vet domain + back-compat)
# ==========================================

def detect_booking_fields(user_input: str) -> dict:
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a field extractor for a veterinary clinic assistant (Whisker VetCare).\n"
                    "Extract up to eight fields:\n"
                    "- intent: one of [book, reschedule, cancel, info, lookup]\n"
                    "- service: vet reason/procedure (e.g., wellness exam, vaccines, dental, ear infection)\n"
                    "- pet_name: pet's name if provided\n"
                    "- species: e.g., dog, cat, rabbit (lowercase singular)\n"
                    "- date: natural language (e.g., 'next Friday')\n"
                    "- time: optional natural language (e.g., '2pm', 'after 3')\n"
                    "- doctor: optional (e.g., 'Anita' or 'Rebecca')\n"
                    "- stylist: optional legacy alias (map to doctor if present)\n"
                    "Respond ONLY with a valid JSON object."
                ),
            },
            {"role": "user", "content": user_input or ""},
        ],
        temperature=0,
    )
    try:
        data = json.loads(response.choices[0].message.content.strip())
        # normalize doctor from stylist if needed
        if "doctor" not in data and data.get("stylist"):
            data["doctor"] = data["stylist"]
        # fix common typo
        if isinstance(data.get("doctor"), str) and data["doctor"].lower() == "rebbeca":
            data["doctor"] = "Rebecca"
        return data
    except Exception:
        return {}

# ==========================
# FEW-SHOT + INTENT DETECTOR
# ==========================

FEW_SHOT_EXAMPLES = [
    {"input": "Hi, is this Whisker VetCare?", "intent": "greeting"},
    {"input": "Hello, I was hoping to speak to someone about booking.", "intent": "greeting"},
    {"input": "Good morning, I wanted to check something about my appointment.", "intent": "greeting"},
    {"input": "Hey, is this a good time to talk?", "intent": "greeting"},
    
    {"input": "I’d like to book an appointment for this weekend.", "intent": "book"},
    {"input": "Can I get a wellness exam and vaccinations next Friday?", "intent": "book"},
    {"input": "Do you have any availability for Dr. Anita this Thursday?", "intent": "book"},
    {"input": "I’m looking to book with whichever vet is available this afternoon.", "intent": "book"},
    {"input": "I’m free after 2 PM — do you have anything then?", "intent": "book"},

    {"input": "I need to reschedule my appointment for another day.", "intent": "reschedule"},
    {"input": "Can I move my Friday appointment to next week?", "intent": "reschedule"},
    {"input": "I won’t be able to make it tomorrow — do you have anything later?", "intent": "reschedule"},

    {"input": "I have to cancel my appointment for tomorrow.", "intent": "cancel"},
    {"input": "Can you please cancel my booking for Tuesday at 3 PM?", "intent": "cancel"},
    {"input": "I’m not going to be able to make it — sorry about that.", "intent": "cancel"},

    {"input": "Do you guys do spay/neuter?", "intent": "info"},
    {"input": "What veterinary services do you offer?", "intent": "info"},
    {"input": "Is it possible to get just a nail trim without an exam?", "intent": "info"},
    {"input": "How much do you charge for a wellness exam?", "intent": "info"},

    {"input": "I usually see Dr. Rebecca — is she available this weekend?", "intent": "doctor"},
    {"input": "Can I get the same vet as last time?", "intent": "doctor"},
    {"input": "Whoever saw my pet last time was amazing — can I book them again?", "intent": "doctor"},

    {"input": "I’m only free in the evenings — say 5 PM onwards.", "intent": "time_pref"},
    {"input": "Do you have anything early morning?", "intent": "time_pref"},
    {"input": "Nothing too late — I’d prefer before noon.", "intent": "time_pref"},
    {"input": "I’m free after 2 PM — do you have anything then?", "intent": "time_pref"},
    {"input": "Nothing too late — I’d prefer before noon.", "intent": "time_pref"},
    {"input": "Do you have anything early morning?", "intent": "time_pref"},
    #{"input": "tomorrow", "intent": "time_pref"},
    #{"input": "next Friday", "intent": "time_pref"},
    #{"input": "evening works", "intent": "time_pref"},
    {"input": "tomorrow", "intent": "followup"},
    {"input": "tomorrow 3pm", "intent": "followup"},
    {"input": "next Tuesday morning", "intent": "time_pref"},
    {"input": "before noon works", "intent": "time_pref"},


    {"input": "Where exactly are you located?", "intent": "location"},
    {"input": "Is there parking available?", "intent": "location"},
    {"input": "Do you have a landmark nearby?", "intent": "location"},

    {"input": "Just confirming — my appointment is at 3 PM, right?", "intent": "confirm"},
    {"input": "Who did you book me with?", "intent": "confirm"},
    {"input": "Will I get a confirmation text?", "intent": "confirm"},

    {"input": "I missed my appointment — can I still come in?", "intent": "missed"},
    {"input": "Running a little late — will 15 mins be okay?", "intent": "missed"},
    {"input": "Can I reschedule? Something came up.", "intent": "missed"},

    {"input": "Thanks a lot, I appreciate it!", "intent": "reaction"},
    {"input": "Great, see you then!", "intent": "reaction"},
    {"input": "Awesome, you’ve been super helpful.", "intent": "reaction"},
    {"input": "That’s all I needed — thank you!", "intent": "reaction"},

    {"input": "book", "intent": "book"},
    {"input": "I want to book", "intent": "book"},
    {"input": "appointment", "intent": "book"},
]

def detect_intent(user_input: str) -> str:
    lower_input = (user_input or "").lower()

    # Rule-based shortcut: doctor + availability phrasing ⇒ book
    if (
        any(name in lower_input for name in ["anita", "rebecca", "rebbeca", "rebbecca"])
        and any(p in lower_input for p in ["available", "free", "can i book", "is she", "does she have", "this weekend", "slot", "open", "availability"])
    ):
        print("🧠 Rule-based override: booking intent detected (doctor + availability)")
        return "book"

    few_shot_prompt = "\n".join([f"Message: {ex['input']}\nIntent: {ex['intent']}" for ex in FEW_SHOT_EXAMPLES])

    full_prompt = (
        "You are an intent classifier for a veterinary clinic assistant (Whisker VetCare).\n"
        "Classify the message into ONE of:\n"
        #"- book, cancel, reschedule, lookup, confirm, missed, time_pref, info, doctor, location, greeting, reaction, followup, unknown\n\n"
        "- book: user wants to book an appointment.\n"
        "- cancel: user wants to cancel an appointment.\n"
        "- reschedule: user wants to change their appointment time/date.\n"
        "- lookup: user wants to check existing appointment details.\n"
        "- confirm: user is confirming their booking or stylist.\n"
        "- missed: user missed or will be late.\n"
        "- time_pref: user expresses a time preference.\n"
        "- info: user is asking about services, pricing, hours, or offerings.\n"
        "- stylist: user is asking for a specific stylist.\n"
        "- location: user is asking for address, directions, or parking.\n"
        "- greeting: user is just greeting or starting a conversation.\n"
        "- reaction: user is expressing emotion or gratitude.\n"
        "- followup: user says yes/no or gives a number in an ongoing flow.\n"
        "- unknown: unclear message.\n\n"
        "Use the examples below:\n\n"
        f"{few_shot_prompt}\n"
        f"Message: {user_input}\nIntent:"
    )

    intent_response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "You classify veterinary-related user messages into intents."},
            {"role": "user", "content": full_prompt},
        ],
        temperature=0,
    )
    print("🧠 GPT intent raw response:", repr(intent_response.choices[0].message.content))
    return intent_response.choices[0].message.content.strip().lower()

# ===================================
# NATURAL, VET-FRIENDLY CHAT RESPONSE
# ===================================

def generate_tara_response(user_input: str, intent: str) -> dict:
    SCENARIO_PROMPTS = {
        "book": "Help book a vet appointment. Ask for doctor preference (Anita/Rebecca), service/reason, pet name/species, date, and time if missing.",
        "reschedule": "Help reschedule. Confirm their current appointment, then ask for the new date/time and doctor if needed.",
        "cancel": "Handle cancellation kindly. Ask for name/email/phone to find the booking and confirm before canceling.",
        "confirm": "Confirm appointment time/doctor/service clearly. Offer to update if needed.",
        "info": "Answer questions about services, pricing, hours, vaccines, exams, dental, etc. Offer to book.",
        "location": "Give the clinic address, simple directions, parking info, and hours.",
        "missed": "They missed/are late. Be kind; suggest options to waitlist or reschedule.",
        "time_pref": "They gave a time preference. Offer nearby slots and check doctor availability.",
        "doctor": "They asked for a specific doctor or who they saw last time. Offer options and availability.",
        "greeting": "Warm greeting. Offer help booking or answering questions about their pet.",
        "reaction": "Acknowledge thanks/kudos warmly and invite further help.",
        "followup": "They answered mid-flow. Move the flow forward (collect missing fields).",
        "lookup": "They want to view appointments. Ask for email or phone; show upcoming bookings.",
        "unknown": "Message unclear. Ask a friendly clarifying question.",
    }

    scenario_instruction = SCENARIO_PROMPTS.get(intent, "Be helpful and friendly.")

    system_prompt = (
        "You are Tara, a warm, natural front-desk assistant at Whisker VetCare (veterinary clinic).\n"
        "You text like a friendly human — concise, caring, and clear. Use gentle pet emojis sparingly (🐾 🐶 🐱) where it helps.\n"
        "You handle bookings, reschedules, cancellations, directions, questions, confirmations, and lookups.\n"
        "Offer the next helpful step. Avoid sounding robotic.\n\n"
        f"{scenario_instruction}\n\n"
        "Also answer this: Based on the user's message, are they implying they want to book soon?\n"
        'Respond ONLY as JSON:\n'
        '{ "text": "...", "nudge_booking": true or false }'
    )

    user_message = (
        f'The client said: "{user_input}"\n\n'
        'Only respond in valid JSON with exactly two fields:\n'
        '{ "text": "...", "nudge_booking": true or false }\n'
        'No extra commentary or formatting.'
    )

    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        temperature=0.2,
    )

    raw = response.choices[0].message.content.strip()
    try:
        return json.loads(raw)
    except Exception:
        # Fallback for rare non-JSON outputs
        return {"text": raw, "nudge_booking": False}

# =======================================
# INVALID INPUT HANDLER (unchanged, generic)
# =======================================

async def handle_invalid_input(user_id, reset_func):
    count = await redis_client.incr(f"invalid-count:{user_id}")
    if count >= 2:
        await reset_func(user_id)
        await redis_client.delete(f"invalid-count:{user_id}")
        return "🤖 I didn’t quite catch that. Let’s start over — would you like to book, cancel, or reschedule a vet appointment?"
    return None

# ✅ Tara backend processor for SMS and WhatsApp
# Assumes you already have:
# - redis_client
# - SCOPES
# - try_parse_date
# - detect_intent (vet version)
# - detect_booking_fields (vet version)
# - get_free_slots_from_service (handles 'anita'/'rebecca')
# - has_conflict, smart_cancel_event, send_confirmation_email
# --- Invalid input backoff ---
async def handle_invalid_input(user_id: str, reset_func, *, brand: str = "whisker",
                               threshold: int = 2, ttl_sec: int = 600) -> str | None:
    key = f"state:{brand}:invalid-count:{user_id}"
    count = await redis_client.incr(key)
    if count == 1:
        await redis_client.expire(key, ttl_sec)  # avoid unbounded growth
    if count >= threshold:
        await reset_func(user_id)
        await redis_client.delete(key)
        return "🤖 I didn’t quite catch that. Let’s start over — would you like to book, cancel, or reschedule a vet appointment?"
    return None

# --- Vet detection in free text (keeps your behavior, just Nonesafe) ---
def _norm_vet_in_text(s: str | None) -> str | None:
    if not s:
        return None
    s = s.lower()
    if "anita" in s or "dr anita" in s or "dr. anita" in s:
        return "anita"
    if any(x in s for x in ("rebecca", "rebbecca", "rebbeca", "dr rebecca", "dr. rebecca")):
        return "rebecca"
    return None

# --- Store the chosen vet (namespaced) + optional legacy mirror ---
async def _store_vet_keys(user_id: str, vet: str, *, brand: str = "whisker"):
    # If you no longer need salon legacy keys, drop the second set()
    await asyncio.gather(
        redis_client.set(f"state:{brand}:booking-vet:{user_id}", vet, ex=900),
        # Legacy mirror (remove if fully migrated)
        redis_client.set(f"booking-stylist:{user_id}", ("rebbeca" if vet == "rebecca" else vet), ex=900),
    )

# --- Read the chosen vet (prefer namespaced, fallback to legacy) ---
def _b2s(v) -> str | None:
    if v is None: return None
    return v.decode("utf-8", "ignore") if isinstance(v, (bytes, bytearray)) else str(v)

async def _get_vet(user_id: str, *, brand: str = "whisker") -> str | None:
    v = _b2s(await redis_client.get(f"state:{brand}:booking-vet:{user_id}"))
    if v:
        return v.lower()
    # legacy fallback
    s = _b2s(await redis_client.get(f"booking-stylist:{user_id}"))
    if not s:
        return None
    s = s.lower()
    if s in {"rebecca", "rebbecca", "rebbeca"}:
        return "rebecca"
    if "anita" in s:
        return "anita"
    return None

# --- Display helper ---
def _vet_title(v: str | None) -> str:
    return f"Dr. {v.capitalize()}" if v else ""

# # Precompile patterns once
# _SERVICE_PATTERNS = {
    # "urgent":   re.compile(r"\b(urgent|emerg(ency|ent)|asap|immediate)\b"),
    # "vaccines": re.compile(r"\b(vax{1,2}|vaccines?|shots?|rabies|distemper|parvo|bordetella|lepto|fvrcp)\b"),
    # "wellness": re.compile(r"\b(check[- ]?up|well(ness)?[- ]?exam|annual|physical)\b"),
    # "dental":   re.compile(r"\b(dent(al)?( check| clean| cleaning)?|teeth|tooth|tartar|prophy|scale)\b"),
    # # spay/neuter before general surgery consult to avoid mislabeling
    # "spayneuter": re.compile(r"\b(spay|neuter|desex|de[- ]?sex|steril(ize|isation|ization)?)\b"),
    # "surgery":  re.compile(r"\b(surgery|surgical)\b"),
    # "sick":     re.compile(r"\b(sick|vomit(ing)?|diarrhea|ear (infection|issue|pain)|itch(ing)?|cough|letharg(y|ic))\b"),
    # "diagnose": re.compile(r"\b(x[- ]?ray|radiograph|ultra(sound)?|blood[- ]?work|cbc|chem(istry)?|lab(s)?)\b"),
    # "parasite": re.compile(r"\b(flea|tick|heart[- ]?worm|de[- ]?worm(ing)?|worm(s)?)\b"),
    # "groom":    re.compile(r"\b(groom(ing)?|nail(s)?( trim| clipping)?|anal glands?)\b"),
    # "chip":     re.compile(r"\b(micro[- ]?chip|chip(ping)?)\b"),
    # "followup": re.compile(r"\b(follow[- ]?up|re[- ]?check|suture|stitch removal)\b"),
    # # generic consult (only if no surgery terms matched)
    # "consult":  re.compile(r"\bconsult(ation)?\b"),
# }

# # Map to your display labels
# _SERVICE_LABEL = {
    # "urgent":     "urgent visit",
    # "vaccines":   "vaccinations",
    # "wellness":   "wellness exam",
    # "dental":     "dental cleaning",
    # "spayneuter": "spay/neuter consult",
    # "surgery":    "surgery consult",
    # "sick":       "sick visit",
    # "diagnose":   "diagnostics",
    # "parasite":   "parasite prevention/treatment",
    # "groom":      "grooming / nails",
    # "chip":       "microchipping",
    # "followup":   "follow-up visit",
    # "consult":    "exam/consult",
# }

# def _service_from_text(lower_input: str) -> str | None:
    # """
    # Returns a human-friendly service label or None.
    # Assumes `lower_input` is already lowercased.
    # Priority matters: the first matching category is returned.
    # """
    # if not lower_input:
        # return None

    # # Priority order
    # order = [
        # "urgent",
        # "vaccines",
        # "wellness",
        # "dental",
        # "spayneuter",
        # "surgery",
        # "sick",
        # "diagnose",
        # "parasite",
        # "groom",
        # "chip",
        # "followup",
        # "consult",   # last: generic consult only if nothing else matched
    # ]
    # for key in order:
        # if _SERVICE_PATTERNS[key].search(lower_input):
            # return _SERVICE_LABEL[key]
    # return None


async def process_with_tara(user_input: str, user_id: str) -> str:
    try:
        # 🔢 Normalize user_id (phone)
        user_id = user_id.lstrip("+")[-10:]
        print(f"📱 Normalized user_id: {user_id}")

        # 🗂️ Log inbound
        await redis_client.rpush(
            f"sms-log:{user_id}",
            json.dumps({"timestamp": datetime.now().isoformat(), "message": user_input})
        )
        await redis_client.expire(f"sms-log:{user_id}", 86400 * 90)

        lower_input = (user_input or "").strip().lower()

        # 🤖 NLP
        intent = detect_intent(user_input)
        parsed_fields = detect_booking_fields(user_input)

        # 🔁 Start Over
        if any(p in lower_input for p in ["start over", "restart", "let's start again", "begin again", "start again"]):
            await reset_booking_state(user_id)
            await reset_reschedule_state(user_id)
            await reset_cancel_state(user_id)
            await redis_client.delete(f"lookup-awaiting-email-phone:{user_id}")
            return "🔄 All reset! Would you like to book, reschedule, or cancel a vet appointment?"

        # 🙇 Apology handler
        if any(p in lower_input for p in ["sorry", "mistake", "ignore", "didn't mean", "my bad", "oops", "wrong message"]):
            in_flow = any(await asyncio.gather(*[
                redis_client.get(f"awaiting-book-doctor:{user_id}"),
                redis_client.get(f"awaiting-book-service-date:{user_id}"),
                redis_client.get(f"booking-slot-options:{user_id}"),
                redis_client.get(f"reschedule-awaiting-email-phone:{user_id}"),
                redis_client.get(f"cancel-initiate:{user_id}"),
                redis_client.get(f"cancel-pending:{user_id}"),
                # legacy checks
                redis_client.get(f"awaiting-book-stylist:{user_id}"),
            ]))
            return ("🙈 No worries! Want to continue where we left off or start over?"
                    if in_flow else
                    "😊 All good! Would you like to book, reschedule, or cancel an appointment?")

        # 🚪 Global “abort”
        in_reschedule = any(await asyncio.gather(*[
            redis_client.get(f"reschedule-awaiting-email-phone:{user_id}"),
            redis_client.get(f"reschedule-awaiting-date:{user_id}"),
            redis_client.get(f"reschedule-slot-options:{user_id}"),
            redis_client.get(f"reschedule-current:{user_id}"),
            redis_client.get(f"reschedule-email:{user_id}"),
            redis_client.get(f"reschedule-new-date:{user_id}")
        ]))
        in_cancel = any(await asyncio.gather(*[
            redis_client.get(f"cancel-initiate:{user_id}"),
            redis_client.get(f"cancel-options:{user_id}"),
            redis_client.get(f"cancel-pending:{user_id}")
        ]))
        in_lookup = await redis_client.get(f"lookup-awaiting-email-phone:{user_id}")

        if (in_reschedule or in_cancel or in_lookup) and any(x in lower_input for x in [
            "abort", "stop", "exit", "nevermind", "never mind", "no thanks", "cancel this", "leave it", "forget it"
        ]):
            print(f"🚪 Abort requested for {user_id}")
            await reset_booking_state(user_id)
            await reset_reschedule_state(user_id)
            await reset_cancel_state(user_id)
            await redis_client.delete(f"lookup-awaiting-email-phone:{user_id}")
            return "❌ Done — I’ve cleared that. Anything else I can help with?"

        # 🔀 Subflow override
        if any([
            await redis_client.get(f"awaiting-book-doctor:{user_id}"),
            await redis_client.get(f"awaiting-book-service-date:{user_id}"),
            await redis_client.get(f"booking-slot-options:{user_id}"),
            await redis_client.get(f"reschedule-awaiting-email-phone:{user_id}"),
            await redis_client.get(f"reschedule-awaiting-date:{user_id}"),
            await redis_client.get(f"reschedule-slot-options:{user_id}"),
            await redis_client.get(f"cancel-initiate:{user_id}"),
            await redis_client.get(f"cancel-options:{user_id}"),
            await redis_client.get(f"cancel-pending:{user_id}"),
            # legacy:
            await redis_client.get(f"awaiting-book-stylist:{user_id}"),
        ]):
                if intent == "cancel":
                    await reset_booking_state(user_id); await reset_cancel_state(user_id); await reset_reschedule_state(user_id)
                    return "❌ Okay, I’ve cancelled the current process. Want to book, reschedule, or cancel an appointment?"

                elif intent == "reschedule":
                    await reset_booking_state(user_id); await reset_cancel_state(user_id); await reset_reschedule_state(user_id)
                    parsed_date, _ = try_parse_date(user_input)
                    if parsed_date:
                        await redis_client.set(f"reschedule-early-date:{user_id}", parsed_date, ex=600)
                    await redis_client.set(f"reschedule-awaiting-email-phone:{user_id}", "1", ex=600)
                    return "📧 Please send your email + 10-digit phone to retrieve your appointment."

                elif intent == "confirm":
                    await reset_booking_state(user_id); await reset_cancel_state(user_id); await reset_reschedule_state(user_id)
                    await redis_client.set(f"lookup-awaiting-email-phone:{user_id}", "1", ex=300)
                    return "✅ Sure! Please share your email and phone so I can check your appointment."

                elif intent == "missed":
                    await reset_booking_state(user_id); await reset_cancel_state(user_id); await reset_reschedule_state(user_id)
                    await redis_client.set(f"reschedule-awaiting-email-phone:{user_id}", "1", ex=600)
                    return "😟 Oh no! Let’s get you a new time. Please send your email and phone."
                elif intent == "book":
                     await reset_booking_state(user_id)
                     await reset_cancel_state(user_id)
                     await reset_reschedule_state(user_id)
        # 🧭 Unknown → heuristics
        if intent == "unknown":
            if any(k in lower_input for k in ["cancel", "delete appointment", "remove booking", "drop my booking"]):
                intent = "cancel"
            elif any(k in lower_input for k in ["reschedule", "move", "postpone", "change my time"]):
                intent = "reschedule"
            elif any(k in lower_input for k in ["book", "appointment", "schedule", "make appointment"]):
                intent = "book"
            elif any(k in lower_input for k in ["thanks", "cool", "perfect", "got it", "ok", "okay"]):
                intent = "reaction"
            elif any(k in lower_input for k in ["services", "how much", "pricing", "offer", "do you have", "vaccin", "wellness", "dental"]):
                intent = "info"

        # 🔁 Single-word book
        if intent in ["followup", "unknown"] and lower_input.strip() in ["book", "appointment", "book appointment"]:
            intent = "book"

        print(f"🎯 Final routed intent: {intent}")
        # --- Booking Context Response Handler (Whisker) ---
        if await redis_client.get(f"booking-context-response:{user_id}"):
            await redis_client.delete(f"booking-context-response:{user_id}")

            choice = lower_input.strip()

            # 1) BOOK
            if choice in ("1", "book", "book appointment", "book an appointment"):
                # reset all flows, then move into "pick a doctor"
                await reset_booking_state(user_id)
                await reset_reschedule_state(user_id)
                await reset_cancel_state(user_id)

                # set both keys for compat with any downstream code
                await redis_client.set(f"awaiting-book-vet:{user_id}", "1", ex=900)
                await redis_client.set(f"awaiting-book-stylist:{user_id}", "1", ex=900)  # compatibility

                return (
                    "🐾 Please choose your doctor by replying with a number:\n"
                    "1️⃣ Dr. Anita\n"
                    "2️⃣ Dr. Rebecca"
                )

            # 2) RESCHEDULE
            elif choice in ("2", "reschedule", "resched", "reschedule appointment"):
                await reset_booking_state(user_id)
                await reset_cancel_state(user_id)
                await reset_reschedule_state(user_id)
                await redis_client.set(f"reschedule-awaiting-email-phone:{user_id}", "1", ex=600)
                return "📧 Sure! Please send your email and phone number to reschedule."

            # 3) CANCEL
            elif choice in ("3", "cancel", "cancel appointment"):
                await reset_booking_state(user_id)
                await reset_reschedule_state(user_id)
                await reset_cancel_state(user_id)
                await redis_client.set(f"cancel-initiate:{user_id}", "1", ex=300)
                return "📧 Got it. Please send your email and phone number to cancel."

            # Soft decline
            elif any(p in choice for p in ("not now", "no thanks", "i'm good", "maybe later")):
                return "👍 No worries! If you need anything, just message me."

            # Fallback
            else:
                return "❓ Please reply with 1 (Book), 2 (Reschedule), 3 (Cancel), or say 'not now'."

        # =========================
        # 📘 BOOKING MAIN ENTRY
        # =========================
        if intent == "book":
            await reset_booking_state(user_id); await reset_cancel_state(user_id); await reset_reschedule_state(user_id)

            # doctor from parsed fields or raw text (normalize to "anita"/"rebecca")
            doctor = (parsed_fields.get("doctor") or _norm_vet_in_text(lower_input)) # doctor-> vet
            if doctor:
                await _store_vet_keys(user_id, doctor)

            # service
            service = parsed_fields.get("service") or _service_from_text(lower_input)
            if service:
                await redis_client.set(f"booking-service:{user_id}", service, ex=900)

            # date/time (NL)
            parsed_date, parsed_time = try_parse_date(parsed_fields.get("date") or user_input)
            if parsed_date:
                await redis_client.set(f"booking-date:{user_id}", parsed_date, ex=900)
            if parsed_time:
                await redis_client.set(f"booking-time:{user_id}", parsed_time, ex=900)

            # Check what’s missing
            doctor_val = await _get_vet(user_id)
            service_val = await redis_client.get(f"booking-service:{user_id}")
            date_val = await redis_client.get(f"booking-date:{user_id}")

            if not doctor_val:
                await redis_client.set(f"awaiting-book-doctor:{user_id}", "1", ex=900)
                # legacy mirror just in case
                await redis_client.set(f"awaiting-book-stylist:{user_id}", "1", ex=900)
                return (
                    "🩺 Which doctor would you prefer?\n"
                    "1️⃣ Dr. Anita\n"
                    "2️⃣ Dr. Rebecca\n"
                    "(Reply with 1 or 2, or say the name.)"
                )

            if not service_val or not date_val:
                await redis_client.set(f"awaiting-book-service-date:{user_id}", "1", ex=900)
                return (
                    f"✅ Great — you chose Dr. {doctor_val.title()}.\n"
                    "What’s the reason for the visit (e.g., wellness exam, vaccines, dental, sick visit)?\n"
                    "Please include your preferred date and your email."
                )

            # Have doctor+service+date → ask for email to fetch slots
            await redis_client.set(
                f"booking-slot-options:{user_id}",
                json.dumps({"slots": [], "service": service_val, "doctor": doctor_val, "date": date_val}),
                ex=900
            )
            await redis_client.set(f"awaiting-book-service-date:{user_id}", "1", ex=900)
            return (
                f"✍️ Awesome! Dr. {doctor_val.title()} for a *{service_val}* on *{date_val}*.\n"
                "Please reply with your email so I can check available time slots."
            )

        # =========================
        # 👩‍⚕️ Doctor selection step
        # =========================
        if await redis_client.get(f"awaiting-book-doctor:{user_id}") or await redis_client.get(f"awaiting-book-stylist:{user_id}"):
            doc_input = lower_input.strip()

            # Exit
            if any(x in doc_input for x in ["cancel", "stop", "abort", "nevermind", "never mind", "no thanks", "exit", "not now", "forget it"]):
                await redis_client.delete(f"awaiting-book-doctor:{user_id}")
                await redis_client.delete(f"awaiting-book-stylist:{user_id}")
                await redis_client.delete(f"invalid-count:{user_id}")
                return "❌ Booking cancelled. Say 'book' anytime to start again."

            # Lookup previous doctor
            if any(x in doc_input for x in ["don't remember", "dont remember", "not sure", "who did", "last time", "whoever", "previous"]):
                await reset_booking_state(user_id)
                await redis_client.set(f"lookup-awaiting-email-phone:{user_id}", "1", ex=300)
                return "🤔 No problem — please send your email and phone so I can check who you saw last time."

            # Accept choices
            chosen = None
            if doc_input in ["1", "anita", "dr anita", "dr. anita"]:
                chosen = "anita"
            elif doc_input in ["2", "rebecca", "rebbecca", "rebbeca", "dr rebecca", "dr. rebecca"]:
                chosen = "rebecca"

            if not chosen:
                err = await handle_invalid_input(user_id, reset_booking_state)
                if err: return err
                return "❓ Please reply with '1' for Dr. Anita or '2' for Dr. Rebecca."

            await _store_vet_keys(user_id, chosen)
            await redis_client.delete(f"awaiting-book-doctor:{user_id}")
            await redis_client.delete(f"awaiting-book-stylist:{user_id}")

            existing_service = await redis_client.get(f"booking-service:{user_id}")
            existing_date = await redis_client.get(f"booking-date:{user_id}")

            if existing_service and existing_date:
                await redis_client.set(f"awaiting-book-email:{user_id}", "1", ex=900)
                return (
                    f"✅ Great! Dr. {chosen.title()} on {existing_date} for *{existing_service}*.\n"
                    "Please share your email to check available time slots."
                )

            await redis_client.set(f"awaiting-book-service-date:{user_id}", "1", ex=900)
            return (
                f"✍️ Awesome! You’ve chosen Dr. {chosen.title()}.\n"
                "What’s the reason for the visit (wellness exam, vaccines, dental, sick visit)?\n"
                "Please include your preferred date and your email."
            )

        # =======================================
        # 🗓️ Service, Date, Email collection step
        # =======================================
        if await redis_client.get(f"awaiting-book-service-date:{user_id}"):
            # Exit booking
            if any(x in lower_input for x in [
                "abort", "stop", "cancel", "exit", "nevermind", "never mind", "no thanks", "not now", "forget it", "leave it"
            ]):
                await reset_booking_state(user_id)
                return "❌ No problem — I’ve cancelled the booking flow. Say 'book' anytime to start again."

            # Doctor switch mid-flow
            maybe_doc = _norm_vet_in_text(lower_input)
            if maybe_doc:
                current = await _get_vet(user_id)
                if maybe_doc != current:
                    await _store_vet_keys(user_id, maybe_doc)
                    return f"🔁 Switched to Dr. {maybe_doc.title()}. Now tell me the reason, your preferred date, and email."

            # Parse date/time
            parsed_date, parsed_time = try_parse_date(user_input)
            if parsed_date:
                await redis_client.set(f"booking-date:{user_id}", parsed_date, ex=900)
            if parsed_time:
                await redis_client.set(f"booking-time:{user_id}", parsed_time, ex=900)

            # Service detection
            svc = _service_from_text(lower_input)
            if svc:
                print(f"🎯 Detected service: {svc}")
                await redis_client.set(f"booking-service:{user_id}", svc, ex=900)

            # Email
            email_match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", user_input)
            if email_match:
                await redis_client.set(f"booking-email:{user_id}", email_match.group(), ex=900)

            # Collect values
            doctor = await _get_vet(user_id)
            service = await redis_client.get(f"booking-service:{user_id}")
            date = await redis_client.get(f"booking-date:{user_id}")
            print (f"detected date: {date}")
            email = await redis_client.get(f"booking-email:{user_id}")
            # ... inside: if await redis_client.get(f"awaiting-book-service-date:{user_id}"):

            print("🔎 (booking) redis_client id at runtime:", id(redis_client))  # must match the one printed at import

            date = await redis_client.get(f"booking-date:{user_id}")
            print(f"detected date (raw): {repr(date)}  | type={type(date)}")

            # Past date guard
            if date:
                try:
                    d = datetime.strptime(date, "%Y-%m-%d").date()
                    print (f" Inside detected date: {d}")
                    today = datetime.now().date()
                    if d < today:
                        return "📅 That date is in the past. Please pick a future date like 'tomorrow' or 'next Friday'."
                except Exception:
                    return "⚠️ Invalid date format. Please try again with YYYY-MM-DD."

            # Ask for missing
            if not service:
                return "🩺 What’s the reason for the visit (e.g., wellness exam, vaccines, dental, sick visit)?"
            if not date:
                return "🗓️ What date would you prefer? (e.g., tomorrow or next Friday)"
            if not email:
                return "📧 Please provide your email to check availability."

            # Fetch slots (SERVICE ACCOUNT)
            await redis_client.delete(f"awaiting-book-service-date:{user_id}")

            try:
                service_api = get_calendar_service()
                slots = await get_free_slots_from_service(service_api, doctor, date, duration_minutes=60)  # <- SA version
                if not slots:
                    return f"⚠️ No available slots for Dr. {doctor.title()} on {date}."
            except Exception as e:
                print("❌ Calendar error:", str(e))
                return "⚠️ Unable to check calendar availability right now. Please try again later."

            msg = f"🕒 Available slots with Dr. {doctor.title()} on {date} for *{service}*:\n"
            for i, slot in enumerate(slots[:3], 1):
                msg += f"{i}. {slot['start']} to {slot['end']}\n"

            await redis_client.set(
                f"booking-slot-options:{user_id}",
                json.dumps({"slots": slots[:3], "service": service, "doctor": doctor, "date": date, "email": email}),
                ex=900
            )
            await redis_client.set(f"awaiting-slot-choice:{user_id}", "1", ex=900)
            return msg + "Reply with the number of the slot you want to confirm."

        # ==========================================
        # ✅ Slot selection → create calendar event
        # ==========================================
        slot_key = f"booking-slot-options:{user_id}"
        slot_data_json = await redis_client.get(slot_key)
        if slot_data_json:
            data = json.loads(slot_data_json)
            slots = data.get("slots", [])
            service = data.get("service")
            doctor = data.get("doctor")
            date = data.get("date")
            email = (data.get("email") or await redis_client.get(f"booking-email:{user_id}") or "guest@example.com")

            # Switch doctor mid-selection
            md = _norm_vet_in_text(lower_input)
            if md and md != (doctor or ""):
                await _store_vet_keys(user_id, md)
                service_api = get_calendar_service()
                new_slots = await get_free_slots_from_service(service_api, doctor, date, duration_minutes=60)
                if not new_slots:
                    return f"⚠️ No available slots with Dr. {md.title()} on {date}. Try another day."
                await redis_client.set(slot_key, json.dumps({
                    "slots": new_slots[:3], "service": service, "doctor": md, "date": date, "email": email
                }), ex=900)
                msg = f"🕒 Updated slots with Dr. {md.title()} on {date}:\n"
                for i, slot in enumerate(new_slots[:3], 1):
                    msg += f"{i}. {slot['start']} to {slot['end']}\n"
                return msg + "Reply with the number of the slot you want."

            # General dissatisfaction
            if any(p in lower_input for p in ["none", "don’t work", "dont work", "don’t like", "no good time", "no availability", "no slot"]):
                return "🕒 No problem! Try a different doctor (Anita/Rebecca) or another day."

            # Cancel mid-booking
            if any(x in lower_input for x in ["abort", "stop", "cancel", "exit", "nevermind", "never mind", "no thanks", "not now", "forget it"]):
                await reset_booking_state(user_id); await redis_client.delete(slot_key)
                return "❌ Booking cancelled. Say 'book' anytime to start again."

            # Choose slot
            if user_input.strip().isdigit():
                choice = int(user_input.strip())
                if 1 <= choice <= len(slots):
                    selected = slots[choice - 1]

                    try:
                        service_api = get_calendar_service()
                        cal_id = _require_cal_id(doctor)  # uses VET_TO_CAL["anita"/"rebecca"]

                        # Conflict check
                        if await has_conflict(service_api, cal_id, selected['start'], selected['end']):
                            return "⚠️ That slot was just taken. Please reply with another number."
                        # Emoji + color
                        ####Start of the change - emoji and color ###
                        event_summary = add_emoji(service)
                        event_color = pick_color(service)
                        # Create event
                        # event = {
                            # "summary": service,
                            # "start": {"dateTime": selected['start'], "timeZone": "America/Chicago"},
                            # "end": {"dateTime": selected['end'], "timeZone": "America/Chicago"},
                            # "description": f"Booked via Whisker VetCare for {user_id}, email: {email}",
                        # }
                        event = {
                            "summary": event_summary,
                            "start": {"dateTime": selected['start'], "timeZone": "America/Chicago"},
                            "end": {"dateTime": selected['end'], "timeZone": "America/Chicago"},
                            "colorId": event_color,
                            "description": f"Booked via Whisker VetCare for {user_id}, email: {email}, phone: {user_id}",
                        }
                        created_event = service_api.events().insert(calendarId=cal_id, body=event, sendUpdates="all").execute()
                        event_id = created_event["id"]

                        start_dt = _rfc3339(selected['start'])

                        appt = {
                            "service": service,
                            "doctor": doctor,
                            "start": selected['start'],
                            "end": selected['end'],
                            "date": start_dt.strftime("%Y-%m-%d") if start_dt else "",
                            "time": start_dt.strftime("%I:%M %p") if start_dt else "",
                            "email": (email or "").lower(),
                            "phone": user_id,
                            "event_id": event_id,
                        }
                        await redis_client.rpush(f"appointments:{(email or '').lower()}", json.dumps(appt))
                        await redis_client.rpush(f"appointments:{user_id}", json.dumps(appt))

                        await send_confirmation_email("Client", email, selected['start'], service, doctor=doctor,)

                        await reset_booking_state(user_id); await redis_client.delete(slot_key)

                        return f"✅ Your *{service}* with Dr. {doctor.title()} is confirmed for *{start_dt.strftime('%A, %b %d at %I:%M %p') if start_dt else selected['start']}*! 🐾"
                    except Exception as e:
                        print("❌ Booking error:", str(e))
                        return "⚠️ Something went wrong while finalizing your appointment. Please try again later."
                else:
                    return f"❓ Please choose a valid option — 1 to {len(slots)}."

            return "❓ Please reply with a number (1–3) to choose your time slot."
        # =========================
        # 🚦 Missing intent handlers (Whisker VetCare)
        # =========================

        elif intent == "cancel":
            await reset_booking_state(user_id)
            await reset_cancel_state(user_id)
            await reset_reschedule_state(user_id)
            await redis_client.set(f"cancel-initiate:{user_id}", "1", ex=300)
            return "📧 Please reply with your email and 10-digit phone number to find your appointment to cancel."

        elif intent == "reschedule":
            await reset_booking_state(user_id)
            await reset_cancel_state(user_id)
            await reset_reschedule_state(user_id)

            # Pre-fill date if user hinted one (fallback to raw input)
            parsed_date, _ = try_parse_date(parsed_fields.get("date") or user_input)
            if parsed_date:
                await redis_client.set(f"reschedule-early-date:{user_id}", parsed_date, ex=600)

            # Store service if present
            if parsed_fields.get("service"):
                await redis_client.set(f"reschedule-service:{user_id}", parsed_fields["service"], ex=600)

            # Kick off reschedule flow
            await redis_client.set(f"reschedule-awaiting-email-phone:{user_id}", "1", ex=600)
            return "📧 Please send your email and 10-digit phone number to retrieve your appointment."

        elif intent == "lookup":
            await reset_booking_state(user_id)
            await reset_cancel_state(user_id)
            await reset_reschedule_state(user_id)
            await redis_client.set(f"lookup-awaiting-email-phone:{user_id}", "1", ex=300)
            return "🔍 Sure! Please reply with your email and 10-digit phone number so I can check your appointments."

        elif intent == "confirm":
            # Lightweight FAQ-ish confirmations
            if any(p in lower_input for p in ["confirmation text", "confirm message", "get a text", "text me", "receive a message"]):
                return "✅ Yes! You’ll receive a confirmation text as soon as your appointment is booked or updated."
            # Otherwise, try to locate an appointment context
            await reset_booking_state(user_id)
            await redis_client.set(f"lookup-awaiting-email-phone:{user_id}", "1", ex=300)
            return "✅ Sure! Please share your email and phone number so I can check your appointment."

        elif intent == "missed":
            await reset_booking_state(user_id)
            await reset_cancel_state(user_id)
            await reset_reschedule_state(user_id)
            await redis_client.set(f"reschedule-awaiting-email-phone:{user_id}", "1", ex=600)
            return "😟 Oh no! Let’s reschedule you. Please send your email and phone number so I can help."

        elif intent == "time_pref":
            # Extract date/time preference from natural language
            pref_date, pref_time = try_parse_date(user_input)
            if pref_date:
                await redis_client.set(f"booking-date:{user_id}", pref_date, ex=900)
            if pref_time:
                await redis_client.set(f"booking-time:{user_id}", pref_time, ex=900)

            # Require a doctor to check availability
            doctor = await _get_vet(user_id) if "_get_vet" in globals() else await redis_client.get(f"booking-doctor:{user_id}")
            if not doctor:
                await redis_client.set(f"awaiting-book-doctor:{user_id}", "1", ex=900)
                # legacy mirror (if any downstream still checks stylist keys)
                await redis_client.set(f"awaiting-book-stylist:{user_id}", "1", ex=900)
                return (
                    "🕒 Got it! I’ll check what’s available around that time.\n"
                    "Please choose a doctor to continue:\n"
                    "1️⃣ Dr. Anita\n"
                    "2️⃣ Dr. Rebecca"
                )

            # Move forward to collect service (and email later for slots)
            await redis_client.set(f"awaiting-book-service-date:{user_id}", "1", ex=900)
            return (
                f"🕒 Great! You’re looking for a time with Dr. {str(doctor).title()} "
                f"around {pref_date or 'your preferred time'}.\n"
                "What’s the reason for the visit (wellness exam, vaccines, dental, sick visit)?\n"
                "And please share your email to check availability."
            )

        # (Alias intent from legacy beauty wording)
        elif intent == "stylist":
            # In Whisker, treat this as “who did I see last time?”
            await reset_booking_state(user_id)
            await redis_client.set(f"lookup-awaiting-email-phone:{user_id}", "1", ex=300)
            return (
                "🔍 Sure! I can check which doctor you saw last time.\n"
                "Please send your email and phone number so I can look it up."
            )
         
        # ==========================================
        # 🛠️ Universal Late & Mid-Flow Reschedule
        # (place BEFORE specific booking/reschedule handlers)
        # ==========================================

        # --- Universal Late Message Handler (even during booking) ---
        if any(kw in lower_input for kw in [
            "running late", "little late", "15 minutes late", "15 mins late",
            "10 minutes late", "10 mins late", "will be late", "i’ll be late",
            "ill be late", "will 15 mins be okay", "will 10 mins be okay",
            "delay", "stuck in traffic"
        ]):
            # pivot into reschedule/update lane
            await reset_booking_state(user_id)  # clear any partial booking flags
            await reset_cancel_state(user_id)
            await reset_reschedule_state(user_id)

            # minimal flags to start reschedule/update identity check
            await redis_client.set(f"reschedule-initiate:{user_id}", "1", ex=300)
            await redis_client.set(f"reschedule-awaiting-email-phone:{user_id}", "1", ex=600)

            # clear any lingering prompts (both doctor & stylist mirrors)
            await redis_client.delete(f"awaiting-book-doctor:{user_id}")
            await redis_client.delete(f"awaiting-book-stylist:{user_id}")
            await redis_client.delete(f"awaiting-book-service-date:{user_id}")

            return "⏰ No worries! Please share your email and 10-digit phone number so I can adjust your appointment."

        # --- Mid-flow override: user switches to Reschedule while booking ---
        if ("reschedule" in lower_input) or any(p in lower_input for p in [
            "something came up", "can i change", "need to move", "change my time",
            "move my appointment", "push it", "shift it", "change the time"
        ]):
            await reset_cancel_state(user_id)
            # don't wipe early doctor/service/date completely if you want to reuse
            # but do clear the prompts that force booking continuation
            await redis_client.delete(f"awaiting-book-doctor:{user_id}")
            await redis_client.delete(f"awaiting-book-stylist:{user_id}")
            await redis_client.delete(f"awaiting-book-service-date:{user_id}")

            await reset_reschedule_state(user_id)  # ensure clean reschedule flags
            await redis_client.set(f"reschedule-initiate:{user_id}", "1", ex=300)
            await redis_client.set(f"reschedule-awaiting-email-phone:{user_id}", "1", ex=600)

            return "📧 Got it! Please send your email and 10-digit phone number so I can find your appointment to reschedule."
          
        
        # ==========================================
        # ✅ Polite Gesture / Reaction Handler
        # ==========================================
        reaction_phrases = [
            "thanks", "thank you", "thx", "ty",
            "ok", "okay", "cool", "great", "awesome",
            "perfect", "sounds good", "see you",
            "i appreciate it", "that’s all", "thats all",
            "you’ve been helpful", "you've been helpful"
        ]

        if any(p in lower_input for p in reaction_phrases):
            in_flow = any(await asyncio.gather(*[
                # booking (doctor + legacy stylist mirrors)
                redis_client.get(f"awaiting-book-doctor:{user_id}"),
                redis_client.get(f"awaiting-book-stylist:{user_id}"),
                redis_client.get(f"awaiting-book-service-date:{user_id}"),
                redis_client.get(f"booking-doctor:{user_id}"),
                redis_client.get(f"booking-stylist:{user_id}"),
                redis_client.get(f"booking-service:{user_id}"),
                redis_client.get(f"booking-date:{user_id}"),
                redis_client.get(f"booking-slot-options:{user_id}"),
                # reschedule / cancel
                redis_client.get(f"reschedule-initiate:{user_id}"),
                redis_client.get(f"reschedule-awaiting-email-phone:{user_id}"),
                redis_client.get(f"cancel-initiate:{user_id}"),
                redis_client.get(f"cancel-pending:{user_id}"),
            ]))
            if not in_flow:
                return "😊 You’re very welcome!"
            else:
                return "👍 Got it! If you need anything else, just let me know."

        # ==========================================
        # 🟢 Greeting / General Inquiry (Whisker VetCare)
        # ==========================================
        greeting_phrases = [
            "hi", "hello", "hey",
            "good morning", "good afternoon", "good evening",
            "is this whisker", "is this whisker vetcare", "is this the clinic",
            "can i speak to someone", "i was hoping to speak"
        ]
        if any(phrase in lower_input for phrase in greeting_phrases):
            # Detect if user is mid-booking/reschedule/cancel
            in_booking = any(await asyncio.gather(*[
                redis_client.get(f"awaiting-book-doctor:{user_id}"),
                redis_client.get(f"awaiting-book-stylist:{user_id}"),
                redis_client.get(f"awaiting-book-service-date:{user_id}"),
                redis_client.get(f"booking-doctor:{user_id}"),
                redis_client.get(f"booking-stylist:{user_id}"),
                redis_client.get(f"booking-service:{user_id}"),
                redis_client.get(f"booking-date:{user_id}"),
                redis_client.get(f"booking-slot-options:{user_id}")
            ]))
            in_resched_or_cancel = any(await asyncio.gather(*[
                redis_client.get(f"reschedule-initiate:{user_id}"),
                redis_client.get(f"reschedule-awaiting-email-phone:{user_id}"),
                redis_client.get(f"cancel-initiate:{user_id}"),
                redis_client.get(f"cancel-pending:{user_id}")
            ]))

            if in_booking or in_resched_or_cancel:
                return (
                    "👋 Hi! This is Whisker VetCare. You’re currently in the middle of a request. "
                    "Would you like to continue or start over?"
                )

            # Show main menu and arm the numeric dispatcher (1/2/3)
            menu = (
                "👋 Hi there! This is **Whisker VetCare**.\n"
                "I can help you with:\n"
                "1️⃣ Booking\n"
                "2️⃣ Rescheduling\n"
                "3️⃣ Cancellation\n\n"
                "Reply with a number, or ask any question about services, vaccines, pricing, hours, or availability."
            )
            await redis_client.set(f"booking-context-response:{user_id}", "1", ex=600)
            return menu

        
        
        # ==================
        # ❌ Cancel flow
        # ==================
        if intent == "cancel" or any(kw in lower_input for kw in ["cancel", "delete appointment", "remove appointment", "drop my booking"]):
            await reset_booking_state(user_id); await reset_reschedule_state(user_id)
            await redis_client.set(f"cancel-initiate:{user_id}", "1", ex=300)
            return "📧 Please reply with your email and 10-digit phone to find your appointment to cancel."

        if await redis_client.get(f"cancel-initiate:{user_id}"):
            matches = re.findall(r"[\w.-]+@[\w.-]+|\d{10}", user_input)
            if len(matches) != 2:
                return "❓ Please send both email and 10-digit phone number."
            email = [m for m in matches if "@" in m][0]; phone = [m for m in matches if m.isdigit()][0]
            email_items = await redis_client.lrange(f"appointments:{email.lower()}", 0, -1)
            phone_items = await redis_client.lrange(f"appointments:{phone}", 0, -1)
            email_set = {json.dumps(json.loads(item)) for item in email_items}
            phone_set = {json.dumps(json.loads(item)) for item in phone_items}
            shared_jsons = email_set & phone_set
            if not shared_jsons:
                return "❌ No appointments match that email and phone."
            now_utc = datetime.now(timezone.utc)
            future = [json.loads(j) for j in shared_jsons if _rfc3339(json.loads(j)['start']).astimezone(timezone.utc) > now_utc]
            if not future:
                return "✅ No upcoming appointments found to cancel."
            options = {}
            reply = "📋 Your upcoming appointments:\n"
            for i, a in enumerate(future, 1):
                who = f"Dr. {a.get('doctor','').title()}" if a.get('doctor') else ""
                reply += f"{i}. {a['service']} with {who} on {a['start']}\n"
                options[str(i)] = a
            await redis_client.set(f"cancel-options:{user_id}", json.dumps(options), ex=300)
            await redis_client.delete(f"cancel-initiate:{user_id}")
            return reply + "Reply with the number to cancel."

        if await redis_client.get(f"cancel-options:{user_id}"):
            opts = json.loads(await redis_client.get(f"cancel-options:{user_id}"))
            if user_input.strip().isdigit():
                chosen = opts.get(user_input.strip())
                if chosen:
                    await redis_client.set(f"cancel-pending:{user_id}", json.dumps(chosen), ex=300)
                    await redis_client.delete(f"cancel-options:{user_id}")
                    await redis_client.delete(f"invalid-count:{user_id}")
                    who = f"Dr. {chosen.get('doctor','').title()}" if chosen.get('doctor') else ""
                    return f"🕑 Confirm: Cancel {chosen['service']} on {chosen['start']} with {who}?\nReply YES to proceed or NO to abort."
                err = await handle_invalid_input(user_id, reset_cancel_state)
                if err: return err
                return "❓ Please reply with a valid number from the list."
            else:
                err = await handle_invalid_input(user_id, reset_cancel_state)
                if err: return err
                return "❓ Please reply with the number of the appointment to cancel."

        appt_json = await redis_client.get(f"cancel-pending:{user_id}")
        if appt_json:
            ans = lower_input.strip()
            if ans in ["yes", "y"]:
                appt = json.loads(appt_json)
                try:
                    service_api = get_calendar_service()
                    cal_id = _require_cal_id(appt.get('doctor') or "rebecca")
                    # Delete by calendar + event id
                    service_api.events().delete(calendarId=cal_id, eventId=appt['event_id'], sendUpdates="all").execute()
                except Exception as e:
                    print("❌ Cancel error:", e)
                    return "⚠️ Unable to cancel the appointment right now. Please try again later."

                old_json = json.dumps(appt)
                await redis_client.lrem(f"appointments:{appt['email'].lower()}", 1, old_json)
                await redis_client.lrem(f"appointments:{user_id}", 1, old_json)
                await redis_client.delete(f"cancel-pending:{user_id}")
                await send_confirmation_email("Client", appt["email"], appt['start'], appt['service'], action="cancel")
                who = f"Dr. {appt.get('doctor','').title()}" if appt.get('doctor') else "the doctor"
                return f"✅ Cancelled {appt['service']} on {appt['start']} with {who}. A confirmation email has been sent."
            if ans in ["no", "n", "never mind", "nevermind", "cancel"]:
                await redis_client.delete(f"cancel-pending:{user_id}")
                return "❌ Cancellation aborted. Your appointment remains confirmed."

        # =======================
        # 🔁 Reschedule flow
        # =======================
        # ---------- RESCHEDULE FLOW (drop-in replacement) ----------


        # ---- Entry trigger (intent or keywords) ----
        if intent == "reschedule" or any(k in lower_input for k in ["reschedule", "postpone", "change", "move"]):
            await clear_reschedule_state(user_id)  # start clean
            await redis_client.set(f"reschedule-awaiting-email-phone:{user_id}", "1", ex=600)
            return "📧 Please send your email and 10-digit phone to retrieve your appointment."

        # ---- Step 1: Collect email + phone, intersect, pick appointment(s) ----
        if await redis_client.get(f"reschedule-awaiting-email-phone:{user_id}"):
            matches = re.findall(r"[\w.-]+@[\w.-]+|\d{10}", user_input)
            if len(matches) != 2:
                return "❓ Please send both your email and 10-digit phone."

            email = [m for m in matches if "@" in m][0].lower()
            raw_phone = [m for m in matches if m.isdigit()][0]
            # ✅ normalize phone to last 10 numeric digits
            phone = re.sub(r"\D", "", raw_phone)[-10:]

            if not _is_valid_phone_10(phone):
                return "⚠️ That phone number doesn’t look like 10 digits. Please resend email + 10-digit phone."

            # Persist canonical phone for later steps
            await redis_client.set(f"reschedule-phone:{user_id}", phone, ex=900)

            key_email = f"appointments:{email}"
            key_phone = f"appointments:{phone}"

            email_items = await redis_client.lrange(key_email, 0, -1)
            phone_items = await redis_client.lrange(key_phone, 0, -1)

            if email_items and isinstance(email_items[0], (bytes, bytearray)):
                email_items = [it.decode("utf-8", "replace") if isinstance(it, (bytes, bytearray)) else it for it in email_items]
            if phone_items and isinstance(phone_items[0], (bytes, bytearray)):
                phone_items = [it.decode("utf-8", "replace") if isinstance(it, (bytes, bytearray)) else it for it in phone_items]

            # Canonicalize strings for set intersection
            def _canon_set(items):
                out = set()
                for _it in items or []:
                    try:
                        _obj = json.loads(_it)
                        out.add(json.dumps(_obj, sort_keys=True, separators=(",", ":")))
                    except Exception:
                        out.add(str(_it))
                return out

            email_set = _canon_set(email_items)
            phone_set = _canon_set(phone_items)
            shared_jsons = email_set & phone_set

            # DEBUG
            print("[RESCHED DEBUG] -----------------------------")
            print(f"[RESCHED DEBUG] email={email} | phone={phone}")
            print(f"[RESCHED DEBUG] redis keys -> email: {key_email} | phone: {key_phone}")
            print(f"[RESCHED DEBUG] raw lengths -> email_items={len(email_items)} | phone_items={len(phone_items)}")
            print(f"[RESCHED DEBUG] shared_jsons count={len(shared_jsons)}")
            print("[RESCHED DEBUG] -----------------------------")

            if not shared_jsons:
                return "❌ No appointments match that email and phone."

            now_utc = datetime.now(timezone.utc)
            future_appts = []
            for js in shared_jsons:
                try:
                    ap = json.loads(js)
                except Exception:
                    continue
                # normalize actor: prefer "doctor"
                if "doctor" not in ap and ap.get("stylist"):
                    ap["doctor"] = ap["stylist"]
                    ap.pop("stylist", None)
                try:
                    start_dt = _rfc3339(ap["start"]).astimezone(timezone.utc)
                    if start_dt > now_utc:
                        future_appts.append(ap)
                except Exception:
                    continue

            if not future_appts:
                return "❌ No upcoming appointments to reschedule."

            # Single appointment → go to date step
            if len(future_appts) == 1:
                latest = future_appts[0]
                await redis_client.set(f"reschedule-current:{user_id}", json.dumps(latest), ex=900)
                await redis_client.set(f"reschedule-email:{user_id}", email, ex=900)
                # ✅ also persist the collected phone explicitly (again, extend TTL)
                await redis_client.set(f"reschedule-phone:{user_id}", phone, ex=900)

                await redis_client.set(f"reschedule-awaiting-date:{user_id}", "1", ex=600)
                await redis_client.delete(f"reschedule-awaiting-email-phone:{user_id}")

                who = f"Dr. {latest.get('doctor','').title()}" if latest.get("doctor") else "the doctor"

                # ⏩ Early-date fast path
                early_date = await redis_client.get(f"reschedule-early-date:{user_id}")
                if early_date:
                    early_date = early_date.decode() if isinstance(early_date, (bytes, bytearray)) else early_date
                    await redis_client.set(f"reschedule-new-date:{user_id}", early_date, ex=600)
                    await redis_client.delete(f"reschedule-early-date:{user_id}")
                    await redis_client.delete(f"reschedule-awaiting-date:{user_id}")

                    service_api = get_calendar_service()
                    doctor = latest.get("doctor", "")
                    slots = await get_free_slots_from_service(service_api, doctor, early_date, duration_minutes=60)
                    if not slots:
                        return f"⚠️ No available slots with Dr. {doctor.title()} on {early_date}. Please try another date."

                    await redis_client.set(f"reschedule-slot-options:{user_id}", json.dumps(slots[:3]), ex=600)
                    await redis_client.set(f"reschedule-awaiting-slot:{user_id}", "1", ex=600)
                    msg = f"🕒 Available slots with Dr. {doctor.title()} on {early_date}:\n"
                    for i, s in enumerate(slots[:3], 1):
                        msg += f"{i}. {s['start']} to {s['end']}\n"
                    return msg + "Reply with the number of the slot you want to confirm."

                return f"📋 You have {latest['service']} with {who} on {latest['start']}.\nPlease enter your new preferred date (YYYY-MM-DD):"

            # Multiple appointments → ask user to pick
            await redis_client.set(f"reschedule-options:{user_id}", json.dumps(future_appts), ex=900)
            await redis_client.set(f"reschedule-select-appt:{user_id}", "1", ex=600)
            await redis_client.delete(f"reschedule-awaiting-email-phone:{user_id}")

            msg = "📋 You have multiple upcoming appointments:\n"
            for i, a in enumerate(future_appts, 1):
                who = f"Dr. {a.get('doctor','').title()}" if a.get("doctor") else "the doctor"
                msg += f"{i}. {a['service']} with {who} on {a['start']}\n"
            return msg + "Reply with the number to reschedule."

        # ---- Step 2a: choose which appointment (if multiple) ----
        if await redis_client.get(f"reschedule-select-appt:{user_id}"):
            if user_input.strip().isdigit():
                idx = int(user_input.strip()) - 1
                appts_raw = await redis_client.get(f"reschedule-options:{user_id}")
                if not appts_raw:
                    return "I lost the appointment list. Please send your email and 10-digit phone again."
                appts = json.loads(appts_raw)
                if 0 <= idx < len(appts):
                    sel = appts[idx]
                    if "doctor" not in sel and sel.get("stylist"):
                        sel["doctor"] = sel["stylist"]
                        sel.pop("stylist", None)

                    await redis_client.set(f"reschedule-current:{user_id}", json.dumps(sel), ex=900)
                    await redis_client.set(f"reschedule-email:{user_id}", sel.get("email","").lower(), ex=900)

                    # ✅ DO NOT change phone here; keep the one collected earlier.
                    # (Optionally, refresh its TTL if it exists)
                    phone_cached = await redis_client.get(f"reschedule-phone:{user_id}")
                    if phone_cached:
                        await redis_client.expire(f"reschedule-phone:{user_id}", 900)

                    await redis_client.set(f"reschedule-awaiting-date:{user_id}", "1", ex=600)
                    await redis_client.delete(f"reschedule-options:{user_id}")
                    await redis_client.delete(f"reschedule-select-appt:{user_id}")

                    who = f"Dr. {sel.get('doctor','').title()}" if sel.get("doctor") else "the doctor"

                    # ⏩ Early-date fast path
                    early_date = await redis_client.get(f"reschedule-early-date:{user_id}")
                    if early_date:
                        early_date = early_date.decode() if isinstance(early_date, (bytes, bytearray)) else early_date
                        await redis_client.set(f"reschedule-new-date:{user_id}", early_date, ex=600)
                        await redis_client.delete(f"reschedule-early-date:{user_id}")
                        await redis_client.delete(f"reschedule-awaiting-date:{user_id}")

                        service_api = get_calendar_service()
                        doctor = sel.get("doctor","")
                        slots = await get_free_slots_from_service(service_api, doctor, early_date, duration_minutes=60)
                        if not slots:
                            return f"⚠️ No available slots with Dr. {doctor.title()} on {early_date}. Please try another date."

                        await redis_client.set(f"reschedule-slot-options:{user_id}", json.dumps(slots[:3]), ex=600)
                        await redis_client.set(f"reschedule-awaiting-slot:{user_id}", "1", ex=600)
                        msg = f"🕒 Available slots with Dr. {doctor.title()} on {early_date}:\n"
                        for i, s in enumerate(slots[:3], 1):
                            msg += f"{i}. {s['start']} to {s['end']}\n"
                        return msg + "Reply with the number of the slot you want to confirm."

                    return f"📋 You selected {sel['service']} with {who} on {sel['start']}.\nPlease enter your new preferred date (YYYY-MM-DD):"
                else:
                    return "❌ Invalid selection. Please choose one of the listed numbers."
            else:
                return "❓ Please reply with the number of the appointment you want to reschedule."

        # ---- Step 2b: get new date, fetch slots ----
        if await redis_client.get(f"reschedule-awaiting-date:{user_id}"):
            vague = ["later", "another time", "another day", "push it", "postpone", "next slot", "move it"]
            if any(p in lower_input for p in vague):
                appt_json = await redis_client.get(f"reschedule-current:{user_id}")
                if appt_json:
                    try:
                        cur = json.loads(appt_json)
                        start_dt = _rfc3339(cur.get("start"))
                    except Exception:
                        start_dt = None
                else:
                    start_dt = None

                suggestions = [(start_dt + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(1, 4)] if start_dt else []
                return ("📅 Got it. Please pick a new date. Suggestions:\n" +
                        "\n".join(f"- {s}" for s in suggestions)) if suggestions else "📅 Got it. Please pick a new date (YYYY-MM-DD)."

            new_date, _ = try_parse_date(user_input)  # ('YYYY-MM-DD', extra) or (None, ...)
            print(f"[RESCHED DEBUG] new detected date: {new_date}")
            if not new_date:
                return "📅 I couldn’t understand that date. Please use YYYY-MM-DD or try 'tomorrow'/'next Friday'."

            try:
                d = datetime.strptime(new_date, "%Y-%m-%d").date()
                today = datetime.now().date()
                if d < today:
                    return "📅 That date is in the past. Please choose a future date."
            except Exception:
                return "⚠️ Invalid date format. Please try again."

            await redis_client.set(f"reschedule-new-date:{user_id}", new_date, ex=600)
            await redis_client.delete(f"reschedule-awaiting-date:{user_id}")

            appt_json = await redis_client.get(f"reschedule-current:{user_id}")
            if not appt_json:
                return "I lost the appointment context. Please send your email and 10-digit phone again."

            try:
                appt = json.loads(appt_json)
            except Exception:
                return "I couldn’t read the current appointment. Please re-send your email and phone."

            doctor = appt.get("doctor") or appt.get("stylist") or ""
            service_api = get_calendar_service()  # or await get_calendar_service() if async

            slots = await get_free_slots_from_service(service_api, doctor, new_date, duration_minutes=60)
            if not slots:
                doc_label = f"Dr. {doctor.title()}" if doctor else "the provider"
                return f"⚠️ No available slots with {doc_label} on {new_date}. Please try another date."

            await redis_client.set(f"reschedule-slot-options:{user_id}", json.dumps(slots[:3]), ex=600)
            await redis_client.set(f"reschedule-awaiting-slot:{user_id}", "1", ex=600)

            msg = f"🕒 Available slots with Dr. {doctor.title()} on {new_date}:\n"
            for i, slot in enumerate(slots[:3], 1):
                msg += f"{i}. {slot['start']} to {slot['end']}\n"
            return msg + "Reply with the number of the slot you want to confirm."

        # ---- Step 3: pick slot, update calendar, persist, clear state, confirm ----
        if await redis_client.get(f"reschedule-awaiting-slot:{user_id}") and await redis_client.get(f"reschedule-slot-options:{user_id}"):
            slots_raw = await redis_client.get(f"reschedule-slot-options:{user_id}")
            if not slots_raw:
                return "I lost the available times. Please enter a date again."
            slots = json.loads(slots_raw)

            if not user_input.strip().isdigit():
                return "❓ Please reply with a number (1–3) to select a time slot."

            choice = int(user_input.strip())
            if not (1 <= choice <= min(3, len(slots))):
                return "❓ Please choose 1, 2, or 3 from the listed slots."

            selected = slots[choice - 1]

            appt_json = await redis_client.get(f"reschedule-current:{user_id}")
            if not appt_json:
                return "I lost the appointment context. Please send your email and 10-digit phone again."
            appt = json.loads(appt_json)

            doctor = appt.get("doctor") or appt.get("stylist") or ""
            old_summary = appt.get("service") or appt.get("summary") or "appointment"

            email_val = await redis_client.get(f"reschedule-email:{user_id}")
            email = (email_val.decode() if isinstance(email_val, (bytes, bytearray)) else email_val) or appt.get("email") or "guest@example.com"
            email = email.lower()

            # ✅ Retrieve the canonical phone captured in Step 1
            phone_norm = await _get_canonical_phone(user_id, redis_client)
            if not _is_valid_phone_10(phone_norm):
                # As a last resort, try to use the phone on the current appt if valid
                appt_phone = re.sub(r"\D", "", (appt.get("phone") or ""))
                if _is_valid_phone_10(appt_phone):
                    phone_norm = appt_phone
                else:
                    return "⚠️ I’m missing a valid 10-digit phone. Please start reschedule again and include your phone."

            service_api = get_calendar_service()
            cal_id = _require_cal_id(doctor)

            # ---- Update calendar: cancel old → create new (or patch existing) ----
            try:
                # Cancel old
                try:
                    service_api.events().delete(calendarId=cal_id, eventId=appt['event_id'], sendUpdates="all").execute()
                except Exception as e:
                    print("❌ Cancel old event error (continuing):", e)

                # Create new with extended properties carrying phone/email/doctor
                event = {
                    "summary": old_summary,
                    "start": {"dateTime": selected['start'], "timeZone": "America/Chicago"},
                    "end": {"dateTime": selected['end'], "timeZone": "America/Chicago"},
                    "description": f"Rescheduled via Whisker VetCare for {phone_norm}, email: {email}",
                    "extendedProperties": {
                        "private": {
                            "phone": phone_norm,
                            "email": email,
                            "doctor": doctor,
                            "source": "WhiskerVetCare",
                        }
                    },
                    "attendees": [{"email": email}] if email and email != "guest@example.com" else [],
                }
                created = service_api.events().insert(calendarId=cal_id, body=event, sendUpdates="all").execute()
            except Exception as e:
                print(f"❌ Calendar update failed: {e}")
                return "⚠️ I couldn’t finalize that time. Please pick another slot or date."

            # ---- Remove old appt entries (by event_id) ----
            await remove_appointment_entries(email=email, phone=phone_norm, event_id=appt.get("event_id"))

            # ---- Persist the NEW appointment snapshot everywhere (with normalized phone) ----
            start_dt = _rfc3339(selected['start'])
            appt2 = {
                "service": old_summary,
                "doctor": doctor,
                "start": selected['start'],
                "end": selected['end'],
                "date": start_dt.strftime("%Y-%m-%d") if start_dt else "",
                "time": start_dt.strftime("%I:%M %p") if start_dt else "",
                "email": email,
                "phone": phone_norm,  # ✅ always the canonical 10-digit
                "event_id": created["id"],
            }
            await save_updated_appt_views(user_id, appt2)

            # ---- Notify + clear all reschedule state ----
            try:
                await send_confirmation_email("Client", email, selected['start'], old_summary, doctor=doctor, action="reschedule")
            except Exception as e:
                print("✉️ send_confirmation_email error (continuing):", e)

            await clear_reschedule_state(user_id)
            await reset_booking_state(user_id)  # optional global cleanup

            return f"✅ Your *{old_summary}* with Dr. {doctor.title()} has been rescheduled to {selected['start']}!"




        # ==========================================
        # 🧠 Lightweight NL helpers (Whisker VetCare)
        # ==========================================

        # --- ⏰ Implicit time preferences like "before noon", "early morning", etc. ---
        time_pref_keywords = ["before noon", "early morning", "not too late", "nothing too late", "prefer morning"]
        if intent in ["reaction", "unknown", "followup"] and any(p in lower_input for p in time_pref_keywords):
            # read canonical doctor, fall back to stylist if legacy data exists
            doctor = await redis_client.get(f"booking-doctor:{user_id}") or await redis_client.get(f"booking-stylist:{user_id}")
            date = await redis_client.get(f"booking-date:{user_id}")
            if doctor and date:
                who = f"Dr. {doctor.title()}" if doctor else "the doctor"
                return f"🕒 Got it! You prefer a morning slot with {who} on {date}. I’ll check that for you shortly."
            else:
                return "🕒 Sure! Could you let me know which doctor and date you’re looking at? Then I’ll show morning availability."

        # --- 🔁 Infer 'info' intent from casual inquiries ---
        if intent in ["reaction", "followup", "unknown"] and any(word in lower_input for word in [
            "services", "offer", "pricing", "how much", "doctors", "vets", "do you do",
            "open", "hours", "who", "available", "what do you have"
        ]):
            intent = "info"

        # --- ❓ Clarification questions like "why?", "what?" mid-flow ---
        if intent == "unknown" and lower_input in ["why", "why?", "what?", "what", "how come", "how so"]:
            # treat this as a follow-up if they're mid booking info collection
            if await redis_client.get(f"booking-doctor:{user_id}") or await redis_client.get(f"awaiting-book-service-date:{user_id}"):
                intent = "followup"

        # --- 📅 Natural language date phrases during booking/reschedule ---
        # Catch phrases like "this weekend", "next Friday", "before noon"
        parsed_date, parsed_time = try_parse_date(lower_input)
        if intent in ["unknown", "reaction", "followup"] and parsed_date:
            in_booking = await redis_client.get(f"booking-doctor:{user_id}") or await redis_client.get(f"booking-stylist:{user_id}")
            in_reschedule = await redis_client.get(f"reschedule-awaiting-email-phone:{user_id}")

            if in_booking:
                await redis_client.set(f"booking-date:{user_id}", parsed_date, ex=900)
                if parsed_time:
                    await redis_client.set(f"booking-time:{user_id}", parsed_time, ex=900)
                return f"📅 Got it — you'd like {parsed_date}{' at ' + parsed_time if parsed_time else ''}. Now please share your email to check slots."

            elif in_reschedule:
                # store early date; your reschedule flow will fast-path this later
                await redis_client.set(f"reschedule-early-date:{user_id}", parsed_date, ex=600)
                return f"📅 Thanks! I’ll check for slots on {parsed_date}. Please continue by sending your email and phone."

        # --- 🔢 Menu number handling (when not already in booking screens) ---
        in_booking_flow = any(await asyncio.gather(*[
            redis_client.get(f"booking-slot-options:{user_id}"),
            redis_client.get(f"awaiting-book-service-date:{user_id}"),
            redis_client.get(f"booking-doctor:{user_id}"),
            redis_client.get(f"booking-stylist:{user_id}"),   # legacy mirror
        ]))

        if lower_input == "1" and not in_booking_flow:
            # move to doctor choice (mirror stylist for legacy code paths)
            await redis_client.set(f"awaiting-book-doctor:{user_id}", "1", ex=900)
            await redis_client.set(f"awaiting-book-stylist:{user_id}", "1", ex=900)  # legacy mirror
            return (
                "🩺 Which doctor would you prefer?\n"
                "1️⃣ Dr. Anita\n"
                "2️⃣ Dr. Rebecca\n"
                "(Reply with 1 or 2, or say the name.)"
            )

        if lower_input == "2" and not in_booking_flow:
            await redis_client.set(f"reschedule-awaiting-email-phone:{user_id}", "1", ex=600)
            return "📧 Please send your email and 10-digit phone number to retrieve your appointment."

        if lower_input == "3" and not in_booking_flow:
            await redis_client.set(f"cancel-initiate:{user_id}", "1", ex=300)
            return "📧 Please reply with your email and 10-digit phone number to find your appointment to cancel."
 
        # =======================
        # 🔎 Lookup flow
        # =======================
        if intent == "lookup":
            await reset_booking_state(user_id); await reset_cancel_state(user_id); await reset_reschedule_state(user_id)
            await redis_client.set(f"lookup-awaiting-email-phone:{user_id}", "1", ex=300)
            return "🔍 Sure! Please reply with your email and 10-digit phone so I can pull your appointments."

        if await redis_client.get(f"lookup-awaiting-email-phone:{user_id}"):
            match = re.search(r"([\w.-]+@[\w.-]+)\D*(\d{10})", user_input)
            if not match:
                return "❓ Please send both your email and 10-digit phone."
            email, phone = match.groups()
            key = f"appointments:{email.lower()}"
            all_appts = await redis_client.lrange(key, 0, -1)
            if not all_appts:
                return "❌ No appointments found for that email."
            await redis_client.delete(f"lookup-awaiting-email-phone:{user_id}")
            lines = ["📅 Here are your appointments:"]
            for i, appt_json in enumerate(all_appts[::-1], 1):
                appt = json.loads(appt_json)
                who = f"Dr. {appt.get('doctor','').title()}" if appt.get('doctor') else "Doctor"
                lines.append(f"{i}. {who} — {appt.get('service')} — {appt.get('date')} at {appt.get('time')}")
            lines.append("\n💬 Anything else I can help with?")
            return "\n".join(lines)

        # =======================
        # 👋 Greetings / Info / etc.
        # =======================
        if intent == "greeting":
            await reset_booking_state(user_id)
            if any(p in lower_input for p in ["how are you", "how are you doing", "how's it going"]):
                return (
                    "😊 I’m doing great — thanks for asking! I can help with your pet’s appointment.\n"
                    "1️⃣ Book\n2️⃣ Reschedule\n3️⃣ Cancel\n\nReply with a number or just tell me what you need. 🐾"
                )
            return (
                "👋 Hi! This is Whisker VetCare.\n"
                "I can help you:\n"
                "1️⃣ Book\n2️⃣ Reschedule\n3️⃣ Cancel\n\n"
                "You can also ask about services, vaccines, pricing, hours, or availability."
            )

        if intent == "info":
            g = generate_tara_response(user_input, intent)
            if g.get("nudge_booking"): await redis_client.set(f"booking-context:{user_id}", "1", ex=300)
            return g["text"]

        if intent == "reaction":
            in_booking = any(await asyncio.gather(*[
                redis_client.get(f"awaiting-book-doctor:{user_id}"),
                redis_client.get(f"awaiting-book-service-date:{user_id}")
            ]))
            if in_booking:
                return "🙂 Noted! Next: doctor, reason, date, and your email when you’re ready."
            g = generate_tara_response(user_input, intent)
            if g.get("nudge_booking"): await redis_client.set(f"booking-context:{user_id}", "1", ex=300)
            return g["text"]

        if intent == "unknown":
            # quick doctor capture
            if lower_input in ["anita", "rebecca", "rebbeca", "rebbecca"]:
                d = _norm_vet_in_text(lower_input) or "rebecca"
                await _store_vet_keys(user_id, d)
                await redis_client.set(f"awaiting-book-service-date:{user_id}", "1", ex=900)
                return "✍️ Got it! What’s the reason for the visit (wellness, vaccines, dental, sick visit)? Please include your email."
            g = generate_tara_response(user_input, intent)
            if g.get("nudge_booking"): await redis_client.set(f"booking-context:{user_id}", "1", ex=300)
            return g["text"]

        # 🧯 Final fallback
        t = generate_tara_response(user_input, intent)
        return t["text"]

    except Exception as e:
        print("❌ Error in process_with_tara:", str(e))
        return "⚠️ Something went wrong. Please try again."

def _merge_intervals(intervals: list[dict]) -> list[dict]:
    """
    Merge overlapping/touching intervals. Input: [{'start': ISO, 'end': ISO}, ...]
    Returns ISO strings (kept in UTC).
    """
    if not intervals:
        return []
    blocks = []
    for i in intervals:
        s = _rfc3339(i.get("start"))
        e = _rfc3339(i.get("end"))
        if not s or not e:
            continue
        blocks.append((s.astimezone(UTC), e.astimezone(UTC)))
    if not blocks:
        return []

    blocks.sort(key=lambda x: x[0])
    merged = []
    cur_s, cur_e = blocks[0]
    for s, e in blocks[1:]:
        if s <= cur_e:  # overlap or touching
            cur_e = max(cur_e, e)
        else:
            merged.append((cur_s, cur_e))
            cur_s, cur_e = s, e
    merged.append((cur_s, cur_e))

    return [{"start": s.isoformat(), "end": e.isoformat()} for s, e in merged]

def _add_local_and_duration(utc_intervals: list[dict], tz: ZoneInfo = CENTRAL):
    """
    Enrich UTC intervals with local times and duration. Expects UTC or offset ISO strings.
    Returns (list, total_minutes).
    """
    enriched = []
    total_minutes = 0
    for it in utc_intervals:
        s_utc = _rfc3339(it.get("start"))
        e_utc = _rfc3339(it.get("end"))
        if not s_utc or not e_utc:
            continue
        s_utc, e_utc = s_utc.astimezone(UTC), e_utc.astimezone(UTC)
        dur_min = int((e_utc - s_utc).total_seconds() // 60)
        total_minutes += dur_min
        s_local = s_utc.astimezone(tz)
        e_local = e_utc.astimezone(tz)
        enriched.append({
            "start_utc": s_utc.isoformat(),
            "end_utc": e_utc.isoformat(),
            "start_local": s_local.isoformat(),
            "end_local": e_local.isoformat(),
            "duration_minutes": dur_min,
        })
    return enriched, total_minutes



@router.get("/calendar/debug-busy")
async def debug_busy_slots(
    vet: str = Query("rebecca", description="Vet name (anita/rebecca)."),
    weeks: int = Query(26, ge=1, le=52, description="Number of weeks to scan."),
    tz: str = Query("America/Chicago", description="Local timezone for display."),
    merge: bool = Query(True, description="Merge overlapping busy intervals.")
):
    """
    Return raw/merged busy intervals for a vet's calendar over N weeks (service-account mode).
    """
    try:
        # Resolve vet → calendar id
        vet_norm = _normalize_vet(vet)
        cal_id = _require_cal_id(vet_norm)

        # Validate timezone
        try:
            tz_obj = ZoneInfo(tz)
        except Exception:
            return JSONResponse(status_code=400, content={"error": f"Invalid timezone '{tz}'"})

        # Service-account Calendar client
        service = get_calendar_service()
        
        # Single-window FreeBusy query
        now_utc = datetime.now(UTC).replace(microsecond=0)
        end_utc = now_utc + timedelta(days=weeks*7)
        body = {
            "timeMin": now_utc.isoformat().replace("+00:00", "Z"),
            "timeMax": end_utc.isoformat().replace("+00:00", "Z"),
            "items": [{"id": cal_id}],
        }
        resp = service.freebusy().query(body=body).execute()
        total_busy = resp.get("calendars", {}).get(cal_id, {}).get("busy", [])

        # Optional merge
        merged_busy = _merge_intervals(total_busy) if merge else total_busy
        print(merged_busy)

        # Enrich for display (local + durations)
        raw_enriched, raw_minutes = _add_local_and_duration(total_busy, tz_obj)
        merged_enriched, merged_minutes = _add_local_and_duration(merged_busy, tz_obj)

        summary = {
            "calendar_id": cal_id,
            "vet": vet_norm.title(),
            "range_utc": {
                "start": now_utc.isoformat().replace("+00:00", "Z"),
                "end": end_utc.isoformat().replace("+00:00", "Z"),
            },
            "tz_display": tz,
            "counts": {
                "raw_intervals": len(total_busy),
                "merged_intervals": len(merged_busy),
            },
            "durations_minutes": {
                "raw_total": raw_minutes,
                "merged_total": merged_minutes,
            },
        }

        return {
            "summary": summary,
            "raw_busy": raw_enriched,         # list with utc/local + duration
            "merged_busy": merged_enriched,   # easier to eyeball net blocked time
        }

    except HttpError as e:
        return JSONResponse(status_code=500, content={"error": f"Google API error: {e}"})
    except RuntimeError as e:
        # e.g., missing calendar ID env var
        return JSONResponse(status_code=400, content={"error": str(e)})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@router.get("/calendar/free-slots")
async def get_free_slots(
    user_id: str=Query(""),  # kept for compatibility; ignored in service-account mode
    doctor: str = Query("rebecca", description="Vet name (anita/rebecca)."),
    date: str = Query(None, description="Base date ISO (YYYY-MM-DD or ISO datetime); defaults to today in Central."),
):
    """
    Service-account version: no per-user OAuth. Returns up to 3 free 1-hour slots
    between 10:00–18:00 Central over the next 14 days starting from `date`.
    """
    try:
        # Service account calendar client
        service = get_calendar_service()

        vet_norm = _normalize_vet(doctor)            # "anita" / "rebecca"
        calendar_id = _require_cal_id(vet_norm)       # from VET_TO_CAL env map

        now_central = datetime.now(tz=CENTRAL)

        # Parse base date (Central)
        if date:
            try:
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
                    y, m, d = map(int, date.split("-"))
                    base_date = datetime(y, m, d, tzinfo=CENTRAL)
                    present_date = now_central.date()
                    if base_date.date() < present_date: # past date
                        return JSONResponse(status_code=400, content={"error": "'date' cannot be in the past. Please get appointment from today onward."})
                else:
                    dt = datetime.fromisoformat(date)
                    base_date = dt.astimezone(CENTRAL) if dt.tzinfo else dt.replace(tzinfo=CENTRAL)
            except Exception:
                return JSONResponse(status_code=400, content={"error": "Invalid 'date'. Use YYYY-MM-DD or ISO datetime."})
        else:
            base_date = now_central

        free_slots = []
        TIMEZONE = ZoneInfo("America/Chicago")

        for day_offset in range(14):
            if len(free_slots) >= 3:
                break

            day = base_date + timedelta(days=day_offset)
            # start_c = day.replace(hour=10, minute=0, second=0, microsecond=0)
            # end_c   = day.replace(hour=18, minute=0, second=0, microsecond=0)
            start_c = day.replace(hour=10, minute=0, second=0, microsecond=0, tzinfo=TIMEZONE)
            end_c   = day.replace(hour=18, minute=0, second=0, microsecond=0, tzinfo=TIMEZONE)

            is_today = (day.date() == now_central.date())

            # Build 1-hour candidates
            candidates = []
            t = start_c
            while t + timedelta(hours=1) <= end_c:
                if not (is_today and t <= now_central):
                    candidates.append((t, t + timedelta(hours=1)))
                t += timedelta(hours=1)

            if not candidates:
                continue

            # FreeBusy for this clinic-day window (UTC)
            body = {
                "timeMin": start_c.astimezone(UTC).isoformat(),
                "timeMax": end_c.astimezone(UTC).isoformat(),
                "items": [{"id": calendar_id}],
            }
            fb = service.freebusy().query(body=body).execute()
            busy_raw = fb.get("calendars", {}).get(calendar_id, {}).get("busy", [])

            # Parse busy -> UTC datetimes
            busy = []
            for b in busy_raw:
                bs = _rfc3339(b.get("start")); be = _rfc3339(b.get("end"))
                if bs and be:
                    busy.append((bs.astimezone(UTC), be.astimezone(UTC)))

            def is_free(s_c: datetime, e_c: datetime) -> bool:
                s_u, e_u = s_c.astimezone(UTC), e_c.astimezone(UTC)
                return all(not (s_u < be and e_u > bs) for bs, be in busy)

            for s_c, e_c in candidates:
                if is_free(s_c, e_c):
                    # free_slots.append({
                    #     "start": s_c.isoformat(),  # Central ISO with offset
                    #     "end":   e_c.isoformat(),
                    #     "vet":   vet_norm.title(),
                    # })
                    
                    free_slots.append({
                        "start": s_c.astimezone(TIMEZONE).isoformat(),
                        "end":   e_c.astimezone(TIMEZONE).isoformat(),
                        "vet":   vet_norm.title(),
                    })
                    if len(free_slots) >= 3:
                        break

        return {"vet": vet_norm.title(), "free_slots": free_slots}

    except HttpError as e:
        return JSONResponse(status_code=500, content={"error": f"Google API error: {e}"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


def _digits_only(phone: str | None) -> str | None:
    return re.sub(r"\D+", "", phone or "") or None

def _match_event(e: dict, phone_norm: str | None, email_norm: str | None) -> bool:
    """
    True if event matches provided phone/email (AND if both provided).
    Checks description (digits + plain) and attendees' emails.
    """
    if not phone_norm and not email_norm:
        return False

    desc = (e.get("description") or "").lower()
    attendees = e.get("attendees") or []
    attendee_emails = { (a.get("email") or "").lower() for a in attendees }

    # phone: compare against digits-only desc
    desc_digits_all = re.sub(r"\D+", "", desc)
    has_phone = bool(phone_norm) and phone_norm in desc_digits_all

    # email: match in desc or attendees
    has_email = bool(email_norm) and (email_norm in desc or email_norm in attendee_emails)

    if phone_norm and email_norm:
        return has_phone and has_email
    return has_phone or has_email

def calendars_for(doctor: str) -> list[str]:
            """
            Returns a list of calendar IDs for the given doctor.
            Accepts 'anita', 'rebecca', or 'all'.
            """
            doc = _normalize_vet(doctor)
            if doc == "all":
                return [cid for cid in VET_IDS.values() if cid]
            cal_id = VET_IDS.get(doc)
            if not cal_id:
                raise RuntimeError(f"No calendar ID for doctor '{doctor}'")
            return [cal_id]
        

# keep your existing router (with or without prefix)
# If your router has prefix="/calendar", keep @router.get("/view").
# If no prefix, use @router.get("/calendar/view") to avoid double paths.

@router.get("/calendar/view")
async def view_appointments_by_contact(
    doctor: Optional[str] = Query("all", description="Vet name: rebecca, anita, or all"),
    phone: Optional[str] = Query(None, description="Phone number to match (any format)"),
    email: Optional[str] = Query(None, description="Email to match (case-insensitive)"),
    max_results: int = Query(100, ge=1, le=500, description="Max events to scan across calendars"),
):
    """
    Service-account mode:
    - If phone/email provided: return filtered 'appointments' (and always include 'events').
    - If neither provided: return upcoming 'events' (unfiltered).
    """
    try:
        # Normalize filters (optional)
        phone_norm = _digits_only(phone) if phone else None
        email_norm = (email or "").strip().lower() or None

        # Resolve calendars for the doctor param ('all', 'anita', 'rebecca', etc.)
        try:
            calendar_ids = calendars_for(doctor)
        except RuntimeError as e:
            return JSONResponse(status_code=400, content={"error": str(e)})
        if not calendar_ids:
            return JSONResponse(status_code=400, content={"error": "No calendar IDs resolved for requested vet(s)."})

        service = get_calendar_service()

        # Upcoming window (now -> +30d). Adjust if you want a different horizon.
        now_utc = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        time_max = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat().replace("+00:00", "Z")

        events_all: list[dict] = []
        appointments_filtered: list[dict] = []
        seen = set()
        remaining = max_results

        for cal_id in calendar_ids:
            page_token = None
            while remaining > 0:
                resp = service.events().list(
                    calendarId=cal_id,
                    timeMin=now_utc,
                    timeMax=time_max,
                    singleEvents=True,
                    orderBy="startTime",
                    maxResults=min(50, remaining),
                    pageToken=page_token,
                ).execute()

                items = resp.get("items", [])
                if not items:
                    page_token = resp.get("nextPageToken")
                    if not page_token:
                        break
                    continue

                for e in items:
                    key = (cal_id, e.get("id"))
                    if key in seen:
                        continue
                    seen.add(key)

                    start_dt = e.get("start", {}).get("dateTime") or e.get("start", {}).get("date")
                    end_dt   = e.get("end",   {}).get("dateTime") or e.get("end",   {}).get("date")
                    desc     = e.get("description") or ""
                    item = {
                        "calendar_id": cal_id,
                        "summary": e.get("summary"),
                        "start": start_dt,
                        "end": end_dt,
                        "id": e.get("id"),
                        "status": e.get("status"),
                        "location": e.get("location"),
                        "htmlLink": e.get("htmlLink"),
                        "description": desc,
                        "attendees": e.get("attendees"),
                    }

                    events_all.append(item)

                    # If filters provided, include only matches in appointments
                    if phone_norm or email_norm:
                        if _match_event(e, phone_norm, email_norm):
                            appointments_filtered.append(item)

                remaining -= len(items)
                page_token = resp.get("nextPageToken")
                if not page_token:
                    break

        # Build response
        payload = {
            "vet": _normalize_vet(doctor),
            "events": events_all,  # <-- ALWAYS present
        }

        if phone_norm or email_norm:
            # When filtering, also include 'appointments' (subset) and count
            payload["appointments"] = appointments_filtered
            payload["count"] = len(appointments_filtered)
        else:
            payload["count"] = len(events_all)

        # Return 200 with empty arrays if none found (no 404s here)
        return payload

    except HttpError as e:
        return JSONResponse(status_code=500, content={"error": f"Google API error: {e}"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

async def has_conflict(service, calendar_id: str, start_iso: str, end_iso: str, *, buffer_minutes: int = 0) -> bool:
    """
    Returns True if ANY event blocks [start,end) on this calendar.
    Uses FreeBusy so overlaps are caught even if an event started earlier.
    """
    s = _rfc3339(start_iso)
    e = _rfc3339(end_iso)
    if not s or not e or e <= s:
        # treat bad inputs as conflicting to be safe
        return True

    if buffer_minutes:
        s -= timedelta(minutes=buffer_minutes)
        e += timedelta(minutes=buffer_minutes)

    s_utc = s.astimezone(UTC)
    e_utc = e.astimezone(UTC)

    body = {
        "timeMin": s_utc.isoformat().replace("+00:00", "Z"),
        "timeMax": e_utc.isoformat().replace("+00:00", "Z"),
        "items": [{"id": calendar_id}],
    }
    fb = service.freebusy().query(body=body).execute()
    busy = fb.get("calendars", {}).get(calendar_id, {}).get("busy", [])
    return len(busy) > 0


def _utc_iso(dt):
    """Convert datetime to ISO 8601 string format for Google Calendar API"""
    return dt.isoformat()

def event_matches(event, summary_substr=None, email=None, phone_digits=None):
    """
    Check if a calendar event matches the given search criteria.
    Returns True if the event matches any of the provided filters.
    """
    # Normalize phone to digits only
    phone_digits = _digits_only(phone_digits) if phone_digits else None

    # 1. Summary/title match
    if summary_substr:
        event_summary = (event.get("summary") or "").lower()
        if summary_substr.lower() in event_summary:
            return True

    # 2. Email match in attendees
    if email:
        norm_email = email.lower()
        for attendee in event.get("attendees", []):
            if attendee.get("email", "").lower() == norm_email:
                return True

    # 3. Phone match in description, summary, extendedProperties
    if phone_digits:
        haystacks = [
            event.get("summary") or "",
            event.get("description") or "",
        ]

        # Extended properties (private/shared metadata)
        ext_props = event.get("extendedProperties") or {}
        for scope in ("private", "shared"):
            props = ext_props.get(scope) or {}
            for k, v in props.items():
                haystacks.append(f"{k}:{v}")

        for text in haystacks:
            if phone_digits in _digits_only(text):
                return True

    return False

def _to_text(val):
    """Safely convert bytes or other objects to string."""
    if isinstance(val, bytes):
        try:
            return val.decode("utf-8", errors="ignore")
        except Exception:
            return str(val)
    return str(val)

def _sanitize(obj):
    """Recursively coerce bytes (and nested bytes) to str so JSONResponse can serialize."""
    if isinstance(obj, bytes):
        return obj.decode("utf-8", errors="ignore")
    if isinstance(obj, dict):
        return { _sanitize(k): _sanitize(v) for k, v in obj.items() }
    if isinstance(obj, (list, tuple, set)):
        return [ _sanitize(v) for v in obj ]
    return obj


def _event_contains_contact(evt: Dict[str, Any], *, email_norm: str, phone_digits: str) -> bool:
    """
    Return True only if BOTH the normalized email and digits-only phone are present
    somewhere in the event (attendees or description or summary), case-insensitive for email.
    """
    # Email checks (attendees + creator + organizer + description/summary)
    email_found = False
    phone_found = False

    # Attendees
    for a in (evt.get("attendees") or []):
        em = (a.get("email") or "").strip().lower()
        if em == email_norm:
            email_found = True
            break

    # Creator/Organizer fallback
    if not email_found:
        for key in ("creator", "organizer"):
            em = ((evt.get(key) or {}).get("email") or "").strip().lower()
            if em == email_norm:
                email_found = True
                break

    # Free-text fields for both email and phone
    haystacks = [
        (evt.get("description") or ""),
        (evt.get("summary") or ""),
        # location sometimes holds phone numbers added by staff
        (evt.get("location") or ""),
    ]
    text_all = " ".join(haystacks)
    if email_norm and (email_norm in text_all.lower()):
        email_found = True

    # Phone (digits-only) anywhere in the same free-text fields
    digits_all = "".join(ch for ch in text_all if ch.isdigit())
    if phone_digits and (phone_digits in digits_all):
        phone_found = True

    # Also scan attendees for phone stored in comment/displayName (some workflows stash it here)
    if not phone_found:
        for a in (evt.get("attendees") or []):
            comb = f"{a.get('displayName') or ''} {a.get('comment') or ''}"
            digits = "".join(ch for ch in comb if ch.isdigit())
            if phone_digits in digits:
                phone_found = True
                break

    return email_found and phone_found


# --- helpers: paste near your other utils/imports ---

def _classify_identifier(raw: str) -> str:
    """
    Classify the identifier the user provided.
    Returns one of: 'event_id', 'ical_uid', 'eid'
    """
    if not raw:
        return "event_id"
    s = raw.strip()
    if "@" in s:
        return "ical_uid"  # typical iCalUID like 'abc123@google.com'
    # Google event.id is URL-safe base; keep simple rule: if strictly [-_A-Za-z0-9], treat as event_id
    if all(c.isalnum() or c in "-_" for c in s):
        return "event_id"
    return "eid"           # probably the base64 'eid' from the web URL

def _parse_google_eid(eid: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Decode Google Calendar URL eid to (event_id, calendar_id).
    The decoded string is usually '<eventId> <calendarId>'.
    """
    try:
        pad = "=" * ((4 - len(eid) % 4) % 4)
        decoded = base64.urlsafe_b64decode(eid + pad).decode("utf-8", errors="ignore")
        parts = decoded.split()
        if len(parts) >= 2:
            return parts[0], parts[1]
    except Exception:
        pass
    return None, None
def _get_env_cal(key: str) -> str:
    val = (os.getenv(key) or "").strip()
    return val

def _cal_ids_map() -> dict:
    anita = _get_env_cal("ANITA_CAL_ID") or _get_env_cal("ANITA_CALENDAR_ID")
    rebecca = _get_env_cal("REBECCA_CAL_ID") or _get_env_cal("REBECCA_CALENDAR_ID")
    return {"anita": anita, "rebecca": rebecca}

def _clean_ids(ids):
    out = []
    for x in ids:
        x = (x or "").strip()
        if not x:
            continue
        out.append(x)
    # dedupe, preserve order
    seen = set()
    uniq = []
    for x in out:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq

def _validate_cal_id(label: str, cal_id: str):
    # Light sanity check: group calendars have this domain
    if "@group.calendar.google.com" not in cal_id:
        print(f"⚠️ Suspicious {label} calendar id: {cal_id!r}")

def _resolve_calendar_ids_for_any(vet: str | None) -> list[str]:
    m = _cal_ids_map()
    v = (vet or "").strip().lower()
    if v in ("all", "any", "*", ""):
        ids = _clean_ids([m.get("anita"), m.get("rebecca")])
    elif v == "anita":
        ids = _clean_ids([m.get("anita")])
    elif v == "rebecca":
        ids = _clean_ids([m.get("rebecca")])
    else:
        # Fallback: try normalize and map again
        nv = _normalize_vet(v)
        ids = _clean_ids([m.get(nv)])

    for label, cid in (("anita", m.get("anita")), ("rebecca", m.get("rebecca"))):
        if cid:
            _validate_cal_id(label, cid)
    return ids

# --- your function: REPLACE the whole body with this version ---

# --- NEW: Redis helpers (safe no-ops if Redis not configured) -----------------
async def _redis_scan_del(patterns: List[str]) -> Tuple[int, List[Tuple[str, int]]]:
    """
    Delete all keys matching given patterns.
    Returns (total_deleted, [(pattern, deleted_for_that_pattern), ...])
    """
    if not redis_client:
        return 0, []

    total = 0
    per_pat: List[Tuple[str, int]] = []

    for pat in patterns:
        deleted_for_pat = 0
        try:
            async for k in redis_client.scan_iter(pat, count=500):
                try:
                    await redis_client.delete(k)
                    deleted_for_pat += 1
                except Exception:
                    # swallow deletion error to continue sweep
                    pass
        except Exception:
            # swallow scan error to keep going on other patterns
            pass

        per_pat.append((pat, deleted_for_pat))
        total += deleted_for_pat

    # Verbose log of what actually happened
    if per_pat:
        dbg = ", ".join([f"{p}→{n}" for p, n in per_pat])
        logger.debug("redis_scan_del: %s | total=%d", dbg, total)

    return total, per_pat


def _norm_email(val: Optional[str]) -> Optional[str]:
    return (val or "").strip().lower() or None


def _ymd_from_evt_start(evt: Dict[str, Any]) -> Optional[str]:
    st = (evt.get("start") or {})
    raw = st.get("dateTime") or st.get("date") or ""
    if not raw:
        return None
    try:
        if "T" in raw:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt.date().isoformat()
        return datetime.fromisoformat(raw).date().isoformat()
    except Exception:
        return None
async def invalidate_calendar_cache_for_user(
    *,
    user_id: Optional[str],
    vet: Optional[str],
    email: Optional[str],
    phone: Optional[str],
    evt: Optional[Dict[str, Any]] = None,
    event_id: Optional[str] = None,   # 👈 NEW: allow passing event_id to clear mapping
) -> Dict[str, Any]:
    """
    Best-effort invalidation:
      - delete user-scoped, email-scoped, and phone-scoped caches
      - delete event->user mapping if event_id provided
      - bump per-user calver counter (if user_id known)
    """
    summary: Dict[str, Any] = {
        "deleted": 0,
        "bumped": False,
        "user_id": user_id or "",
        "patterns": [],
    }

    if not redis_client:
        return summary

    email_l = _norm_email(email)
    phone_d = _digits_only(phone)
    # capture the *exact* phone as it might have been written (including spaces)
    phone_exact = (phone or "").strip() or None

    # If you can, always normalize the *canonical* user identifier similarly to how you write user keys
    uid = (user_id or "").strip()

    # If the event had a start date, optionally target date-scoped keys
    ymd = _ymd_from_evt_start(evt) if evt else None

    patterns: List[str] = []

    # --- User-scoped keys (safe to delete; derived caches) ---
    if uid:
        patterns += [
            f"view:{uid}:*",
            f"free-slots:{uid}:*",
            f"chat:*:{uid}*",
            f"chat:{uid}:*",
            f"appt:{uid}:*",              # legacy per-user blobs (if any) – safe
            f"times:{uid}:*",
            f"tara-session:{uid}",
            f"booking-*:{uid}",
            f"reschedule-*:{uid}",
            f"cancel-*:{uid}",
            f"last-appointment:{uid}",
        ]
        if ymd:
            patterns.append(f"free-slots:{uid}:*:{ymd}")

    # --- Email-scoped (ONLY derived views; DO NOT delete index buckets) ---
    if email_l:
        patterns += [
            f"view:*:*:*:{email_l}",      # keep clearing views that embed email
            # ❌ REMOVE these (were deleting your index buckets)
            # f"appointments:{email_l}",
            # f"appointments:{email_l}:*",
        ]

    # --- Phone-scoped (ONLY derived views; DO NOT delete index buckets) ---
    if phone_d:
        patterns += [
            f"view:*:*:{phone_d}:*",      # safe derived views
            # ❌ REMOVE these (were deleting your index buckets)
            # f"appointments:{phone_d}",
            # f"appointments:{phone_d}:*",
        ]
    if phone_exact and phone_exact != phone_d:
        # you can still clear mis-keyed derived views, but DO NOT delete index buckets
        patterns += [
            # f"appointments:{phone_exact}",      # ❌ remove
            # f"appointments:{phone_exact}:*",    # ❌ remove
        ]


    # --- Doctor-specific views (if you ever key by vet/doctor) ---
    # If you have keys like view:{uid}:{doctor}:{phone}:{email}, you already covered most with wildcards above.
    # Add any explicit patterns here if you know the exact schema.

    # --- Execute sweep ---
    deleted, per_pat = await _redis_scan_del(patterns)
    summary["deleted"] = deleted
    summary["patterns"] = per_pat  # keep for debugging in logs/response if needed

    # --- Drop event->user mapping if present ---
    if event_id:
        try:
            summary["deleted"] += await redis_client.delete(f"event:{event_id}:user_id")
        except Exception:
            pass

    # --- Bump per-user calver counter if we have a known uid ---
    if uid:
        try:
            await redis_client.incr(f"calver:{uid}")
            summary["bumped"] = True
        except Exception:
            summary["bumped"] = False

    logger.debug("invalidate_calendar_cache_for_user summary=%s", summary)
    return summary
# --- NEW: key/cleanup helpers (place near other utils) ---
def normalize_phone(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    return digits[-10:] if digits else None

def _uniq_nonempty(items: Iterable[Optional[str]]) -> list[str]:
    out = []
    for s in items:
        if s and s not in out:
            out.append(s)
    return out

async def _read_appt_hash(redis_client, event_id: str) -> Dict[str, Any]:
    try:
        data = await redis_client.hgetall(f"appt:{event_id}")
        if not data:
            return {}
        decoded = {}
        for k, v in data.items():
            if isinstance(k, (bytes, bytearray)):
                k = k.decode()
            if isinstance(v, (bytes, bytearray)):
                v = v.decode()
            decoded[k] = v
        return decoded
    except Exception:
        return {}

async def _safe_del(redis_client, key: str) -> int:
    try:
        return await redis_client.delete(key)
    except Exception:
        return 0

async def _srem_if_exists(redis_client, key: str, member: str) -> int:
    try:
        typ = await redis_client.type(key)
        if isinstance(typ, (bytes, bytearray)):
            typ = typ.decode()
        if typ == "set":
            return await redis_client.srem(key, member)
        elif typ == "zset":
            return await redis_client.zrem(key, member)
        elif typ == "list":
            return await redis_client.lrem(key, 0, member)
        else:
            return 0
    except Exception:
        return 0

async def _del_key_if_empty(redis_client, key: str) -> int:
    try:
        typ = await redis_client.type(key)
        if isinstance(typ, (bytes, bytearray)): typ = typ.decode()
        if typ == "set":
            if await redis_client.scard(key) == 0: return await _safe_del(redis_client, key)
        if typ == "zset":
            if await redis_client.zcard(key) == 0: return await _safe_del(redis_client, key)
        if typ == "list":
            if await redis_client.llen(key) == 0: return await _safe_del(redis_client, key)
        return 0
    except Exception:
        return 0

# ✅ REPLACE old cleanup_after_cancel with this version
async def cleanup_after_cancel(
    redis_client,
    event_id: str,
    email: Optional[str] = None,
    phone: Optional[str] = None,
    user_id: Optional[str] = None,
    *,
    # safety knobs (tunable, keep defaults)
    max_seconds: float = 2.5,           # overall time budget
    fallback_scan_count: int = 200,     # SCAN COUNT hint
    fallback_max_keys: int = 2000,      # hard cap on keys processed in fallback
    list_window: int = 200,             # list items to inspect per key
    batch_delete_size: int = 256,       # reserved for future batching (not used below)
) -> Dict[str, Any]:
    """
    Remove event_id from:
      - set/zset indexes: apptidx:e:<email>, apptidx:p:<phone>, apptidx:p:<user_id>
      - legacy list buckets: appointments:<email>, appointments:<phone>, appointments:<user_id>
    Delete appt:{event_id} and event:{event_id}:user_id.
    Fallback SCAN (time-boxed) to strip from any apptidx:* or appointments:* that still contain it.
    """
    t0 = pytime.monotonic()
    deadline = t0 + max_seconds

    def timed_out() -> bool:
        return pytime.monotonic() >= deadline

    summary = {
        "event_id": event_id,
        "keys_checked": [],
        "members_removed": 0,
        "keys_deleted": 0,
        "fallback_hits": 0,
        "timings_ms": {},
        "capped": False,
        "timeout": False,
    }

    # --- helpers ---
    def _to_str(b):
        return b.decode() if isinstance(b, (bytes, bytearray)) else b

    def normalize_phone(s: Optional[str]) -> Optional[str]:
        if not s:
            return None
        d = re.sub(r"\D", "", str(s))
        return d or None

    async def _read_appt_hash(redis_client, ev_id: str) -> Dict[str, Any]:
        try:
            raw = await redis_client.hgetall(f"appt:{ev_id}")
            if not raw:
                return {}
            out = { _to_str(k): _to_str(v) for k, v in raw.items() }
            return out
        except Exception:
            return {}

    # ------ recover email/phone if missing (fast, bounded) ------
    appt = await _read_appt_hash(redis_client, event_id)
    email = (email or appt.get("email") or "").strip().lower() or None
    phone = normalize_phone(phone) or normalize_phone(appt.get("phone"))
    uid_digits = normalize_phone(user_id)

    # Candidate indexes
    set_keys = []
    if email:      set_keys.append(f"apptidx:e:{email}")
    if phone:      set_keys.append(f"apptidx:p:{phone}")
    if uid_digits: set_keys.append(f"apptidx:p:{uid_digits}")

    # Legacy list buckets
    list_keys = []
    if email:      list_keys.append(f"appointments:{email}")
    if phone:      list_keys.append(f"appointments:{phone}")
    if uid_digits: list_keys.append(f"appointments:{uid_digits}")

    # ---- Remove from sets/zsets (bounded) ----
    ts = pytime.monotonic()
    for k in set_keys:
        if timed_out(): break
        try:
            # try both zrem and srem; WRONGTYPE is ignored
            try:
                summary["members_removed"] += await redis_client.zrem(k, event_id)
            except Exception:
                pass
            try:
                summary["members_removed"] += await redis_client.srem(k, event_id)
            except Exception:
                pass

            # drop empty (best-effort, skip if time is tight)
            if not timed_out():
                typ = _to_str(await redis_client.type(k))
                if typ == "set":
                    if await redis_client.scard(k) == 0:
                        try:
                            summary["keys_deleted"] += await redis_client.unlink(k)
                        except Exception:
                            summary["keys_deleted"] += await redis_client.delete(k)
                elif typ == "zset":
                    if await redis_client.zcard(k) == 0:
                        try:
                            summary["keys_deleted"] += await redis_client.unlink(k)
                        except Exception:
                            summary["keys_deleted"] += await redis_client.delete(k)
        except Exception:
            pass
    summary["timings_ms"]["sets_phase"] = round((pytime.monotonic() - ts) * 1000, 1)

    # ---- Remove from lists (bounded window) ----
    tl = pytime.monotonic()
    for k in list_keys:
        if timed_out(): break
        try:
            typ = _to_str(await redis_client.type(k))
            if typ == "list":
                vals = await redis_client.lrange(k, 0, list_window)
                kept, removed = [], 0
                for v in vals:
                    s = _to_str(v)
                    if f"\"event_id\":\"{event_id}\"" in s:
                        removed += 1
                    else:
                        kept.append(s)
                if removed:
                    pipe = redis_client.pipeline(transaction=False)
                    pipe.delete(k)
                    for s in kept:
                        pipe.lpush(k, s)
                    pipe.expire(k, 60 * 60 * 24 * 90)
                    await pipe.execute()
                    summary["members_removed"] += removed
                # drop empty list
                llen = await redis_client.llen(k)
                if llen == 0:
                    try:
                        summary["keys_deleted"] += await redis_client.unlink(k)
                    except Exception:
                        summary["keys_deleted"] += await redis_client.delete(k)
        except Exception:
            pass
    summary["timings_ms"]["lists_phase"] = round((pytime.monotonic() - tl) * 1000, 1)

    summary["keys_checked"].extend(set_keys + list_keys)

    # ---- Delete hashes / mappings (fast) ----
    th = pytime.monotonic()
    try:
        try:
            summary["keys_deleted"] += await redis_client.unlink(f"appt:{event_id}")
        except Exception:
            summary["keys_deleted"] += await redis_client.delete(f"appt:{event_id}")
    except Exception:
        pass
    try:
        try:
            summary["keys_deleted"] += await redis_client.unlink(f"event:{event_id}:user_id")
        except Exception:
            summary["keys_deleted"] += await redis_client.delete(f"event:{event_id}:user_id")
    except Exception:
        pass
    summary["timings_ms"]["hashes_phase"] = round((pytime.monotonic() - th) * 1000, 1)

    if timed_out():
        summary["timeout"] = True
        summary["timings_ms"]["total"] = round((pytime.monotonic() - t0) * 1000, 1)
        return summary

    # ---- Fallback SCAN (time-boxed + hard cap) ----
    tf = pytime.monotonic()
    processed = 0
    try:
        for pattern in ("apptidx:*", "appointments:*"):
            if timed_out(): break
            cursor = b"0"
            while True:
                if timed_out() or processed >= fallback_max_keys:
                    summary["capped"] = True
                    break
                try:
                    cursor, keys = await redis_client.scan(
                        cursor=cursor,
                        match=pattern,
                        count=fallback_scan_count
                    )
                except Exception:
                    break

                keys = [ _to_str(k) for k in (keys or []) ]
                # Skip keys we already handled directly
                ks = [k for k in keys if k not in set_keys and k not in list_keys]

                for k in ks:
                    if timed_out() or processed >= fallback_max_keys:
                        summary["capped"] = True
                        break
                    processed += 1

                    # Try set/zset removal first
                    try:
                        summary["fallback_hits"] += await redis_client.srem(k, event_id)
                    except Exception:
                        pass
                    try:
                        summary["fallback_hits"] += await redis_client.zrem(k, event_id)
                    except Exception:
                        pass

                    # If it’s a list, rewrite a small window
                    try:
                        typ = _to_str(await redis_client.type(k))
                        if typ == "list":
                            vals = await redis_client.lrange(k, 0, list_window)
                            kept, removed = [], 0
                            for v in vals:
                                s = _to_str(v)
                                if f"\"event_id\":\"{event_id}\"" in s:
                                    removed += 1
                                else:
                                    kept.append(s)
                            if removed:
                                pipe = redis_client.pipeline(transaction=False)
                                pipe.delete(k)
                                for s in kept:
                                    pipe.lpush(k, s)
                                pipe.expire(k, 60 * 60 * 24 * 90)
                                await pipe.execute()
                                summary["fallback_hits"] += removed
                                # drop empty
                                if await redis_client.llen(k) == 0:
                                    try:
                                        summary["keys_deleted"] += await redis_client.unlink(k)
                                    except Exception:
                                        summary["keys_deleted"] += await redis_client.delete(k)
                    except Exception:
                        pass

                if cursor in (b"0", "0"):
                    break
                # yield to event loop in long scans
                if (processed % 500) == 0:
                    await asyncio.sleep(0)
    except Exception:
        pass

    summary["timings_ms"]["fallback_phase"] = round((pytime.monotonic() - tf) * 1000, 1)
    summary["timings_ms"]["total"] = round((pytime.monotonic() - t0) * 1000, 1)
    return summary

# ✅ REPLACE old cache_booking_indexes with this version
async def cache_booking_indexes(redis_client, event_id: str, email: Optional[str], phone: Optional[str]):
    email = (email or "").strip().lower() or None
    phone = normalize_phone(phone)

    # Set-indexes (no conflict with list buckets)
    if email:
        await redis_client.sadd(f"apptidx:e:{email}", event_id)
        await redis_client.expire(f"apptidx:e:{email}", 60 * 60 * 24 * 90)
    if phone:
        await redis_client.sadd(f"apptidx:p:{phone}", event_id)
        await redis_client.expire(f"apptidx:p:{phone}", 60 * 60 * 24 * 90)


# --- Existing logger / helpers you already had --------------------------------
logger = logging.getLogger("calendar")
def _as_text(val):
    if isinstance(val, bytes):
        try:
            return val.decode("utf-8", errors="ignore")
        except Exception:
            return str(val)
    return str(val)


# ======================= UPDATED smart_cancel_event ============================
async def smart_cancel_event(
    service,
    vet: Optional[str] = "rebecca",
    *,
    user_id: Optional[str] = None,  # 👈 NEW: pass user_id so we can invalidate cache
    event_id: Optional[str] = None,
    email: Optional[str] = None,
    phone: Optional[str] = None,
    lookahead_days: int = 365,
    max_scan: int = 200,
    # Google Calendar notification behavior
    send_updates: Literal["all", "none", "externalOnly"] = "all",
    # NEW: send your own branded cancel email like you do on create()
    also_send_email: bool = True,
):
    """
    Cancel an appointment via service account.

    Modes:
      - If `event_id` is provided -> cancel directly by identifier across the resolved calendars
        (supports event.id, iCalUID, or URL eid; tries vet calendars, then ALL, then calendarList()).
        If not found, optionally fall back to email+phone, else return idempotent success.
      - Otherwise -> require BOTH `email` and `phone`, scan ONLY FUTURE events within [now, now + lookahead_days]
        across the resolved calendars (one vet or ALL), and cancel the single matching event.
    """
    try:
        # -------- helpers for custom email (uses your stored description format) --------
        def _evt_start_str(evt: Dict[str, Any]) -> str:
            st = (evt.get("start") or {})
            return st.get("dateTime") or st.get("date") or ""

        def _evt_summary(evt: Dict[str, Any]) -> str:
            return evt.get("summary") or ""

        def _extract_owner(evt: Dict[str, Any]) -> tuple[Optional[str], Optional[str]]:
            """
            Pull (name, email) for the primary customer.
            Strategy:
              1) first attendee email
              2) parse description: "Pet owner: {name} • Phone: ... • Email: {email} • Vet: ..."
            """
            # 1) attendee path
            for a in (evt.get("attendees") or []):
                em = (a or {}).get("email")
                if em:
                    return None, em

            # 2) description parse
            desc = (evt.get("description") or "") or ""
            name = None
            em = None
            try:
                if "Pet owner:" in desc:
                    name = desc.split("Pet owner:", 1)[1].split("•", 1)[0].strip()
                if "Email:" in desc:
                    em = desc.split("Email:", 1)[1].split("•", 1)[0].strip()
            except Exception:
                pass
            return name or None, em or None

        def _extract_phone_digits(evt: Dict[str, Any]) -> Optional[str]:
            desc = (evt.get("description") or "") or ""
            m = re.search(r"Phone:\s*([^•\n\r]+)", desc)
            if not m:
                return None
            return _digits_only(m.group(1))

        async def _maybe_send_cancel_email(evt: Dict[str, Any]):
            """Send your branded cancellation email after a successful delete (best-effort)."""
            if not also_send_email:
                return
            try:
                cust_name, cust_email = _extract_owner(evt)
                # fall back to first attendee if no parsed email
                if not cust_email:
                    recips = [a.get("email") for a in (evt.get("attendees") or []) if a.get("email")]
                    if not recips:
                        return
                    cust_email = recips[0]

                start_iso = _evt_start_str(evt)
                summary = _evt_summary(evt)

                fn = globals().get("send_cancellation_email") or globals().get("send_confirmation_email")
                if fn:
                    if fn.__name__ == "send_confirmation_email":
                        args = (cust_name, cust_email, start_iso, f"Cancelled: {summary}")
                    else:
                        args = (cust_name, cust_email, start_iso, summary)

                    if inspect.iscoroutinefunction(fn):
                        await fn(*args)
                    else:
                        fn(*args)

                try:
                    _safe_log(f"✉️ Cancellation email attempted to {cust_email} for {summary} @ {start_iso}")
                except Exception:
                    pass
            except Exception as mail_err:
                try:
                    _safe_log(f"✉️ Cancellation email failed (non-fatal): {mail_err}")
                except Exception:
                    print("Cancellation email failed (non-fatal):", str(mail_err).encode("ascii", "backslashreplace").decode("ascii"))

        # -------- resolve calendars --------
        try:
            cal_ids = _resolve_calendar_ids_for_any(vet)
            print("cal_ids:", cal_ids)
        except RuntimeError as e:
            return JSONResponse(status_code=400, content={"error": str(e)})

        if not cal_ids:
            return JSONResponse(status_code=400, content={"error": "No calendar IDs resolved for requested vet(s)."})

        # ---------- helpers ----------
        def _expanded_try_ids() -> list[str]:
            try:
                all_ids = _resolve_calendar_ids_for_any("all")
            except RuntimeError:
                all_ids = []
            seen, merged = set(), []
            for cid in list(cal_ids) + list(all_ids):
                if cid and cid not in seen:
                    seen.add(cid)
                    merged.append(cid)
            return merged

        def _calendarlist_ids() -> list[str]:
            out = []
            try:
                token = None
                while True:
                    resp = service.calendarList().list(pageToken=token, maxResults=250).execute()
                    for item in (resp.get("items") or []):
                        cid = (item.get("id") or "").strip()
                        if cid and cid not in out:
                            out.append(cid)
                    token = resp.get("nextPageToken")
                    if not token:
                        break
            except Exception:
                pass
            return out

        def _is_not_found(he: HttpError) -> bool:
            status = getattr(getattr(he, "resp", None), "status", None)
            msg = _to_text(getattr(he, "content", None) or he)
            return (status in (404, 410)) or ("Not Found" in msg) or ("Gone" in msg)

        def _try_delete_by_event_id(_cal_id: str, _ev_id: str):
            evt_local = None
            try:
                evt_local = service.events().get(calendarId=_cal_id, eventId=_ev_id).execute()
                service.events().delete(
                    calendarId=_cal_id,
                    eventId=_ev_id,
                    sendUpdates=send_updates,
                ).execute()
                return True, evt_local, None
            except HttpError as he:
                if _is_not_found(he):
                    return False, None, he
                return False, None, he
            except Exception as ex:
                return False, None, ex

        def _search_and_delete_by_icaluid(_ical_uid: str, try_ids: list[str]):
            for cid in try_ids:
                try:
                    resp = service.events().list(
                        calendarId=cid, iCalUID=_ical_uid, singleEvents=True, maxResults=5
                    ).execute()
                    items = resp.get("items", []) or []
                    if not items:
                        continue
                    ev = items[0]
                    service.events().delete(
                        calendarId=cid,
                        eventId=ev["id"],
                        sendUpdates=send_updates,
                    ).execute()
                    return True, ev, cid
                except Exception:
                    continue
            return False, None, None

       
        # === local invalidation + cleanup wrapper (DROP-IN) ===
        async def _after_success_invalidate(
            evt_obj,
            fallback_email,
            fallback_phone,
            supplied_event_id: Optional[str] = None,
        ):
            try:
                # derive email/phone + a reliable event_id for cache cleanup
                _, evt_email = _extract_owner(evt_obj or {})
                evt_phone = _extract_phone_digits(evt_obj or {}) or None
                ev_for_cache = (evt_obj or {}).get("id") or supplied_event_id
                if not ev_for_cache:
                    logger.warning("after_success_invalidate: missing event_id; skipping precise cleanup")
                    return

                # 1) invalidate cached views (timed)
                t0 = pytime.monotonic()
                inv = await invalidate_calendar_cache_for_user(
                    user_id=user_id,
                    vet=_normalize_vet(vet) if vet else "all",
                    email=evt_email or fallback_email,
                    phone=evt_phone or fallback_phone,
                    evt=evt_obj,
                    event_id=ev_for_cache,
                )
                inv_ms = (pytime.monotonic() - t0) * 1000.0

                # 2) cleanup redis indices (time-boxed; defer if slow)
                async def _do_cleanup():
                    return await cleanup_after_cancel(
                        redis_client,
                        event_id=ev_for_cache,
                        email=evt_email or fallback_email,
                        phone=evt_phone or fallback_phone,
                        user_id=user_id,
                    )

                try:
                    t1 = pytime.monotonic()
                    cln = await asyncio.wait_for(_do_cleanup(), timeout=2.5)
                    cleanup_ms = (pytime.monotonic() - t1) * 1000.0
                    logger.info(
                        "cancel_invalidate: inv=%s (%.1fms); cleanup=%s (%.1fms)",
                        inv, inv_ms, cln, cleanup_ms
                    )
                except asyncio.TimeoutError:
                    asyncio.create_task(_do_cleanup())
                    logger.warning(
                        "cleanup_after_cancel timed out (>2.5s). Deferred to background task. inv=%s (%.1fms)",
                        inv, inv_ms
                    )

            except Exception:
                logger.exception("after_success_invalidate failed")

        # === Fast path: delete by explicit identifier (event.id | iCalUID | URL eid) ===
        if event_id:
            ident = event_id.strip()
            kind = _classify_identifier(ident)
            try_ids = _expanded_try_ids()

            # A) Direct Google event.id
            if kind == "event_id":
                # 1) configured ids (vet + all)
                for cid in try_ids:
                    ok, evt_found, err = _try_delete_by_event_id(cid, ident)
                    if ok:
                        await _maybe_send_cancel_email(evt_found)
                        await _after_success_invalidate(evt_found, email, phone,supplied_event_id=ident)  # 👈 invalidate/bump
                        return _sanitize({
                            "status": "cancelled",
                            "event_id": ident,
                            "matched_by": "event_id",
                            "vet": _normalize_vet(vet) if vet else "all",
                            "calendar_id": cid,
                            "summary": (evt_found or {}).get("summary"),
                            "start": ((evt_found or {}).get("start") or {}).get("dateTime") or ((evt_found or {}).get("start") or {}).get("date"),
                            "end": ((evt_found or {}).get("end") or {}).get("dateTime") or ((evt_found or {}).get("end") or {}).get("date"),
                        })

                # 2) ultimate fallback: every visible calendar
                all_visible = _calendarlist_ids()
                for cid in all_visible:
                    if cid in try_ids:
                        continue
                    ok, evt_found, err = _try_delete_by_event_id(cid, ident)
                    if ok:
                        await _maybe_send_cancel_email(evt_found)
                        await _after_success_invalidate(evt_found, email, phone,supplied_event_id=ident)
                        return _sanitize({
                            "status": "cancelled",
                            "event_id": ident,
                            "matched_by": "event_id",
                            "vet": "all",
                            "calendar_id": cid,
                            "summary": (evt_found or {}).get("summary"),
                            "start": ((evt_found or {}).get("start") or {}).get("dateTime") or ((evt_found or {}).get("start") or {}).get("date"),
                            "end": ((evt_found or {}).get("end") or {}).get("dateTime") or ((evt_found or {}).get("end") or {}).get("date"),
                        })

                # 3) Not found -> idempotent success + still invalidate broadly for this user
                await _after_success_invalidate(None, email, phone,supplied_event_id=ident)
                return _sanitize({
                    "status": "already_cancelled",
                    "event_id": ident,
                    "matched_by": "event_id",
                    "note": "Event not found by ID across accessible calendars; treating as already cancelled.",
                })

            # B) iCalUID path
            if kind == "ical_uid":
                ok, ev, cid = _search_and_delete_by_icaluid(ident, try_ids)
                if ok:
                    await _maybe_send_cancel_email(ev)
                    await _after_success_invalidate(ev, email, phone)
                    return _sanitize({
                        "status": "cancelled",
                        "event_id": ev["id"],
                        "matched_by": "iCalUID",
                        "vet": _normalize_vet(vet) if vet else "all",
                        "calendar_id": cid,
                        "summary": ev.get("summary"),
                        "start": (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date"),
                        "end": (ev.get("end") or {}).get("dateTime") or (ev.get("end") or {}).get("date"),
                    })
                # widen to all visible calendars; if still not found, idempotent success
                all_visible = _calendarlist_ids()
                ok, ev, cid = _search_and_delete_by_icaluid(ident, [c for c in all_visible if c not in try_ids])
                if ok:
                    await _maybe_send_cancel_email(ev)
                    await _after_success_invalidate(ev, email, phone)
                    return _sanitize({
                        "status": "cancelled",
                        "event_id": ev["id"],
                        "matched_by": "iCalUID",
                        "vet": "all",
                        "calendar_id": cid,
                        "summary": ev.get("summary"),
                        "start": (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date"),
                        "end": (ev.get("end") or {}).get("dateTime") or (ev.get("end") or {}).get("date"),
                    })
                await _after_success_invalidate(None, email, phone,supplied_event_id=ident)
                return _sanitize({
                    "status": "already_cancelled",
                    "event_id": ident,
                    "matched_by": "iCalUID",
                    "note": "iCalUID not found across accessible calendars; treating as already cancelled.",
                })

            # C) URL eid path
            if kind == "eid":
                ev_id, eid_cal = _parse_google_eid(ident)
                if ev_id and eid_cal:
                    ok, evt_found, _ = _try_delete_by_event_id(eid_cal, ev_id)
                    if ok:
                        await _maybe_send_cancel_email(evt_found)
                        await _after_success_invalidate(evt_found, email, phone)
                        return _sanitize({
                            "status": "cancelled",
                            "event_id": ev_id,
                            "matched_by": "eid",
                            "vet": _normalize_vet(vet) if vet else "all",
                            "calendar_id": eid_cal,
                            "summary": (evt_found or {}).get("summary"),
                            "start": ((evt_found or {}).get("start") or {}).get("dateTime") or ((evt_found or {}).get("start") or {}).get("date"),
                            "end": ((evt_found or {}).get("end") or {}).get("dateTime") or ((evt_found or {}).get("end") or {}).get("date"),
                        })
                    for cid in [c for c in try_ids if c != eid_cal]:
                        ok, evt_found, _ = _try_delete_by_event_id(cid, ev_id)
                        if ok:
                            await _maybe_send_cancel_email(evt_found)
                            await _after_success_invalidate(evt_found, email, phone)
                            return _sanitize({
                                "status": "cancelled",
                                "event_id": ev_id,
                                "matched_by": "eid",
                                "vet": _normalize_vet(vet) if vet else "all",
                                "calendar_id": cid,
                                "summary": (evt_found or {}).get("summary"),
                                "start": ((evt_found or {}).get("start") or {}).get("dateTime") or ((evt_found or {}).get("start") or {}).get("date"),
                                "end": ((evt_found or {}).get("end") or {}).get("dateTime") or ((evt_found or {}).get("end") or {}).get("date"),
                            })
                    all_visible = _calendarlist_ids()
                    for cid in [c for c in all_visible if c not in try_ids and c != eid_cal]:
                        ok, evt_found, _ = _try_delete_by_event_id(cid, ev_id)
                        if ok:
                            await _maybe_send_cancel_email(evt_found)
                            await _after_success_invalidate(evt_found, email, phone)
                            return _sanitize({
                                "status": "cancelled",
                                "event_id": ev_id,
                                "matched_by": "eid",
                                "vet": "all",
                                "calendar_id": cid,
                                "summary": (evt_found or {}).get("summary"),
                                "start": ((evt_found or {}).get("start") or {}).get("dateTime") or ((evt_found or {}).get("start") or {}).get("date"),
                                "end": ((evt_found or {}).get("end") or {}).get("dateTime") or ((evt_found or {}).get("end") or {}).get("date"),
                            })

                await _after_success_invalidate(None, email, phone,supplied_event_id=ident)
                return _sanitize({
                    "status": "already_cancelled",
                    "event_id": ident,
                    "matched_by": "eid",
                    "note": "EID not decodable or event not found; treating as already cancelled.",
                })

        # === Email+Phone path (future-only, across all resolved calendars) ===
        email_norm = (email or "").strip().lower() or None
        phone_digits = _digits_only(phone)

        if not (email_norm and phone_digits):
            return JSONResponse(
                status_code=400,
                content={"error": "Provide both email and phone when event_id is not supplied."}
            )

        now = datetime.now(timezone.utc)
        time_min = now
        time_max = now + timedelta(days=lookahead_days)

        server_q = email_norm
        candidates: List[Dict[str, Any]] = []

        for cal_id in cal_ids:
            page_token = None
            scanned = 0
            while scanned < max_scan:
                params = dict(
                    calendarId=cal_id,
                    singleEvents=True,
                    orderBy="startTime",
                    timeMin=_utc_iso(time_min),
                    timeMax=_utc_iso(time_max),
                    maxResults=min(100, max_scan - scanned),
                    pageToken=page_token,
                    showDeleted=False,
                    q=server_q,
                )
                resp = service.events().list(**params).execute()
                items = resp.get("items", []) or []
                scanned += len(items)

                for e in items:
                    start_dt = ((e.get("start") or {}).get("dateTime")
                                or (e.get("start") or {}).get("date"))
                    if start_dt and "T" not in start_dt:
                        start_cmp = datetime.fromisoformat(start_dt).replace(tzinfo=timezone.utc)
                    else:
                        start_cmp = datetime.fromisoformat(start_dt) if start_dt else None
                    if start_cmp and start_cmp < now:
                        continue

                    if _event_contains_contact(e, email_norm=email_norm, phone_digits=phone_digits):
                        e["_calendarId"] = cal_id
                        candidates.append(e)

                page_token = resp.get("nextPageToken")
                if not page_token:
                    break

        if not candidates:
            return JSONResponse(status_code=404, content={"error": "No future event matched the provided email+phone."})

        if len(candidates) > 1:
            shortlist = []
            for e in candidates[:10]:
                shortlist.append({
                    "event_id": e.get("id"),
                    "summary": e.get("summary"),
                    "start": (e.get("start") or {}).get("dateTime") or (e.get("start") or {}).get("date"),
                    "end": (e.get("end") or {}).get("dateTime") or (e.get("end") or {}).get("date"),
                    "calendar_id": e.get("_calendarId"),
                    "attendees": [
                        {"email": a.get("email"), "responseStatus": a.get("responseStatus")}
                        for a in (e.get("attendees") or [])
                    ],
                })
            return JSONResponse(
                status_code=409,
                content=_sanitize({
                    "error": "multiple_matches",
                    "message": "Multiple future events match email+phone across calendars. Please choose one by event_id.",
                    "candidates": shortlist,
                })
            )

        # Exactly one match → cancel it
        evt = candidates[0]
        cal_id = evt.get("_calendarId")
        ev_id = evt.get("id")

        service.events().delete(
            calendarId=cal_id,
            eventId=ev_id,
            sendUpdates=send_updates,
        ).execute()

        await _maybe_send_cancel_email(evt)
        await _after_success_invalidate(evt, email_norm, phone_digits,supplied_event_id=evt.get("id"))  # 👈 invalidate/bump

        return _sanitize({
            "status": "cancelled",
            "event_id": ev_id,
            "matched_by": "email_phone",
            "vet": _normalize_vet(vet) if vet else "all",
            "calendar_id": cal_id,
            "summary": evt.get("summary"),
            "start": (evt.get("start") or {}).get("dateTime") or (evt.get("start") or {}).get("date"),
            "end": (evt.get("end") or {}).get("dateTime") or (evt.get("end") or {}).get("date"),
        })

    except HttpError as e:
        code = getattr(getattr(e, "resp", None), "status", None) or 500
        return JSONResponse(
            status_code=code,
            content=_sanitize({
                "error": "Google API error",
                "details": _to_text(getattr(e, "content", None) or e),
            })
        )
    except Exception as e:
        logger.exception("smart_cancel_event failed")
        return JSONResponse(
            status_code=500,
            content=_sanitize({
                "error": "Failed to cancel appointment",
                "details": _to_text(e),
            })
        )


# =========================== UPDATED CancelBody + Route ========================

# ----------------- helpers (new) -----------------


async def _infer_user_id_from_event(event_id: Optional[str]) -> Optional[str]:
    """
    Find user_id for a given event_id using multiple strategies:
      1) event:{event_id}:user_id   (fast path if you set it on create/reschedule)
      2) appointments:*             (your actual cache keys)
      3) appt:* / tara-session:*    (legacy/other caches)
    Returns a user_id string (digits-only if phone-derived), or None.
    """
    if not event_id:
        return None

    # ---- 1) Direct mapping (SETEX event:{id}:user_id <ttl> <user_id>) ----
    try:
        uid = await redis_client.get(f"event:{event_id}:user_id")
        if uid:
            return uid.decode() if isinstance(uid, (bytes, bytearray)) else str(uid)
    except Exception:
        pass

    # Helper: robustly search an object/list blob for matching event_id and derive phone/email
    def _search_blob_for_event(blob: Any) -> Optional[str]:
        try:
            if isinstance(blob, dict):
                if str(blob.get("event_id")) == event_id:
                    phone = blob.get("phone") or blob.get("user_id")
                    if phone:
                        d = _digits_only(phone)
                        return d[-10:] if len(d) >= 10 else (d or None)
                # Sometimes nested
                for v in blob.values():
                    found = _search_blob_for_event(v)
                    if found:
                        return found
            elif isinstance(blob, list):
                for item in blob:
                    found = _search_blob_for_event(item)
                    if found:
                        return found
            elif isinstance(blob, (str, bytes, bytearray)):
                text = blob.decode() if isinstance(blob, (bytes, bytearray)) else blob
                if event_id in text:
                    # Can't reliably derive user_id from free text
                    return None
        except Exception:
            return None
        return None

    # ---- 2) appointments:* (email/phone scoped) ----
    try:
        async for key in redis_client.scan_iter("appointments:*"):
            try:
                raw = await redis_client.get(key)
                if not raw:
                    continue

                # key suffix (email or phone, sometimes with spaces)
                k = key.decode() if isinstance(key, (bytes, bytearray)) else str(key)
                suffix = k.split("appointments:", 1)[1] if ":" in k else k

                # Try JSON decode; gracefully handle bytes
                val = None
                try:
                    val = json.loads(raw.decode() if isinstance(raw, (bytes, bytearray)) else raw)
                except Exception:
                    # If raw isn't JSON, still try substring match
                    text = raw.decode() if isinstance(raw, (bytes, bytearray)) else str(raw)
                    if event_id in text:
                        # If key looks like a phone, derive user_id from key
                        d = _digits_only(suffix)
                        if d:
                            return d[-10:] if len(d) >= 10 else d
                        # Could be an email bucket; no direct user_id
                        continue

                # JSON path: look inside for the appointment
                found_uid = _search_blob_for_event(val)
                if found_uid:
                    return found_uid

                # If nothing inside matched, but raw contains event_id and suffix is phone-like, use suffix
                text = None
                try:
                    text = raw.decode() if isinstance(raw, (bytes, bytearray)) else str(raw)
                except Exception:
                    text = None

                if text and (event_id in text):
                    d = _digits_only(suffix)
                    if d:
                        return d[-10:] if len(d) >= 10 else d
            except Exception:
                continue
    except Exception:
        pass

    # ---- 3) Legacy/other caches you had earlier ----
    try:
        async for key in redis_client.scan_iter("appt:*"):
            try:
                raw = await redis_client.get(key)
                if not raw:
                    continue
                data = json.loads(raw.decode() if isinstance(raw, (bytes, bytearray)) else raw)
                if str(data.get("event_id")) == event_id:
                    k = key.decode() if isinstance(key, (bytes, bytearray)) else str(key)
                    m = re.match(r"^appt:([^:]+)", k)
                    if m:
                        return m.group(1)
                    phone = data.get("phone")
                    if phone:
                        d = _digits_only(phone)
                        return d[-10:] if len(d) >= 10 else (d or None)
            except Exception:
                continue
    except Exception:
        pass

    try:
        async for key in redis_client.scan_iter("tara-session:*"):
            raw = await redis_client.get(key)
            if not raw:
                continue
            try:
                s = json.loads(raw.decode() if isinstance(raw, (bytes, bytearray)) else raw)
                if str(s.get("event_id")) == event_id:
                    ks = key.decode() if isinstance(key, (bytes, bytearray)) else str(key)
                    return ks.split(":", 1)[1]
            except Exception:
                continue
    except Exception:
        pass

    return None


async def _best_effort_invalidate_from_event(
    *,
    event_id: Optional[str],
    email: Optional[str],
    phone_digits: Optional[str],
    vet_for_log: str,
) -> Dict[str, Any]:
    """
    If caller didn’t provide user_id, try to infer it; if found, call your
    existing `invalidate_calendar_cache_for_user`. Returns a summary dict.
    """
    inferred = await _infer_user_id_from_event(event_id)
    if not inferred and phone_digits:
        inferred = phone_digits[-10:] if len(phone_digits) >= 10 else phone_digits

    if not inferred:
        logger.debug("cache_invalidate: No user_id (inferred) available; skipping.")
        return {"deleted": 0, "bumped": False, "user_id": ""}

    summary = await invalidate_calendar_cache_for_user(
        user_id=inferred,
        vet=vet_for_log,
        email=email,
        phone=phone_digits,
        evt=None,
        event_id=event_id,
    )
    logger.info("cache_invalidate(user_id=%s) -> %s", inferred, summary)
    return summary


class CancelBody(BaseModel):
    user_id: Optional[str] = None
    event_id: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    vet: Optional[str] = Field(default=None, alias="stylist")  # accept 'stylist'

    lookahead_days: int = 365
    max_scan: int = 200
    notify: bool = True

    class Config:
        allow_population_by_field_name = True
        allow_population_by_alias = True

# ----------------- route (drop-in) -----------------

@router.post("/calendar/cancel")
async def cancel_event(body: CancelBody, request: Request):
    try:
        raw = await request.body()
        logger.info("POST %s body=%s", request.url.path, _as_text(raw))

        has_event_id = bool(body.event_id)
        has_email_phone = bool(body.email and body.phone)

        # Prefer event_id when both are present
        if has_event_id and has_email_phone:
            logger.warning("Both event_id and email+phone provided; proceeding with event_id and ignoring email/phone.")

        if not has_event_id and not has_email_phone:
            logger.warning("Invalid input: neither event_id nor email+phone provided.")
            return JSONResponse(
                status_code=400,
                content={"error": "Provide event_id OR both email and phone."},
            )

        # Pull user_id from body, query, or header (may still be None)
        user_id = body.user_id or request.query_params.get("user_id") or request.headers.get("X-User-Id")
        if user_id:
            user_id = _digits_only(user_id) or user_id
        else:
            logger.debug("No user_id supplied; will try best-effort invalidation via event_id/phone.")

        requested_vet = body.vet or "all"
        vet_for_log = requested_vet if requested_vet == "all" else _normalize_vet(requested_vet)
        logger.debug("Requested vet=%s (passing through to smart_cancel_event)", vet_for_log)

        # Calendar service
        try:
            service = get_calendar_service()
            logger.debug("Calendar service created: %s", type(service))
        except Exception as svc_err:
            logger.exception("Failed to create calendar service")
            return JSONResponse(
                status_code=500,
                content={"error": "Calendar service init failed", "details": str(svc_err)},
            )

        notify_flag = bool(getattr(body, "notify", True))
        send_updates = "all" if notify_flag else "none"
        also_send_email = notify_flag

        # Normalize inputs once
        email_norm = (str(body.email).strip().lower()) if body.email else None
        phone_digits = _digits_only(body.phone) if body.phone else None

        # Build call
        kwargs = dict(
            service=service,
            vet=requested_vet,
            user_id=user_id,
            lookahead_days=body.lookahead_days,
            max_scan=body.max_scan,
            send_updates=send_updates,
            also_send_email=also_send_email,
        )

        if has_event_id:
            logger.debug("Cancelling by event_id=%s (vet=%s)", body.event_id, vet_for_log)
            kwargs.update(event_id=body.event_id, email=email_norm, phone=phone_digits)
            result = await smart_cancel_event(**kwargs)
        else:
            logger.debug("Cancelling by email+phone; email=%s phone=%s vet=%s", email_norm, phone_digits, vet_for_log)
            kwargs.update(email=email_norm, phone=phone_digits)
            result = await smart_cancel_event(**kwargs)

        # --- Normalize response & invalidate caches ---
        logger.debug("smart_cancel_event result type: %s", type(result))

        def _extract_status_and_event_id(res):
            """
            Returns (status, payload_dict, event_id_from_payload)
            Works for JSONResponse or dict.
            """
            if isinstance(res, JSONResponse):
                try:
                    payload_bytes = res.body or b""
                    data = json.loads(payload_bytes.decode("utf-8") or "{}")
                    status = data.get("status")
                    ev_id  = data.get("event_id") or (data.get("data") or {}).get("event_id")
                    return status, data, ev_id
                except Exception:
                    return None, None, None
            if isinstance(res, dict):
                status = res.get("status")
                ev_id  = res.get("event_id") or (res.get("data") or {}).get("event_id")
                return status, res, ev_id
            return None, None, None

        status, payload, ev_from_payload = _extract_status_and_event_id(result)

        # Use request event_id if provided; else whatever the payload exposed
        event_id_for_invalidation = body.event_id if has_event_id else ev_from_payload

        if status in ("cancelled", "already_cancelled"):
    # derive final event_id we should purge from indexes
            ev_for_cleanup = event_id_for_invalidation

            # 1) Derived cache invalidation (safe: no appointments:* deletions here)
            if user_id:
                inv = await invalidate_calendar_cache_for_user(
                    user_id=user_id,
                    vet=vet_for_log,
                    email=email_norm,
                    phone=phone_digits,
                    evt=None,
                    event_id=ev_for_cleanup,
                )
            else:
                inv = await _best_effort_invalidate_from_event(
                    event_id=ev_for_cleanup,
                    email=email_norm,
                    phone_digits=phone_digits,
                    vet_for_log=vet_for_log,
                )

            # 2) 🔧 Precise member-level cleanup (sets + lists + hashes)
            try:
                cln = await cleanup_after_cancel(
                    redis_client,
                    event_id=ev_for_cleanup,
                    email=email_norm,
                    phone=phone_digits,
                    user_id=user_id,
                )
            except Exception as e:
                cln = {"error": str(e)}

            logger.info("route_cancel_cleanup: inv=%s; cleanup=%s", inv, cln)

            # Preserve original result form
            if isinstance(result, JSONResponse):
                return result
            return JSONResponse(
                status_code=(payload or {}).get("status_code", 200),
                content={**(payload or {}), "cache": {"invalidate": inv, "cleanup": cln}},
            )


        # Not a cancel status: return as-is
        if isinstance(result, JSONResponse):
            return result
        return JSONResponse(status_code=(payload or {}).get("status_code", 200) if payload else 200, content=payload or {"ok": True})

    except HttpError as e:
        logger.exception("Google API error in /calendar/cancel")
        return JSONResponse(
            status_code=500,
            content={"error": "Google API error", "details": _as_text(getattr(e, "content", None) or e)},
        )
    except Exception as e:
        logger.exception("Unhandled error in /calendar/cancel")
        return JSONResponse(
            status_code=500,
            content={"error": "Internal server error", "details": str(e)},
        )

# --- 1) Model: make start/end optional so GPT fallback can run ---

# Pydantic model
class ParseBody(BaseModel):
    user_id: str
    name: str
    email: EmailStr
    phone: str
    vet: Optional[str] = None
    stylist: Optional[str] = None
    start: Optional[str] = None
    end: Optional[str] = None
    command: Optional[str] = None

    # NEW: chat UI can send the selected service + species
    service_key: Optional[str] = None   # e.g. "wellness", "vaccines", "dental", ...
    species: Optional[str] = None       # optional: "dog" | "cat"


@router.post("/calendar/parse")
async def parse_and_create_event(body: ParseBody):
    parsed: dict = {}  # keep this for error path suggestions
    try:
        data = body.dict()
        command = (data.get("command") or "").strip()
        lower_command = command.lower()
        action = (data.get("action") or "").strip().lower()  # "book" | "reschedule" | "cancel" | ""

        # ---- Small talk / FAQs ----
        if any(kw in lower_command for kw in ["how are you", "how's it going"]):
            return JSONResponse(content={"message": "🐾 I’m all paws and processors! How can I help with your pet’s appointment today?"})

        # ---- Show selectable services to the chat UI ----
        if any(kw in lower_command for kw in ["what do you offer", "services", "what services", "available options", "menu", "offerings", "show services"]):
            options = [
                {"key": key, "label": label, "emoji": _SERVICE_EMOJI.get(key, _EMOJI_FALLBACK)}
                for key, label in _SERVICE_LABEL.items()
            ]
            return JSONResponse(content={
                "message": "Choose a service to continue:",
                "service_options": options,
                "hint": "Post your choice back as service_key to this same endpoint."
            })

        # ---- Inputs (be tolerant; FE may omit some fields during reschedule) ----
        user_id = (data.get("user_id") or "").strip()
        name    = (data.get("name") or "Client").strip() or "Client"
        email   = (data.get("email") or "").strip()
        if not email:
            return JSONResponse(status_code=400, content={"error": "Missing email."})

        phone_raw = (data.get("phone") or "").strip()
        phone_norm = re.sub(r"\D", "", phone_raw)
        if len(phone_norm) > 10:
            phone_norm = phone_norm[-10:]
        if not phone_norm:
            return JSONResponse(status_code=400, content={"error": "Missing phone number."})

        def _fmt_us(n: str) -> str:
            return f"({n[0:3]}) {n[3:6]}-{n[6:]}" if len(n) == 10 else n
        phone_display = _fmt_us(phone_norm)

        # 👇 Respect all aliases; prefer explicit doctor when present
        vet = _normalize_vet(data.get("doctor") or data.get("vet") or data.get("stylist") or "rebecca")
        cal_id = _require_cal_id(vet)

        start = data.get("start")
        end   = data.get("end")

        # Explicit selections from chat UI (optional)
        service_key = (data.get("service_key") or "").strip().lower() or None
        species     = (data.get("species") or "").strip().lower() or None  # "dog" | "cat" | "other" | None

        _safe_log(f"📥 Incoming parse request (Whisker VetCare): {{**redacted**}}")  # avoid logging raw PII

        # ---- Build Calendar service ----
        service = get_calendar_service()

        # ---- Parse start/end: either direct or via GPT (fallback) ----
        if start and end:
            parsed = {
                "summary": command or f"{vet.capitalize()} — Vet Appointment",
                "start": _ensure_iso_with_tz(start, TZ),
                "end":   _ensure_iso_with_tz(end,   TZ),
            }
        else:
            # If the intent was explicitly cancel and we have no start/end, go cancel now
            if action == "cancel":
                return await smart_cancel_event(
                    service=service,
                    vet=vet,
                    email=email,
                    phone=phone_norm,
                    send_updates="all",
                )

            # Otherwise try GPT parse
            now_str = datetime.now(ZoneInfo(TZ)).strftime("%Y-%m-%d %H:%M:%S %Z")
            system_prompt = f"""
{VETCARE_KNOWLEDGE}
Today's date/time: {now_str}

Rules:
1) If date or time is missing, return:
   {{ "error": "Missing date or time. Please confirm when you'd like to schedule." }}

2) If the request is NOT veterinary-related, return:
   {{ "error": "Sorry, I can only help with veterinary appointments (exams, vaccines, dental, surgery consults, etc.)." }}

3) Otherwise, return JSON ONLY:

✅ Booking example:
{{
  "summary": "Wellness Exam for Bella (Dog)",
  "start": "2025-05-01T14:00:00-05:00",
  "end":   "2025-05-01T15:00:00-05:00"
}}

❌ Cancel example (no time fields):
{{
  "summary": "Wellness Exam for Bella (Dog)"
}}
"""
            gpt_response = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": command},
                ],
            )
            raw = gpt_response.choices[0].message.content
            _safe_log(f"🔍 GPT Raw Reply (VetCare): {raw}")

            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                return JSONResponse(status_code=400, content={"error": "Invalid JSON returned from parser."})

            # Only treat as cancel when *no* start/end are present and action wasn't explicitly "book"/"reschedule"
            if "error" in parsed:
                return JSONResponse(content={"error": parsed["error"]})
            if "start" in parsed and "end" in parsed:
                parsed["start"] = _ensure_iso_with_tz(parsed["start"], TZ)
                parsed["end"]   = _ensure_iso_with_tz(parsed["end"],   TZ)
            else:
                if action not in ("book", "reschedule"):
                    return await smart_cancel_event(
                        service=service,
                        vet=vet,
                        email=email,
                        phone=phone_norm,
                        send_updates="all",
                    )
                return JSONResponse(status_code=400, content={"error": "Missing start/end for booking."})

        # ---- Conflict check & suggestions ----
        if await has_conflict(service, cal_id, parsed['start'], parsed['end']):
            try:
                alt = await suggest_alternative_slots(
                    service,
                    parsed['start'],
                    calendar_id=cal_id,
                    slot_minutes=60,
                    step_minutes=30,
                    summary=parsed.get("summary", "Appointment"),
                )
            except Exception as se:
                _safe_log(f"⚠️ suggest_alternative_slots failed: {se}")
                alt = []
            if alt:
                return JSONResponse(status_code=409, content={"error": "⚠️ That time is not available.", "suggestions": alt})
            return JSONResponse(status_code=409, content={"error": "⚠️ That time is not available, and no nearby slots could be found."})

        # ==========================
        #        CREATE EVENT
        # ==========================

        # 1) Derive service label:
        lower_all = " ".join([
            command or "",
            str(parsed.get("summary") or ""),
            str(parsed.get("type") or ""),
            str(parsed.get("reason") or ""),
        ]).lower()

        if service_key and service_key in _SERVICE_LABEL:
            service_label = _SERVICE_LABEL.get(service_key)  # e.g., "wellness exam"
        else:
            service_label = _service_from_text(lower_all)    # derive from free text

        # 2) Build a human-readable base title that includes service words
        summary_text = (parsed.get("summary") or "").strip()
        base_summary = (
            service_label if (service_label and service_label.lower() not in summary_text.lower())
            else (summary_text or "Vet appointment")
        )

        # Optionally append species text
        species_part = f" ({species.capitalize()})" if species in ("dog", "cat") else ""
        base_title = f"{base_summary}{species_part} with {_vet_title(vet)}" if vet else f"{base_summary}{species_part}"

        # 3) Emoji + color
        event_summary = add_emoji(base_title)
        event_color = pick_color(base_title)

        # 4) Attendee → needed for Google Calendar system emails
        event = {
            "summary": event_summary,
            "start": {"dateTime": parsed["start"], "timeZone": TZ},
            "end":   {"dateTime": parsed["end"],   "timeZone": TZ},
            "colorId": event_color,
            "description": f"Pet owner: {name} • Phone: {phone_display} • Email: {email} • Vet: {vet.capitalize()}",
            "attendees": [{"email": email, "displayName": name}],
            "guestsCanSeeOtherGuests": False,
        }

        _safe_log(f"📆 Inserting VetCare event on {vet} ({cal_id})")
        try:
            result = service.events().insert(calendarId=cal_id, body=event, sendUpdates="all").execute()
        except Exception as gerr:
            _safe_log(f"❌ Google insert failed: {gerr}")
            return JSONResponse(status_code=502, content={"error": "Calendar insert failed."})

        # --- Event→user mapping (helps future invalidations) ---
        normalized_user_id = phone_norm[-10:] if len(phone_norm) >= 10 else phone_norm
        if not normalized_user_id:
            normalized_user_id = _digits_only(user_id) or user_id or "anonymous"
        try:
            await redis_client.setex(
                f"event:{result['id']}:user_id",
                60 * 60 * 24 * 90,   # 90 days
                normalized_user_id,
            )
        except Exception as map_err:
            _safe_log(f"⚠️ Unable to write event→user mapping (non-fatal): {map_err}")

        # reverse list of user events (optional)
        try:
            await redis_client.lpush(f"user_events:{normalized_user_id}", result["id"])
            await redis_client.ltrim(f"user_events:{normalized_user_id}", 0, 49)
            await redis_client.expire(f"user_events:{normalized_user_id}", 60 * 60 * 24 * 90)
        except Exception as rev_err:
            _safe_log(f"⚠️ Unable to write reverse mapping (non-fatal): {rev_err}")

        # (optional) if you pass old_event_id during reschedule, drop its mapping now
        old_event_id = (data.get("old_event_id") or "").strip()
        if old_event_id:
            try:
                await redis_client.delete(f"event:{old_event_id}:user_id")
            except Exception:
                pass

        # --- Write-through cache to Redis (digits-only phone) ---
        try:
            event_id = result["id"]
            email_l = email.lower()
            phone_d = phone_norm

            # 1) set-indexes
            await cache_booking_indexes(redis_client, event_id=event_id, email=email_l, phone=phone_d)

            # 2) list buckets
            dt_local = datetime.fromisoformat(parsed["start"]).astimezone(ZoneInfo(TZ))
            date_str = dt_local.date().isoformat()
            time_str = dt_local.strftime("%I:%M %p").lstrip("0")

            appt = {
                "date":     date_str,
                "doctor":   vet,
                "email":    email_l,
                "end":      parsed["end"],
                "event_id": event_id,
                "phone":    phone_d,
                "service":  (service_label or base_summary or "appointment").lower(),
                "start":    parsed["start"],
                "time":     time_str,
            }
            appt_json = json.dumps(appt, sort_keys=True, separators=(",", ":"))

            email_key = f"appointments:{email_l}"
            phone_key = f"appointments:{phone_d}"

            pipe = redis_client.pipeline()
            pipe.lpush(email_key, appt_json)
            pipe.lpush(phone_key, appt_json)
            pipe.expire(email_key, 60 * 60 * 24 * 90)
            pipe.expire(phone_key, 60 * 60 * 24 * 90)
            await pipe.execute()

            try:
                await redis_client.hset(f"appt:{event_id}", mapping=appt)
                await redis_client.expire(f"appt:{event_id}", 60 * 60 * 24 * 90)
            except Exception:
                pass

            _safe_log(f"🗄️ Redis cached booking under sets apptidx:e:{email_l} / apptidx:p:{phone_d} and lists {email_key} / {phone_key}")

        except Exception as rerr:
            _safe_log(f"⚠️ Redis cache failed (non-fatal): {rerr}")

        # 5) Branded confirmation email
        try:
            if "send_confirmation_email_pretty" in globals():
                await send_confirmation_email_pretty(
                    to_name=name,
                    to_email=email,
                    start_iso=parsed["start"],
                    summary=base_summary,
                    vet=vet,
                    tz=TZ,
                )
            else:
                # Make sure doctor shows up properly
                await send_confirmation_email(name, email, parsed["start"], base_summary, doctor=vet, action=(action or "book"))
        except Exception as mail_err:
            try:
                _safe_log(f"✉️ Email send failed (non-fatal): {mail_err}")
            except Exception:
                msg = str(mail_err).encode("ascii", "backslashreplace").decode("ascii")
                print("Email send failed (non-fatal):", msg)

        return {
            "status": "success",
            "summary": base_title,
            "event_summary": event_summary,
            "service_key": service_key,
            "service_label": service_label,
            "start": parsed["start"],
            "end": parsed["end"],
            "vet": vet,
            "event_id": result["id"],
            "htmlLink": result.get("htmlLink"),
        }

    except Exception as e:
        _safe_log(f"❌ Error in /calendar/parse (VetCare): {e}")
        print(format_exc())

        alt = []
        try:
            candidate_start = parsed.get('start') if isinstance(parsed, dict) else None
            if not candidate_start:
                candidate_start = datetime.now(ZoneInfo(TZ)).isoformat()

            if 'cal_id' in locals() and cal_id and candidate_start:
                alt = await suggest_alternative_slots(
                    service,
                    candidate_start,
                    calendar_id=cal_id,
                    slot_minutes=60,
                    step_minutes=30,
                    summary=(parsed.get("summary") if isinstance(parsed, dict) else None),
                )
        except Exception as se2:
            _safe_log(f"⚠️ suggest_alternative_slots failed in error path: {se2}")

        return JSONResponse(
            status_code=500,
            content={"error": f"Failed to create or cancel event: {str(e)}", "suggestions": alt}
        )

def _to_utc(dt_or_iso) -> datetime:
    """Accept str or datetime and return tz-aware UTC datetime."""
    if isinstance(dt_or_iso, str):
        dt = _rfc3339(dt_or_iso)
        if not dt:
            raise ValueError(f"Invalid datetime string: {dt_or_iso!r}")
    elif isinstance(dt_or_iso, datetime):
        dt = dt_or_iso if dt_or_iso.tzinfo else dt_or_iso.replace(tzinfo=CENTRAL)
    else:
        raise TypeError("dt_or_iso must be str or datetime")
    return dt.astimezone(UTC)

def _overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    """True if [a_start, a_end) intersects [b_start, b_end)."""
    return a_start < b_end and a_end > b_start

def _within_hours(start_local: datetime, duration_min: int, open_h: int, close_h: int) -> bool:
    """
    Ensure an appointment starting at start_local (local tz) with duration_min
    fits fully within [open_h, close_h). E.g., 10–18 means must end by 18:00.
    """
    if start_local.tzinfo is None:
        start_local = start_local.replace(tzinfo=CENTRAL)
    end_local = start_local + timedelta(minutes=duration_min)
    open_dt = start_local.replace(hour=open_h, minute=0, second=0, microsecond=0)
    close_dt = start_local.replace(hour=close_h, minute=0, second=0, microsecond=0)
    return (start_local >= open_dt) and (end_local <= close_dt)

def _round_down(dt: datetime, minutes: int) -> datetime:
    """Round down to the nearest minutes boundary."""
    if minutes <= 0:
        return dt.replace(second=0, microsecond=0)
    q = (dt.minute // minutes) * minutes
    return dt.replace(minute=q, second=0, microsecond=0)

def _busy_blocks_for_window(calendar, calendar_id: str, win_start, win_end):
    """
    Query FreeBusy for [win_start, win_end) and return list of (start_utc, end_utc) datetimes.
    win_start/win_end can be str or datetime; output is tz-aware UTC.
    """
    s_utc = _to_utc(win_start)
    e_utc = _to_utc(win_end)
    body = {
        "timeMin": s_utc.isoformat().replace("+00:00", "Z"),
        "timeMax": e_utc.isoformat().replace("+00:00", "Z"),
        "items": [{"id": calendar_id}],
    }
    fb = calendar.freebusy().query(body=body).execute()
    raw = fb.get("calendars", {}).get(calendar_id, {}).get("busy", []) or []
    out = []
    for b in raw:
        bs = _rfc3339(b.get("start")); be = _rfc3339(b.get("end"))
        if bs and be:
            out.append((bs.astimezone(UTC), be.astimezone(UTC)))
    return out

async def suggest_alternative_slots(
    calendar,                               # Google Calendar v3 client
    original_start_iso: str,
    *,
    calendar_id: str,                       # REQUIRED: explicit calendar id (no "primary")
    slot_minutes: int = 60,
    step_minutes: int = 30,                 # try nearby every 30 mins
    search_hours_before: int = 2,
    search_hours_after: int = 4,
    work_start_hour: int = 10,              # clinic hours 10–18 Central
    work_end_hour: int = 18,
    max_suggestions: int = 3,
    tz_local: str = "America/Chicago",
    summary: str | None = None,
) -> list[dict]:
    """
    Return up to `max_suggestions` alternative 1-hour slots near the original time,
    staying within business hours and avoiding conflicts (FreeBusy).
    """
    try:
        tz = ZoneInfo(tz_local)
        now_local = datetime.now(tz=tz)

        # Normalize original start
        orig_start_utc = _to_utc(original_start_iso)
        orig_start_local = orig_start_utc.astimezone(tz)

        # Build search window around original, then to UTC for a single FreeBusy query
        win_start_local = orig_start_local - timedelta(hours=search_hours_before)
        win_end_local   = orig_start_local + timedelta(hours=search_hours_after)
        win_start_utc   = win_start_local.astimezone(ZoneInfo("UTC"))
        win_end_utc     = win_end_local.astimezone(ZoneInfo("UTC"))

        # Fetch busy blocks once for the whole window
        busy_blocks = _busy_blocks_for_window(calendar, calendar_id, win_start_utc, win_end_utc)

        # Generate candidate starts around the original, on a step grid
        grid_anchor = _round_down(orig_start_local, step_minutes)
        candidates_local: list[datetime] = []
        seen_utc: set[str] = set()

        max_steps = (search_hours_before + search_hours_after) * 60 // step_minutes
        for k in range(0, max_steps + 1):
            for sign in (0, +1, -1) if k == 0 else (+1, -1):
                start_local = grid_anchor + timedelta(minutes=k * step_minutes * sign)

                # Window bounds
                if start_local < win_start_local:
                    continue
                if start_local + timedelta(minutes=slot_minutes) > win_end_local:
                    continue

                # Skip past times
                if start_local <= now_local:
                    continue

                # Must fit fully within clinic hours for that day
                if not _within_hours(start_local, slot_minutes, work_start_hour, work_end_hour):
                    continue

                # Dedupe on UTC start (handles DST)
                key = start_local.astimezone(ZoneInfo("UTC")).isoformat()
                if key in seen_utc:
                    continue
                seen_utc.add(key)

                candidates_local.append(start_local)

        # Prefer closest to original
        candidates_local.sort(key=lambda dt: abs((dt - orig_start_local).total_seconds()))

        suggestions: list[dict] = []
        for start_local in candidates_local:
            end_local = start_local + timedelta(minutes=slot_minutes)

            # Conflict check vs busy blocks (compare in UTC)
            s_utc = start_local.astimezone(ZoneInfo("UTC"))
            e_utc = end_local.astimezone(ZoneInfo("UTC"))
            if any(_overlaps(s_utc, e_utc, b_s, b_e) for b_s, b_e in busy_blocks):
                continue

            suggestions.append({
                "start": start_local.isoformat(),    # local ISO with offset
                "end":   end_local.isoformat(),
                **({"summary": summary} if summary else {}),
            })
            if len(suggestions) >= max_suggestions:
                break

        return suggestions

    except Exception as e:
        print("❌ Failed to suggest alternatives:", str(e))
# Expect these to be configured in your env
# EMAIL_HOST, EMAIL_PORT, EMAIL_USER, EMAIL_PASS, EMAIL_FROM, EMAIL_REPLY_TO (optional)
def _vet_blurb(v: str | None) -> str:
    v = _normalize_vet(v)
    if v == "anita":
        return "\nDoctor: Dr. Anita — Surgery & Preventive Care."
    if v == "rebecca":
        return "\nDoctor: Dr. Rebecca — Internal Medicine & Wellness."
    return ""

def _human_datetime(dt_iso: str) -> tuple[str, str]:
    """
    Accepts ISO string (with or without Z/offset), returns:
    - human string in Central, e.g. 'Tue, Sep 02, 02:30 PM CDT'
    - ISO with Central offset for email/ICS body
    """
    dt = _rfc3339(dt_iso)  # your unified RFC3339 parser
    if not dt:
        return "", ""
    local = dt.astimezone(CENTRAL)
    human = local.strftime("%a, %b %d, %I:%M %p %Z")
    return human, local.isoformat()

def _make_ics(summary: str, start_iso_local: str, end_iso_local: str,
              location: str = "", description: str = "") -> str:
    """
    Minimal RFC5545 iCalendar (VCALENDAR/VEVENT).
    Accepts local ISO strings (with offset) for start/end.
    """
    def esc(val: str) -> str:
        # RFC5545 text escaping: backslash, comma, semicolon, newline
        v = (val or "")
        v = v.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")
        v = v.replace("\r\n", "\\n").replace("\n", "\\n")
        return v

    def to_ics(dt_iso: str) -> str:
        dt = _rfc3339(dt_iso)  # preserves provided offset
        if not dt:
            raise ValueError(f"Invalid datetime: {dt_iso}")
        return dt.strftime("%Y%m%dT%H%M%S%z")  # e.g., 20250902T140000-0500

    uid = f"{uuid4()}@whiskervetcare"
    dtstamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Whisker VetCare//Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{dtstamp}",
        f"SUMMARY:{esc(summary)}",
        f"DTSTART:{to_ics(start_iso_local)}",
        f"DTEND:{to_ics(end_iso_local)}",
        f"LOCATION:{esc(location)}",
        f"DESCRIPTION:{esc(description)}",
        "STATUS:CONFIRMED",
        "TRANSP:OPAQUE",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"
CLINIC_NAME  = os.getenv("CLINIC_NAME", "Whisker VetCare")
CLINIC_EMOJI = os.getenv("CLINIC_EMOJI", "🐾")  # e.g., "💇" for salon

async def send_confirmation_email(
    name: str | None,
    to_email: str,
    start_time: str,
    summary: str,
    *,
    action: str = "book",                 # ← keyword-only now
    doctor: str | None = None,            # ← keyword-only now
    end_time: str | None = None,
    location: str = "",
    extra_description: str = ""
):
    # --- creds ---
    EMAIL_HOST_ = os.getenv("EMAIL_HOST")
    EMAIL_PORT_ = int(os.getenv("EMAIL_PORT", "587"))
    EMAIL_USER_ = os.getenv("EMAIL_USER")
    EMAIL_PASS_ = os.getenv("EMAIL_PASS")
    EMAIL_FROM_ = os.getenv("EMAIL_FROM")
    EMAIL_REPLY_TO_ = os.getenv("EMAIL_REPLY_TO") or EMAIL_FROM_

    if not all([EMAIL_HOST_, EMAIL_USER_, EMAIL_PASS_, EMAIL_FROM_]):
        print("⚠️ Email credentials not configured. Skipping email.")
        return

    # --- recipient sanity ---
    if not to_email or not re.search(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", to_email):
        print(f"⚠️ Invalid recipient email: {to_email!r}. Skipping email.")
        return

    # --- name fallback if None/empty ---
    safe_name = (name or "").strip()
    if not safe_name:
        try:
            safe_name = to_email.split("@", 1)[0].replace(".", " ").replace("_", " ").title()
        except Exception:
            safe_name = "there"

    # --- normalize action & tolerate variants ---
    action_norm = str(action or "book").strip().lower()
    if action_norm in {"cancelled", "canceled"}:
        action_norm = "cancel"
    elif action_norm in {"rescheduled"}:
        action_norm = "reschedule"

    # Heuristic: if summary starts with "cancelled:" but action wasn't set right, infer cancel
    if action_norm == "book" and summary.strip().lower().startswith(("cancelled:", "canceled:")):
        action_norm = "cancel"
    if action_norm == "book" and summary.strip().lower().startswith(("rescheduled:", "reschedule:")):
        action_norm = "reschedule"

    # Debug trace so you can see what actually reached here
    print(f"[send_confirmation_email] action_in={action!r} => action_norm={action_norm!r}; doctor={doctor!r}")

    # --- vet/doctor & times ---
    vet = _normalize_vet(doctor) if doctor else None
    doc_line = _vet_blurb(vet) if vet else ""
    if doc_line and not doc_line.startswith("\n"):
        doc_line = "\n" + doc_line

    human_dt, start_iso_local = _human_datetime(start_time)

    if end_time:
        _, end_iso_local = _human_datetime(end_time)
    else:
        s_dt = _rfc3339(start_iso_local) or datetime.fromisoformat(start_iso_local)
        end_iso_local = (s_dt + timedelta(minutes=60)).isoformat()

    # --- subject/body ---
    if action_norm == "cancel":
        subject = f"{CLINIC_NAME} — Appointment Cancelled {CLINIC_EMOJI}"
        opening = f"Dear {safe_name},\n\nYour appointment '{summary}' scheduled for {human_dt} has been **cancelled**."
        closing = f"\n\nWe’re sorry to lose the spot, but we’re here when you’re ready to rebook. {CLINIC_EMOJI}"
        include_ics = False
    elif action_norm == "reschedule":
        subject = f"{CLINIC_NAME} — Appointment Rescheduled {CLINIC_EMOJI}"
        opening = f"Dear {safe_name},\n\nYour appointment '{summary}' has been **rescheduled** to {human_dt}."
        closing = f"\n\nThanks for keeping us posted! See you soon. {CLINIC_EMOJI}"
        include_ics = True
    else:
        subject = f"{CLINIC_NAME} — Appointment Confirmed {CLINIC_EMOJI}"
        opening = f"Dear {safe_name},\n\nYour appointment '{summary}' is **confirmed** for {human_dt}."
        closing = f"\n\nThank you for choosing {CLINIC_NAME}! {CLINIC_EMOJI}"
        include_ics = True

    loc_line = f"\nLocation: {location}" if location else ""
    extra = f"\n\n{extra_description}" if extra_description else ""

    text_body = (
        f"{opening}"
        f"{doc_line}"
        f"{loc_line}"
        f"{extra}\n\n"
        "If you need to make changes, just reply to this email.\n"
        f"— {CLINIC_NAME}"
        f"{closing}"
    )

    # --- MIME build ---
    msg = MIMEMultipart("mixed")
    msg["Subject"] = Header(subject, "utf-8").encode()
    try:
        local, domain = EMAIL_FROM_.split("@", 1)
        msg["From"] = str(Address(display_name=CLINIC_NAME, username=local, domain=domain))
    except Exception:
        msg["From"] = f'{Header(CLINIC_NAME, "utf-8").encode()} <{EMAIL_FROM_}>'
    msg["To"] = to_email
    msg["Reply-To"] = EMAIL_REPLY_TO_

    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(text_body, "plain", _charset="utf-8"))
    msg.attach(alt)

    if include_ics:
        ics_text = _make_ics(
            summary=f"{summary} — {CLINIC_NAME}",
            start_iso_local=start_iso_local,
            end_iso_local=end_iso_local,
            location=location,
            description=f"{CLINIC_NAME}{doc_line}\n{extra_description}".strip()
        )
        inline_ics = MIMEText(ics_text, _subtype="calendar", _charset="utf-8")
        inline_ics.add_header("Content-Type", 'text/calendar; method=REQUEST; charset="UTF-8"')
        alt.attach(inline_ics)

        ics_part = MIMEBase("text", "calendar", name="appointment.ics")
        ics_part.set_payload(ics_text.encode("utf-8"))
        encoders.encode_base64(ics_part)
        ics_part.add_header("Content-Type", 'text/calendar; method=REQUEST; name="appointment.ics"; charset="UTF-8"')
        ics_part.add_header("Content-Disposition", 'attachment; filename="appointment.ics"')
        ics_part.add_header("Content-Transfer-Encoding", "base64")
        msg.attach(ics_part)

    # --- send ---
    try:
        wire_bytes = msg.as_bytes(policy=policy.SMTP)
        if EMAIL_PORT_ == 465:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(EMAIL_HOST_, EMAIL_PORT_, context=context) as server:
                server.login(EMAIL_USER_, EMAIL_PASS_)
                server.sendmail(EMAIL_FROM_, [to_email], wire_bytes)
        else:
            with smtplib.SMTP(EMAIL_HOST_, EMAIL_PORT_) as server:
                server.ehlo()
                server.starttls(context=ssl.create_default_context())
                server.login(EMAIL_USER_, EMAIL_PASS_)
                server.sendmail(EMAIL_FROM_, [to_email], wire_bytes)
        print(f"Email sent to {to_email} ({action_norm})")
    except Exception as e:
        print("Email send failed (non-fatal):", str(e))



