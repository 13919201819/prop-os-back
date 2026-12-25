import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Query, Depends, Header, HTTPException
from app.core.deps import get_optional_current_user
from app.core.supabase_rest import fetch_supabase_table, fetch_tenant_by_id_async
from app.models.models import User

logger = logging.getLogger(__name__)
router = APIRouter()

@router.get("/")
@router.get("/dashboard-metrics")
async def get_dashboard_metrics(
    tenant_id: Optional[str] = Query(None)
):
    if not tenant_id or not str(tenant_id).strip():
        logger.info("[ANALYTICS STEP] get_dashboard_metrics skipped: missing tenant_id")
        return {
            "totalProjects": 0,
            "totalLeads": 0,
            "hotLeadsCount": 0,
            "totalSiteVisits": 0,
            "conversionRate": "0.0%",
            "grossRevenueCr": 0.0,
            "totalUnits": 0,
            "soldUnits": 0,
        }
    target_tenant_id = str(tenant_id).strip()
    logger.info("[ANALYTICS STEP] get_dashboard_metrics tenant_id=%s", target_tenant_id)
    
    total_projects = 0
    total_leads = 0
    hot_leads_count = 0
    booked_visits_count = 0
    total_units = 0
    sold_units = 0
    total_revenue_lakhs = 0.0

    if target_tenant_id:
        try:
            projects, leads, visits, flats = await asyncio.gather(
                fetch_supabase_table("projects", target_tenant_id, select_cols="id"),
                fetch_supabase_table("leads", target_tenant_id, select_cols="id,lead_score"),
                fetch_supabase_table("site_visit_bookings", target_tenant_id, select_cols="id"),
                fetch_supabase_table("flats", target_tenant_id, select_cols="id,status,price_lakhs"),
            )

            total_projects = len(projects)
            total_leads = len(leads)
            hot_leads_count = sum(1 for l in leads if l.get('lead_score') == 'HOT')
            booked_visits_count = len(visits)
            total_units = len(flats)
            
            for f in flats:
                if f.get('status') in ('Sold', 'Booked', 'Reserved'):
                    sold_units += 1
                    total_revenue_lakhs += float(f.get('price_lakhs') or 0.0)
        except Exception as e:
            print(f"[Analytics REST notice] {e}")

    conv_rate = f"{((booked_visits_count / total_leads * 100) if total_leads > 0 else 0):.1f}%"
    gross_revenue_cr = round(total_revenue_lakhs / 100.0, 2)

    return {
        "totalProjects": total_projects,
        "totalLeads": total_leads,
        "hotLeadsCount": hot_leads_count,
        "totalSiteVisits": booked_visits_count,
        "conversionRate": conv_rate,
        "grossRevenueCr": gross_revenue_cr,
        "totalUnits": total_units,
        "soldUnits": sold_units
    }

