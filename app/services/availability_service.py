import json
import os
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

_DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data")
_AVAIL_FILE = os.path.join(_DATA_DIR, "exec_availability.json")

STANDARD_VISIT_SLOTS = [
    "10:00 AM",
    "11:30 AM",
    "02:00 PM",
    "03:30 PM",
    "05:00 PM",
    "06:30 PM",
]

_AVAIL_CACHE: Optional[Dict[str, Any]] = None


def _load_avail_store() -> Dict[str, Any]:
    global _AVAIL_CACHE
    if _AVAIL_CACHE is not None:
        return _AVAIL_CACHE
    if os.path.exists(_AVAIL_FILE):
        try:
            with open(_AVAIL_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    data.setdefault("blocked_slots", {})
                    data.setdefault("holidays", {})
                    _AVAIL_CACHE = data
                    return _AVAIL_CACHE
        except Exception:
            pass
    _AVAIL_CACHE = {"blocked_slots": {}, "holidays": {}}
    return _AVAIL_CACHE


def _save_avail_store(data: Dict[str, Any]) -> None:
    global _AVAIL_CACHE
    _AVAIL_CACHE = data
    try:
        os.makedirs(_DATA_DIR, exist_ok=True)
        with open(_AVAIL_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def parse_time_to_minutes(time_str: Optional[str]) -> Optional[int]:
    """Converts normalized or free-text time string ('05:30 PM', '5 30', '17:30') into minutes since midnight."""
    if not time_str:
        return None
    s = str(time_str).strip().upper()
    m_ampm = re.match(r"^(\d{1,2})[:.\s](\d{2})\s*(AM|PM)$", s)
    if m_ampm:
        hr = int(m_ampm.group(1))
        mn = int(m_ampm.group(2))
        mer = m_ampm.group(3)
        if hr == 12:
            hr = 0 if mer == "AM" else 12
        elif mer == "PM":
            hr += 12
        return hr * 60 + mn

    m_ampm_hr = re.match(r"^(\d{1,2})\s*(AM|PM)$", s)
    if m_ampm_hr:
        hr = int(m_ampm_hr.group(1))
        mer = m_ampm_hr.group(2)
        if hr == 12:
            hr = 0 if mer == "AM" else 12
        elif mer == "PM":
            hr += 12
        return hr * 60

    m_24 = re.match(r"^(\d{1,2})[:.](\d{2})$", s)
    if m_24:
        hr = int(m_24.group(1))
        mn = int(m_24.group(2))
        if 1 <= hr <= 7:
            hr += 12
        return hr * 60 + mn
    return None


def set_exec_availability(
    tenant_id: str,
    exec_id: str,
    visit_date: str,
    visit_time: str,
    blocked: bool,
    reason: str = "",
) -> Dict[str, Any]:
    """Marks a time slot, executive whole-day leave ('ALL'), or tenant holiday ('ALL_TEAM' + 'ALL') as blocked/open."""
    store = _load_avail_store()
    t_str = str(tenant_id).strip()
    e_str = str(exec_id or "ALL_TEAM").strip()
    d_str = str(visit_date).strip()
    tm_str = str(visit_time or "ALL").strip().upper()
    if tm_str != "ALL":
        # Preserve standard formatting like '05:30 PM'
        mins = parse_time_to_minutes(tm_str)
        if mins is not None:
            hr24, mn = divmod(mins, 60)
            mer = "AM" if hr24 < 12 else "PM"
            hr12 = hr24 % 12 or 12
            tm_str = f"{hr12:02d}:{mn:02d} {mer}"

    if tm_str == "ALL" and e_str in ("ALL", "ALL_TEAM"):
        h_key = f"{t_str}:{d_str}"
        if blocked:
            store["holidays"][h_key] = reason.strip() or "Sales team holiday / closed"
        else:
            store["holidays"].pop(h_key, None)
    else:
        b_key = f"{t_str}:{e_str}:{d_str}"
        slots = list(store["blocked_slots"].get(b_key, []))
        if blocked:
            if tm_str not in slots:
                slots.append(tm_str)
            store["blocked_slots"][b_key] = slots
        else:
            slots = [x for x in slots if x != tm_str]
            if slots:
                store["blocked_slots"][b_key] = slots
            else:
                store["blocked_slots"].pop(b_key, None)

    _save_avail_store(store)
    return get_tenant_availability(t_str, d_str)


def get_tenant_availability(tenant_id: str, visit_date: Optional[str] = None) -> Dict[str, Any]:
    store = _load_avail_store()
    t_prefix = f"{str(tenant_id).strip()}:"
    holidays = {
        k[len(t_prefix):]: v
        for k, v in store.get("holidays", {}).items()
        if k.startswith(t_prefix) and (not visit_date or k.endswith(f":{visit_date}"))
    }
    blocked_slots: Dict[str, List[str]] = {}
    for k, v in store.get("blocked_slots", {}).items():
        if not k.startswith(t_prefix):
            continue
        rest = k[len(t_prefix):]  # exec_id:date
        if visit_date and not rest.endswith(f":{visit_date}"):
            continue
        blocked_slots[rest] = v
    return {
        "tenant_id": str(tenant_id),
        "holidays": holidays,
        "blocked_slots": blocked_slots,
    }


def _times_conflict(mins_a: Optional[int], slot_str_b: Optional[str], gap_mins: int = 45) -> bool:
    if slot_str_b and str(slot_str_b).strip().upper() == "ALL":
        return True
    mins_b = parse_time_to_minutes(slot_str_b)
    if mins_a is None or mins_b is None:
        return False
    return abs(mins_a - mins_b) < gap_mins


def _suggest_next_open_dates(tenant_id: str, from_date_str: str, store: Dict[str, Any], count: int = 2) -> List[str]:
    try:
        base_dt = date.fromisoformat(from_date_str)
    except Exception:
        base_dt = date.today()
    suggestions: List[str] = []
    for offset in range(1, 8):
        cand = base_dt + timedelta(days=offset)
        cand_iso = cand.isoformat()
        if f"{tenant_id}:{cand_iso}" in store.get("holidays", {}):
            continue
        if "ALL" in store.get("blocked_slots", {}).get(f"{tenant_id}:ALL_TEAM:{cand_iso}", []):
            continue
        suggestions.append(cand.strftime("%a, %d %b"))
        if len(suggestions) >= count:
            break
    return suggestions


async def check_sales_exec_availability(
    tenant_id: str,
    visit_date: str,
    visit_time: str,
) -> Dict[str, Any]:
    """
    Checks real Sales Executive availability for (tenant_id, visit_date, visit_time):
    1. Enforces site visiting hours (09:00 AM - 08:00 PM).
    2. Checks tenant holidays / full-day off notices.
    3. Checks active executives ('is_active' & not 'On Leave'/'Holiday'), blocked slots,
       and existing bookings in 'site_visit_bookings' for conflicts.
    """
    t_str = str(tenant_id).strip()
    store = _load_avail_store()
    req_mins = parse_time_to_minutes(visit_time)

    # 1. Site visiting hours (09:00 AM - 08:00 PM)
    if req_mins is not None and (req_mins < 9 * 60 or req_mins > 20 * 60):
        return {
            "available": False,
            "reason": "outside_hours",
            "detail": "Site visits are available between 09:00 AM and 08:00 PM.",
            "whole_day_unavailable": False,
            "suggested_slots": ["10:30 AM", "02:30 PM", "05:30 PM"],
            "suggested_dates": _suggest_next_open_dates(t_str, visit_date, store),
        }

    # 2. Tenant-wide Holiday check
    hol_reason = store.get("holidays", {}).get(f"{t_str}:{visit_date}")
    if not hol_reason and "ALL" in store.get("blocked_slots", {}).get(f"{t_str}:ALL_TEAM:{visit_date}", []):
        hol_reason = "Sales team holiday / full day off"
    if hol_reason:
        return {
            "available": False,
            "reason": "holiday",
            "detail": hol_reason,
            "whole_day_unavailable": True,
            "suggested_slots": [],
            "suggested_dates": _suggest_next_open_dates(t_str, visit_date, store),
        }

    # 3. Fetch sales executives & bookings on target date from Supabase REST
    from app.core.supabase_rest import fetch_supabase_table
    users = await fetch_supabase_table("users", tenant_id=t_str) or []
    team_rows = await fetch_supabase_table("tenant_sales_executives", tenant_id=t_str) or []
    bookings = await fetch_supabase_table(
        "site_visit_bookings",
        tenant_id=t_str,
        extra_params={"visit_date": f"eq.{visit_date}"},
    ) or []

    team_by_id = {str(r.get("id")): r for r in team_rows if r.get("id")}
    raw_execs = [u for u in users if u.get("role") == "sales_exec"]

    active_execs: List[Dict[str, Any]] = []
    inactive_exec_count = 0
    for u in raw_execs:
        uid = str(u.get("id"))
        t_row = team_by_id.get(uid, {})
        meta_txt = f"{t_row.get('role', '')} {t_row.get('badge', '')} {u.get('status', '')}".lower()
        is_off = (u.get("is_active") is False) or any(
            k in meta_txt for k in ["on leave", "holiday", "inactive", "off duty", "unavailable"]
        )
        if is_off:
            inactive_exec_count += 1
        else:
            active_execs.append({"id": uid, "name": u.get("name") or t_row.get("name") or "Sales Executive"})

    if raw_execs and not active_execs:
        return {
            "available": False,
            "reason": "all_execs_on_leave",
            "detail": "All sales executives are currently on leave or unavailable.",
            "whole_day_unavailable": True,
            "suggested_slots": [],
            "suggested_dates": _suggest_next_open_dates(t_str, visit_date, store),
        }

    active_bookings = [
        b for b in bookings if str(b.get("status") or "").lower() not in ("cancelled", "completed")
    ]
    team_blocked_on_date = store.get("blocked_slots", {}).get(f"{t_str}:ALL_TEAM:{visit_date}", [])

    def _is_exec_free(exec_id: str, check_mins: Optional[int]) -> bool:
        if any(_times_conflict(check_mins, sl) for sl in team_blocked_on_date):
            return False
        exec_blocked = store.get("blocked_slots", {}).get(f"{t_str}:{exec_id}:{visit_date}", [])
        if any(_times_conflict(check_mins, sl) for sl in exec_blocked):
            return False
        for b in active_bookings:
            b_exec = str(b.get("assigned_sales_exec_id") or "")
            if (b_exec == exec_id or not exec_id) and _times_conflict(check_mins, b.get("visit_time")):
                return False
        return True

    if active_execs:
        free_exec = next((ex for ex in active_execs if _is_exec_free(ex["id"], req_mins)), None)
        if free_exec:
            return {
                "available": True,
                "assigned_exec_id": free_exec["id"],
                "assigned_exec_name": free_exec["name"],
            }

        open_slots = [
            sl
            for sl in STANDARD_VISIT_SLOTS
            if any(_is_exec_free(ex["id"], parse_time_to_minutes(sl)) for ex in active_execs)
        ]
        all_day_blocked = all(
            "ALL" in store.get("blocked_slots", {}).get(f"{t_str}:{ex['id']}:{visit_date}", [])
            for ex in active_execs
        )
        return {
            "available": False,
            "reason": "exec_holiday_or_leave" if (all_day_blocked or not open_slots) else "exec_busy",
            "detail": (
                "Our sales executives are on leave or fully booked for this date."
                if (all_day_blocked or not open_slots)
                else f"No sales executive is available at {visit_time} on {visit_date}."
            ),
            "whole_day_unavailable": bool(all_day_blocked or not open_slots),
            "suggested_slots": open_slots[:3],
            "suggested_dates": _suggest_next_open_dates(t_str, visit_date, store),
        }

    # Tenant has no named sales_exec rows yet: check team-wide blocks and existing bookings
    team_slot_busy = any(_times_conflict(req_mins, sl) for sl in team_blocked_on_date) or any(
        _times_conflict(req_mins, b.get("visit_time")) for b in active_bookings
    )
    if not team_slot_busy:
        return {
            "available": True,
            "assigned_exec_id": None,
            "assigned_exec_name": "Sales Executive Team",
        }

    open_slots = [
        sl
        for sl in STANDARD_VISIT_SLOTS
        if not any(_times_conflict(parse_time_to_minutes(sl), b.get("visit_time")) for b in active_bookings)
        and not any(_times_conflict(parse_time_to_minutes(sl), blk) for blk in team_blocked_on_date)
    ]
    return {
        "available": False,
        "reason": "exec_busy",
        "detail": f"That {visit_time} slot is unavailable or already booked on {visit_date}.",
        "whole_day_unavailable": len(open_slots) == 0,
        "suggested_slots": open_slots[:3],
        "suggested_dates": _suggest_next_open_dates(t_str, visit_date, store),
    }
