"""Thin client for the UN Comtrade+ API.

Works without an API key (public preview endpoint, max 500 records per call).
Set COMTRADE_API_KEY to use the full endpoint (higher limits).
"""

from __future__ import annotations

import os
import re
import time
import unicodedata
from functools import lru_cache
from pathlib import Path

import httpx

BASE = "https://comtradeapi.un.org"
REF = f"{BASE}/files/v1/app/reference"
PREVIEW = f"{BASE}/public/v1/preview/C/{{freq}}/HS"
FULL = f"{BASE}/data/v1/get/C/{{freq}}/HS"

WORLD = 0
PREVIEW_LIMIT = 500
FLOWS = {"M": "Import", "X": "Export"}

# Common names that differ from Comtrade's official labels.
ALIASES = {
    "turkey": "turkiye",
    "united states": "usa",
    "us": "usa",
    "uk": "united kingdom",
    "russia": "russian federation",
    "south korea": "rep. of korea",
    "korea": "rep. of korea",
    "vietnam": "viet nam",
    "czech republic": "czechia",
    "tanzania": "united rep. of tanzania",
    "moldova": "rep. of moldova",
    "hong kong": "china, hong kong sar",
    "ivory coast": "cote d'ivoire",
    "laos": "lao people's dem. rep.",
    "bolivia": "bolivia (plurinational state of)",
}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).strip().lower()


def _load_dotenv() -> None:
    """Read KEY=value lines from a .env file in the project folder (never committed)."""
    env = Path(__file__).resolve().parent.parent / ".env"
    if not env.is_file():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            if v.strip():
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def has_key() -> bool:
    return bool(os.getenv("COMTRADE_API_KEY"))


def _get_json(url: str, params: dict | None = None, headers: dict | None = None) -> dict:
    for attempt in range(4):
        r = httpx.get(url, params=params, headers=headers, timeout=60)
        if r.status_code != 429 or attempt == 3:
            break
        wait = re.search(r"(\d+) second", r.text)  # "Try again in 3 seconds."
        time.sleep(int(wait.group(1)) + 1 if wait else 2 ** (attempt + 1))
    if r.status_code >= 400:
        try:
            msg = r.json().get("error") or r.text
        except ValueError:
            msg = r.text
        raise RuntimeError(f"Comtrade API {r.status_code}: {msg[:300]}")
    r.encoding = "utf-8-sig"
    return r.json()


@lru_cache(maxsize=1)
def reporters() -> list[dict]:
    return _get_json(f"{REF}/Reporters.json")["results"]


@lru_cache(maxsize=1)
def partners() -> list[dict]:
    return _get_json(f"{REF}/partnerAreas.json")["results"]


@lru_cache(maxsize=1)
def hs_codes() -> list[dict]:
    return _get_json(f"{REF}/HS.json")["results"]


@lru_cache(maxsize=1)
def reporter_names() -> dict[int, str]:
    return {r["reporterCode"]: r["text"] for r in reporters()}


@lru_cache(maxsize=1)
def reporter_groups() -> set[int]:
    return {r["reporterCode"] for r in reporters() if r.get("isGroup")}


@lru_cache(maxsize=1)
def partner_names() -> dict[int, str]:
    return {p["PartnerCode"]: p["text"] for p in partners()}


def find_country(query: str) -> list[dict]:
    """Match by name, ISO2 or ISO3 (case-insensitive)."""
    q = _norm(query)
    q = ALIASES.get(q, q)
    out = []
    for r in reporters():
        if "(..." in r["text"]:  # historical entities, e.g. 'Czechoslovakia (...1992)'
            continue
        iso2 = (r.get("reporterCodeIsoAlpha2") or "").lower()
        iso3 = (r.get("reporterCodeIsoAlpha3") or "").lower()
        if q in (iso2, iso3) or q in _norm(r["text"]):
            out.append({
                "code": r["reporterCode"],
                "name": r["text"],
                "iso2": r.get("reporterCodeIsoAlpha2"),
                "iso3": r.get("reporterCodeIsoAlpha3"),
            })
    return out


def find_hs(query: str, limit: int = 20) -> list[dict]:
    """Search HS codes by code prefix or description keyword."""
    q = query.strip().lower().replace(".", "")
    out = []
    for h in hs_codes():
        code = str(h["id"])
        if code == "TOTAL":
            continue
        if (q.isdigit() and code.startswith(q)) or (not q.isdigit() and q in h["text"].lower()):
            out.append({"code": code, "description": h["text"].split(" - ", 1)[-1], "level": h.get("aggrLevel")})
            if len(out) >= limit:
                break
    return out


def resolve_country(value: str | int) -> int:
    """Accept a numeric code, ISO2/ISO3 or a name; return the Comtrade code."""
    s = str(value).strip()
    if s.isdigit():
        return int(s)
    hits = find_country(s)
    q = ALIASES.get(_norm(s), _norm(s))
    exact = [h for h in hits if q in (_norm(h["name"]), (h["iso2"] or "").lower(), (h["iso3"] or "").lower())]
    pick = exact or hits
    if not pick:
        raise ValueError(f"Unknown country: {value!r}. Use search_country first.")
    if len(pick) > 1 and not exact:
        names = ", ".join(f"{h['name']} ({h['code']})" for h in pick[:5])
        raise ValueError(f"Ambiguous country {value!r}: {names}")
    return pick[0]["code"]


def fetch(
    *,
    cmd: str,
    period: str,
    flow: str,
    reporter: int | None = None,
    partner: int | None = None,
    freq: str = "A",
) -> list[dict]:
    """Raw Comtrade query. Returns only top-level rows (no transport/customs breakdowns)."""
    flow = flow.upper()
    if flow not in FLOWS:
        raise ValueError("flow must be 'M' (import) or 'X' (export)")
    params = {"cmdCode": cmd.replace(".", ""), "period": period, "flowCode": flow}
    if reporter is not None:
        params["reporterCode"] = reporter
    if partner is not None:
        params["partnerCode"] = partner

    key = os.getenv("COMTRADE_API_KEY")
    if key:
        params["maxRecords"] = 250000
        data = _get_json(FULL.format(freq=freq), params, {"Ocp-Apim-Subscription-Key": key})
    else:
        data = _get_json(PREVIEW.format(freq=freq), params)
        if len(data.get("data") or []) >= PREVIEW_LIMIT:
            raise RuntimeError(
                f"Result hit the {PREVIEW_LIMIT}-row limit of the keyless endpoint, so totals would be wrong. "
                "Narrow the query or set COMTRADE_API_KEY (free at comtradeplus.un.org)."
            )

    if data.get("error"):  # API reports errors in the body
        raise RuntimeError(f"Comtrade API error: {data['error']}")

    rows = [
        r for r in data.get("data", [])
        if r.get("partner2Code", 0) == 0 and r.get("motCode", 0) == 0 and r.get("customsCode", "C00") == "C00"
    ]
    rnames, pnames = reporter_names(), partner_names()
    return [
        {
            "year": r.get("refYear"),
            "period": r.get("period"),
            "reporter_code": r["reporterCode"],
            "reporter": rnames.get(r["reporterCode"], str(r["reporterCode"])),
            "partner_code": r["partnerCode"],
            "partner": pnames.get(r["partnerCode"], str(r["partnerCode"])),
            "flow": FLOWS[r["flowCode"]],
            "hs": r["cmdCode"],
            "value_usd": r.get("primaryValue"),
            "net_weight_kg": r.get("netWgt"),
            "qty": r.get("qty"),
        }
        for r in rows
    ]
