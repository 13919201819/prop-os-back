import os
import re
import time
import json
import logging
from datetime import date, datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple

logger = logging.getLogger("propos.redis_memory")

# In-Memory Cache Fallback (TTL 24 Hours)
_memory_cache: Dict[str, List[Dict[str, Any]]] = {}
_memory_timestamps: Dict[str, float] = {}
_session_contexts: Dict[str, Dict[str, Any]] = {}
TTL_SECONDS = 86400

# Redis Client Initialization (Optional)
_redis_client = None
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

try:
    import redis.asyncio as aioredis
    _redis_client = aioredis.from_url(REDIS_URL, decode_responses=True, socket_connect_timeout=0.5)
    logger.info("Redis Memory Service initialized with async client.")
except Exception as e:
    logger.warning(f"Redis not connected ({e}). Using in-memory session memory fallback.")
    _redis_client = None


def _default_session_context(session_id: str, tenant_id: Optional[str] = None) -> Dict[str, Any]:
    return {
        "session_id": session_id,
        "tenant_id": str(tenant_id) if tenant_id else None,
        "buyer_name": None,
        "buyer_phone": None,
        "buyer_email": None,
        "preferred_config": None,
        "budget_hint": None,
        "active_topic": None,
        "visit_date": None,
        "visit_date_label": None,
        "visit_time": None,
        "awaiting_visit_datetime": False,
        "past_date_error": False,
        "visit_booked": False,
        "hitl_status": "ai",  # ai | pending_human | human_active
        "assigned_executive": None,
        "escalation_reason": None,
        "pending_approval": None,
        "awaiting_lead_contact": False,
        "lead_captured": False,
        "captured_lead_id": None,
        "updated_at": time.time(),
    }


_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_WEEKDAY_MAP = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}


