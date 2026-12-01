"""BUSINESS & ENTREPRENEUR INTELLIGENCE LAYER FOR THE COMMANDAGI PYTHON SDK.

Orients the SDK around how founders, operators, and executives run a business — Sensor Tower +
PostHog++++ with closed-loop bounded commands — while neatly subordinating raw developer telemetry
as a secondary ingestion layer underneath (`cagi.telemetry`).

Standard library only: every pure analytics and guardrail function works offline (including Pyodide),
and every namespace attaches cleanly onto :class:`commandagi.CommandAGI`.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Union

PROVENANCE_STATUSES = ("observed", "derived", "modeled", "planned")
RISK_CLASSES = ("low", "medium", "high", "critical")
APPROVAL_POLICIES = ("auto_within_limit", "owner_review", "dual_approval", "manual_only")
COMMAND_STATES = (
    "draft",
    "pending_approval",
    "approved",
    "executing",
    "completed",
    "rolled_back",
    "rejected",
)
DATASET_LENSES = (
    "sensor_tower",
    "consumer_edge",
    "whop",
    "gamalytic",
    "airdna",
    "first_party",
    "macro",
)


def _num(v: Any, default: float = 0.0) -> float:
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
        return float(v)
    return default


def _opt_num(v: Any) -> Optional[float]:
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
        return float(v)
    return None


def _clamp(v: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, v))


def _rnd(v: Optional[float], places: int = 2) -> Optional[float]:
    if v is None or not math.isfinite(v):
        return None
    return round(v, places)


def create_provenance(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    d = data or {}
    status = d.get("status") if d.get("status") in PROVENANCE_STATUSES else "observed"
    source = str(d.get("source") or "").strip() or "first_party"
    observed_at = d.get("observedAt") or d.get("observed_at")
    conf = _opt_num(d.get("confidence"))
    notes = str(d.get("notes") or "").strip() or None
    return {
        "status": status,
        "source": source,
        "observedAt": str(observed_at) if observed_at else None,
        "confidence": _clamp(conf, 0.0, 1.0) if conf is not None else None,
        "notes": notes,
    }


def compute_unit_economics(data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Compute executive unit economics: MRR/ARR, GMV, margin, CAC, LTV, payback, NDR, burn multiple."""
    d = data or {}
    currency = str(d.get("currency") or "USD").strip().upper() or "USD"
    mrr = _num(d.get("mrrUsd", d.get("mrr_usd")), 0.0)
    arr = _opt_num(d.get("arrUsd", d.get("arr_usd")))
    if arr is None:
        arr = mrr * 12.0
    gmv = _opt_num(d.get("gmvUsd", d.get("gmv_usd")))
    revenue = _opt_num(d.get("revenueUsd", d.get("revenue_usd")))
    if revenue is None:
        revenue = mrr
    cogs = _opt_num(d.get("cogsUsd", d.get("cogs_usd")))
    active = _opt_num(d.get("activeCustomers", d.get("active_customers")))
    new_cust = _opt_num(d.get("newCustomers", d.get("new_customers")))
    sm_spend = _opt_num(d.get("salesMarketingSpendUsd", d.get("sales_marketing_spend_usd")))
    churn = _opt_num(d.get("monthlyChurnRate", d.get("monthly_churn_rate")))
    starting_mrr = _opt_num(d.get("startingMrrUsd", d.get("starting_mrr_usd")))
    expansion = _num(d.get("expansionMrrUsd", d.get("expansion_mrr_usd")), 0.0)
    contraction = _num(d.get("contractionMrrUsd", d.get("contraction_mrr_usd")), 0.0)
    churned_mrr = _num(d.get("churnedMrrUsd", d.get("churned_mrr_usd")), 0.0)
    net_burn = _opt_num(d.get("netBurnUsd", d.get("net_burn_usd")))
    net_new_arr = _opt_num(d.get("netNewArrUsd", d.get("net_new_arr_usd")))

    gross_margin = _opt_num(d.get("grossMarginPct", d.get("gross_margin_pct")))
    if gross_margin is None and revenue > 0 and cogs is not None:
        gross_margin = ((revenue - cogs) / revenue) * 100.0

    take_rate = (revenue / gmv) * 100.0 if gmv is not None and gmv > 0 else None
    arpu = _opt_num(d.get("avgMonthlyRevenuePerCustomerUsd", d.get("arpu_usd")))
    if arpu is None and active is not None and active > 0:
        arpu = mrr / active
    cac = (
        sm_spend / new_cust
        if sm_spend is not None and new_cust is not None and new_cust > 0
        else _opt_num(d.get("cacUsd", d.get("cac_usd")))
    )

    margin_frac = _clamp(gross_margin / 100.0, 0.0, 1.0) if gross_margin is not None else 1.0
    gp_per_cust = arpu * margin_frac if arpu is not None else None
    ltv = _opt_num(d.get("ltvUsd", d.get("ltv_usd")))
    if ltv is None and gp_per_cust is not None and churn is not None and churn > 0:
        ltv = gp_per_cust / churn
    ltv_to_cac = ltv / cac if ltv is not None and cac is not None and cac > 0 else None
    payback = cac / gp_per_cust if cac is not None and gp_per_cust is not None and gp_per_cust > 0 else None

    ndr = (
        ((starting_mrr + expansion - contraction - churned_mrr) / starting_mrr) * 100.0
        if starting_mrr is not None and starting_mrr > 0
        else _opt_num(d.get("netDollarRetentionPct", d.get("net_dollar_retention_pct")))
    )
    gdr = (
        ((starting_mrr - contraction - churned_mrr) / starting_mrr) * 100.0
        if starting_mrr is not None and starting_mrr > 0
        else _opt_num(d.get("grossDollarRetentionPct", d.get("gross_dollar_retention_pct")))
    )
    burn_mult = net_burn / net_new_arr if net_burn is not None and net_new_arr is not None and net_new_arr > 0 else None

    flags: List[Dict[str, str]] = []
    if ltv_to_cac is not None and ltv_to_cac < 3.0:
        flags.append({"code": "low_ltv_cac", "severity": "warn", "message": f"LTV:CAC is {round(ltv_to_cac, 2)}x (target >= 3.0x)"})
    if payback is not None and payback > 18.0:
        flags.append({"code": "long_payback", "severity": "warn", "message": f"CAC payback is {round(payback, 1)} months (target <= 18)"})
    if ndr is not None and ndr < 100.0:
        flags.append({"code": "net_contraction", "severity": "warn", "message": f"Net Dollar Retention is {round(ndr, 1)}% (< 100%)"})
    if ndr is not None and ndr >= 115.0:
        flags.append({"code": "strong_ndr", "severity": "good", "message": f"Net Dollar Retention is {round(ndr, 1)}%"})
    if burn_mult is not None and burn_mult > 2.0:
        flags.append({"code": "high_burn_multiple", "severity": "warn", "message": f"Burn multiple is {round(burn_mult, 2)}x (target <= 2.0x)"})

    return {
        "currency": currency,
        "mrrUsd": _rnd(mrr, 2),
        "arrUsd": _rnd(arr, 2),
        "gmvUsd": _rnd(gmv, 2),
        "revenueUsd": _rnd(revenue, 2),
        "takeRatePct": _rnd(take_rate, 2),
        "grossMarginPct": _rnd(gross_margin, 2),
        "arpuUsd": _rnd(arpu, 2),
        "cacUsd": _rnd(cac, 2),
        "ltvUsd": _rnd(ltv, 2),
        "ltvToCac": _rnd(ltv_to_cac, 2),
        "paybackMonths": _rnd(payback, 1),
        "monthlyChurnRatePct": _rnd(churn * 100.0, 2) if churn is not None else None,
        "netDollarRetentionPct": _rnd(ndr, 2),
        "grossDollarRetentionPct": _rnd(gdr, 2),
        "burnMultiple": _rnd(burn_mult, 2),
        "healthFlags": flags,
        "provenance": create_provenance(d.get("provenance") or {"status": "derived", "source": "unit_economics_engine"}),
    }