@router.get("/executive-leaderboard")
async def get_executive_leaderboard(
    tenant_id: Optional[str] = Query(None)
):
    if not tenant_id or not str(tenant_id).strip():
        logger.info("[ANALYTICS STEP] get_executive_leaderboard skipped: missing tenant_id")
        return []
    target_tenant_id = str(tenant_id).strip()
    logger.info("[ANALYTICS STEP] get_executive_leaderboard tenant_id=%s", target_tenant_id)
    executives_data = []

    if target_tenant_id:
        try:
            execs, leads, users, tenant_row = await asyncio.gather(
                fetch_supabase_table("tenant_sales_executives", target_tenant_id),
                fetch_supabase_table(
                    "leads",
                    target_tenant_id,
                    select_cols="id,assigned_sales_exec_id,status,budget_lakhs"
                ),
                fetch_supabase_table("users", target_tenant_id),
                fetch_tenant_by_id_async(target_tenant_id),
            )
            if not execs:
                return []

            wcfg = (tenant_row.get("widget_config") or {}) if (tenant_row and isinstance(tenant_row.get("widget_config"), dict)) else {}
            allowed_dash_ids = {str(x) for x in (wcfg.get("dashboard_allowed_exec_ids") or [])}
            users_by_id = {str(u.get("id")): u for u in (users or []) if u.get("id")}
            leads_by_exec_id = {}
            for l in leads:
                eid = l.get('assigned_sales_exec_id')
                if eid:
                    leads_by_exec_id.setdefault(str(eid), []).append(l)

            for index, e in enumerate(execs):
                exec_id = str(e.get('id'))
                u_row = users_by_id.get(exec_id, {})
                exec_name = e.get('name') or u_row.get('name') or "Sales Executive"

                assigned_leads = leads_by_exec_id.get(exec_id, [])
                closed = sum(1 for l in assigned_leads if l.get('status') in ('Closed Won', 'Booked', 'Site Visit Booked', 'Negotiation'))
                rev_lakhs = sum(float(l.get('budget_lakhs') or 0) for l in assigned_leads if l.get('status') in ('Closed Won', 'Booked', 'Site Visit Booked', 'Negotiation'))
                conv = f"{round((closed / len(assigned_leads) * 100))}%" if len(assigned_leads) > 0 else (e.get('conversion_rate') or "0%")
                
                deals_closed = closed if closed > 0 else int(e.get('deals_closed') or 0)
                sales_revenue_cr = round(rev_lakhs / 100.0, 2) if rev_lakhs > 0 else float(e.get('sales_revenue_cr') or 0.0)
                
                badge_title = e.get('badge')
                if badge_title == "Inactive" or u_row.get("is_active") is False:
                    exec_status = "Inactive"
                elif badge_title == "On Leave":
                    exec_status = "On Leave"
                else:
                    exec_status = "Active"

                if not badge_title or badge_title == "Active Executive":
                    badge_title = "🏆 Top Producer" if (index == 0 and deals_closed > 0) else "Active Executive"

                executives_data.append({
                    "id": exec_id,
                    "tenant_id": target_tenant_id,
                    "name": exec_name,
                    "email": u_row.get('email') or e.get('email') or f"{exec_name.lower().replace(' ', '.')}@builder.com",
                    "phone": u_row.get('phone') or e.get('phone') or "",
                    "role": e.get('role') or "Sales Executive",
                    "systemRole": u_row.get('role') or "sales_exec",
                    "status": exec_status,
                    "avatar_url": e.get('avatar_url') or u_row.get('avatar_url') or e.get('avatar') or "",
                    "deals_closed": deals_closed,
                    "sales_revenue_cr": sales_revenue_cr,
                    "conversion_rate": conv,
                    "avg_response_time": e.get('avg_response_time') or "N/A",
                    "badge": badge_title,
                    "canViewAdminDashboard": exec_id in allowed_dash_ids,
                })

            # Sort by deals closed descending
            executives_data.sort(key=lambda x: x['deals_closed'], reverse=True)
        except Exception as err:
            print(f"[Leaderboard REST notice] {err}")

    return executives_data

@router.get("/lead-channel-analytics")
async def get_lead_channel_analytics(
    tenant_id: Optional[str] = Query(None)
):
    if not tenant_id or not str(tenant_id).strip():
        logger.info("[ANALYTICS STEP] get_lead_channel_analytics skipped: missing tenant_id")
        return []
    target_tenant_id = str(tenant_id).strip()
    logger.info("[ANALYTICS STEP] get_lead_channel_analytics tenant_id=%s", target_tenant_id)
    
    channels = {}
    if target_tenant_id:
        try:
            leads = await fetch_supabase_table("leads", target_tenant_id)
            for l in leads:
                src = l.get('source') or "AI Web Widget"
                channels[src] = channels.get(src, 0) + 1
        except Exception as e:
            print(f"[Lead channels REST notice] {e}")

    return [{"channel": k, "leads": v} for k, v in channels.items()]


