"""Decision-ready views on top of raw Comtrade rows."""

from __future__ import annotations

from . import client


def _unit_price(row: dict) -> float | None:
    v, w = row.get("value_usd"), row.get("net_weight_kg")
    return round(v / w, 3) if v and w else None


def top_partners(reporter: str | int, hs: str, year: str, flow: str = "X", n: int = 15) -> dict:
    """Rank a country's trade partners for one HS code (share and USD/kg)."""
    code = client.resolve_country(reporter)
    rows = client.fetch(cmd=hs, period=str(year), flow=flow, reporter=code)
    world = next((r for r in rows if r["partner_code"] == client.WORLD), None)
    items = sorted(
        (r for r in rows if r["partner_code"] != client.WORLD and r["value_usd"]),
        key=lambda r: -r["value_usd"],
    )
    total = world["value_usd"] if world else sum(r["value_usd"] for r in items)
    return {
        "reporter": client.reporter_names().get(code, str(code)),
        "hs": hs,
        "year": str(year),
        "flow": client.FLOWS[flow.upper()],
        "total_usd": total,
        "partners": [
            {
                "rank": i,
                "partner": r["partner"],
                "value_usd": r["value_usd"],
                "share_pct": round(100 * r["value_usd"] / total, 2) if total else None,
                "usd_per_kg": _unit_price(r),
            }
            for i, r in enumerate(items[:n], 1)
        ],
    }


def top_importers(hs: str, year: str, n: int = 20) -> dict:
    """Rank the world's importing countries for one HS code (reported imports from World)."""
    rows = client.fetch(cmd=hs, period=str(year), flow="M", partner=client.WORLD)
    groups = client.reporter_groups()
    items = sorted(
        (r for r in rows if r["reporter_code"] not in groups and r["value_usd"]),
        key=lambda r: -r["value_usd"],
    )
    total = sum(r["value_usd"] for r in items)
    return {
        "hs": hs,
        "year": str(year),
        "reporting_countries": len(items),
        "total_reported_imports_usd": total,
        "note": "Totals cover reporting countries only; some countries report late or not at all.",
        "importers": [
            {
                "rank": i,
                "country": r["reporter"],
                "value_usd": r["value_usd"],
                "share_pct": round(100 * r["value_usd"] / total, 2) if total else None,
                "usd_per_kg": _unit_price(r),
            }
            for i, r in enumerate(items[:n], 1)
        ],
    }


def trend(reporter: str | int, hs: str, start_year: int, end_year: int,
          flow: str = "M", partner: str | int = "World") -> dict:
    """Year-by-year values and CAGR for one reporter/partner/HS combination."""
    if end_year <= start_year:
        raise ValueError("end_year must be greater than start_year")
    rcode = client.resolve_country(reporter)
    pcode = client.WORLD if str(partner).lower() == "world" else client.resolve_country(partner)
    years_list = [str(y) for y in range(start_year, end_year + 1)]
    if client.has_key():
        rows = client.fetch(cmd=hs, period=",".join(years_list), flow=flow, reporter=rcode, partner=pcode)
    else:  # the keyless preview endpoint accepts one period per call
        rows = [r for y in years_list for r in client.fetch(cmd=hs, period=y, flow=flow, reporter=rcode, partner=pcode)]
    by_year = {int(r["year"]): r["value_usd"] for r in rows if r["value_usd"]}
    series = [{"year": y, "value_usd": by_year.get(y)} for y in range(start_year, end_year + 1)]
    first = next((s for s in series if s["value_usd"]), None)
    last = next((s for s in reversed(series) if s["value_usd"]), None)
    cagr = None
    if first and last and last["year"] > first["year"]:
        years = last["year"] - first["year"]
        cagr = round(100 * ((last["value_usd"] / first["value_usd"]) ** (1 / years) - 1), 2)
    return {
        "reporter": client.reporter_names().get(rcode, str(rcode)),
        "partner": client.partner_names().get(pcode, str(pcode)),
        "hs": hs,
        "flow": client.FLOWS[flow.upper()],
        "series": series,
        "cagr_pct": cagr,
        "cagr_window": f"{first['year']}-{last['year']}" if cagr is not None else None,
    }