def compute_channel_mix(channels: Sequence[Dict[str, Any]] = ()) -> Dict[str, Any]:
    total_spend = sum(_num(c.get("spendUsd", c.get("spend_usd")), 0.0) for c in channels)
    total_rev = sum(_num(c.get("revenueUsd", c.get("revenue_usd")), 0.0) for c in channels)
    total_cust = sum(int(_num(c.get("customers"), 0.0)) for c in channels)
    rows = []
    for c in channels:
        spend = _num(c.get("spendUsd", c.get("spend_usd")), 0.0)
        rev = _num(c.get("revenueUsd", c.get("revenue_usd")), 0.0)
        cust = int(_num(c.get("customers"), 0.0))
        gm = _opt_num(c.get("grossMarginPct", c.get("gross_margin_pct")))
        gm_frac = _clamp((gm if gm is not None else 100.0) / 100.0, 0.0, 1.0)
        contrib = rev * gm_frac - spend
        rows.append(
            {
                "id": str(c.get("id") or c.get("name") or "channel"),
                "name": str(c.get("name") or c.get("id") or "Unnamed channel"),
                "kind": str(c.get("kind") or "paid"),
                "spendUsd": _rnd(spend, 2),
                "revenueUsd": _rnd(rev, 2),
                "customers": cust,
                "spendSharePct": _rnd((spend / total_spend) * 100.0, 2) if total_spend > 0 else 0.0,
                "revenueSharePct": _rnd((rev / total_rev) * 100.0, 2) if total_rev > 0 else 0.0,
                "roas": _rnd(rev / spend, 2) if spend > 0 else None,
                "cacUsd": _rnd(spend / cust, 2) if cust > 0 else None,
                "contributionUsd": _rnd(contrib, 2),
                "provenance": create_provenance(c.get("provenance") or {"status": "observed", "source": "channel_attribution"}),
            }
        )
    rows.sort(key=lambda r: r["contributionUsd"] or 0.0, reverse=True)
    return {
        "totalSpendUsd": _rnd(total_spend, 2),
        "totalRevenueUsd": _rnd(total_rev, 2),
        "totalCustomers": total_cust,
        "blendedRoas": _rnd(total_rev / total_spend, 2) if total_spend > 0 else None,
        "blendedCacUsd": _rnd(total_spend / total_cust, 2) if total_cust > 0 else None,
        "channels": rows,
    }