def extract_visit_date_and_time(
    text: str,
    allow_bare_hour: bool = False,
) -> Tuple[Optional[str], Optional[str], Optional[str], bool, str]:
    """
    Extracts natural calendar dates ('today', 'tomorrow', 'day after tomorrow', 'next monday', '25 Dec', '2026-12-24')
    and times ('10 am', '4:30 pm', '5 30', '5:30', '5', 'morning', 'evening') from conversational text.
    Returns (visit_date_iso, visit_date_label, visit_time_str, past_date_error, text_without_datetime).
    """
    if not text:
        return None, None, None, False, text

    today = date.today()
    stripped = text
    visit_date_obj: Optional[date] = None
    visit_date_hint: Optional[str] = None
    past_date_error = False
    visit_time_str: Optional[str] = None

    # 1. Date phrases
    if re.search(r"\bday\s+after\s+tomorrow\b", stripped, re.IGNORECASE):
        visit_date_obj = today + timedelta(days=2)
        visit_date_hint = "day after tomorrow"
        stripped = re.sub(r"\bday\s+after\s+tomorrow\b", " ", stripped, flags=re.IGNORECASE)
    elif re.search(r"\b(tomorrow|tommorrow|tmrw|tmw)\b", stripped, re.IGNORECASE):
        visit_date_obj = today + timedelta(days=1)
        visit_date_hint = "tomorrow"
        stripped = re.sub(r"\b(tomorrow|tommorrow|tmrw|tmw)\b", " ", stripped, flags=re.IGNORECASE)
    elif re.search(r"\btoday\b", stripped, re.IGNORECASE):
        visit_date_obj = today
        visit_date_hint = "today"
        stripped = re.sub(r"\btoday\b", " ", stripped, flags=re.IGNORECASE)
    elif re.search(r"\byesterday\b", stripped, re.IGNORECASE):
        past_date_error = True
        stripped = re.sub(r"\byesterday\b", " ", stripped, flags=re.IGNORECASE)
    elif re.search(r"\b(this\s+weekend|weekend)\b", stripped, re.IGNORECASE):
        days_to_sat = (5 - today.weekday()) % 7
        visit_date_obj = today + timedelta(days=days_to_sat)
        visit_date_hint = "this weekend"
        stripped = re.sub(r"\b(this\s+weekend|weekend)\b", " ", stripped, flags=re.IGNORECASE)
    elif re.search(r"\bnext\s+week\b", stripped, re.IGNORECASE):
        visit_date_obj = today + timedelta(days=7)
        visit_date_hint = "next week"
        stripped = re.sub(r"\bnext\s+week\b", " ", stripped, flags=re.IGNORECASE)

    # 1b. Weekday ("monday", "next friday", "on saturday")
    if visit_date_obj is None and not past_date_error:
        m_wd = re.search(
            r"\b(?:(this|next|on)\s+)?(monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)\b",
            stripped,
            re.IGNORECASE,
        )
        if m_wd:
            wd_idx = _WEEKDAY_MAP.get(m_wd.group(2).lower())
            if wd_idx is not None:
                days_ahead = (wd_idx - today.weekday()) % 7
                if m_wd.group(1) and m_wd.group(1).lower() == "next" and days_ahead == 0:
                    days_ahead = 7
                elif days_ahead == 0:
                    days_ahead = 7
                visit_date_obj = today + timedelta(days=days_ahead)
                visit_date_hint = m_wd.group(2).title()
                stripped = stripped[:m_wd.start()] + " " + stripped[m_wd.end():]

    # 1c. ISO / Slash / Dash Date (YYYY-MM-DD or DD-MM-YYYY or DD/MM/YYYY)
    if visit_date_obj is None and not past_date_error:
        m_iso = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", stripped)
        m_dmy = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b", stripped)
        try:
            if m_iso:
                y, mo, da = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
                cand = date(y, mo, da)
                if cand < today:
                    past_date_error = True
                else:
                    visit_date_obj = cand
                stripped = stripped[:m_iso.start()] + " " + stripped[m_iso.end():]
            elif m_dmy:
                da, mo, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
                if y < 100:
                    y += 2000
                cand = date(y, mo, da)
                if cand < today:
                    past_date_error = True
                else:
                    visit_date_obj = cand
                stripped = stripped[:m_dmy.start()] + " " + stripped[m_dmy.end():]
        except ValueError:
            pass

    # 1d. Month Name Date ("25 Dec", "25th December 2026", "Dec 25")
    if visit_date_obj is None and not past_date_error:
        month_pat = "|".join(_MONTH_MAP.keys())
        m_dm = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({month_pat})(?:\s+(\d{{4}}))?\b", stripped, re.IGNORECASE)
        m_md = re.search(rf"\b({month_pat})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,?\s*(\d{{4}}))?\b", stripped, re.IGNORECASE)
        try:
            if m_dm:
                da = int(m_dm.group(1))
                mo = _MONTH_MAP[m_dm.group(2).lower()]
                yr = int(m_dm.group(3)) if m_dm.group(3) else today.year
                cand = date(yr, mo, da)
                if cand < today and not m_dm.group(3):
                    # Check if caller picked a past date in the current month or next year
                    past_date_error = True
                elif cand < today:
                    past_date_error = True
                else:
                    visit_date_obj = cand
                stripped = stripped[:m_dm.start()] + " " + stripped[m_dm.end():]
            elif m_md:
                mo = _MONTH_MAP[m_md.group(1).lower()]
                da = int(m_md.group(2))
                yr = int(m_md.group(3)) if m_md.group(3) else today.year
                cand = date(yr, mo, da)
                if cand < today:
                    past_date_error = True
                else:
                    visit_date_obj = cand
                stripped = stripped[:m_md.start()] + " " + stripped[m_md.end():]
        except ValueError:
            pass

    # 2. Time extraction ("10 am", "5 30", "5:30", "5.40", "17:30", "11 o'clock", "at 5", "morning", "evening")
    def _format_business_time(hr_val: int, mn_val: int, explicit_mer: Optional[str] = None) -> Optional[str]:
        if explicit_mer:
            if not (1 <= hr_val <= 12 and 0 <= mn_val <= 59):
                return None
            return f"{hr_val:02d}:{mn_val:02d} {explicit_mer}"
        if not (0 <= hr_val <= 23 and 0 <= mn_val <= 59):
            return None
        if 13 <= hr_val <= 23:
            hr12 = hr_val % 12 or 12
            return f"{hr12:02d}:{mn_val:02d} PM"
        if hr_val == 12:
            return f"12:{mn_val:02d} PM"
        if hr_val == 0:
            return f"12:{mn_val:02d} AM"
        if 1 <= hr_val <= 7:
            return f"{hr_val:02d}:{mn_val:02d} PM"
        return f"{hr_val:02d}:{mn_val:02d} AM"

    has_visit_ctx = bool(
        allow_bare_hour
        or visit_date_obj is not None
        or re.search(r"\b(visit|tour|appointment|schedule|slot|time)\b", stripped, re.IGNORECASE)
    )
    m_ampm = re.search(r"\b(\d{1,2})(?:[:.\s](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)\b", stripped, re.IGNORECASE)
    m_colon = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", stripped)
    m_dot_hm = (
        re.search(
            r"\b([01]?\d|2[0-3])\.([0-5]\d)\b(?!\s*(?:bhk|cr|crore|lakh|lac|l\b|sq|ft|k\b|m\b|rs|inr|%))",
            stripped,
            re.IGNORECASE,
        )
        if has_visit_ctx
        else None
    )
    m_space_hm = (
        re.search(
            r"\b(1[0-9]|2[0-3]|[1-9])\s+([0-5]\d)\b(?!\s*(?:bhk|cr|crore|lakh|lac|l\b|sq|ft|tower|floor|unit|%))",
            stripped,
            re.IGNORECASE,
        )
        if has_visit_ctx
        else None
    )
    m_oclock = re.search(r"\b(\d{1,2})\s*o['’]?\s*clock\b", stripped, re.IGNORECASE)
    m_at_hr = (
        re.search(
            r"\b(?:at|around|by)\s+(\d{1,2})(?![.\d])\b(?!\s*(?:bhk|cr|crore|lakh|lac|l\b|sq|ft|th|st|nd|rd|rs|inr|%|percent|k\b|m\b))",
            stripped,
            re.IGNORECASE,
        )
        if has_visit_ctx
        else None
    )
    m_bare_hr = (
        re.fullmatch(r"\s*(\d{1,2})\s*(?:hrs?|hr)?\s*", stripped, re.IGNORECASE)
        if (allow_bare_hour or visit_date_obj is not None)
        else None
    )

    if m_ampm:
        hr = int(m_ampm.group(1))
        mn = int(m_ampm.group(2) or "00")
        mer = "AM" if m_ampm.group(3).lower().startswith("a") else "PM"
        fmt = _format_business_time(hr, mn, mer)
        if fmt:
            visit_time_str = fmt
            stripped = stripped[:m_ampm.start()] + " " + stripped[m_ampm.end():]
    elif m_colon:
        fmt = _format_business_time(int(m_colon.group(1)), int(m_colon.group(2)))
        if fmt:
            visit_time_str = fmt
            stripped = stripped[:m_colon.start()] + " " + stripped[m_colon.end():]
    elif m_dot_hm:
        fmt = _format_business_time(int(m_dot_hm.group(1)), int(m_dot_hm.group(2)))
        if fmt:
            visit_time_str = fmt
            stripped = stripped[:m_dot_hm.start()] + " " + stripped[m_dot_hm.end():]
    elif m_space_hm:
        fmt = _format_business_time(int(m_space_hm.group(1)), int(m_space_hm.group(2)))
        if fmt:
            visit_time_str = fmt
            stripped = stripped[:m_space_hm.start()] + " " + stripped[m_space_hm.end():]
    elif m_oclock:
        fmt = _format_business_time(int(m_oclock.group(1)), 0)
        if fmt:
            visit_time_str = fmt
            stripped = stripped[:m_oclock.start()] + " " + stripped[m_oclock.end():]
    elif m_at_hr:
        hr_val = int(m_at_hr.group(1))
        if 1 <= hr_val <= 22:
            fmt = _format_business_time(hr_val, 0)
            if fmt:
                visit_time_str = fmt
                stripped = stripped[:m_at_hr.start()] + " " + stripped[m_at_hr.end():]
    elif m_bare_hr:
        hr_val = int(m_bare_hr.group(1))
        if 1 <= hr_val <= 22:
            fmt = _format_business_time(hr_val, 0)
            if fmt:
                visit_time_str = fmt
                stripped = ""
    elif re.search(r"\b(morning|forenoon)\b", stripped, re.IGNORECASE):
        visit_time_str = "10:30 AM"
        stripped = re.sub(r"\b(morning|forenoon)\b", " ", stripped, flags=re.IGNORECASE)
    elif re.search(r"\b(noon|midday)\b", stripped, re.IGNORECASE):
        visit_time_str = "12:00 PM"
        stripped = re.sub(r"\b(noon|midday)\b", " ", stripped, flags=re.IGNORECASE)
    elif re.search(r"\bafternoon\b", stripped, re.IGNORECASE):
        visit_time_str = "02:30 PM"
        stripped = re.sub(r"\bafternoon\b", " ", stripped, flags=re.IGNORECASE)
    elif re.search(r"\b(evening|sunset)\b", stripped, re.IGNORECASE):
        visit_time_str = "05:30 PM"
        stripped = re.sub(r"\b(evening|sunset)\b", " ", stripped, flags=re.IGNORECASE)

    visit_date_iso = visit_date_obj.isoformat() if visit_date_obj else None
    visit_date_label = None
    if visit_date_obj:
        pretty = visit_date_obj.strftime("%a, %d %b %Y")
        visit_date_label = f"{pretty} ({visit_date_hint})" if visit_date_hint else pretty

    return visit_date_iso, visit_date_label, visit_time_str, past_date_error, stripped.strip()


