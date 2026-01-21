import logging
import math
import datetime
import time
import pandas as pd
from dash import Dash, html, dcc, Input, Output, State, ALL
from dash.exceptions import PreventUpdate
import yfinance as yf
import plotly.graph_objects as go

# =========================================================
# Logging & Globals
# =========================================================
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger("ratios")

try:
    from cachetools import TTLCache, cached
    HAS_CACHETOOLS = True
except ImportError:
    HAS_CACHETOOLS = False
    logger.warning("cachetools not available, using simple dict cache")
logging.getLogger("yfinance").setLevel(logging.CRITICAL)

# Apply a conservative, uniform spread margin offset to all multi-leg positions
SPREAD_OFFSET = 0.67   # 67% of standalone margin when legs form a spread
MARGIN_LIMIT_FRACTION = 0.50  # max 50% of account size

# Month codes kept for possible future use (we default to continuous Yahoo symbols below)
MONTH_CODES = ['F', 'G', 'H', 'J', 'K', 'M', 'N', 'Q', 'U', 'V', 'X', 'Z']

# =========================================================
# Caching & Batch Fetching
# =========================================================
if HAS_CACHETOOLS:
    _quote_cache = TTLCache(maxsize=256, ttl=20)  # 20s cache
else:
    _quote_cache = {}
    _quote_cache_times = {}

def _batch_fetch(symbols_tuple):
    """Batch fetch prices and volumes with caching and retry logic."""
    symbols = list(dict.fromkeys([s for s in symbols_tuple if s]))  # unique, keep order
    if not symbols:
        return {}, {}
    
    # Check cache
    cache_key = tuple(sorted(symbols))
    if HAS_CACHETOOLS:
        cached_result = _quote_cache.get(cache_key)
        if cached_result:
            return cached_result
    else:
        if cache_key in _quote_cache:
            cached_time, cached_result = _quote_cache[cache_key]
            if time.time() - cached_time < 20:
                return cached_result
    
    out_px, out_vol = {}, {}
    
    # Retry logic with exponential backoff
    max_attempts = 3
    for attempt in range(max_attempts):
        try:
            # Batch download
            data = yf.download(symbols, period="5d", interval="1d", progress=False, threads=True, timeout=10)
            
            # Handle single symbol vs multi-symbol response
            # yf.download returns DataFrame with multi-level columns for multiple symbols
            if isinstance(data.columns, pd.MultiIndex):
                # Multi-symbol: columns are (Attribute, Symbol)
                for s in symbols:
                    if ("Close", s) in data.columns:
                        last_close = data[("Close", s)].ffill().iloc[-1]
                        out_px[s] = float(last_close) if math.isfinite(last_close) and last_close > 0 else 0.0
                    else:
                        out_px[s] = 0.0
                    if ("Volume", s) in data.columns and len(data) >= 2:
                        yday_vol = data[("Volume", s)].iloc[-2]
                        out_vol[s] = f"{int(yday_vol):,}" if math.isfinite(yday_vol) else "N/A"
                    else:
                        out_vol[s] = "N/A"
            elif len(symbols) == 1:
                # Single symbol: simple columns
                if "Close" in data.columns:
                    last_close = data["Close"].ffill().iloc[-1]
                    out_px[symbols[0]] = float(last_close) if math.isfinite(last_close) and last_close > 0 else 0.0
                if "Volume" in data.columns and len(data) >= 2:
                    yday_vol = data["Volume"].iloc[-2]
                    out_vol[symbols[0]] = f"{int(yday_vol):,}" if math.isfinite(yday_vol) else "N/A"
            else:
                # Fallback: try to extract by symbol name
                if "Close" in data.columns:
                    last = data["Close"].ffill().iloc[-1]
                    for s in symbols:
                        if hasattr(last, 'get') and s in last.index:
                            v = float(last[s])
                            out_px[s] = v if math.isfinite(v) and v > 0 else 0.0
                        else:
                            out_px[s] = 0.0
                
                if "Volume" in data.columns and len(data) >= 2:
                    yday = data["Volume"].iloc[-2]
                    for s in symbols:
                        if hasattr(yday, 'get') and s in yday.index:
                            try:
                                out_vol[s] = f"{int(yday[s]):,}" if math.isfinite(yday[s]) else "N/A"
                            except Exception:
                                out_vol[s] = "N/A"
                        else:
                            out_vol[s] = "N/A"
            
            # Cache result
            result = (out_px, out_vol)
            if HAS_CACHETOOLS:
                _quote_cache[cache_key] = result
            else:
                _quote_cache[cache_key] = (time.time(), result)
            
            return result
            
        except Exception as e:
            if attempt < max_attempts - 1:
                time.sleep(0.5 * (2 ** attempt))  # Exponential backoff
                continue
            logger.warning(f"Batch fetch failed after {max_attempts} attempts: {e}")
    
    # Fallback: per-symbol fetch
    for s in symbols:
        out_px[s] = fetch_last_price(s)
        out_vol[s] = fetch_yesterday_volume(s)
    
    result = (out_px, out_vol)
    if HAS_CACHETOOLS:
        _quote_cache[cache_key] = result
    else:
        _quote_cache[cache_key] = (time.time(), result)
    return result

def fetch_last_price(symbol: str) -> float:
    """Fallback single-symbol price fetch."""
    try:
        df = yf.Ticker(symbol).history(period="1d", interval="1m", timeout=5)
        if len(df) and "Close" in df.columns:
            val = float(df["Close"].dropna().iloc[-1])
            if math.isfinite(val) and val > 0:
                return val
    except Exception:
        pass
    try:
        df = yf.Ticker(symbol).history(period="5d", interval="1d", timeout=5)
        if len(df) and "Close" in df.columns:
            val = float(df["Close"].dropna().iloc[-1])
            if math.isfinite(val) and val > 0:
                return val
    except Exception:
        pass
    return 0.0

def fetch_yesterday_volume(symbol: str) -> str:
    """Fallback single-symbol volume fetch."""
    try:
        df = yf.Ticker(symbol).history(period="3d", interval="1d", timeout=5)
        if len(df) >= 2 and "Volume" in df.columns:
            vol = int(df["Volume"].iloc[-2])
            return f"{vol:,}"
    except Exception:
        pass
    return "N/A"

def fetch_30day_history(symbol: str):
    """Fetch last 30 days of historical price data."""
    try:
        df = yf.Ticker(symbol).history(period="1mo", interval="1d", timeout=10)
        if len(df) > 0 and "Close" in df.columns:
            return df["Close"]
    except Exception as e:
        logger.warning(f"Failed to fetch 30-day history for {symbol}: {e}")
    return pd.Series(dtype=float)