def compute_market_share(
    category: Optional[Dict[str, Any]] = None,
    competitors: Sequence[Dict[str, Any]] = (),
    own: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cat = category or {}
    lens = cat.get("lens") if cat.get("lens") in DATASET_LENSES else "sensor_tower"
    entries = []
    for c in competitors:
        entries.append(
            {
                **c,
                "id": str(c.get("id") or c.get("name") or "competitor"),
                "name": str(c.get("name") or c.get("id") or "Unknown"),
                "isSelf": bool(c.get("isSelf") or c.get("is_self")),
                "estimatedMonthlyRevenueUsd": _num(
                    c.get("estimatedMonthlyRevenueUsd", c.get("estimated_monthly_revenue_usd")), 0.0
                ),
                "provenance": create_provenance(c.get("provenance") or {"status": "modeled", "source": lens}),
            }
        )
    if own and not any(e["isSelf"] for e in entries):
        entries.append(
            {
                **own,
                "id": str(own.get("id") or "self"),
                "name": str(own.get("name") or "Your Business"),
                "isSelf": True,
                "estimatedMonthlyRevenueUsd": _num(
                    own.get("estimatedMonthlyRevenueUsd", own.get("mrrUsd", own.get("mrr_usd"))), 0.0
                ),
                "provenance": create_provenance(own.get("provenance") or {"status": "observed", "source": "first_party"}),
            }
        )
    total = _opt_num(cat.get("totalMonthlyRevenueUsd", cat.get("total_monthly_revenue_usd")))
    if total is None:
        total = sum(e["estimatedMonthlyRevenueUsd"] for e in entries)

    entries.sort(key=lambda e: e["estimatedMonthlyRevenueUsd"], reverse=True)
    ranked = []
    for idx, e in enumerate(entries, start=1):
        share = (e["estimatedMonthlyRevenueUsd"] / total) * 100.0 if total > 0 else 0.0
        ranked.append({**e, "rank": idx, "sharePct": _rnd(share, 2)})

    hhi = round(sum((r["sharePct"] or 0.0) ** 2 for r in ranked), 1)
    concentration = "concentrated" if hhi >= 2500 else "moderate" if hhi >= 1500 else "fragmented"
    self_row = next((r for r in ranked if r["isSelf"]), None)
    return {
        "category": {
            "id": str(cat.get("id") or "category"),
            "name": str(cat.get("name") or "Market Category"),
            "lens": lens,
            "region": str(cat.get("region") or "GLOBAL"),
            "period": cat.get("period"),
        },
        "totalMonthlyRevenueUsd": _rnd(total, 2),
        "hhi": hhi,
        "concentration": concentration,
        "selfRank": self_row["rank"] if self_row else None,
        "selfSharePct": self_row["sharePct"] if self_row else None,
        "competitors": ranked,
        "provenance": create_provenance(cat.get("provenance") or {"status": "derived", "source": "market_share_model"}),
    }


def detect_trend_signals(
    series_list: Sequence[Dict[str, Any]] = (),
    *,
    z_threshold: float = 2.0,
    min_history: int = 4,
) -> List[Dict[str, Any]]:
    signals: List[Dict[str, Any]] = []
    for s in series_list:
        pts = [
            p
            for p in (s.get("points") or [])
            if isinstance(p.get("value"), (int, float)) and math.isfinite(p["value"])
        ]
        pts.sort(key=lambda p: str(p.get("period") or ""))
        if len(pts) < 2:
            continue
        latest, prev = pts[-1], pts[-2]
        delta = float(latest["value"]) - float(prev["value"])
        delta_pct = (delta / abs(float(prev["value"]))) * 100.0 if prev["value"] != 0 else None

        deltas = [float(pts[i]["value"]) - float(pts[i - 1]["value"]) for i in range(1, len(pts) - 1)]
        z_score: Optional[float] = None
        if len(deltas) >= min_history:
            mean = sum(deltas) / len(deltas)
            sd = math.sqrt(sum((x - mean) ** 2 for x in deltas) / len(deltas))
            if sd > 0:
                z_score = (delta - mean) / sd

        direction = "stable"
        if z_score is not None and abs(z_score) >= z_threshold:
            direction = "anomaly"
        elif delta_pct is not None and delta_pct >= 5.0:
            direction = "rising"
        elif delta_pct is not None and delta_pct <= -5.0:
            direction = "falling"
        elif len(pts) >= 3:
            prev_delta = float(prev["value"]) - float(pts[-3]["value"])
            if (prev_delta < 0 < delta) or (prev_delta > 0 > delta):
                direction = "inflection"

        signals.append(
            {
                "id": f"sig:{s.get('id') or s.get('name') or len(signals) + 1}",
                "seriesId": str(s.get("id") or s.get("name") or "series"),
                "name": str(s.get("name") or s.get("id") or "Metric"),
                "category": s.get("category"),
                "unit": str(s.get("unit") or "usd"),
                "period": latest.get("period"),
                "previousPeriod": prev.get("period"),
                "latestValue": _rnd(float(latest["value"]), 4),
                "previousValue": _rnd(float(prev["value"]), 4),
                "delta": _rnd(delta, 4),
                "deltaPct": _rnd(delta_pct, 2),
                "zScore": _rnd(z_score, 2),
                "direction": direction,
                "provenance": create_provenance(
                    latest.get("provenance") or s.get("provenance") or {"status": "derived", "source": "trend_detector"}
                ),
            }
        )
    signals.sort(key=lambda x: (abs(x["zScore"] or 0.0), abs(x["deltaPct"] or 0.0)), reverse=True)
    return signals


def filter_datasets(datasets: Sequence[Dict[str, Any]] = (), query: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    q = query or {}
    search = str(q.get("search") or "").strip().lower()
    raw_status = q.get("status")
    status_set = (
        set(raw_status)
        if isinstance(raw_status, (list, tuple, set))
        else {raw_status}
        if isinstance(raw_status, str) and raw_status
        else None
    )
    out = []
    for d in datasets:
        lens = d.get("lens") if d.get("lens") in DATASET_LENSES else "first_party"
        prov = create_provenance(
            d.get("provenance")
            or {
                "status": d.get("status"),
                "source": d.get("source") or lens,
                "observedAt": d.get("updatedAt"),
                "confidence": d.get("confidence"),
            }
        )
        row = {
            "id": str(d.get("id") or "dataset"),
            "name": str(d.get("name") or d.get("id") or "Untitled dataset"),
            "lens": lens,
            "category": str(d.get("category") or "general"),
            "region": str(d.get("region") or "GLOBAL"),
            "cadence": str(d.get("cadence") or "daily"),
            "rowCount": _opt_num(d.get("rowCount", d.get("row_count"))),
            "priceUsdPerMonth": _opt_num(d.get("priceUsdPerMonth", d.get("price_usd_per_month"))),
            "description": str(d.get("description") or ""),
            "provenance": prov,
        }
        if q.get("lens") and row["lens"] != q["lens"]:
            continue
        if q.get("category") and row["category"].lower() != str(q["category"]).lower():
            continue
        if q.get("region") and row["region"].upper() != str(q["region"]).upper():
            continue
        if status_set and prov["status"] not in status_set:
            continue
        min_conf = _opt_num(q.get("minConfidence", q.get("min_confidence")))
        if min_conf is not None and (prov["confidence"] or 0.0) < min_conf:
            continue
        if search and search not in f"{row['id']} {row['name']} {row['category']} {row['description']} {row['lens']}".lower():
            continue
        out.append(row)
    limit = _opt_num(q.get("limit"))
    if limit is not None and limit > 0:
        out = out[: int(limit)]
    return out


def analyze_revenue_funnel(
    steps: Sequence[Dict[str, Any]] = (),
    *,
    avg_order_value_usd: float = 100.0,
    period_days: int = 30,
    recoverable_capture_rate: float = 0.25,
) -> Dict[str, Any]:
    """Price every funnel step's drop-off in dollars at risk and recoverable revenue."""
    clean = [
        {
            "id": str(s.get("id") or f"step-{i + 1}"),
            "name": str(s.get("name") or f"Step {i + 1}"),
            "visitors": max(0, int(round(_num(s.get("visitors"), 0.0)))),
            "avgOrderValueUsd": _opt_num(s.get("avgOrderValueUsd", s.get("avg_order_value_usd"))),
            "benchmarkConversionRate": _opt_num(s.get("benchmarkConversionRate", s.get("benchmark_conversion_rate"))),
            "recommendedAction": s.get("recommendedAction", s.get("recommended_action")),
        }
        for i, s in enumerate(steps)
    ]
    if not clean:
        return {
            "periodDays": period_days,
            "avgOrderValueUsd": _rnd(avg_order_value_usd, 2),
            "entryVisitors": 0,
            "convertedVisitors": 0,
            "overallConversionRatePct": 0.0,
            "observedRevenueUsd": 0.0,
            "totalRevenueAtRiskUsd": 0.0,
            "totalRecoverableRevenueUsd": 0.0,
            "biggestLeakStepId": None,
            "steps": [],
            "provenance": create_provenance({"status": "derived", "source": "revenue_funnel_engine"}),
        }

    first_v = clean[0]["visitors"]
    final_v = clean[-1]["visitors"]
    scale = 30.0 / period_days if period_days > 0 else 1.0
    evaluated = []
    for i, step in enumerate(clean):
        prev_v = step["visitors"] if i == 0 else clean[i - 1]["visitors"]
        step_conv = 1.0 if i == 0 else (_clamp(step["visitors"] / prev_v, 0.0, 1.0) if prev_v > 0 else 0.0)
        cum_rate = _clamp(step["visitors"] / first_v, 0.0, 1.0) if first_v > 0 else 0.0
        drop = 0 if i == 0 else max(0, prev_v - step["visitors"])
        downstream = _clamp(final_v / step["visitors"], 0.0, 1.0) if step["visitors"] > 0 else 0.0
        aov = step["avgOrderValueUsd"] if step["avgOrderValueUsd"] is not None else avg_order_value_usd
        at_risk = 0.0 if i == 0 else drop * downstream * aov
        bench = step["benchmarkConversionRate"]
        if i > 0 and drop > 0:
            if bench is not None and bench > step_conv:
                target_v = round(prev_v * _clamp(bench, 0.0, 1.0))
                recoverable = max(0, target_v - step["visitors"]) * downstream * aov
            else:
                recoverable = at_risk * _clamp(recoverable_capture_rate, 0.0, 1.0)
        else:
            recoverable = 0.0
        evaluated.append(
            {
                "id": step["id"],
                "name": step["name"],
                "visitors": step["visitors"],
                "dropOffCount": drop,
                "conversionRatePct": _rnd(step_conv * 100.0, 2),
                "cumulativeRatePct": _rnd(cum_rate * 100.0, 2),
                "downstreamConversionPct": _rnd(downstream * 100.0, 2),
                "revenueAtRiskUsd": _rnd(at_risk, 2),
                "monthlyRevenueAtRiskUsd": _rnd(at_risk * scale, 2),
                "recoverableRevenueUsd": _rnd(recoverable, 2),
                "monthlyRecoverableRevenueUsd": _rnd(recoverable * scale, 2),
                "recommendedAction": step["recommendedAction"],
            }
        )

    leaks = sorted(evaluated[1:], key=lambda x: x["revenueAtRiskUsd"] or 0.0, reverse=True)
    return {
        "periodDays": period_days,
        "avgOrderValueUsd": _rnd(avg_order_value_usd, 2),
        "entryVisitors": first_v,
        "convertedVisitors": final_v,
        "overallConversionRatePct": _rnd((final_v / first_v) * 100.0, 2) if first_v > 0 else 0.0,
        "observedRevenueUsd": _rnd(final_v * avg_order_value_usd, 2),
        "totalRevenueAtRiskUsd": _rnd(sum(x["revenueAtRiskUsd"] or 0.0 for x in evaluated), 2),
        "totalRecoverableRevenueUsd": _rnd(sum(x["recoverableRevenueUsd"] or 0.0 for x in evaluated), 2),
        "biggestLeakStepId": leaks[0]["id"] if leaks and (leaks[0]["revenueAtRiskUsd"] or 0.0) > 0 else None,
        "steps": evaluated,
        "provenance": create_provenance({"status": "derived", "source": "revenue_funnel_engine"}),
    }


def evaluate_experiment(exp: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate a pricing/offer/copy experiment in Revenue per Visitor (RPV) and annualized dollars."""
    ctrl = exp.get("control") or {}
    var = exp.get("variant") or {}
    n_c = max(0, int(round(_num(ctrl.get("visitors"), 0.0))))
    n_v = max(0, int(round(_num(var.get("visitors"), 0.0))))
    conv_c = max(0, int(round(_num(ctrl.get("conversions"), 0.0))))
    conv_v = max(0, int(round(_num(var.get("conversions"), 0.0))))
    rev_c = _num(ctrl.get("revenueUsd", ctrl.get("revenue_usd")), 0.0)
    rev_v = _num(var.get("revenueUsd", var.get("revenue_usd")), 0.0)
    monthly = _num(exp.get("monthlyTraffic", exp.get("monthly_traffic")), float(n_c + n_v))

    rate_c = conv_c / n_c if n_c > 0 else 0.0
    rate_v = conv_v / n_v if n_v > 0 else 0.0
    conv_lift = ((rate_v - rate_c) / rate_c) * 100.0 if rate_c > 0 else None

    rpv_c = rev_c / n_c if n_c > 0 else 0.0
    rpv_v = rev_v / n_v if n_v > 0 else 0.0
    rpv_delta = rpv_v - rpv_c
    rpv_lift = (rpv_delta / rpv_c) * 100.0 if rpv_c > 0 else None

    monthly_impact = rpv_delta * monthly
    pooled = (conv_c + conv_v) / (n_c + n_v) if (n_c + n_v) > 0 else 0.0
    se = math.sqrt(pooled * (1.0 - pooled) * (1.0 / n_c + 1.0 / n_v)) if (n_c > 0 and n_v > 0 and 0.0 < pooled < 1.0) else 0.0
    z_score = (rate_v - rate_c) / se if se > 0 else 0.0
    p_value = math.erfc(abs(z_score) / math.sqrt(2.0)) if se > 0 else 1.0
    sig = p_value < 0.05 and n_c >= 30 and n_v >= 30

    decision = "keep_running"
    if sig and rpv_delta > 0:
        decision = "ship_variant"
    elif sig and rpv_delta < 0:
        decision = "keep_control"
    elif n_c >= 500 and n_v >= 500 and not sig:
        decision = "inconclusive"

    return {
        "id": str(exp.get("id") or "exp-1"),
        "name": str(exp.get("name") or "Untitled Experiment"),
        "hypothesis": str(exp.get("hypothesis") or ""),
        "control": {"visitors": n_c, "conversions": conv_c, "revenueUsd": _rnd(rev_c, 2), "conversionRatePct": _rnd(rate_c * 100.0, 2), "rpvUsd": _rnd(rpv_c, 4)},
        "variant": {"visitors": n_v, "conversions": conv_v, "revenueUsd": _rnd(rev_v, 2), "conversionRatePct": _rnd(rate_v * 100.0, 2), "rpvUsd": _rnd(rpv_v, 4)},
        "conversionLiftPct": _rnd(conv_lift, 2),
        "rpvDeltaUsd": _rnd(rpv_delta, 4),
        "rpvLiftPct": _rnd(rpv_lift, 2),
        "estimatedMonthlyImpactUsd": _rnd(monthly_impact, 2),
        "estimatedAnnualImpactUsd": _rnd(monthly_impact * 12.0, 2),
        "zScore": _rnd(z_score, 3),
        "pValue": _rnd(p_value, 4),
        "confidencePct": _rnd((1.0 - p_value) * 100.0, 2),
        "statisticallySignificant": sig,
        "decision": decision,
        "provenance": create_provenance(exp.get("provenance") or {"status": "observed", "source": "experiment_engine"}),
    }


def validate_business_command(cmd: Dict[str, Any]) -> List[str]:
    problems: List[str] = []
    if not str(cmd.get("title") or "").strip():
        problems.append("command requires a non-empty title")
    if not str(cmd.get("target") or "").strip():
        problems.append("command requires a target")
    risk = cmd.get("riskClass")
    policy = cmd.get("approvalPolicy")
    if risk not in RISK_CLASSES:
        problems.append("riskClass must be low, medium, high, or critical")
    if policy not in APPROVAL_POLICIES:
        problems.append("invalid approvalPolicy")
    if cmd.get("state") not in COMMAND_STATES:
        problems.append("invalid command state")
    spend = cmd.get("spendLimitUsd")
    if not isinstance(spend, (int, float)) or isinstance(spend, bool) or not math.isfinite(spend) or spend < 0:
        problems.append("spendLimitUsd must be a non-negative finite number")
    if risk in ("high", "critical") and policy == "auto_within_limit":
        problems.append("high or critical risk commands cannot use auto_within_limit approvalPolicy")
    if risk != "low" and not str(cmd.get("rollbackPlan") or "").strip():
        problems.append("medium, high, and critical commands require an explicit rollbackPlan")
    return problems


def create_business_command(data: Dict[str, Any]) -> Dict[str, Any]:
    risk = data.get("riskClass", data.get("risk_class", "medium"))
    policy = data.get("approvalPolicy", data.get("approval_policy", "owner_review"))
    spend = max(0.0, _num(data.get("spendLimitUsd", data.get("spend_limit_usd")), 0.0))
    impact = _num(data.get("expectedImpactUsd", data.get("expected_impact_usd")), 0.0)
    cmd = {
        "id": str(data.get("id") or f"cmd-{int(datetime.now(timezone.utc).timestamp())}"),
        "title": str(data.get("title") or "").strip(),
        "intent": str(data.get("intent") or data.get("title") or "").strip(),
        "target": str(data.get("target") or "").strip(),
        "action": str(data.get("action") or "propose_change").strip(),
        "spendLimitUsd": _rnd(spend, 2),
        "riskClass": risk,
        "approvalPolicy": policy,
        "expectedImpactUsd": _rnd(impact, 2),
        "expectedRoiMultiple": _rnd(impact / spend, 2) if spend > 0 else None,
        "rollbackPlan": str(data.get("rollbackPlan", data.get("rollback_plan")) or "").strip(),
        "evidenceRefs": [str(x) for x in (data.get("evidenceRefs", data.get("evidence_refs")) or [])],
        "state": data.get("state") or "pending_approval",
        "createdAt": str(data.get("createdAt") or datetime.now(timezone.utc).isoformat()),
        "approvedBy": data.get("approvedBy"),
        "approvedAt": data.get("approvedAt"),
    }
    problems = validate_business_command(cmd)
    if problems:
        raise ValueError(f"invalid business command: {'; '.join(problems)}")
    return cmd


def command_from_session_opportunity(opportunity: Dict[str, Any], **overrides: Any) -> Dict[str, Any]:
    monthly = _num(opportunity.get("estimatedMonthlyLossUsd", opportunity.get("estimated_monthly_loss_usd")), 0.0)
    path = str(opportunity.get("path") or "/")
    fix = str(opportunity.get("recommendedFix", opportunity.get("recommended_fix")) or opportunity.get("summary") or "conversion leak")
    sid = opportunity.get("sessionId", opportunity.get("session_id"))
    payload: Dict[str, Any] = {
        "id": f"cmd-fix-{re.sub(r'[^a-zA-Z0-9_-]+', '-', str(opportunity.get('id') or 'session'))}",
        "title": f"Fix {path}: {fix}",
        "intent": f"Recover ~${round(monthly)}/mo lost at {path}",
        "target": f"site:{path}",
        "action": "ux_fix_pr_and_experiment",
        "spendLimitUsd": 0.0,
        "riskClass": "high" if monthly >= 5000 else "medium",
        "approvalPolicy": "owner_review",
        "expectedImpactUsd": monthly,
        "rollbackPlan": f"Revert commit or disable feature flag for {path} if conversion drops > 5% over 24h",
        "evidenceRefs": [f"session:{sid}"] if sid else [],
    }
    payload.update(overrides)
    return create_business_command(payload)


def rollup_telemetry_to_business(
    events: Sequence[Dict[str, Any]] = (),
    orders: Sequence[Dict[str, Any]] = (),
    sessions: Sequence[Dict[str, Any]] = (),
    *,
    default_avg_order_value_usd: float = 100.0,
    period_days: int = 30,
) -> Dict[str, Any]:
    """Subordinated developer telemetry rollup into business revenue & conversion funnels."""
    session_ids = {str(s.get("sid") or s.get("id")) for s in sessions if s.get("sid") or s.get("id")}
    latencies: List[float] = []
    hotspots: Dict[str, Dict[str, Any]] = {}
    flags: Dict[str, int] = {}
    stages: Dict[str, set] = {"landing": set(), "product": set(), "checkout": set(), "purchase": set()}
    pageviews = clicks = rage = dead = errors = 0

    for e in events:
        sid = e.get("sessionId") or e.get("sid")
        if sid:
            session_ids.add(str(sid))
        etype = str(e.get("type") or e.get("t") or "").lower()
        path = str(e.get("path") or "/")
        row = hotspots.setdefault(path, {"path": path, "pageviews": 0, "rageClicks": 0, "deadClicks": 0, "errors": 0})
        if etype in ("pageview", "view"):
            pageviews += 1
            row["pageviews"] += 1
            if sid:
                stages["landing"].add(str(sid))
                if re.search(r"product|pricing|shop|item|plan", path, re.I):
                    stages["product"].add(str(sid))
                if re.search(r"checkout|cart|pay|billing", path, re.I):
                    stages["checkout"].add(str(sid))
        elif etype == "click":
            clicks += 1
            if e.get("rage"):
                rage += 1
                row["rageClicks"] += 1
            if e.get("dead"):
                dead += 1
                row["deadClicks"] += 1
        elif etype == "rage_click":
            clicks += 1
            rage += 1
            row["rageClicks"] += 1
        elif etype == "dead_click":
            clicks += 1
            dead += 1
            row["deadClicks"] += 1
        elif etype == "error":
            errors += 1
            row["errors"] += 1
        elif etype in ("web_vital", "latency"):
            ms = _opt_num(e.get("ms", e.get("value")))
            if ms is not None and ms >= 0:
                latencies.append(ms)
        elif etype == "flag_exposure":
            key = f"{e.get('flag') or 'unknown'}:{e.get('variant') or 'default'}"
            flags[key] = flags.get(key, 0) + 1
        elif etype == "checkout_start" and sid:
            for k in ("landing", "product", "checkout"):
                stages[k].add(str(sid))
        elif etype == "purchase" and sid:
            for k in stages:
                stages[k].add(str(sid))

    rev_usd = 0.0
    for o in orders:
        cents = _opt_num(o.get("amountCents", o.get("amount_cents")))
        rev_usd += _num(o.get("amountUsd", o.get("amount_usd")), cents / 100.0 if cents is not None else 0.0)
        sid = o.get("sessionId") or o.get("sid")
        if sid:
            session_ids.add(str(sid))
            for k in stages:
                stages[k].add(str(sid))

    orders_count = len(orders) or len(stages["purchase"])
    aov = rev_usd / orders_count if orders_count > 0 else default_avg_order_value_usd
    latencies.sort()
    p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))] if latencies else None
    unique_sessions = len(session_ids)

    funnel = analyze_revenue_funnel(
        [
            {"id": "landing", "name": "Site Visitors", "visitors": max(len(stages["landing"]), unique_sessions)},
            {"id": "product", "name": "Product / Pricing Viewed", "visitors": len(stages["product"])},
            {"id": "checkout", "name": "Checkout Started", "visitors": len(stages["checkout"])},
            {"id": "purchase", "name": "Completed Purchase", "visitors": max(len(stages["purchase"]), len(orders))},
        ],
        avg_order_value_usd=aov,
        period_days=period_days,
    )
    ranked_hotspots = []
    for r in hotspots.values():
        score = r["rageClicks"] * 3 + r["deadClicks"] * 2 + r["errors"] * 5
        if score > 0:
            ranked_hotspots.append({**r, "frictionScore": score, "estimatedRevenueDragUsd": _rnd(score * aov * 0.05, 2)})
    ranked_hotspots.sort(key=lambda r: r["frictionScore"], reverse=True)

    return {
        "telemetrySummary": {
            "totalEvents": len(events),
            "uniqueSessions": unique_sessions,
            "pageviews": pageviews,
            "clicks": clicks,
            "rageClicks": rage,
            "deadClicks": dead,
            "errors": errors,
            "errorRatePct": _rnd((errors / pageviews) * 100.0, 2) if pageviews > 0 else 0.0,
            "p95LatencyMs": _rnd(p95, 1),
            "flagExposures": flags,
        },
        "businessRollup": {
            "revenueObservedUsd": _rnd(rev_usd, 2),
            "ordersCount": orders_count,
            "avgOrderValueUsd": _rnd(aov, 2),
            "revenuePerSessionUsd": _rnd(rev_usd / unique_sessions, 2) if unique_sessions > 0 else 0.0,
            "funnel": funnel,
            "frictionHotspots": ranked_hotspots,
        },
        "provenance": create_provenance({"status": "observed", "source": "telemetry_rollup"}),
    }


# ── ERGONOMIC BUSINESS-FIRST CLIENT NAMESPACES ──────────────────────────────────────────────────

class BusinessNamespace:
    def __init__(self, client: Any) -> None:
        self._client = client

    def overview(self, **opts: Any) -> Any:
        return self._client.call("business_overview", opts)

    def scorecard(
        self,
        *,
        profile: Dict[str, Any],
        unit_economics: Dict[str, Any],
        channels: Sequence[Dict[str, Any]] = (),
        category: Optional[Dict[str, Any]] = None,
        competitors: Sequence[Dict[str, Any]] = (),
        funnel_steps: Sequence[Dict[str, Any]] = (),
    ) -> Dict[str, Any]:
        econ = compute_unit_economics(unit_economics)
        return {
            "profile": profile,
            "economics": econ,
            "channelMix": compute_channel_mix(channels),
            "market": compute_market_share(category or {"name": profile.get("category", "Market")}, competitors, {"id": profile.get("id", "self"), "name": profile.get("name", "Business"), "mrrUsd": econ["mrrUsd"]}),
            "funnel": analyze_revenue_funnel(funnel_steps, avg_order_value_usd=econ["arpuUsd"] or 100.0),
        }


class IntelligenceNamespace:
    def __init__(self, client: Any) -> None:
        self._client = client

    market_share = staticmethod(compute_market_share)
    signals = staticmethod(detect_trend_signals)
    funnel = staticmethod(analyze_revenue_funnel)

    def sessions(self, site: str, **opts: Any) -> Any:
        return self._client.call("site_sessions", {"site": site, **opts})

    def competitors(self, query: str, **opts: Any) -> Any:
        return self._client.call("web_search", {"query": query, **opts})


class DatasetsNamespace:
    def __init__(self, client: Any) -> None:
        self._client = client

    def query(self, query: Dict[str, Any], catalog: Optional[Sequence[Dict[str, Any]]] = None) -> Any:
        if catalog is not None:
            return filter_datasets(catalog, query)
        return self._client.call("market_list", query)

    def list(self, **opts: Any) -> Any:
        return self._client.call("market_list", opts)


class EconomicsNamespace:
    def __init__(self, client: Any) -> None:
        self._client = client

    unit_economics = staticmethod(compute_unit_economics)
    channel_mix = staticmethod(compute_channel_mix)

    def revenue_series(self, **opts: Any) -> Any:
        return self._client.call("billing_charges", opts)


class ExperimentsNamespace:
    def __init__(self, client: Any) -> None:
        self._client = client

    evaluate = staticmethod(evaluate_experiment)

    def propose(self, name: str, hypothesis: str, target: str, spend_limit_usd: float = 0.0) -> Any:
        return self._client.call(
            "create_thread",
            {
                "title": f"Experiment: {name}",
                "intent": f"{hypothesis} (target: {target}, spendLimitUsd: {spend_limit_usd})",
            },
        )


class CommandsNamespace:
    def __init__(self, client: Any) -> None:
        self._client = client

    draft = staticmethod(create_business_command)
    validate = staticmethod(validate_business_command)
    from_session_opportunity = staticmethod(command_from_session_opportunity)

    def submit(self, command: Dict[str, Any]) -> Any:
        cmd = create_business_command(command)
        return self._client.call(
            "create_thread",
            {
                "title": cmd["title"],
                "intent": (
                    f"[{cmd['riskClass'].upper()} | {cmd['approvalPolicy']} | limit=${cmd['spendLimitUsd']} | "
                    f"expectedImpact=${cmd['expectedImpactUsd']}] {cmd['intent']}\n"
                    f"Target: {cmd['target']}\nAction: {cmd['action']}\nRollback: {cmd['rollbackPlan']}"
                ),
                "metadata": {"businessCommand": cmd},
            },
        )


class TelemetryNamespace:
    def __init__(self, client: Any) -> None:
        self._client = client

    rollup = staticmethod(rollup_telemetry_to_business)

    def capture(self, event: Dict[str, Any]) -> Any:
        return self._client.call("site_event_capture", event)