def extract_short_term_slots(text: str, current_ctx: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Extracts structured short-term conversational facts from natural user utterances
    (buyer name, 10-digit phone, email, preferred BHK/unit type, budget, and active topic)
    so follow-up replies stay natural and context-aware like human-to-human dialogue.
    """
    if not text:
        return {}

    updates: Dict[str, Any] = {}
    raw = text.strip()
    low = raw.lower()

    stop_names = {
        "looking", "interested", "asking", "here", "ready", "calling",
        "buying", "wanting", "from", "and", "for", "with", "in", "around", "about",
        "hello", "hi", "hey", "yes", "no", "sure", "ok", "okay", "please", "thanks", "thank",
        "what", "whats", "how", "where", "when", "which", "who", "price", "details",
        "site", "visit", "book", "schedule", "tower", "towers", "bhk", "flat", "email", "phone",
        # Calendar / date / time words must NEVER be mistaken for buyer names
        "day", "after", "tomorrow", "tommorrow", "tmrw", "tmw", "today", "yesterday", "tonight",
        "morning", "forenoon", "afternoon", "evening", "night", "noon", "midday", "sunset",
        "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
        "mon", "tue", "tues", "wed", "thu", "thur", "thurs", "fri", "sat", "sun",
        "jan", "january", "feb", "february", "mar", "march", "apr", "april", "may", "jun", "june",
        "jul", "july", "aug", "august", "sep", "sept", "september", "oct", "october",
        "nov", "november", "dec", "december",
        "this", "next", "coming", "week", "weekend", "month", "year",
        "am", "pm", "oclock", "at", "on", "date", "time", "slot", "preferred", "prefer",
    }

    # 0. Extract Natural Date & Time first so temporal phrases are never treated as buyer names
    allow_bare_hr = bool(
        current_ctx and (current_ctx.get("awaiting_visit_datetime") or current_ctx.get("active_topic") == "site_visit")
    )
    v_date_iso, v_date_label, v_time_str, past_err, residual_text = extract_visit_date_and_time(
        raw, allow_bare_hour=allow_bare_hr
    )
    if past_err:
        updates["past_date_error"] = True
    else:
        if v_date_iso:
            updates["visit_date"] = v_date_iso
            updates["visit_date_label"] = v_date_label
            updates["past_date_error"] = False
        if v_time_str:
            updates["visit_time"] = v_time_str

    # 1. Explicit Buyer Name ("I'm Rahul", "My name is Priya Sharma", "This is Ankit")
    m_name = re.search(
        r"(?:my name is|name\s*[:\-]\s*|i am|i'm|this is|call me)\s+([A-Za-z][a-zA-Z]{1,20}(?:\s+[A-Za-z][a-zA-Z]{1,20})?)",
        raw,
        re.IGNORECASE,
    )
    if m_name:
        parts = m_name.group(1).strip().split()
        if parts and parts[0].lower() not in stop_names:
            cleaned_parts = [parts[0]]
            if len(parts) > 1 and parts[1].lower() not in stop_names:
                cleaned_parts.append(parts[1])
            updates["buyer_name"] = " ".join(cleaned_parts).title()

    # 2. 10-digit Phone Number
    m_phone = re.search(r"(?<!\d)(?:\+91[\s-]?)?([6-9]\d{9})(?!\d)", raw)
    if m_phone:
        updates["buyer_phone"] = m_phone.group(1)

    # 3. Email Address
    m_email = re.search(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", raw)
    if m_email:
        updates["buyer_email"] = m_email.group(0)

    # 3b. Bare/structured contact submission ONLY when awaiting lead contact (not awaiting date/time!) or paired with phone/email
    just_extracted_datetime = bool(v_date_iso or v_time_str or past_err)
    if "buyer_name" not in updates and (
        bool(m_phone or m_email)
        or (current_ctx and current_ctx.get("awaiting_lead_contact") and not current_ctx.get("awaiting_visit_datetime") and not just_extracted_datetime)
    ):
        cleaned_for_name = residual_text
        if m_email:
            cleaned_for_name = cleaned_for_name.replace(m_email.group(0), " ")
        if m_phone:
            cleaned_for_name = re.sub(r"(?:\+91[\s-]?)?[6-9]\d{9}", " ", cleaned_for_name)
        cleaned_for_name = re.sub(r"\b(?:name|phone|number|mobile|email|mail|is|my|and|or)\b[:\-]?", " ", cleaned_for_name, flags=re.IGNORECASE)
        segments = [seg.strip(" ,;|\t\n:-") for seg in re.split(r"[,;\n|]+", cleaned_for_name) if seg.strip(" ,;|\t\n:-")]
        for seg in segments:
            words = re.findall(r"[A-Za-z]{2,20}", seg)
            if 1 <= len(words) <= 3 and all(w.lower() not in stop_names for w in words):
                updates["buyer_name"] = " ".join(words).title()
                break

    # 4. Preferred Property / Unit Configuration
    m_cfg = re.search(r"\b([1-5]\s*bhk|penthouse|duplex|villa|bungalow|tenement|shop|plot)\b", low)
    if m_cfg:
        cfg_val = re.sub(r"\s+", " ", m_cfg.group(1)).upper()
        updates["preferred_config"] = cfg_val
    elif current_ctx and current_ctx.get("active_topic") in {"pricing", "floor_plan"}:
        # Handle short follow-ups like "for 3", "for 4", "what about 2"
        m_short_num = re.search(r"^(?:for|in|what about|how about|about)?\s*([1-5])\s*\??$", low)
        if m_short_num:
            updates["preferred_config"] = f"{m_short_num.group(1)} BHK"

    # 5. Budget Hint
    m_budget = re.search(
        r"(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(?:-\s*\d+(?:\.\d+)?)?\s*(cr|crore|crores|l|lakh|lakhs|lac)\b",
        low,
    )
    if m_budget:
        unit_label = "Cr" if m_budget.group(2).startswith("c") else "Lakhs"
        updates["budget_hint"] = f"₹{m_budget.group(1)} {unit_label}"

    # 6. Active Conversational Topic
    if any(k in low for k in ["visit", "tour", "schedule", "appointment"]):
        updates["active_topic"] = "site_visit"
    elif any(k in low for k in ["price", "cost", "budget", "rate", "discount", "offer"]):
        updates["active_topic"] = "pricing"
    elif any(k in low for k in ["floor plan", "layout", "carpet", "area", "sqft", "sq.ft", "dimension"]):
        updates["active_topic"] = "floor_plan"
    elif any(k in low for k in ["rera", "legal", "title", "approval"]):
        updates["active_topic"] = "rera_legal"
    elif any(k in low for k in ["loan", "bank", "emi", "payment", "milestone"]):
        updates["active_topic"] = "payment_and_loans"
    elif any(k in low for k in ["pool", "gym", "clubhouse", "amenities", "parking", "garden"]):
        updates["active_topic"] = "amenities"
    elif any(k in low for k in ["tower", "towers", "apartment", "apartments", "site", "location"]):
        updates["active_topic"] = "project_overview"
    elif current_ctx and current_ctx.get("active_topic"):
        updates["active_topic"] = current_ctx["active_topic"]

    return updates


def _prune_expired_sessions() -> None:
    now = time.time()
    expired = [sid for sid, ts in _memory_timestamps.items() if (now - ts) > TTL_SECONDS]
    for sid in expired:
        _memory_cache.pop(sid, None)
        _session_contexts.pop(sid, None)
        _memory_timestamps.pop(sid, None)


async def get_session_context(session_id: str, tenant_id: Optional[str] = None) -> Dict[str, Any]:
    """Returns extracted short-term memory slots & HITL state for a conversation session."""
    global _redis_client
    if not session_id:
        return _default_session_context("default", tenant_id)

    ctx = _session_contexts.get(session_id)
    if ctx is None and _redis_client:
        try:
            raw_ctx = await _redis_client.get(f"propos:session:{session_id}:context")
            if raw_ctx:
                ctx = json.loads(raw_ctx)
                _session_contexts[session_id] = ctx
        except Exception:
            _redis_client = None

    if ctx is None:
        ctx = _default_session_context(session_id, tenant_id)
        _session_contexts[session_id] = ctx
    elif tenant_id and not ctx.get("tenant_id"):
        ctx["tenant_id"] = str(tenant_id)

    return dict(ctx)


async def update_session_context(session_id: str, patch: Dict[str, Any]) -> Dict[str, Any]:
    """Updates short-term working memory slots or HITL state for a session."""
    global _redis_client
    if not session_id:
        return {}
    ctx = await get_session_context(session_id, tenant_id=patch.get("tenant_id"))
    for k, v in patch.items():
        if v is not None:
            ctx[k] = v
    ctx["updated_at"] = time.time()
    _session_contexts[session_id] = ctx
    _memory_timestamps[session_id] = time.time()

    if _redis_client:
        try:
            await _redis_client.setex(
                f"propos:session:{session_id}:context",
                TTL_SECONDS,
                json.dumps(ctx),
            )
        except Exception:
            _redis_client = None
    return dict(ctx)


async def add_message_to_memory(
    session_id: str,
    role: str,
    content: str,
    sender_name: Optional[str] = None,
    tenant_id: Optional[str] = None,
) -> bool:
    """
    Saves a message ('user' | 'assistant' | 'human_agent' | 'system') to short-term session memory
    and automatically updates extracted buyer context slots on user messages.
    """
    global _redis_client
    if not session_id or not content:
        return False

    _prune_expired_sessions()

    msg_entry = {
        "role": role,
        "content": content,
        "sender_name": sender_name,
        "timestamp": time.time(),
    }

    if role == "user":
        current_ctx = await get_session_context(session_id, tenant_id=tenant_id)
        slot_updates = extract_short_term_slots(content, current_ctx)
        if tenant_id and not current_ctx.get("tenant_id"):
            slot_updates["tenant_id"] = str(tenant_id)
        if slot_updates:
            await update_session_context(session_id, slot_updates)
    elif tenant_id:
        current_ctx = await get_session_context(session_id, tenant_id=tenant_id)
        if not current_ctx.get("tenant_id"):
            await update_session_context(session_id, {"tenant_id": str(tenant_id)})

    if _redis_client:
        try:
            key = f"propos:session:{session_id}:history"
            await _redis_client.rpush(key, json.dumps(msg_entry))
            await _redis_client.ltrim(key, -24, -1)
            await _redis_client.expire(key, TTL_SECONDS)
            history = _memory_cache.setdefault(session_id, [])
            history.append(msg_entry)
            if len(history) > 24:
                _memory_cache[session_id] = history[-24:]
            _memory_timestamps[session_id] = time.time()
            return True
        except Exception as r_err:
            logger.warning(f"Redis add error ({r_err}). Switching to fast in-memory store.")
            _redis_client = None

    history = _memory_cache.setdefault(session_id, [])
    history.append(msg_entry)
    if len(history) > 24:
        _memory_cache[session_id] = history[-24:]
    _memory_timestamps[session_id] = time.time()
    return True


async def get_conversation_memory(session_id: str, max_turns: int = 8) -> List[Dict[str, Any]]:
    """
    Retrieves recent conversation turns for short-term continuity.
    """
    global _redis_client
    if not session_id:
        return []

    if _redis_client:
        try:
            key = f"propos:session:{session_id}:history"
            items = await _redis_client.lrange(key, -max_turns * 2, -1)
            if items:
                parsed = [json.loads(item) for item in items]
                _memory_cache[session_id] = parsed
                return parsed
        except Exception as r_err:
            logger.warning(f"Redis read error ({r_err}). Disabling Redis client and falling back to in-memory store.")
            _redis_client = None

    history = _memory_cache.get(session_id, [])
    return history[-max_turns * 2 :]


async def get_session_state(session_id: str, tenant_id: Optional[str] = None) -> Dict[str, Any]:
    """Returns full session state: history turns + extracted short-term memory + HITL status."""
    ctx = await get_session_context(session_id, tenant_id=tenant_id)
    messages = await get_conversation_memory(session_id, max_turns=12)
    return {
        "session_id": session_id,
        "tenant_id": ctx.get("tenant_id"),
        "hitl_status": ctx.get("hitl_status", "ai"),
        "assigned_executive": ctx.get("assigned_executive"),
        "escalation_reason": ctx.get("escalation_reason"),
        "context": ctx,
        "messages": messages,
    }


async def list_tenant_hitl_sessions(tenant_id: str) -> List[Dict[str, Any]]:
    """
    Lists active/escalated buyer chat sessions strictly belonging to tenant_id,
    ordered so pending_human & human_active appear first, then newest activity.
    """
    _prune_expired_sessions()
    t_low = str(tenant_id).strip().lower()
    sessions: List[Dict[str, Any]] = []
    seen = set(list(_session_contexts.keys()) + list(_memory_cache.keys()))

    for sid in seen:
        ctx = _session_contexts.get(sid) or _default_session_context(sid)
        ctx_tenant = str(ctx.get("tenant_id") or "").strip().lower()
        if ctx_tenant != t_low:
            continue
        msgs = _memory_cache.get(sid, [])
        if not msgs and ctx.get("hitl_status", "ai") == "ai":
            continue
        last_msg = msgs[-1] if msgs else None
        status_val = ctx.get("hitl_status", "ai")
        priority_rank = 0 if status_val == "pending_human" else (1 if status_val == "human_active" else 2)
        sessions.append({
            "session_id": sid,
            "tenant_id": ctx.get("tenant_id"),
            "hitl_status": status_val,
            "assigned_executive": ctx.get("assigned_executive"),
            "escalation_reason": ctx.get("escalation_reason"),
            "context": ctx,
            "message_count": len(msgs),
            "last_message": last_msg.get("content") if last_msg else "",
            "last_role": last_msg.get("role") if last_msg else "",
            "updated_at": ctx.get("updated_at") or _memory_timestamps.get(sid, 0),
            "messages": msgs[-24:],
            "_rank": priority_rank,
        })

    sessions.sort(key=lambda s: (s["_rank"], -(s.get("updated_at") or 0)))
    for s in sessions:
        s.pop("_rank", None)
    return sessions


async def clear_session_memory(session_id: str) -> bool:
    """Clears short-term history & context for a session."""
    if _redis_client:
        try:
            await _redis_client.delete(f"propos:session:{session_id}:history")
            await _redis_client.delete(f"propos:session:{session_id}:context")
        except Exception:
            pass

    _memory_cache.pop(session_id, None)
    _session_contexts.pop(session_id, None)
    _memory_timestamps.pop(session_id, None)
    return True
