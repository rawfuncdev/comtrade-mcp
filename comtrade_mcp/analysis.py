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


def _cagr(start: float | None, end: float | None, years: int) -> float | None:
    if not start or not end or years <= 0:
        return None
    return round(100 * ((end / start) ** (1 / years) - 1), 2)


def _by_reporter(hs: str, year: int, flow: str) -> dict[int, dict]:
    """Each country's reported trade with World, keyed by reporter code (groups excluded)."""
    groups = client.reporter_groups()
    rows = client.fetch(cmd=hs, period=str(year), flow=flow, partner=client.WORLD)
    return {r["reporter_code"]: r for r in rows if r["reporter_code"] not in groups and r["value_usd"]}


def mirror_totals(hs: str, year: int) -> dict[int, dict]:
    """Imports of each country as reported by its trade partners (sum of their exports to it).

    Needs every bilateral export row for the HS code, so it requires COMTRADE_API_KEY.
    """
    if not client.has_key():
        raise RuntimeError(
            "A world-wide mirror scan needs COMTRADE_API_KEY (free at comtradeplus.un.org). "
            "Without a key, use mirror_imports for one country at a time."
        )
    groups = client.reporter_groups()
    rows = client.fetch(cmd=hs, period=str(year), flow="X")
    out: dict[int, dict] = {}
    for r in rows:
        if r["partner_code"] == client.WORLD or r["reporter_code"] in groups or not r["value_usd"]:
            continue
        m = out.setdefault(r["partner_code"], {"value_usd": 0.0, "net_weight_kg": 0.0, "exporters": 0})
        m["value_usd"] += r["value_usd"]
        m["net_weight_kg"] += r["net_weight_kg"] or 0
        m["exporters"] += 1
    return out


# Reported imports below this share of the mirror value are treated as under-reporting.
MIRROR_THRESHOLD = 0.5


def world_ranking(hs: str, year: str | int, flow: str = "M", n: int = 20,
                  growth_years: int = 5, mirror: bool = False) -> dict:
    """Rank countries by imports (flow='M') or exports (flow='X') of one HS code.

    growth_years: adds the value N years earlier and the CAGR (0 to skip).
    mirror (imports only): fill missing or under-reported imports with partners' export data.
    """
    flow = flow.upper()
    year = int(year)
    current = _by_reporter(hs, year, flow)
    names = dict(client.reporter_names())

    values: dict[int, dict] = {
        code: {"value_usd": r["value_usd"], "net_weight_kg": r["net_weight_kg"], "source": "reported"}
        for code, r in current.items()
    }
    if mirror:
        if flow != "M":
            raise ValueError("mirror applies to imports (flow='M') only")
        partner_names = client.partner_names()
        for code, m in mirror_totals(hs, year).items():
            if code in client.reporter_groups():
                continue
            rep = values.get(code)
            if rep is None or rep["value_usd"] < MIRROR_THRESHOLD * m["value_usd"]:
                values[code] = {
                    "value_usd": m["value_usd"],
                    "net_weight_kg": m["net_weight_kg"],
                    "source": "mirror",
                    "reported_usd": rep["value_usd"] if rep else None,
                }
                names.setdefault(code, partner_names.get(code, str(code)))

    start = {}
    if growth_years:
        start = {c: r["value_usd"] for c, r in _by_reporter(hs, year - growth_years, flow).items()}

    items = sorted(values.items(), key=lambda kv: -kv[1]["value_usd"])
    total = sum(v["value_usd"] for v in values.values())
    ranked = []
    for i, (code, v) in enumerate(items[:n], 1):
        row = {
            "rank": i,
            "country": names.get(code, str(code)),
            "value_usd": round(v["value_usd"], 2),
            "share_pct": round(100 * v["value_usd"] / total, 2) if total else None,
            "net_weight_kg": v["net_weight_kg"],
            "usd_per_kg": _unit_price(v),
        }
        if growth_years:
            row[f"value_{year - growth_years}_usd"] = start.get(code)
            row["cagr_pct"] = _cagr(start.get(code), v["value_usd"], growth_years)
        if mirror:
            row["source"] = v["source"]
            if v["source"] == "mirror":
                row["reported_usd"] = v["reported_usd"]
        ranked.append(row)

    label = "importers" if flow == "M" else "exporters"
    result = {
        "hs": hs,
        "year": str(year),
        "flow": client.FLOWS[flow],
        "countries": len(values),
        f"total_{label}_usd": round(total, 2),
        label: ranked,
        "note": "Totals cover reporting countries; the latest year fills in gradually.",
    }
    if growth_years:
        result["note"] += (f" CAGR {year - growth_years}-{year} uses reported values for the start year;"
                           " countries without data that year show null.")
    if mirror:
        result["note"] += (f" source='mirror' means the country's own report was missing or below "
                           f"{int(MIRROR_THRESHOLD * 100)}% of what partners say they shipped to it.")
    return result


