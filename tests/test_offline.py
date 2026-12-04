"""Offline tests: the Comtrade API is replaced by a small in-memory dataset."""

import pytest

from comtrade_mcp import analysis, client

TR, DE, IT, IQ, EU = 792, 276, 380, 368, 97

REPORTERS = [
    {"reporterCode": TR, "text": "Türkiye", "reporterCodeIsoAlpha2": "TR", "reporterCodeIsoAlpha3": "TUR", "isGroup": False},
    {"reporterCode": DE, "text": "Germany", "reporterCodeIsoAlpha2": "DE", "reporterCodeIsoAlpha3": "DEU", "isGroup": False},
    {"reporterCode": IT, "text": "Italy", "reporterCodeIsoAlpha2": "IT", "reporterCodeIsoAlpha3": "ITA", "isGroup": False},
    {"reporterCode": IQ, "text": "Iraq", "reporterCodeIsoAlpha2": "IQ", "reporterCodeIsoAlpha3": "IRQ", "isGroup": False},
    {"reporterCode": EU, "text": "European Union", "reporterCodeIsoAlpha3": "EUR", "isGroup": True},
    {"reporterCode": 200, "text": "Czechoslovakia (...1992)", "reporterCodeIsoAlpha3": "CSK", "isGroup": False},
]
PARTNERS = [{"PartnerCode": c, "text": t} for c, t in
            [(0, "World"), (DE, "Germany"), (IT, "Italy"), (TR, "Türkiye"), (IQ, "Iraq")]]
HS = [
    {"id": "TOTAL", "text": "Total", "aggrLevel": 0},
    {"id": "0802", "text": "0802 - Nuts, other", "aggrLevel": 4},
    {"id": "080222", "text": "080222 - Hazelnuts, shelled", "aggrLevel": 6},
]


def row(reporter, partner, flow, value, kg, year=2024, **extra):
    r = {"refYear": year, "period": str(year), "reporterCode": reporter, "partnerCode": partner,
         "flowCode": flow, "cmdCode": "080222", "primaryValue": value, "netWgt": kg, "qty": kg,
         "partner2Code": 0, "motCode": 0, "customsCode": "C00"}
    r.update(extra)
    return r


DATA = [
    # 2024 exports
    row(TR, 0, "X", 1000, 100), row(TR, IT, "X", 600, 60), row(TR, DE, "X", 300, 40), row(TR, IQ, "X", 90, 10),
    row(TR, IT, "X", 999, 1, motCode=2100),  # transport breakdown, must be dropped
    row(IT, 0, "X", 200, 20), row(IT, DE, "X", 150, 15), row(IT, IQ, "X", 10, 1),
    # 2024 imports (Iraq under-reports: 5 vs 100 shipped to it)
    row(DE, 0, "M", 500, 70), row(IT, 0, "M", 650, 70), row(IQ, 0, "M", 5, 1), row(EU, 0, "M", 900, 120),
    # 2019 values for CAGR
    row(DE, 0, "M", 250, 40, 2019), row(IT, 0, "M", 650, 70, 2019),
    row(TR, 0, "X", 500, 60, 2019), row(IT, 0, "X", 400, 40, 2019),
    # trend series
    row(DE, 0, "M", 100, 10, 2021), row(DE, 0, "M", 110, 10, 2022), row(DE, 0, "M", 121, 10, 2023),
]


def matches(r, params):
    years = {int(y) for y in str(params["period"]).split(",")}
    return (r["refYear"] in years and r["flowCode"] == params["flowCode"]
            and ("reporterCode" not in params or r["reporterCode"] == params["reporterCode"])
            and ("partnerCode" not in params or r["partnerCode"] == params["partnerCode"]))


@pytest.fixture
def api(monkeypatch):
    monkeypatch.delenv("COMTRADE_API_KEY", raising=False)
    for f in (client.reporters, client.partners, client.hs_codes, client.reporter_names,
              client.reporter_groups, client.partner_names):
        f.cache_clear()
    calls = []

    def fake_get(url, params=None, headers=None):
        calls.append((url, params, headers))
        if url.endswith("Reporters.json"):
            return {"results": REPORTERS}
        if url.endswith("partnerAreas.json"):
            return {"results": PARTNERS}
        if url.endswith("HS.json"):
            return {"results": HS}
        return {"data": [r for r in DATA if matches(r, params)], "error": ""}

    monkeypatch.setattr(client, "_get_json", fake_get)
    return calls


def test_resolve_country_aliases_and_codes(api):
    assert client.resolve_country("Turkey") == TR
    assert client.resolve_country("turkiye") == TR
    assert client.resolve_country("DE") == DE
    assert client.resolve_country("ITA") == IT
    assert client.resolve_country("792") == TR
    with pytest.raises(ValueError):
        client.resolve_country("Atlantis")


def test_historical_entities_excluded(api):
    assert client.find_country("Czechoslovakia") == []


def test_find_hs_by_code_and_keyword(api):
    assert [h["code"] for h in client.find_hs("0802")] == ["0802", "080222"]
    assert client.find_hs("hazelnut")[0]["code"] == "080222"


