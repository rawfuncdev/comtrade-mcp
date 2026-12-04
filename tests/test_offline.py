"""Offline tests: the Comtrade API is replaced by small fixtures."""

import pytest

from comtrade_mcp import analysis, client

REPORTERS = [
    {"reporterCode": 792, "text": "Türkiye", "reporterCodeIsoAlpha2": "TR", "reporterCodeIsoAlpha3": "TUR", "isGroup": False},
    {"reporterCode": 276, "text": "Germany", "reporterCodeIsoAlpha2": "DE", "reporterCodeIsoAlpha3": "DEU", "isGroup": False},
    {"reporterCode": 380, "text": "Italy", "reporterCodeIsoAlpha2": "IT", "reporterCodeIsoAlpha3": "ITA", "isGroup": False},
    {"reporterCode": 97, "text": "European Union", "reporterCodeIsoAlpha3": "EUR", "isGroup": True},
    {"reporterCode": 200, "text": "Czechoslovakia (...1992)", "reporterCodeIsoAlpha3": "CSK", "isGroup": False},
]
PARTNERS = [{"PartnerCode": c, "text": t} for c, t in [(0, "World"), (276, "Germany"), (380, "Italy"), (792, "Türkiye")]]
HS = [
    {"id": "TOTAL", "text": "Total", "aggrLevel": 0},
    {"id": "0802", "text": "0802 - Nuts, other", "aggrLevel": 4},
    {"id": "080222", "text": "080222 - Hazelnuts, shelled", "aggrLevel": 6},
]


def row(reporter, partner, value, kg, flow="X", year=2023):
    return {"refYear": year, "period": str(year), "reporterCode": reporter, "partnerCode": partner,
            "flowCode": flow, "cmdCode": "080222", "primaryValue": value, "netWgt": kg, "qty": kg,
            "partner2Code": 0, "motCode": 0, "customsCode": "C00"}


@pytest.fixture(autouse=True)
def fake_api(monkeypatch):
    monkeypatch.delenv("COMTRADE_API_KEY", raising=False)
    for f in (client.reporters, client.partners, client.hs_codes, client.reporter_names,
              client.reporter_groups, client.partner_names):
        f.cache_clear()
    calls = []

    def fake_get(url, params=None, headers=None):
        calls.append((url, params))
        if url.endswith("Reporters.json"):
            return {"results": REPORTERS}
        if url.endswith("partnerAreas.json"):
            return {"results": PARTNERS}
        if url.endswith("HS.json"):
            return {"results": HS}
        p = params
        if p.get("reporterCode") == 792:  # Türkiye exports by partner
            data = [row(792, 0, 1000, 100), row(792, 380, 600, 60), row(792, 276, 400, 50),
                    dict(row(792, 380, 999, 1), motCode=2100)]  # breakdown row, must be dropped
        elif p.get("partnerCode") == 0 and "reporterCode" not in p:  # world importers
            data = [row(276, 0, 500, 70, "M"), row(380, 0, 300, 50, "M"), row(97, 0, 900, 120, "M")]
        else:  # trend, one year per call
            y = int(p["period"])
            data = [row(276, 0, {2021: 100, 2022: 110, 2023: 121}[y], 10, "M", y)]
        return {"data": data, "error": ""}

    monkeypatch.setattr(client, "_get_json", fake_get)
    return calls


def test_resolve_country_aliases_and_codes():
    assert client.resolve_country("Turkey") == 792
    assert client.resolve_country("turkiye") == 792
    assert client.resolve_country("DE") == 276
    assert client.resolve_country("ITA") == 380
    assert client.resolve_country("792") == 792
    with pytest.raises(ValueError):
        client.resolve_country("Atlantis")


def test_historical_entities_excluded():
    assert client.find_country("Czechoslovakia") == []


def test_find_hs_by_code_and_keyword():
    assert [h["code"] for h in client.find_hs("0802")] == ["0802", "080222"]
    assert client.find_hs("hazelnut")[0]["code"] == "080222"


def test_top_partners_shares_and_unit_price():
    r = analysis.top_partners("Turkey", "080222", "2023", "X")
    assert r["total_usd"] == 1000
    assert [p["partner"] for p in r["partners"]] == ["Italy", "Germany"]
    assert r["partners"][0]["share_pct"] == 60.0
    assert r["partners"][0]["usd_per_kg"] == 10.0


def test_top_importers_excludes_groups():
    r = analysis.top_importers("080222", "2023")
    assert [i["country"] for i in r["importers"]] == ["Germany", "Italy"]
    assert r["total_reported_imports_usd"] == 800


def test_trend_cagr_and_one_period_per_call_without_key(fake_api):
    r = analysis.trend("Germany", "080222", 2021, 2023)
    assert r["cagr_pct"] == 10.0
    periods = [p["period"] for u, p in fake_api if p and "period" in p]
    assert periods == ["2021", "2022", "2023"]


def test_bad_flow():
    with pytest.raises(ValueError):
        client.fetch(cmd="080222", period="2023", flow="Z")