def top_importers(hs: str, year: str, n: int = 20, growth_years: int = 5, mirror: bool = False) -> dict:
    """Largest importers of one HS code, with share, USD/kg, CAGR and optional mirror fill."""
    return world_ranking(hs, year, "M", n, growth_years, mirror)


def top_exporters(hs: str, year: str, n: int = 20, growth_years: int = 5) -> dict:
    """Largest exporters of one HS code (the competitor list), with share, USD/kg and CAGR."""
    return world_ranking(hs, year, "X", n, growth_years)


def mirror_imports(country: str | int, hs: str, year: str | int) -> dict:
    """One country's reported imports next to what its partners report exporting to it."""
    code = client.resolve_country(country)
    groups = client.reporter_groups()
    reported = client.fetch(cmd=hs, period=str(year), flow="M", reporter=code, partner=client.WORLD)
    rep_value = reported[0]["value_usd"] if reported else None
    rows = client.fetch(cmd=hs, period=str(year), flow="X", partner=code)
    sources = sorted(
        (r for r in rows if r["reporter_code"] not in groups and r["value_usd"]),
        key=lambda r: -r["value_usd"],
    )
    mirror_value = sum(r["value_usd"] for r in sources)
    ratio = round(mirror_value / rep_value, 2) if rep_value and mirror_value else None
    if rep_value is None:
        verdict = "No own report: use the mirror value."
    elif ratio is not None and ratio > 1 / MIRROR_THRESHOLD:
        verdict = "Likely under-reported: the mirror value is the better estimate."
    else:
        verdict = "Consistent: a 5-10% gap is normal (imports CIF, exports FOB)."
    return {
        "country": client.reporter_names().get(code, str(code)),
        "hs": hs,
        "year": str(year),
        "reported_imports_usd": rep_value,
        "mirror_imports_usd": round(mirror_value, 2),
        "mirror_to_reported": ratio,
        "verdict": verdict,
        "suppliers": [
            {
                "country": r["reporter"],
                "value_usd": r["value_usd"],
                "share_pct": round(100 * r["value_usd"] / mirror_value, 2) if mirror_value else None,
                "usd_per_kg": _unit_price(r),
            }
            for r in sources[:15]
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


def _hhi(values: list[float]) -> float | None:
    """Herfindahl-Hirschman index of supplier shares, 0-1 (1 = a single supplier)."""
    total = sum(values)
    if not total:
        return None
    return round(sum((v / total) ** 2 for v in values), 3)


def market_indicators(hs: str, year: str | int, exporter: str | int = "Türkiye", n: int = 25,
                      growth_years: int = 5, mirror: bool = False) -> dict:
    """TradeMap-style importer indicators for one HS code, seen from one exporting country.

    Per importing country: imports, share in world imports, USD/kg, value and quantity CAGR over
    `growth_years`, last-year growth, trade balance, the exporter's shipments there, its share of
    that market and the market's rank among its destinations. With COMTRADE_API_KEY it also adds
    supplier concentration (HHI) and, if mirror=True, fills under-reported imports from partner data.
    """
    year = int(year)
    exp_code = client.resolve_country(exporter)
    names = dict(client.reporter_names())
    groups = client.reporter_groups()

    base = world_ranking(hs, year, "M", n=10_000, growth_years=0, mirror=mirror)
    code_of = {v: k for k, v in names.items()}

    imp_start = _by_reporter(hs, year - growth_years, "M") if growth_years else {}
    imp_prev = _by_reporter(hs, year - 1, "M")
    exports_now = _by_reporter(hs, year, "X")

    exp_rows = client.fetch(cmd=hs, period=str(year), flow="X", reporter=exp_code)
    exp_world = next((r["value_usd"] for r in exp_rows if r["partner_code"] == client.WORLD), None)
    exp_by_partner = {r["partner_code"]: r["value_usd"] for r in exp_rows
                      if r["partner_code"] != client.WORLD and r["value_usd"]}
    exp_rank = {code: i for i, (code, _) in
                enumerate(sorted(exp_by_partner.items(), key=lambda kv: -kv[1]), 1)}

    hhi = {}
    if client.has_key():
        bilateral = client.fetch(cmd=hs, period=str(year), flow="M")
        suppliers: dict[int, list[float]] = {}
        for r in bilateral:
            if r["partner_code"] != client.WORLD and r["reporter_code"] not in groups and r["value_usd"]:
                suppliers.setdefault(r["reporter_code"], []).append(r["value_usd"])
        hhi = {code: _hhi(v) for code, v in suppliers.items()}

    out = []
    for r in base["importers"][:n]:
        code = code_of.get(r["country"])
        value, kg = r["value_usd"], r["net_weight_kg"]
        start, prev, xp = imp_start.get(code), imp_prev.get(code), exports_now.get(code)
        shipped = exp_by_partner.get(code)
        item = {
            "rank": r["rank"],
            "country": r["country"],
            "imports_usd": value,
            "share_world_imports_pct": r["share_pct"],
            "usd_per_kg": r["usd_per_kg"],
            "growth_value_last_year_pct": round(100 * (value / prev["value_usd"] - 1), 2) if prev else None,
            "trade_balance_usd": round((xp["value_usd"] if xp else 0) - value, 2),
            f"{client.reporter_names().get(exp_code, 'exporter')}_exports_usd": shipped,
            "exporter_share_of_market_pct": round(100 * shipped / value, 2) if shipped and value else 0.0,
            "rank_among_exporter_destinations": exp_rank.get(code),
        }
        if growth_years:
            item[f"cagr_value_{year - growth_years}_{year}_pct"] = _cagr(start["value_usd"] if start else None,
                                                                       value, growth_years)
            item[f"cagr_quantity_{year - growth_years}_{year}_pct"] = _cagr(
                start["net_weight_kg"] if start else None, kg, growth_years)
        if shipped and value and shipped > value:
            item["warning"] = ("Exporter shipped more than the country reports importing: likely "
                               "under-reported. Check mirror_imports or use mirror=True.")
        if hhi:
            item["supplier_concentration_hhi"] = hhi.get(code)
        if mirror:
            item["source"] = r["source"]
        out.append(item)

    notes = [
        "Shares and growth use reported data; the latest year fills in gradually.",
        "trade_balance = the country's exports minus imports of this HS code.",
        "Not included: tariffs (use ITC MacMap) and average distance to suppliers.",
    ]
    if not hhi:
        notes.append("supplier_concentration_hhi needs COMTRADE_API_KEY.")
    return {
        "hs": hs,
        "year": str(year),
        "exporter": client.reporter_names().get(exp_code, str(exp_code)),
        "exporter_world_exports_usd": exp_world,
        "total_world_imports_usd": base["total_importers_usd"],
        "markets": out,
        "notes": notes,
    }