def test_top_partners_shares_and_unit_price(api):
    r = analysis.top_partners("Turkey", "080222", "2024", "X")
    assert r["total_usd"] == 1000
    assert [p["partner"] for p in r["partners"]] == ["Italy", "Germany", "Iraq"]
    assert r["partners"][0]["share_pct"] == 60.0
    assert r["partners"][0]["usd_per_kg"] == 10.0


def test_top_importers_excludes_groups_and_adds_cagr(api):
    r = analysis.top_importers("080222", "2024")
    assert [i["country"] for i in r["importers"]] == ["Italy", "Germany", "Iraq"]
    de = r["importers"][1]
    assert de["value_2019_usd"] == 250
    assert de["cagr_pct"] == 14.87  # (500/250)^(1/5) - 1
    assert r["importers"][0]["cagr_pct"] == 0.0


def test_growth_can_be_skipped(api):
    r = analysis.top_importers("080222", "2024", growth_years=0)
    assert "cagr_pct" not in r["importers"][0]
    assert all(p["period"] == "2024" for _, p, _ in api if p)


def test_top_exporters(api):
    r = analysis.top_exporters("080222", "2024")
    assert [e["country"] for e in r["exporters"]] == ["Türkiye", "Italy"]
    assert r["exporters"][0]["share_pct"] == 83.33
    assert r["exporters"][1]["cagr_pct"] == -12.94


def test_mirror_imports_flags_under_reporting(api):
    r = analysis.mirror_imports("Iraq", "080222", "2024")
    assert r["reported_imports_usd"] == 5
    assert r["mirror_imports_usd"] == 100
    assert r["mirror_to_reported"] == 20.0
    assert r["verdict"].startswith("Likely under-reported")
    assert [s["country"] for s in r["suppliers"]] == ["Türkiye", "Italy"]


def test_world_mirror_needs_key(api):
    with pytest.raises(RuntimeError, match="COMTRADE_API_KEY"):
        analysis.top_importers("080222", "2024", mirror=True)


def test_world_mirror_with_key_replaces_under_reported(api, monkeypatch):
    monkeypatch.setenv("COMTRADE_API_KEY", "test")
    r = analysis.top_importers("080222", "2024", growth_years=0, mirror=True)
    by_country = {i["country"]: i for i in r["importers"]}
    assert by_country["Iraq"]["source"] == "mirror"
    assert by_country["Iraq"]["value_usd"] == 100
    assert by_country["Iraq"]["reported_usd"] == 5
    # Germany reports 500, partners say 450: within range, keep the report
    assert by_country["Germany"]["source"] == "reported"
    assert by_country["Germany"]["value_usd"] == 500
    assert any(h == {"Ocp-Apim-Subscription-Key": "test"} for _, _, h in api)


def test_trend_cagr_and_one_period_per_call_without_key(api):
    r = analysis.trend("Germany", "080222", 2021, 2023)
    assert r["cagr_pct"] == 10.0
    periods = [p["period"] for _, p, _ in api if p and "period" in p]
    assert periods == ["2021", "2022", "2023"]


def test_keyless_row_limit_raises(api, monkeypatch):
    monkeypatch.setattr(client, "_get_json",
                        lambda url, params=None, headers=None: {"data": [row(TR, 0, "X", 1, 1)] * 500, "error": ""})
    with pytest.raises(RuntimeError, match="500-row limit"):
        client.fetch(cmd="080222", period="2024", flow="X")


def test_bad_flow(api):
    with pytest.raises(ValueError):
        client.fetch(cmd="080222", period="2024", flow="Z")


def test_market_indicators_from_turkey(api):
    DATA.append(row(DE, 0, "M", 400, 50, 2023))  # last-year value for Germany
    try:
        r = analysis.market_indicators("080222", "2024", "Turkey")
    finally:
        DATA.pop()
    m = {x["country"]: x for x in r["markets"]}
    assert r["exporter_world_exports_usd"] == 1000
    assert m["Italy"]["Türkiye_exports_usd"] == 600
    assert m["Italy"]["exporter_share_of_market_pct"] == 92.31
    assert m["Italy"]["rank_among_exporter_destinations"] == 1
    assert m["Germany"]["growth_value_last_year_pct"] == 25.0
    assert m["Germany"]["cagr_value_2019_2024_pct"] == 14.87
    assert m["Germany"]["cagr_quantity_2019_2024_pct"] == 11.84  # 40 -> 70 kg
    assert m["Italy"]["trade_balance_usd"] == 200 - 650
    assert m["Iraq"]["exporter_share_of_market_pct"] == 1800.0
    assert "under-reported" in m["Iraq"]["warning"]
    assert "supplier_concentration_hhi" not in m["Italy"]


def test_market_indicators_hhi_with_key(api, monkeypatch):
    monkeypatch.setenv("COMTRADE_API_KEY", "test")
    DATA.extend([row(IT, TR, "M", 600, 60), row(IT, 276, "M", 50, 10)])
    try:
        r = analysis.market_indicators("080222", "2024", "Turkey", growth_years=0)
    finally:
        del DATA[-2:]
    it = next(x for x in r["markets"] if x["country"] == "Italy")
    assert it["supplier_concentration_hhi"] == round((600 / 650) ** 2 + (50 / 650) ** 2, 3)