# =========================================================
# Product Catalog
#  - Available products for custom ratio mixing
#  - Includes industrial and healthcare sector ETFs/indices
#  - px_mult: price multiplier for P/L calculation
#  - margin: approximate maintenance margin per contract/share
# =========================================================
PRODUCTS = {
    # Metals
    "Gold": {"symbol": "GC=F", "px_mult": 10, "margin": 1650, "category": "Metals"},
    "Silver": {"symbol": "SI=F", "px_mult": 1000, "margin": 3300, "category": "Metals"},
    
    # Energy
    "WTI": {"symbol": "CL=F", "px_mult": 1000, "margin": 6200, "category": "Energy"},
    "Brent": {"symbol": "BZ=F", "px_mult": 1000, "margin": 6500, "category": "Energy"},
    "Gasoline": {"symbol": "RB=F", "px_mult": 42000, "margin": 7000, "category": "Energy"},
    "Heating Oil": {"symbol": "HO=F", "px_mult": 42000, "margin": 7200, "category": "Energy"},
    "Crude": {"symbol": "CL=F", "px_mult": 1000, "margin": 6200, "category": "Energy"},
    
    # Grains
    "Corn": {"symbol": "ZC=F", "px_mult": 5000, "margin": 1400, "category": "Grains"},
    "Wheat": {"symbol": "ZW=F", "px_mult": 5000, "margin": 1700, "category": "Grains"},
    
    # Soy
    "Soybeans": {"symbol": "ZS=F", "px_mult": 5000, "margin": 2200, "category": "Soy"},
    "Soy Meal": {"symbol": "ZM=F", "px_mult": 100, "margin": 1800, "category": "Soy"},
    "Soy Oil": {"symbol": "ZL=F", "px_mult": 60000, "margin": 1600, "category": "Soy"},
    
    # Yields
    "2Y": {"symbol": "^UST2Y", "px_mult": 1, "margin": 500, "category": "Yields"},
    "10Y": {"symbol": "^TNX", "px_mult": 1, "margin": 2500, "category": "Yields"},
    
    # Sector ETFs - Popular Sectors
    "XLI": {"symbol": "XLI", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Industrials"},
    "XLV": {"symbol": "XLV", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Healthcare"},
    "XLF": {"symbol": "XLF", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Financials"},
    "XLK": {"symbol": "XLK", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Technology"},
    "XLE": {"symbol": "XLE", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Energy"},
    "XLP": {"symbol": "XLP", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Consumer Staples"},
    "XLY": {"symbol": "XLY", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Consumer Discretionary"},
    "XLB": {"symbol": "XLB", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Materials"},
    "XLU": {"symbol": "XLU", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Utilities"},
    "XLC": {"symbol": "XLC", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Communication Services"},
    "XLRE": {"symbol": "XLRE", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Real Estate"},
    "IYJ": {"symbol": "IYJ", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Industrials"},
    "IYH": {"symbol": "IYH", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Healthcare"},
    "IYF": {"symbol": "IYF", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Financials"},
    "IYW": {"symbol": "IYW", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Technology"},
    "IYE": {"symbol": "IYE", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Energy"},
    "IYC": {"symbol": "IYC", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Consumer Discretionary"},
    "IYK": {"symbol": "IYK", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Consumer Staples"},
    "IYM": {"symbol": "IYM", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Materials"},
    "IDU": {"symbol": "IDU", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Utilities"},
    "FIDU": {"symbol": "FIDU", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Industrials"},
    "FHLC": {"symbol": "FHLC", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Healthcare"},
    "FNCL": {"symbol": "FNCL", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Financials"},
    "FTEC": {"symbol": "FTEC", "px_mult": 1, "margin": 100, "category": "Sector", "sector_name": "Technology"},
}

# =========================================================
# Ratio definitions
#  - Predefined ratios for common spread trades
#  - Custom ratio option allows mixing any two products
# =========================================================

def ratio_gs(p):           return p["Gold"] / p["Silver"] if p["Silver"] else float("nan")
def ratio_wti_brent(p):    return p["WTI"] / p["Brent"] if p["Brent"] else float("nan")
def ratio_crack321(p):
    # proxy: (2*RB + 1*HO) / (3*CL)
    denom = 3 * p["Crude"]
    return ((2 * p["Gasoline"]) + p["Heating Oil"]) / denom if denom else float("nan")
def ratio_corn_wheat(p):   return p["Corn"] / p["Wheat"] if p["Wheat"] else float("nan")
def ratio_soy_crush(p):
    # proxy: (Meal + Oil) / Beans
    denom = p["Soybeans"]
    return (p["Soy Meal"] + p["Soy Oil"]) / denom if denom else float("nan")
def _to_percent_tnx(x):
    """Convert ^TNX (reports yield*10) to percent."""
    if x is None or not math.isfinite(x):
        return None
    return x / 10.0

def _to_percent_ust2y(x):
    """^UST2Y is already in percent."""
    if x is None or not math.isfinite(x):
        return None
    return x

def ratio_2s10s_bps(p):
    """Calculate 2s/10s spread in true basis points."""
    tnx = _to_percent_tnx(p.get("10Y"))
    ust2 = _to_percent_ust2y(p.get("2Y"))
    if tnx is None or ust2 is None:
        return float("nan")
    return (tnx - ust2) * 100.0
def ratio_custom(p, x_name, y_name):  # Custom X/Y ratio
    return p[x_name] / p[y_name] if p.get(y_name) and p[y_name] != 0 else float("nan")

RATIOS = {
    "GSR": {
        "label": "Gold / Silver",
        "meaning": "Gold price divided by Silver price",
        "legs": [
            {"name": "Gold",   "symbol": "GC=F", "px_mult": 10,    "side": +1, "margin": 1650},   # MGC simulation
            {"name": "Silver", "symbol": "SI=F", "px_mult": 1000,  "side": -1, "margin": 3300},   # SIL simulation
        ],
        "calc": ratio_gs,
    },
    "WTI_BRENT": {
        "label": "WTI / Brent",
        "meaning": "WTI divided by Brent",
        "legs": [
            {"name": "WTI",   "symbol": "CL=F", "px_mult": 1000, "side": +1, "margin": 6200},
            {"name": "Brent", "symbol": "BZ=F", "px_mult": 1000, "side": -1, "margin": 6500},
        ],
        "calc": ratio_wti_brent,
    },
    "CRACK_321": {
        "label": "Crack 3:2:1",
        "meaning": "Proxy: (2×Gasoline + 1×Heating Oil) / (3×Crude)",
        "legs": [
            {"name": "Crude",       "symbol": "CL=F", "px_mult": 1000,  "side": -3, "margin": 6200},
            {"name": "Gasoline",    "symbol": "RB=F", "px_mult": 42000, "side": +2, "margin": 7000},
            {"name": "Heating Oil", "symbol": "HO=F", "px_mult": 42000, "side": +1, "margin": 7200},
        ],
        "calc": ratio_crack321,
    },
    "CORN_WHEAT": {
        "label": "Corn / Wheat",
        "meaning": "Corn divided by Wheat",
        "legs": [
            {"name": "Corn",  "symbol": "ZC=F", "px_mult": 5000, "side": +1, "margin": 1400},
            {"name": "Wheat", "symbol": "ZW=F", "px_mult": 5000, "side": -1, "margin": 1700},
        ],
        "calc": ratio_corn_wheat,
    },
    "SOY_CRUSH": {
        "label": "Soy Crush",
        "meaning": "Proxy: (Meal + Oil) / Beans",
        "legs": [
            {"name": "Soybeans", "symbol": "ZS=F", "px_mult": 5000,  "side": -1, "margin": 2200},
            {"name": "Soy Meal", "symbol": "ZM=F", "px_mult": 100,   "side": +1, "margin": 1800},
            {"name": "Soy Oil",  "symbol": "ZL=F", "px_mult": 60000, "side": +1, "margin": 1600},
        ],
        "calc": ratio_soy_crush,
    },
    "2S10S": {
        "label": "2s/10s (bps)",
        "meaning": "10-year minus 2-year U.S. yield, in basis points",
        "legs": [
            # For P/L we keep px_mult=1 (we display yield points only);
            # Margin approximated using ZT/ZN futures notionally.
            {"name": "2Y",  "symbol": "^UST2Y", "px_mult": 1, "side": -1, "margin": 500},
            {"name": "10Y", "symbol": "^TNX",   "px_mult": 1, "side": +1, "margin": 2500},
        ],
        "calc": ratio_2s10s_bps,
    },
    "CUSTOM": {
        "label": "Custom Ratio (X / Y)",
        "meaning": "Select any two products to create a custom ratio",
        "legs": [
            {"name": "Product X", "symbol": None, "px_mult": 1, "side": +1, "margin": 100},
            {"name": "Product Y", "symbol": None, "px_mult": 1, "side": -1, "margin": 100},
        ],
        "calc": None,  # Will be set dynamically
        "is_custom": True,
    },
}

# =========================================================
# Dash App
# =========================================================
app = Dash(__name__, suppress_callback_exceptions=True)

def serve_layout():
    return html.Div([
        dcc.Store(id="xy-store", storage_type="session"),
        dcc.Store(id="chart-toggle-store", data={"show": False}),
        
        html.H1("Multi-Ratio / Spread Dashboard", style={"textAlign": "center", "marginBottom": "16px"}),

        html.Div([
            html.Div([
                html.Label("Ratio / Spread", style={"fontWeight": "bold"}),
                dcc.Dropdown(
                    id="ratio-type",
                    options=[{"label": RATIOS[k]["label"], "value": k} for k in RATIOS],
                    value="CUSTOM",
                    clearable=False,
                    style={"width": "280px"}
                )
            ]),
        ], style={"display": "flex", "alignItems": "end", "justifyContent": "center", "gap": "12px"}),

        html.Div([
            html.Div([
                html.Label([
                    "Product X (Numerator):",
                    html.Span(" ℹ️", title="Numerator (X) - The product in the numerator of the ratio", 
                            style={"fontSize": "12px", "color": "#666", "marginLeft": "4px"})
                ], style={"fontWeight": "bold", "marginRight": "8px"}),
                dcc.Dropdown(
                    id="custom-product-x",
                    options=[],
                    value=None,
                    clearable=False,
                    style={"width": "300px", "display": "inline-block"}
                )
            ], style={"marginBottom": "8px"}),
            html.Div([
                html.Label([
                    "Product Y (Denominator):",
                    html.Span(" ℹ️", title="Denominator (Y) - The product in the denominator of the ratio",
                            style={"fontSize": "12px", "color": "#666", "marginLeft": "4px"})
                ], style={"fontWeight": "bold", "marginRight": "8px"}),
                dcc.Dropdown(
                    id="custom-product-y",
                    options=[],
                    value=None,
                    clearable=False,
                    style={"width": "300px", "display": "inline-block"}
                )
            ]),
            html.Div([
                html.Button("Swap X ↔ Y", id="swap-xy", n_clicks=0,
                           style={"marginTop": "8px", "padding": "6px 12px", "fontWeight": "bold",
                                 "backgroundColor": "#0074D9", "color": "white", "border": "none",
                                 "borderRadius": "4px", "cursor": "pointer", "marginRight": "16px"}),
                html.Button("Show Graph", id="graph-toggle-button", n_clicks=0,
                           style={"marginTop": "8px", "padding": "6px 12px", "fontWeight": "bold",
                                 "backgroundColor": "#28a745", "color": "white", "border": "none",
                                 "borderRadius": "4px", "cursor": "pointer"})
            ], style={"display": "flex", "justifyContent": "center", "alignItems": "center", "marginTop": "8px"}),
            html.Div(id="chart-container", style={"display": "none", "marginTop": "16px"})
        ], id="custom-product-selectors", style={"display": "none", "marginTop": "12px", "marginBottom": "12px", 
                                                  "flexDirection": "column", "alignItems": "center", "gap": "8px"}),

        html.Div(id="clarity-banner", style={"marginTop": "12px", "marginBottom": "12px"}),

        html.Hr(),

        html.Div(id="dashboard-output", style={
            "padding": "16px", "backgroundColor": "#f9f9f9", "borderRadius": "6px",
            "maxWidth": "880px", "margin": "0 auto"
        }),

        html.Hr(),

        html.Div([
            html.H2("Trade Calculator", style={"textAlign": "center", "marginBottom": "12px"}),

            html.Div([
                dcc.RadioItems(
                    id="size-type-selector",
                    options=[
                        {"label": "Position Size ($)", "value": "position"},
                        {"label": "TP Size ($)", "value": "tp"},
                        {"label": "SL Size ($)", "value": "sl"}
                    ],
                    value="position",
                    inline=True,
                    style={"display": "flex", "justifyContent": "space-around", "marginBottom": "8px", "width": "100%"}
                ),
                html.Div([
                    html.Div([
                        dcc.Input(id="position-size", type="number", value=100000, min=0, step=1000, 
                                 style={"width": "160px", "margin": "0 auto", "display": "block"})
                    ], id="position-size-container", style={"display": "inline-block", "width": "33%", "textAlign": "center"}),
                    
                    html.Div([
                        dcc.Input(id="tp-size", type="number", value=None, min=0, step=1000, 
                                 style={"width": "160px", "margin": "0 auto", "display": "block", "backgroundColor": "#e9ecef", "color": "#6c757d"})
                    ], id="tp-size-container", style={"display": "inline-block", "width": "33%", "textAlign": "center"}),
                    
                    html.Div([
                        dcc.Input(id="sl-size", type="number", value=None, min=0, step=1000, 
                                 style={"width": "160px", "margin": "0 auto", "display": "block", "backgroundColor": "#e9ecef", "color": "#6c757d"})
                    ], id="sl-size-container", style={"display": "inline-block", "width": "33%", "textAlign": "center"})
                ], style={"display": "flex", "justifyContent": "space-around", "width": "100%"})
            ], style={"marginBottom": "12px"}),

            html.Div([
                html.Label("Position Strategy", style={"fontWeight": "bold"}),
                dcc.RadioItems(
                    id="position-strategy",
                    options=[
                        {"label": "Default Long (follow sides)", "value": "DEFAULT_LONG"},
                        {"label": "Invert (flip sides)", "value": "INVERT"},
                    ],
                    value="DEFAULT_LONG",
                    inline=True
                )
            ], style={"marginBottom": "8px"}),

            html.Div([
                html.Label("Direction", style={"fontWeight": "bold"}),
                dcc.RadioItems(
                    id="direction",
                    options=[{"label": "Long Ratio/Spread", "value": "LONG"}, {"label": "Short Ratio/Spread", "value": "SHORT"}],
                    value="LONG",
                    inline=True
                )
            ], style={"marginBottom": "8px"}),

            html.Div([
                html.Label("Target (same units as 'Current Value')", style={"fontWeight": "bold", "marginRight": "8px"}),
                dcc.Input(id="target-metric", type="number", placeholder="e.g. 90 (or +50 if bps spread)"),
                html.Span("  or  "),
                html.Label("% Change", style={"fontWeight": "bold", "margin": "0 8px"}),
                dcc.Input(id="percent-change", type="number", placeholder="e.g. 5")
            ], style={"marginBottom": "8px"}),

            html.Div([
                html.Label("Stop-Loss (optional)", style={"fontWeight": "bold", "marginRight": "8px"}),
                dcc.Input(id="stop-metric", type="number", placeholder="e.g. 85 (or -25 bps)"),
                html.Span("  or  "),
                html.Label("% Change", style={"fontWeight": "bold", "margin": "0 8px"}),
                dcc.Input(id="stop-percent", type="number", placeholder="e.g. 3")
            ], style={"marginBottom": "12px"}),

            html.Div(id="leg-qty-controls", style={"display": "flex", "flexWrap": "wrap", "gap": "16px", "marginBottom": "12px"}),

            html.Button("Calculate", id="calc-button", n_clicks=0,
                        style={"backgroundColor": "#0074D9", "color": "white", "border": "none",
                               "padding": "10px 20px", "borderRadius": "4px", "cursor": "pointer", "fontWeight": "bold"}),

            html.Div(id="calc-output", style={"padding": "16px"})
        ], style={
            "padding": "16px", "border": "2px solid #0074D9", "borderRadius": "6px",
            "maxWidth": "980px", "margin": "0 auto 24px", "backgroundColor": "white"
        }),
    ])

app.layout = serve_layout

# =========================================================
# UI: Show/hide custom product selectors and update options
# Prevent same product in both dropdowns
# =========================================================
@app.callback(
    [Output("custom-product-selectors", "style"),
     Output("custom-product-x", "options"),
     Output("custom-product-y", "options")],
    [Input("ratio-type", "value"),
     Input("custom-product-x", "value"),
     Input("custom-product-y", "value")]
)
def update_custom_selectors(ratio_key, x_val, y_val):
    # Group products by category
    regular_products = []
    sector_products = []
    
    for name, info in sorted(PRODUCTS.items()):
        # Use sector_name for sectors, otherwise use category
        if info['category'] == "Sector":
            display_category = info.get('sector_name', 'Sector')
            option = {"label": f"{name} ({display_category})", "value": name}
            sector_products.append(option)
        else:
            option = {"label": f"{name} ({info['category']})", "value": name}
            regular_products.append(option)
    
    # Helper function to build options list with separator
    def build_options_list(exclude_value=None):
        options = []
        # Add regular products (excluding the one to exclude)
        for opt in regular_products:
            if opt["value"] != exclude_value:
                options.append(opt)
        
        # Add separator if we have both regular and sector products remaining
        if sector_products and (not exclude_value or exclude_value not in [p["value"] for p in regular_products]):
            has_sectors = any(opt["value"] != exclude_value for opt in sector_products)
            if options and has_sectors:
                options.append({
                    "label": "────────────────────────────────────",
                    "value": "__SEPARATOR__",
                    "disabled": True
                })
        
        # Add sector products (excluding the one to exclude)
        for opt in sector_products:
            if opt["value"] != exclude_value:
                options.append(opt)
        
        return options
    
    # Build filtered options
    x_options = build_options_list(exclude_value=y_val)
    y_options = build_options_list(exclude_value=x_val)
    
    # Build full options list for non-CUSTOM mode
    full_options = build_options_list(exclude_value=None)
    
    if ratio_key == "CUSTOM":
        return (
            {"display": "flex", "marginTop": "12px", "marginBottom": "12px", 
             "flexDirection": "column", "alignItems": "center", "gap": "8px"},
            x_options,
            y_options
        )
    return (
        {"display": "none", "marginTop": "12px", "marginBottom": "12px", 
         "flexDirection": "column", "alignItems": "center", "gap": "8px"},
        full_options,
        full_options
    )

# =========================================================
# Swap X and Y products
# =========================================================
@app.callback(
    [Output("custom-product-x", "value"),
     Output("custom-product-y", "value"),
     Output("xy-store", "data")],
    Input("swap-xy", "n_clicks"),
    [State("ratio-type", "value"),
     State("custom-product-x", "value"),
     State("custom-product-y", "value"),
     State("xy-store", "data")],
    prevent_initial_call=True
)
def swap_xy(n, ratio_key, x, y, store):
    if ratio_key != "CUSTOM":
        raise PreventUpdate
    if not x or not y:
        raise PreventUpdate
    store = store or {}
    store.update({"x": y, "y": x})
    return y, x, store

# =========================================================
# Restore X/Y from store on load
# =========================================================
@app.callback(
    [Output("custom-product-x", "value", allow_duplicate=True),
     Output("custom-product-y", "value", allow_duplicate=True)],
    [Input("ratio-type", "value"),
     Input("xy-store", "data")],
    prevent_initial_call=True
)
def restore_xy(ratio_key, store):
    if ratio_key != "CUSTOM" or not store:
        raise PreventUpdate
    return store.get("x"), store.get("y")

# =========================================================
# Clarity Banner: Show ratio interpretation
# =========================================================
@app.callback(
    Output("clarity-banner", "children"),
    [Input("ratio-type", "value"),
     Input("custom-product-x", "value"),
     Input("custom-product-y", "value"),
     Input("position-strategy", "value")]
)
def update_clarity_banner(ratio_key, custom_x, custom_y, pos_strategy):
    if ratio_key == "CUSTOM":
        if not custom_x or not custom_y:
            return html.Div()
        if custom_x == custom_y:
            return html.Div(
                "⚠️ X and Y must be different products.",
                style={"backgroundColor": "#ffebee", "color": "#c62828", "padding": "12px",
                       "borderRadius": "4px", "textAlign": "center", "fontWeight": "bold"}
            )
        x_name, y_name = custom_x, custom_y
    else:
        cfg = RATIOS[ratio_key]
        if len(cfg["legs"]) >= 2:
            x_name, y_name = cfg["legs"][0]["name"], cfg["legs"][1]["name"]
        else:
            return html.Div()
    
    is_inverted = (pos_strategy == "INVERT")
    interpretation = f"Short {x_name} / Long {y_name}" if is_inverted else f"Long {x_name} / Short {y_name}"
    
    return html.Div(
        [
            html.Strong(f"Current ratio = {x_name} / {y_name}"),
            html.Span(" • ", style={"margin": "0 8px"}),
            html.Span(f"Interpreted as {interpretation} by default.")
        ],
        style={
            "backgroundColor": "#e3f2fd",
            "color": "#1565c0",
            "padding": "12px",
            "borderRadius": "4px",
            "textAlign": "center",
            "fontWeight": "bold",
            "fontSize": "14px"
        }
    )

# =========================================================
# Chart: Toggle chart display and update button text
# =========================================================
@app.callback(
    [Output("chart-toggle-store", "data"),
     Output("graph-toggle-button", "children"),
     Output("graph-toggle-button", "style")],
    Input("graph-toggle-button", "n_clicks"),
    [State("chart-toggle-store", "data"),
     State("custom-product-x", "value"),
     State("custom-product-y", "value"),
     State("ratio-type", "value")],
    prevent_initial_call=True
)
def toggle_chart(n_clicks, store, custom_x, custom_y, ratio_key):
    store = store or {"show": False}
    current_state = store.get("show", False)
    new_state = not current_state
    
    # Only allow toggle if we have valid products
    if ratio_key != "CUSTOM" or not custom_x or not custom_y:
        raise PreventUpdate
    
    store["show"] = new_state
    
    # Update button text and color
    if new_state:
        button_text = "Hide Graph"
        button_color = "#dc3545"  # Red for hide
    else:
        button_text = "Show Graph"
        button_color = "#28a745"  # Green for show
    
    button_style = {
        "marginTop": "8px", "padding": "6px 12px", "fontWeight": "bold",
        "backgroundColor": button_color, "color": "white", "border": "none",
        "borderRadius": "4px", "cursor": "pointer"
    }
    
    return store, button_text, button_style

# =========================================================
# Chart: 30-day ratio history
# =========================================================
@app.callback(
    Output("chart-container", "children"),
    Output("chart-container", "style"),
    [Input("chart-toggle-store", "data"),
     Input("custom-product-x", "value"),
     Input("custom-product-y", "value"),
     Input("ratio-type", "value")]
)
def update_chart(chart_store, custom_x, custom_y, ratio_key):
    # Determine if chart should be shown
    show_chart = chart_store.get("show", False) if chart_store else False
    
    # Only show for custom ratios with both products selected
    if ratio_key != "CUSTOM" or not custom_x or not custom_y:
        return None, {"display": "none", "marginTop": "16px"}
    
    if not show_chart:
        return None, {"display": "none", "marginTop": "16px"}
    
    # Fetch 30-day history for both products
    symbol_x = PRODUCTS[custom_x]["symbol"]
    symbol_y = PRODUCTS[custom_y]["symbol"]
    
    hist_x = fetch_30day_history(symbol_x)
    hist_y = fetch_30day_history(symbol_y)
    
    if len(hist_x) == 0 or len(hist_y) == 0:
        return html.Div("Unable to fetch historical data for one or both products.", 
                       style={"color": "gray", "textAlign": "center", "padding": "16px"}), \
               {"display": "block", "marginTop": "16px"}
    
    # Align the two series by date index and calculate ratio
    # Find common dates
    common_dates = hist_x.index.intersection(hist_y.index)
    if len(common_dates) == 0:
        return html.Div("No overlapping dates found in historical data.", 
                       style={"color": "gray", "textAlign": "center", "padding": "16px"}), \
               {"display": "block", "marginTop": "16px"}
    
    # Calculate ratio for each date
    ratio_values = []
    ratio_dates = []
    for date in sorted(common_dates):
        x_val = hist_x[date]
        y_val = hist_y[date]
        if pd.notna(x_val) and pd.notna(y_val) and y_val != 0:
            ratio = x_val / y_val
            if math.isfinite(ratio):
                ratio_values.append(ratio)
                ratio_dates.append(date)
    
    if len(ratio_values) == 0:
        return html.Div("Unable to calculate ratio from historical data.", 
                       style={"color": "gray", "textAlign": "center", "padding": "16px"}), \
               {"display": "block", "marginTop": "16px"}
    
    # Create Plotly figure with single ratio line
    fig = go.Figure()
    
    fig.add_trace(go.Scatter(
        x=ratio_dates,
        y=ratio_values,
        mode='lines',
        name=f"{custom_x} / {custom_y}",
        line=dict(color='#0074D9', width=2),
        hovertemplate='Date: %{x}<br>Ratio: %{y:.4f}<extra></extra>'
    ))
    
    # Update layout
    fig.update_layout(
        title=f"30-Day Ratio History: {custom_x} / {custom_y}",
        xaxis_title="Date",
        yaxis_title="Ratio Value",
        hovermode='x unified',
        height=400,
        margin=dict(l=50, r=50, t=50, b=50),
        legend=dict(yanchor="top", y=0.99, xanchor="left", x=0.01),
        template="plotly_white"
    )
    
    return dcc.Graph(figure=fig, id="price-chart"), {"display": "block", "marginTop": "16px"}

# =========================================================
# Size Type Selector: Enable/disable inputs based on selection
# =========================================================
@app.callback(
    [Output("position-size", "value"),
     Output("position-size", "disabled"),
     Output("position-size", "style"),
     Output("tp-size", "value"),
     Output("tp-size", "disabled"),
     Output("tp-size", "style"),
     Output("sl-size", "value"),
     Output("sl-size", "disabled"),
     Output("sl-size", "style")],
    Input("size-type-selector", "value"),
    [State("position-size", "value"),
     State("tp-size", "value"),
     State("sl-size", "value")]
)
def update_size_inputs(selected_type, pos_val, tp_val, sl_val):
    # Input styles
    enabled_input_style = {"width": "160px", "margin": "0 auto", "display": "block"}
    disabled_input_style = {"width": "160px", "margin": "0 auto", "display": "block", "backgroundColor": "#e9ecef", "color": "#6c757d", "cursor": "not-allowed"}
    
    if selected_type == "position":
        # Position Size enabled, others disabled and cleared
        return (
            pos_val,  # position-size value
            False,  # position-size enabled
            enabled_input_style,  # position-size style
            None,  # tp-size value cleared
            True,  # tp-size disabled
            disabled_input_style,  # tp-size style
            None,  # sl-size value cleared
            True,  # sl-size disabled
            disabled_input_style  # sl-size style
        )
    elif selected_type == "tp":
        # TP Size enabled, others disabled and cleared
        return (
            None,  # position-size value cleared
            True,  # position-size disabled
            disabled_input_style,  # position-size style
            tp_val,  # tp-size value
            False,  # tp-size enabled
            enabled_input_style,  # tp-size style
            None,  # sl-size value cleared
            True,  # sl-size disabled
            disabled_input_style  # sl-size style
        )
    else:  # selected_type == "sl"
        # SL Size enabled, others disabled and cleared
        return (
            None,  # position-size value cleared
            True,  # position-size disabled
            disabled_input_style,  # position-size style
            None,  # tp-size value cleared
            True,  # tp-size disabled
            disabled_input_style,  # tp-size style
            sl_val,  # sl-size value
            False,  # sl-size enabled
            enabled_input_style  # sl-size style
        )

# =========================================================
# UI: per-leg qty editors (signed by default according to 'side')
# =========================================================
@app.callback(
    Output("leg-qty-controls", "children"),
    [Input("ratio-type", "value"),
     Input("custom-product-x", "value"),
     Input("custom-product-y", "value")]
)
def render_leg_qty_controls(ratio_key, custom_x, custom_y):
    if ratio_key == "CUSTOM":
        if not custom_x or not custom_y:
            return html.Div("Please select both Product X and Product Y", style={"color": "gray"})
        legs = RATIOS[ratio_key]["legs"].copy()
        # Update legs with selected products
        legs[0]["name"] = custom_x
        legs[1]["name"] = custom_y
        legs[0]["symbol"] = PRODUCTS[custom_x]["symbol"]
        legs[1]["symbol"] = PRODUCTS[custom_y]["symbol"]
        legs[0]["px_mult"] = PRODUCTS[custom_x]["px_mult"]
        legs[1]["px_mult"] = PRODUCTS[custom_y]["px_mult"]
        legs[0]["margin"] = PRODUCTS[custom_x]["margin"]
        legs[1]["margin"] = PRODUCTS[custom_y]["margin"]
    else:
        legs = RATIOS[ratio_key]["legs"]
    
    items = []
    for idx, leg in enumerate(legs):
        default_qty = 1 * (1 if leg["side"] > 0 else -1)
        items.append(html.Div([
            html.Label(f"{leg['name']} Qty ({'Buy' if leg['side']>0 else 'Sell'}):", style={"fontWeight": "bold", "display": "block"}),
            dcc.Input(id={"type": "leg-qty", "index": idx}, type="number", value=default_qty, step=1, style={"width": "120px"})
        ]))
    return items

# =========================================================
# Dashboard (prices, volumes, ratio value)
# =========================================================
@app.callback(
    Output("dashboard-output", "children"),
    [Input("ratio-type", "value"),
     Input("custom-product-x", "value"),
     Input("custom-product-y", "value")]
)
def update_dashboard(ratio_key, custom_x, custom_y):
    cfg = RATIOS[ratio_key]
    
    # Handle custom ratio
    if ratio_key == "CUSTOM":
        if not custom_x or not custom_y:
            return html.Div("Please select both Product X and Product Y to view dashboard.", 
                          style={"padding": "16px", "textAlign": "center", "color": "gray"})
        if custom_x == custom_y:
            return html.Div("X and Y must be different products.", 
                          style={"padding": "16px", "textAlign": "center", "color": "darkred", "fontWeight": "bold"})
        legs = [
            {"name": custom_x, "symbol": PRODUCTS[custom_x]["symbol"], "side": +1},
            {"name": custom_y, "symbol": PRODUCTS[custom_y]["symbol"], "side": -1}
        ]
        calc_func = lambda p: ratio_custom(p, custom_x, custom_y)
        meaning = f"{custom_x} divided by {custom_y}"
    else:
        legs = cfg["legs"]
        calc_func = cfg["calc"]
        meaning = cfg["meaning"]

    # Batch fetch prices and volumes
    symbols = tuple(leg["symbol"] for leg in legs if leg.get("symbol"))
    px_map, vol_map = _batch_fetch(symbols)
    
    prices = {}
    volumes = {}
    for leg in legs:
        sym = leg["symbol"]
        if sym:
            prices[leg["name"]] = px_map.get(sym, 0.0)
            volumes[leg["name"]] = vol_map.get(sym, "N/A")

    # Validate denominator
    if ratio_key == "CUSTOM" and prices.get(custom_y, 0) == 0:
        return html.Div([
            html.Div([html.Strong("Last Update:"), f" {datetime.datetime.now():%Y-%m-%d %H:%M:%S}"],
                     style={"marginBottom": "8px"}),
            html.Div("⚠️ Denominator price is zero or unavailable. Cannot calculate ratio.",
                    style={"color": "darkred", "fontWeight": "bold", "padding": "12px"})
        ])

    try:
        val = calc_func(prices)
    except Exception:
        val = float("nan")

    rows = []
    for leg in legs:
        nm, sym, side = leg["name"], leg["symbol"], leg.get("side", 0)
        if sym:
            badge_text = "Buy" if side > 0 else "Sell"
            badge_color = "#4caf50" if side > 0 else "#f44336"  # Green for Buy, Red for Sell
            rows.append(html.Div([
                html.Span(f"{nm} ("),
                html.Code(sym),
                html.Span("): "),
                html.Strong(f"{prices.get(nm, 0):,.4f}"),
                html.Span("  "),
                html.Span(badge_text, style={
                    "backgroundColor": badge_color,
                    "color": "white",
                    "padding": "2px 8px",
                    "borderRadius": "3px",
                    "fontSize": "11px",
                    "fontWeight": "bold",
                    "marginLeft": "4px"
                }),
                html.Span(f", Volume (Yday): {volumes.get(nm, 'N/A')}")
            ], style={"marginBottom": "4px"}))

    return html.Div([
        html.Div([html.Strong("Last Update:"), f" {datetime.datetime.now():%Y-%m-%d %H:%M:%S}"],
                 style={"marginBottom": "8px"}),
        html.Div(rows),
        html.Div([html.Strong("Meaning: "), meaning], style={"marginTop": "8px", "fontWeight": "bold"}),
        html.Div([html.Strong("Current Value: "),
                  f"{val:,.4f}" if math.isfinite(val) else "N/A"], style={"marginTop": "4px", "fontSize": "16px"})
    ])

# =========================================================
# Calculator & universal margin
# =========================================================
@app.callback(
    Output("calc-output", "children"),
    Input("calc-button", "n_clicks"),
    [
        State("ratio-type", "value"),
        State("custom-product-x", "value"),
        State("custom-product-y", "value"),
        State("position-strategy", "value"),
        State("direction", "value"),
        State("target-metric", "value"),
        State("percent-change", "value"),
        State("stop-metric", "value"),
        State("stop-percent", "value"),
        State({"type": "leg-qty", "index": ALL}, "value"),
        State("position-size", "value"),
        State("tp-size", "value"),
        State("sl-size", "value"),
        State("size-type-selector", "value"),
    ]
)
def calculate(n, ratio_key, custom_x, custom_y, pos_strategy, direction, tgt_abs, tgt_pct, sl_abs, sl_pct, qties_in, position_size, tp_size, sl_size, size_type):
    if n == 0:
        return html.P("Enter inputs and click Calculate.")

    # Validate TP/SL sizing requirements
    if size_type == "tp":
        if tp_size is None or tp_size <= 0:
            return html.P("TP Size must be greater than 0 when TP Size is selected.", 
                         style={"color": "red", "fontWeight": "bold"})
        if tgt_abs is None and tgt_pct is None:
            return html.P("Please set a Target (absolute or percentage) to calculate position size for TP.", 
                         style={"color": "red", "fontWeight": "bold"})
    elif size_type == "sl":
        if sl_size is None or sl_size <= 0:
            return html.P("SL Size must be greater than 0 when SL Size is selected.", 
                         style={"color": "red", "fontWeight": "bold"})
        if sl_abs is None and sl_pct is None:
            return html.P("Please set a Stop (absolute or percentage) to calculate position size for SL.", 
                         style={"color": "red", "fontWeight": "bold"})

    # Determine which size to use based on selection
    if size_type == "position":
        account_size = max(0, float(position_size or 0))
    elif size_type == "tp":
        account_size = max(0, float(tp_size or 0))  # Will be recalculated based on margin
    else:  # size_type == "sl"
        account_size = max(0, float(sl_size or 0))  # Will be recalculated based on margin
    
    # Input validation
    if tgt_pct is not None:
        tgt_pct = max(-100, min(100, float(tgt_pct)))
    if sl_pct is not None:
        sl_pct = max(-100, min(100, float(sl_pct)))

    # Handle custom ratio
    if ratio_key == "CUSTOM":
        if not custom_x or not custom_y:
            return html.P("Select two different products before calculating.", style={"color": "red", "fontWeight": "bold"})
        if custom_x == custom_y:
            return html.P("X and Y must be different products.", style={"color": "red", "fontWeight": "bold"})
        legs = [
            {"name": custom_x, "symbol": PRODUCTS[custom_x]["symbol"], 
             "px_mult": PRODUCTS[custom_x]["px_mult"], "side": +1, "margin": PRODUCTS[custom_x]["margin"]},
            {"name": custom_y, "symbol": PRODUCTS[custom_y]["symbol"],
             "px_mult": PRODUCTS[custom_y]["px_mult"], "side": -1, "margin": PRODUCTS[custom_y]["margin"]}
        ]
        calc_func = lambda p: ratio_custom(p, custom_x, custom_y)
    else:
        cfg = RATIOS[ratio_key]
        legs = cfg["legs"]
        calc_func = cfg["calc"]

    # Batch fetch prices
    symbols = tuple(leg["symbol"] for leg in legs if leg.get("symbol"))
    px_map, _ = _batch_fetch(symbols)
    prices = {leg["name"]: px_map.get(leg["symbol"], 0.0) for leg in legs}
    
    # Validate denominator for custom ratios
    if ratio_key == "CUSTOM" and prices.get(custom_y, 0) == 0:
        return html.P("Denominator price is zero or unavailable. Cannot calculate.", 
                     style={"color": "red", "fontWeight": "bold"})

    # Current metric
    try:
        current = calc_func(prices)
    except Exception:
        current = float("nan")

    # Determine signs (strategy invert + direction)
    base_signs = [1 if leg["side"] > 0 else -1 for leg in legs]
    if pos_strategy == "INVERT":
        base_signs = [-s for s in base_signs]
    if direction == "SHORT":
        base_signs = [-s for s in base_signs]

    # Resolve quantities: allow user to type any sign; if 0/None -> 0
    qties = []
    for i, leg in enumerate(legs):
        raw = qties_in[i] if i < len(qties_in) else 0
        try:
            raw = int(raw)
        except Exception:
            raw = 0
        # If user typed 0, leave 0; otherwise keep user sign
        if raw == 0:
            qties.append(0)
        else:
            qties.append(raw)

    # If all zeros, seed with 1/-1 defaults:
    if all(q == 0 for q in qties):
        qties = [base_signs[i] for i in range(len(legs))]

    # Target / Stop values
    def resolve_target(curr, pct, abs_val):
        if pct is not None:
            if pct <= 0:
                return None
            return curr * (1 + (pct/100 if direction == "LONG" else -pct/100))
        return abs_val

    target = resolve_target(current, tgt_pct, tgt_abs)
    stop   = resolve_target(current, sl_pct,  sl_abs)

    # Naive projection to map metric move into one "primary" leg for P/L illustration
    proj_tp = prices.copy()
    proj_sl = prices.copy()

    if math.isfinite(current) and target is not None:
        if ratio_key in ("GSR", "CORN_WHEAT", "WTI_BRENT") or ratio_key == "CUSTOM":
            # A/B = target -> hold B, solve A
            A, B = legs[0]["name"], legs[1]["name"]
            denom = prices[B]
            proj_tp[A] = target * denom if denom else prices[A]

        elif ratio_key == "CRACK_321":
            # (2*RB + HO)/(3*CL) = target -> hold CL & HO, solve RB
            CL = prices["Crude"]; HO = prices["Heating Oil"]
            proj_tp["Gasoline"] = ((target * 3 * CL) - HO) / 2 if CL else prices["Gasoline"]

        elif ratio_key == "SOY_CRUSH":
            # (Meal + Oil)/Beans = target -> hold Beans & Meal, solve Oil
            B = prices["Soybeans"]; M = prices["Soy Meal"]
            proj_tp["Soy Oil"] = target * B - M if B else prices["Soy Oil"]

        elif ratio_key == "2S10S":
            # 10y - 2y (bps) => adjust 10y keeping 2y
            two = prices["2Y"]
            proj_tp["10Y"] = (target / 100.0) + two

    if math.isfinite(current) and stop is not None:
        proj_sl = proj_tp.copy()
        if ratio_key in ("GSR", "CORN_WHEAT", "WTI_BRENT") or ratio_key == "CUSTOM":
            A, B = legs[0]["name"], legs[1]["name"]
            denom = prices[B]
            proj_sl[A] = stop * denom if denom else prices[A]
        elif ratio_key == "CRACK_321":
            CL = prices["Crude"]; HO = prices["Heating Oil"]
            proj_sl["Gasoline"] = ((stop * 3 * CL) - HO) / 2 if CL else prices["Gasoline"]
        elif ratio_key == "SOY_CRUSH":
            B = prices["Soybeans"]; M = prices["Soy Meal"]
            proj_sl["Soy Oil"] = stop * B - M if B else prices["Soy Oil"]
        elif ratio_key == "2S10S":
            two = prices["2Y"]; proj_sl["10Y"] = (stop / 100.0) + two

    # P/L calculator (linear what-if)
    def leg_pnl(px0, px1, qty, mult): return (px1 - px0) * qty * mult

    def total_pnl(now, new):
        total = 0.0
        for i, leg in enumerate(legs):
            qty = qties[i]
            if qty == 0: 
                continue
            total += leg_pnl(now[leg["name"]], new[leg["name"]], qty, leg["px_mult"])
        return total

    pnl_tp = total_pnl(prices, proj_tp) if target is not None else None
    pnl_sl = total_pnl(prices, proj_sl) if stop   is not None else None

    # Scale quantities based on TP Size or SL Size if selected
    scale_factor = 1.0
    scaled_qties = qties.copy()
    
    if size_type == "tp" and tp_size is not None and tp_size > 0:
        if pnl_tp is not None and abs(pnl_tp) > 1e-6:  # Avoid division by zero
            scale_factor = tp_size / pnl_tp
            scaled_qties = [int(round(q * scale_factor)) for q in qties]
            # Recalculate P/L with scaled quantities
            pnl_tp = total_pnl(prices, proj_tp)  # Will be recalculated below with scaled quantities
        else:
            return html.P("Cannot calculate position size for TP: Target P/L is zero or invalid. Please set a target first.", 
                         style={"color": "red", "fontWeight": "bold"})
    
    elif size_type == "sl" and sl_size is not None and sl_size > 0:
        if pnl_sl is not None and abs(pnl_sl) > 1e-6:  # Avoid division by zero
            # pnl_sl is negative for losses, so we need to scale to achieve -sl_size
            scale_factor = -sl_size / pnl_sl  # Negative because pnl_sl is negative
            scaled_qties = [int(round(q * scale_factor)) for q in qties]
            # Recalculate P/L with scaled quantities
            pnl_sl = total_pnl(prices, proj_sl)  # Will be recalculated below with scaled quantities
        else:
            return html.P("Cannot calculate position size for SL: Stop P/L is zero or invalid. Please set a stop first.", 
                         style={"color": "red", "fontWeight": "bold"})
    
    # Recalculate P/L with scaled quantities
    def total_pnl_scaled(now, new, qty_list):
        total = 0.0
        for i, leg in enumerate(legs):
            qty = qty_list[i]
            if qty == 0: 
                continue
            total += leg_pnl(now[leg["name"]], new[leg["name"]], qty, leg["px_mult"])
        return total
    
    pnl_tp_scaled = total_pnl_scaled(prices, proj_tp, scaled_qties) if target is not None else None
    pnl_sl_scaled = total_pnl_scaled(prices, proj_sl, scaled_qties) if stop is not None else None

    # Universal Margin (per-leg × qty) with spread offset - use scaled quantities
    per_leg_lines = []
    standalone = 0.0
    for i, leg in enumerate(legs):
        qty = abs(scaled_qties[i])
        leg_m = float(leg.get("margin", 0) or 0)
        need  = qty * leg_m
        standalone += need
        per_leg_lines.append(html.Li(f"{leg['name']}: |{qty}| × ${leg_m:,.0f} = ${need:,.0f}"))

    spread_margin = standalone * SPREAD_OFFSET if standalone > 0 else 0.0
    
    # For TP/SL sizing, calculate the implied position size from margin
    if size_type == "tp" or size_type == "sl":
        # Calculate implied account size from margin requirements
        implied_account_size = spread_margin / MARGIN_LIMIT_FRACTION if MARGIN_LIMIT_FRACTION > 0 else spread_margin
        account_size = implied_account_size
    
    limit = (account_size or 0) * MARGIN_LIMIT_FRACTION
    ok = spread_margin <= limit

    # 2-leg hedge sizing table (any 2-leg ratio)
    hedge_table = None
    if len(legs) == 2:
        A, B = legs[0], legs[1]
        pA, pB = prices[A["name"]], prices[B["name"]]
        mA, mB = A["px_mult"],     B["px_mult"]

        if pA > 0 and pB > 0 and mA > 0 and mB > 0:
            # dollar-neutral A per 1 B  =>  (mB * pB) / (mA * pA)
            ideal_A_per_1B = (mB * pB) / (mA * pA)
            # propose up to three integer combos under margin limit
            combos = []
            # Use scaled quantities as base if TP/SL sizing was used
            base_a, base_b = scaled_qties[0], scaled_qties[1]
            if base_a != 0 and base_b != 0:
                # Start from scaled quantities and explore nearby combos
                start_b = max(1, abs(base_b))
                range_b = range(max(1, start_b - 5), start_b + 6)
            else:
                range_b = range(1, 21)
            
            # assume B from range, compute required A=round(ideal*B)
            # use spread margin for capacity
            for b in range_b:
                a = max(1, round(ideal_A_per_1B * b))
                # standalone margin for |a|A + |b|B
                need = (abs(a) * A["margin"] + abs(b) * B["margin"])
                sprd = need * SPREAD_OFFSET
                if sprd <= limit:
                    # simple mismatch score
                    disc = abs(a/b - ideal_A_per_1B) / ideal_A_per_1B * 100
                    # Gross notional: |a| * pA * mA + |b| * pB * mB
                    gross_notional = abs(a) * pA * mA + abs(b) * pB * mB
                    combos.append((a, b, disc, need, sprd, gross_notional))
            combos = sorted(combos, key=lambda x: x[2])[:3]

            header = html.Tr([html.Th(x, style={"border":"1px solid #ccc","padding":"6px"})
                              for x in [f"{A['name']} Qty", f"{B['name']} Qty", "Disc %", "Stand Mg", "Spread Mg", "Gross Notional"]])
            rows = [html.Tr([
                        html.Td(str(a), style={"border":"1px solid #ccc","padding":"6px"}),
                        html.Td(str(b), style={"border":"1px solid #ccc","padding":"6px"}),
                        html.Td(f"{disc:,.2f}%", style={"border":"1px solid #ccc","padding":"6px"}),
                        html.Td(f"${need:,.0f}", style={"border":"1px solid #ccc","padding":"6px"}),
                        html.Td(f"${sprd:,.0f}", style={"border":"1px solid #ccc","padding":"6px"}),
                        html.Td(f"${gross_notional:,.0f}", style={"border":"1px solid #ccc","padding":"6px"}),
                    ]) for a,b,disc,need,sprd,gross_notional in combos]
            hedge_table = html.Div([
                html.H4("Closest Dollar-Neutral Combos Under Account", style={"marginTop":"12px"}),
                html.Table([header] + rows, style={"width":"100%","borderCollapse":"collapse","backgroundColor":"#fff"})
            ])

    # Output block
    out = [
        html.Div([html.Strong("Current Value: "), f"{current:,.4f}" if math.isfinite(current) else "N/A"]),
        html.Div([html.Strong("Target: "), f"{target:,.4f}" if (target is not None and math.isfinite(target)) else "N/A"]),
    ]
    
    # Show scaled P/L if TP/SL sizing was used
    if size_type == "tp" and pnl_tp_scaled is not None:
        out.append(html.Div([html.Strong("P/L (@ Target): "), f"${pnl_tp_scaled:,.0f}", 
                            html.Span(" (sized for TP)", style={"color": "green", "fontSize": "12px", "marginLeft": "8px"})]))
    elif size_type == "sl" and pnl_sl_scaled is not None:
        out.append(html.Div([html.Strong("P/L (@ Stop): "), f"${pnl_sl_scaled:,.0f}", 
                            html.Span(" (sized for SL)", style={"color": "orange", "fontSize": "12px", "marginLeft": "8px"})]))
    else:
        # Show both TP and SL if available (when using Position Size)
        if pnl_tp is not None:
            out.append(html.Div([html.Strong("P/L (@ Target): "), f"${pnl_tp:,.0f}"]))
        if pnl_sl is not None:
            out.append(html.Div([html.Strong("P/L (@ Stop): "), f"${pnl_sl:,.0f}"]))
    
    # Show sizing method and scaled quantities if applicable
    if size_type == "tp":
        out.append(html.Div([html.Strong("Sizing Method: "), "TP Size (Target Profit)", 
                            html.Span(f" - Position sized to achieve ${tp_size:,.0f} profit", 
                                     style={"color": "green", "fontSize": "12px", "marginLeft": "8px"})]))
        # Show scaled quantities
        qty_info = []
        for i, leg in enumerate(legs):
            qty_info.append(f"{leg['name']}: {scaled_qties[i]}")
        out.append(html.Div([html.Strong("Scaled Quantities: "), ", ".join(qty_info)], 
                          style={"marginTop": "4px", "color": "green", "fontWeight": "bold"}))
    elif size_type == "sl":
        out.append(html.Div([html.Strong("Sizing Method: "), "SL Size (Stop Loss)", 
                            html.Span(f" - Position sized to limit loss to ${sl_size:,.0f}", 
                                     style={"color": "orange", "fontSize": "12px", "marginLeft": "8px"})]))
        # Show scaled quantities
        qty_info = []
        for i, leg in enumerate(legs):
            qty_info.append(f"{leg['name']}: {scaled_qties[i]}")
        out.append(html.Div([html.Strong("Scaled Quantities: "), ", ".join(qty_info)], 
                          style={"marginTop": "4px", "color": "orange", "fontWeight": "bold"}))
    else:
        out.append(html.Div([html.Strong("Sizing Method: "), "Position Size"]))

    if hedge_table:
        out += [html.Hr(), hedge_table]

    out += [
        html.Hr(),
        html.H4("Margin Details"),
        html.P("Per-leg maintenance margin (approx):"),
        html.Ul(per_leg_lines),
        html.P(f"Standalone Margin (sum): ${standalone:,.0f}"),
        html.P(f"Spread Offset: {int(SPREAD_OFFSET*100)}%  →  Spread Margin: ${spread_margin:,.0f}"),
        html.P(f"Size: ${account_size:,.0f}  •  Limit (50%): ${limit:,.0f}"),
        html.P(("Status: Within limit" if ok else "Status: Exceeds limit"),
               style={"color": "green" if ok else "red", "fontWeight": "bold"})
    ]
    return html.Div(out)

# =========================================================
# Main
# =========================================================
if __name__ == "__main__":
    app.run(debug=True, port=8080)
