"""MCP server exposing UN Comtrade trade data as tools."""

from __future__ import annotations

try:  # mcp SDK 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp SDK 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from . import analysis, client

mcp = _Server("comtrade")


@mcp.tool()
def search_country(query: str) -> list[dict]:
    """Find Comtrade country codes by name, ISO2 or ISO3 (e.g. 'Germany', 'DE', 'TUR')."""
    return client.find_country(query)


@mcp.tool()
def search_hs(query: str, limit: int = 20) -> list[dict]:
    """Find HS codes by code prefix ('0802') or keyword ('hazelnut')."""
    return client.find_hs(query, limit)


@mcp.tool()
def trade_flow(reporter: str, hs: str, year: str, flow: str = "M", partner: str = "World") -> list[dict]:
    """Raw value/weight for one reporter, partner, HS code and year.

    flow: 'M' import or 'X' export. year: '2023' or '2021,2022,2023'.
    Countries accept a name, ISO code or Comtrade numeric code.
    """
    rcode = client.resolve_country(reporter)
    pcode = client.WORLD if partner.lower() == "world" else client.resolve_country(partner)
    years = [y.strip() for y in year.split(",") if y.strip()]
    if len(years) > 1 and not client.has_key():
        return [r for y in years for r in client.fetch(cmd=hs, period=y, flow=flow, reporter=rcode, partner=pcode)]
    return client.fetch(cmd=hs, period=",".join(years), flow=flow, reporter=rcode, partner=pcode)


@mcp.tool()
def top_partners(reporter: str, hs: str, year: str, flow: str = "X", n: int = 15) -> dict:
    """Rank a country's export destinations (flow='X') or import sources (flow='M')
    for one HS code, with market share and USD/kg unit value."""
    return analysis.top_partners(reporter, hs, year, flow, n)


@mcp.tool()
def top_importers(hs: str, year: str, n: int = 20, growth_years: int = 5, mirror: bool = False) -> dict:
    """Rank the world's largest importing countries for one HS code: value, share, USD/kg and
    CAGR over `growth_years` (0 to skip). The starting point for a target-market shortlist.

    mirror=True fills countries that don't report, or under-report, with what their partners
    say they exported to them (needs COMTRADE_API_KEY)."""
    return analysis.top_importers(hs, year, n, growth_years, mirror)


@mcp.tool()
def top_exporters(hs: str, year: str, n: int = 20, growth_years: int = 5) -> dict:
    """Rank the world's largest exporting countries for one HS code (the competitor list):
    value, share, USD/kg and CAGR over `growth_years` (0 to skip)."""
    return analysis.top_exporters(hs, year, n, growth_years)


@mcp.tool()
def market_indicators(hs: str, year: str, exporter: str = "Türkiye", n: int = 25,
                      growth_years: int = 5, mirror: bool = False) -> dict:
    """TradeMap-style target-market table for one HS code, seen from one exporter (default Türkiye).

    Per importing country: imports, share of world imports, USD/kg, value and quantity CAGR,
    last-year growth, trade balance, the exporter's shipments there, its market share and the
    market's rank among its destinations. With COMTRADE_API_KEY: supplier concentration (HHI),
    and mirror=True fills under-reported imports from partner data."""
    return analysis.market_indicators(hs, year, exporter, n, growth_years, mirror)


@mcp.tool()
def mirror_imports(country: str, hs: str, year: str) -> dict:
    """Compare a country's own reported imports of an HS code with what its partners report
    exporting to it, and list the suppliers. Use for markets that report late or poorly
    (e.g. Iraq). Works without an API key."""
    return analysis.mirror_imports(country, hs, year)


@mcp.tool()
def trend(reporter: str, hs: str, start_year: int, end_year: int,
          flow: str = "M", partner: str = "World") -> dict:
    """Year-by-year trade values and CAGR for one reporter/partner/HS code."""
    return analysis.trend(reporter, hs, start_year, end_year, flow, partner)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