def _parse_iso_dt(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        try:
            dt = datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            return dt
        except Exception:
            return None


def _parse_lead_lakhs(lead_row: Dict[str, Any]) -> float:
    raw_val = lead_row.get("budget_lakhs")
    if raw_val is not None:
        try:
            num = float(raw_val)
            if num > 0:
                return round(num, 2)
        except Exception:
            pass
    text = str(lead_row.get("budget_range_str") or "").strip()
    if text:
        nums = re.findall(r"[\d]+(?:\.\d+)?", text.replace(",", ""))
        if nums:
            v = float(nums[0])
            if "cr" in text.lower() or "crore" in text.lower():
                return round(v * 100.0, 2)
            return round(v, 2)
    return 100.0


def _extract_quote_from_event(ev: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    desc = str(ev.get("description") or "")
    m = re.search(r"<!--QUOTE_DATA:(.*?)-->", desc)
    if not m:
        return None
    try:
        meta = json.loads(m.group(1))
        if isinstance(meta, dict):
            return meta
    except Exception:
        return None
    return None


@router.get("/builder-admin-dashboard")
async def get_builder_admin_dashboard(
    tenant_id: Optional[str] = Query(None),
    days: int = Query(30, ge=0, le=365),
    project_id: Optional[str] = Query(None),
    current_user: User | None = Depends(get_optional_current_user),
    x_active_role: Optional[str] = Header(None, alias="X-Active-Role"),
    x_user_id: Optional[str] = Header(None, alias="X-User-Id"),
):
    """
    Comprehensive Builder-Admin-only analytics endpoint (accessible to Builder Admin
    and explicitly permitted sales executives).
    """
    effective_role = (x_active_role or (getattr(current_user, "role", None) if current_user else "") or "").strip()
    if effective_role not in ("builder_admin", "super_admin"):
        allowed = False
        if effective_role == "sales_exec" and tenant_id:
            requester_id = (str(current_user.id) if current_user else "") or (x_user_id or "")
            t_row = await fetch_tenant_by_id_async(str(tenant_id).strip())
            wcfg = (t_row.get("widget_config") or {}) if (t_row and isinstance(t_row.get("widget_config"), dict)) else {}
            allowed_ids = {str(x) for x in (wcfg.get("dashboard_allowed_exec_ids") or [])}
            allowed = bool(requester_id and requester_id in allowed_ids)
        if not allowed:
            raise HTTPException(status_code=403, detail="Builder Admin permission required for this dashboard.")

    if not tenant_id or not str(tenant_id).strip():
        return {
            "rangeDays": days,
            "projectId": project_id,
            "kpis": {
                "totalLeads": 0, "hotLeads": 0, "warmLeads": 0, "coldLeads": 0,
                "totalBookings": 0, "confirmedBookings": 0, "completedBookings": 0,
                "rescheduledBookings": 0, "cancelledBookings": 0, "bookingCompletionRate": 0.0,
                "totalQuotesSent": 0, "totalQuotedValueLakhs": 0.0, "avgQuoteValueLakhs": 0.0,
                "negotiatingDeals": 0, "buyersConverted": 0, "lostLeads": 0,
                "leadToVisitRate": 0.0, "visitToQuoteRate": 0.0, "quoteToBuyerRate": 0.0,
                "overallLeadToBuyerRate": 0.0, "avgDaysToConvert": 0.0,
                "realizedRevenueLakhs": 0.0, "quotedPipelineLakhs": 0.0,
                "weightedEstimatedRevenueLakhs": 0.0, "estimatedTotalRevenueLakhs": 0.0,
                "availableInventoryValueLakhs": 0.0,
                "totalUnits": 0, "availableUnits": 0, "reservedUnits": 0, "soldUnits": 0, "sellThroughPct": 0.0,
            },
            "timelineBars": [],
            "stageFunnel": [],
            "projectBreakdown": [],
            "sourceBreakdown": [],
            "executivePerformance": [],
            "bookingStatusBreakdown": [],
            "bookingSourceBreakdown": [],
            "inventoryConfigBreakdown": [],
        }

    target_tenant_id = str(tenant_id).strip()
    filter_project_id = str(project_id).strip() if project_id and str(project_id).strip() else None

    projects, leads, visits, flats, execs = await asyncio.gather(
        fetch_supabase_table("projects", target_tenant_id),
        fetch_supabase_table("leads", target_tenant_id),
        fetch_supabase_table("site_visit_bookings", target_tenant_id),
        fetch_supabase_table("flats", target_tenant_id),
        fetch_supabase_table("tenant_sales_executives", target_tenant_id),
    )

    projects = projects or []
    leads = leads or []
    visits = visits or []
    flats = flats or []
    execs = execs or []

    # Fetch lead timeline events (quotes & buyer conversions) for all tenant leads
    all_lead_ids = [str(l["id"]) for l in leads if l.get("id")]
    timeline_events: List[Dict[str, Any]] = []
    if all_lead_ids:
        timeline_events = await fetch_supabase_table(
            "lead_timeline_events",
            tenant_id=None,
            extra_params={"lead_id": f"in.({','.join(all_lead_ids)})"},
        ) or []

    # Apply project filter if selected
    if filter_project_id:
        leads = [l for l in leads if str(l.get("project_id") or "") == filter_project_id]
        visits = [v for v in visits if str(v.get("project_id") or "") == filter_project_id]
        flats = [f for f in flats if str(f.get("project_id") or "") == filter_project_id]

    filtered_lead_ids = {str(l["id"]) for l in leads if l.get("id")}
    timeline_events = [ev for ev in timeline_events if str(ev.get("lead_id") or "") in filtered_lead_ids]

    now = datetime.now(timezone.utc)
    cutoff_dt = (now - timedelta(days=days)) if days > 0 else None

    def _in_range(raw_dt: Any) -> bool:
        if cutoff_dt is None:
            return True
        dt = _parse_iso_dt(raw_dt)
        return dt is None or dt >= cutoff_dt

    ranged_leads = [l for l in leads if _in_range(l.get("created_at"))]
    ranged_visits = [v for v in visits if _in_range(v.get("created_at") or v.get("visit_date"))]
    ranged_events = [ev for ev in timeline_events if _in_range(ev.get("created_at"))]

    # Map quote, stage, and buyer conversion events per lead
    events_by_lead: Dict[str, List[Dict[str, Any]]] = {}
    quotes_by_lead: Dict[str, List[Dict[str, Any]]] = {}
    quote_events_list: List[Dict[str, Any]] = []
    conversion_events_by_lead: Dict[str, Dict[str, Any]] = {}
    for ev in ranged_events:
        lid = str(ev.get("lead_id") or "")
        events_by_lead.setdefault(lid, []).append(ev)
        desc = str(ev.get("description") or "")
        if "<!--QUOTE_DATA:" in desc or ev.get("event_type") in ("quote_created", "quote_revised"):
            qmeta = _extract_quote_from_event(ev)
            if qmeta:
                q_item = {"created_at": ev.get("created_at"), "lead_id": lid, **qmeta}
                quotes_by_lead.setdefault(lid, []).append(q_item)
                quote_events_list.append(q_item)
        elif "<!--CONVERSION_DATA:" in desc or ev.get("event_type") == "buyer_converted":
            conversion_events_by_lead[lid] = ev

    def _effective_lead_stage(lead_row: Dict[str, Any]) -> str:
        raw_st = lead_row.get("status") or "New"
        if raw_st != "Negotiation":
            return raw_st
        lid = str(lead_row.get("id") or "")
        lead_evs = sorted(events_by_lead.get(lid, []), key=lambda x: str(x.get("created_at") or ""), reverse=True)
        for ev in lead_evs:
            d = str(ev.get("description") or "")
            m_st = re.search(r"<!--STAGE_DATA:(.*?)-->", d)
            if m_st:
                try:
                    sv = json.loads(m_st.group(1)).get("stage")
                    if sv in ("Quote Sent", "Negotiation"):
                        return sv
                except Exception:
                    pass
            m_qt = re.search(r"<!--QUOTE_DATA:(.*?)-->", d)
            if m_qt:
                try:
                    qm = json.loads(m_qt.group(1))
                    sv = qm.get("stage") or qm.get("nextStatus")
                    if sv in ("Quote Sent", "Negotiation"):
                        return sv
                    return "Quote Sent"
                except Exception:
                    return "Quote Sent"
        return raw_st

    # Apply effective stage onto ranged leads cleanly for consistent metrics & timelines
    for l in ranged_leads:
        l["_effective_status"] = _effective_lead_stage(l)

    # Stage & score counters
    stage_order = ["New", "Contacted", "Site Visit Booked", "Quote Sent", "Negotiation", "Closed Won"]
    stage_weights = {
        "New": 0.10,
        "Contacted": 0.20,
        "Site Visit Booked": 0.35,
        "Quote Sent": 0.55,
        "Negotiation": 0.75,
        "Closed Won": 1.00,
        "Lost": 0.0,
    }

    total_leads = len(ranged_leads)
    hot_leads = sum(1 for l in ranged_leads if (l.get("lead_score") or "").upper() == "HOT")
    warm_leads = sum(1 for l in ranged_leads if (l.get("lead_score") or "").upper() == "WARM")
    cold_leads = sum(1 for l in ranged_leads if (l.get("lead_score") or "").upper() == "COLD")

    confirmed_bookings = sum(1 for v in ranged_visits if (v.get("status") or "Confirmed") == "Confirmed")
    completed_bookings = sum(1 for v in ranged_visits if v.get("status") == "Completed")
    rescheduled_bookings = sum(1 for v in ranged_visits if v.get("status") == "Rescheduled")
    cancelled_bookings = sum(1 for v in ranged_visits if v.get("status") == "Cancelled")
    total_bookings = len(ranged_visits)
    booking_completion_rate = round((completed_bookings / total_bookings) * 100, 1) if total_bookings > 0 else 0.0

    # Funnel counts and revenue
    stage_counts: Dict[str, int] = {s: 0 for s in stage_order}
    stage_values: Dict[str, float] = {s: 0.0 for s in stage_order}
    lost_leads = 0
    weighted_est_lakhs = 0.0
    quoted_pipeline_lakhs = 0.0
    buyers_converted_lakhs = 0.0
    convert_days_list: List[float] = []

    for l in ranged_leads:
        st = l.get("_effective_status") or l.get("status") or "New"
        lid = str(l.get("id") or "")
        val = _parse_lead_lakhs(l)
        if st == "Lost":
            lost_leads += 1
            continue
        if st not in stage_counts:
            st = "New"
        stage_counts[st] += 1
        stage_values[st] = round(stage_values[st] + val, 2)
        weighted_est_lakhs += val * stage_weights.get(st, 0.15)
        if st in ("Quote Sent", "Negotiation"):
            quoted_pipeline_lakhs += val
        if st == "Closed Won":
            buyers_converted_lakhs += val
            created_dt = _parse_iso_dt(l.get("created_at"))
            conv_ev = conversion_events_by_lead.get(lid)
            closed_dt = _parse_iso_dt(conv_ev.get("created_at") if conv_ev else l.get("updated_at"))
            if created_dt and closed_dt and closed_dt >= created_dt:
                convert_days_list.append((closed_dt - created_dt).total_seconds() / 86400.0)

    total_quotes_sent = len(quote_events_list)
    if total_quotes_sent == 0:
        # Include leads already placed directly in Quote Sent / Negotiation / Closed Won
        total_quotes_sent = stage_counts["Quote Sent"] + stage_counts["Negotiation"]
        total_quoted_value_lakhs = round(stage_values["Quote Sent"] + stage_values["Negotiation"], 2)
    else:
        total_quoted_value_lakhs = round(sum(float(q.get("finalPriceLakhs") or q.get("quotedPriceLakhs") or 0) for q in quote_events_list), 2)

    avg_quote_value_lakhs = round(total_quoted_value_lakhs / total_quotes_sent, 2) if total_quotes_sent > 0 else 0.0
    negotiating_deals = stage_counts["Negotiation"]
    buyers_converted = stage_counts["Closed Won"]

    # Units & Inventory revenue
    total_units = len(flats)
    sold_units_list = [f for f in flats if f.get("status") in ("Sold", "Booked")]
    reserved_units_list = [f for f in flats if f.get("status") == "Reserved"]
    available_units_list = [f for f in flats if f.get("status") == "Available"]

    flats_sold_rev_lakhs = sum(float(f.get("price_lakhs") or 0) for f in sold_units_list)
    flats_reserved_rev_lakhs = sum(float(f.get("price_lakhs") or 0) for f in reserved_units_list)
    available_inventory_val_lakhs = round(sum(float(f.get("price_lakhs") or 0) for f in available_units_list), 2)
    sell_through_pct = round(((len(sold_units_list) + len(reserved_units_list)) / total_units) * 100, 1) if total_units > 0 else 0.0

    # Realized revenue combines Closed Won deal value and Sold/Reserved inventory without overstating below zero
    realized_revenue_lakhs = round(max(buyers_converted_lakhs, flats_sold_rev_lakhs + flats_reserved_rev_lakhs), 2)
    weighted_estimated_revenue_lakhs = round(weighted_est_lakhs, 2)
    estimated_total_revenue_lakhs = round(
        realized_revenue_lakhs + sum(
            _parse_lead_lakhs(l) * stage_weights.get(l.get("_effective_status") or l.get("status") or "New", 0.15)
            for l in ranged_leads
            if (l.get("_effective_status") or l.get("status") or "New") not in ("Closed Won", "Lost")
        ),
        2,
    )

    visited_or_further = (
        stage_counts["Site Visit Booked"]
        + stage_counts["Quote Sent"]
        + stage_counts["Negotiation"]
        + stage_counts["Closed Won"]
    )
    visited_total = max(total_bookings, visited_or_further)
    quoted_or_further = max(
        total_quotes_sent,
        stage_counts["Quote Sent"] + stage_counts["Negotiation"] + stage_counts["Closed Won"],
    )

    lead_to_visit_rate = round((visited_total / total_leads) * 100, 1) if total_leads > 0 else 0.0
    visit_to_quote_rate = round(min(100.0, (quoted_or_further / visited_total) * 100), 1) if visited_total > 0 else 0.0
    quote_to_buyer_rate = round(min(100.0, (buyers_converted / quoted_or_further) * 100), 1) if quoted_or_further > 0 else 0.0
    overall_lead_to_buyer_rate = round((buyers_converted / total_leads) * 100, 1) if total_leads > 0 else 0.0
    avg_days_to_convert = round(sum(convert_days_list) / len(convert_days_list), 1) if convert_days_list else 0.0

    # --- BUILD TIMELINE BAR SERIES ---
    timeline_bars: List[Dict[str, Any]] = []
    if days == 7:
        bucket_specs = [
            (
                (now - timedelta(days=6 - i)).replace(hour=0, minute=0, second=0, microsecond=0),
                (now - timedelta(days=5 - i)).replace(hour=0, minute=0, second=0, microsecond=0),
                (now - timedelta(days=6 - i)).strftime("%d %b"),
            )
            for i in range(7)
        ]
    elif days == 30:
        bucket_specs = [
            (
                now - timedelta(days=30 - i * 5),
                now - timedelta(days=25 - i * 5),
                f"{(now - timedelta(days=30 - i * 5)).strftime('%d %b')}",
            )
            for i in range(6)
        ]
    elif days == 90:
        bucket_specs = [
            (
                now - timedelta(days=90 - i * 15),
                now - timedelta(days=75 - i * 15),
                f"{(now - timedelta(days=90 - i * 15)).strftime('%d %b')}",
            )
            for i in range(6)
        ]
    else:
        # All time -> 6 monthly buckets ending current month
        bucket_specs = []
        for i in range(5, -1, -1):
            start_m = (now.replace(day=1, hour=0, minute=0, second=0, microsecond=0) - timedelta(days=i * 30)).replace(day=1)
            end_m = (start_m + timedelta(days=32)).replace(day=1)
            bucket_specs.append((start_m, end_m, start_m.strftime("%b '%y")))

    for b_start, b_end, b_label in bucket_specs:
        b_leads = [l for l in leads if (dt := _parse_iso_dt(l.get("created_at"))) is not None and b_start <= dt < b_end]
        if days == 0 and b_label == bucket_specs[-1][2]:
            # Include any timestamp slightly past/now inside latest bucket
            b_leads = [l for l in leads if (dt := _parse_iso_dt(l.get("created_at"))) is None or b_start <= dt]
            b_visits = [v for v in visits if (dt := _parse_iso_dt(v.get("created_at") or v.get("visit_date"))) is None or b_start <= dt]
            b_quotes = [q for q in quote_events_list if (dt := _parse_iso_dt(q.get("created_at"))) is None or b_start <= dt]
        else:
            b_visits = [v for v in visits if (dt := _parse_iso_dt(v.get("created_at") or v.get("visit_date"))) is not None and b_start <= dt < b_end]
            b_quotes = [q for q in quote_events_list if (dt := _parse_iso_dt(q.get("created_at"))) is not None and b_start <= dt < b_end]

        b_buyers = [l for l in b_leads if l.get("status") == "Closed Won"]
        b_est_rev = sum(_parse_lead_lakhs(l) * stage_weights.get(l.get("_effective_status") or l.get("status") or "New", 0.2) for l in b_leads)
        b_real_rev = sum(_parse_lead_lakhs(l) for l in b_buyers)

        timeline_bars.append({
            "label": b_label,
            "leadsCount": len(b_leads),
            "hotLeadsCount": sum(1 for l in b_leads if (l.get("lead_score") or "").upper() == "HOT"),
            "siteBookingsCount": len(b_visits),
            "quotesSentCount": len(b_quotes),
            "buyersConvertedCount": len(b_buyers),
            "estimatedRevenueLakhs": round(b_est_rev, 2),
            "realizedRevenueLakhs": round(b_real_rev, 2),
        })

    # --- STAGE FUNNEL ---
    stage_funnel = [
        {
            "stage": st,
            "count": stage_counts[st],
            "pctOfLeads": round((stage_counts[st] / total_leads) * 100, 1) if total_leads > 0 else 0.0,
            "stageValueLakhs": round(stage_values[st], 2),
        }
        for st in stage_order
    ]

    # --- PROJECT BREAKDOWN ---
    project_breakdown = []
    target_projects = [p for p in projects if not filter_project_id or str(p.get("id")) == filter_project_id]
    for p in target_projects:
        pid = str(p.get("id") or "")
        p_leads = [l for l in ranged_leads if str(l.get("project_id") or "") == pid]
        p_visits = [v for v in ranged_visits if str(v.get("project_id") or "") == pid]
        p_lead_ids = {str(l.get("id")) for l in p_leads}
        p_quotes = [q for q in quote_events_list if str(q.get("lead_id")) in p_lead_ids]
        p_buyers = [l for l in p_leads if l.get("status") == "Closed Won"]
        p_flats = [f for f in flats if str(f.get("project_id") or "") == pid]
        p_sold = [f for f in p_flats if f.get("status") in ("Sold", "Booked", "Reserved")]
        p_realized = max(
            sum(_parse_lead_lakhs(l) for l in p_buyers),
            sum(float(f.get("price_lakhs") or 0) for f in p_sold),
        )
        p_est = p_realized + sum(
            _parse_lead_lakhs(l) * stage_weights.get(l.get("status") or "New", 0.2)
            for l in p_leads if l.get("status") not in ("Closed Won", "Lost")
        )
        project_breakdown.append({
            "projectId": pid,
            "projectName": p.get("name") or "Project",
            "leads": len(p_leads),
            "bookings": len(p_visits),
            "quotes": max(len(p_quotes), sum(1 for l in p_leads if l.get("status") in ("Quote Sent", "Negotiation"))),
            "buyersWon": len(p_buyers),
            "soldUnits": len(p_sold),
            "totalUnits": len(p_flats) or int(p.get("total_units") or 0),
            "realizedRevenueLakhs": round(p_realized, 2),
            "estimatedRevenueLakhs": round(p_est, 2),
        })

    # --- SOURCE BREAKDOWN ---
    src_map: Dict[str, List[Dict[str, Any]]] = {}
    for l in ranged_leads:
        src_map.setdefault(l.get("source") or "AI Web Widget", []).append(l)
    source_breakdown = []
    for src, items in sorted(src_map.items(), key=lambda kv: len(kv[1]), reverse=True):
        s_ids = {str(x.get("id")) for x in items}
        s_quotes = sum(1 for q in quote_events_list if str(q.get("lead_id")) in s_ids)
        s_buyers = sum(1 for x in items if x.get("status") == "Closed Won")
        s_est = sum(_parse_lead_lakhs(x) * stage_weights.get(x.get("status") or "New", 0.2) for x in items)
        source_breakdown.append({
            "source": src,
            "leads": len(items),
            "quotes": max(s_quotes, sum(1 for x in items if x.get("status") in ("Quote Sent", "Negotiation"))),
            "buyersWon": s_buyers,
            "conversionRate": round((s_buyers / len(items)) * 100, 1) if items else 0.0,
            "estimatedRevenueLakhs": round(s_est, 2),
        })

    # --- EXECUTIVE PERFORMANCE ---
    exec_perf = []
    for e in execs:
        eid = str(e.get("id") or "")
        e_leads = [l for l in ranged_leads if str(l.get("assigned_sales_exec_id") or "") == eid]
        e_visits = [v for v in ranged_visits if str(v.get("assigned_sales_exec_id") or "") == eid]
        e_lead_ids = {str(l.get("id")) for l in e_leads}
        e_quotes = [q for q in quote_events_list if str(q.get("lead_id")) in e_lead_ids]
        e_buyers = [l for l in e_leads if l.get("status") == "Closed Won"]
        e_realized = sum(_parse_lead_lakhs(l) for l in e_buyers)
        e_pipeline = sum(_parse_lead_lakhs(l) for l in e_leads if l.get("status") in ("Quote Sent", "Negotiation", "Site Visit Booked"))
        exec_perf.append({
            "id": eid,
            "name": e.get("name") or "Executive",
            "role": e.get("role") or "Sales Executive",
            "assignedLeads": len(e_leads),
            "bookingsCount": len(e_visits),
            "quotesSent": max(len(e_quotes), sum(1 for l in e_leads if l.get("status") in ("Quote Sent", "Negotiation"))),
            "buyersClosed": len(e_buyers),
            "realizedRevenueLakhs": round(e_realized, 2),
            "estimatedPipelineLakhs": round(e_pipeline, 2),
            "conversionRate": round((len(e_buyers) / len(e_leads)) * 100, 1) if e_leads else 0.0,
        })
    exec_perf.sort(key=lambda x: (x["realizedRevenueLakhs"], x["buyersClosed"], x["assignedLeads"]), reverse=True)

    # --- BOOKING BREAKDOWNS ---
    booking_status_breakdown = [
        {"status": "Confirmed", "count": confirmed_bookings},
        {"status": "Completed", "count": completed_bookings},
        {"status": "Rescheduled", "count": rescheduled_bookings},
        {"status": "Cancelled", "count": cancelled_bookings},
    ]
    b_src_counts: Dict[str, int] = {}
    for v in ranged_visits:
        b_type = v.get("booking_type") or "Manual"
        b_src_counts[b_type] = b_src_counts.get(b_type, 0) + 1
    booking_source_breakdown = [{"source": k, "count": c} for k, c in b_src_counts.items()]

    # --- INVENTORY CONFIG MIX ---
    cfg_map: Dict[str, Dict[str, Any]] = {}
    for f in flats:
        cfg = f.get("config") or "Unit"
        slot = cfg_map.setdefault(cfg, {"config": cfg, "totalUnits": 0, "soldUnits": 0, "availableUnits": 0, "inventoryValueLakhs": 0.0, "realizedValueLakhs": 0.0})
        price = float(f.get("price_lakhs") or 0)
        slot["totalUnits"] += 1
        slot["inventoryValueLakhs"] += price
        if f.get("status") in ("Sold", "Booked", "Reserved"):
            slot["soldUnits"] += 1
            slot["realizedValueLakhs"] += price
        elif f.get("status") == "Available":
            slot["availableUnits"] += 1
    inventory_config_breakdown = [
        {**v, "inventoryValueLakhs": round(v["inventoryValueLakhs"], 2), "realizedValueLakhs": round(v["realizedValueLakhs"], 2)}
        for v in sorted(cfg_map.values(), key=lambda x: x["totalUnits"], reverse=True)
    ]

    return {
        "rangeDays": days,
        "projectId": filter_project_id,
        "kpis": {
            "totalLeads": total_leads,
            "hotLeads": hot_leads,
            "warmLeads": warm_leads,
            "coldLeads": cold_leads,
            "totalBookings": total_bookings,
            "confirmedBookings": confirmed_bookings,
            "completedBookings": completed_bookings,
            "rescheduledBookings": rescheduled_bookings,
            "cancelledBookings": cancelled_bookings,
            "bookingCompletionRate": booking_completion_rate,
            "totalQuotesSent": total_quotes_sent,
            "totalQuotedValueLakhs": total_quoted_value_lakhs,
            "avgQuoteValueLakhs": avg_quote_value_lakhs,
            "negotiatingDeals": negotiating_deals,
            "buyersConverted": buyers_converted,
            "lostLeads": lost_leads,
            "leadToVisitRate": lead_to_visit_rate,
            "visitToQuoteRate": visit_to_quote_rate,
            "quoteToBuyerRate": quote_to_buyer_rate,
            "overallLeadToBuyerRate": overall_lead_to_buyer_rate,
            "avgDaysToConvert": avg_days_to_convert,
            "realizedRevenueLakhs": realized_revenue_lakhs,
            "quotedPipelineLakhs": round(quoted_pipeline_lakhs, 2),
            "weightedEstimatedRevenueLakhs": weighted_estimated_revenue_lakhs,
            "estimatedTotalRevenueLakhs": estimated_total_revenue_lakhs,
            "availableInventoryValueLakhs": available_inventory_val_lakhs,
            "totalUnits": total_units,
            "availableUnits": len(available_units_list),
            "reservedUnits": len(reserved_units_list),
            "soldUnits": len(sold_units_list),
            "sellThroughPct": sell_through_pct,
        },
        "timelineBars": timeline_bars,
        "stageFunnel": stage_funnel,
        "projectBreakdown": project_breakdown,
        "sourceBreakdown": source_breakdown,
        "executivePerformance": exec_perf,
        "bookingStatusBreakdown": booking_status_breakdown,
        "bookingSourceBreakdown": booking_source_breakdown,
        "inventoryConfigBreakdown": inventory_config_breakdown,
    }
