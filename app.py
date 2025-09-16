# app.py
# Minimal FastAPI service to provide up-to-date stock data for a "Benjamin Graham" GPT
# MVP-friendly: no external cache, simple TTL in memory, B3 support via .SA

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta, timezone
import yfinance as yf

app = FastAPI(title="Graham Data API", version="1.0.0")

# Allow calls from ChatGPT and browsers
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ------------- Small TTL cache -------------
class TTLCache:
    def __init__(self):
        self._store: Dict[str, Dict[str, Any]] = {}

    def get(self, key: str):
        item = self._store.get(key)
        if not item:
            return None
        if item["expires_at"] < datetime.now(timezone.utc):
            self._store.pop(key, None)
            return None
        return item["value"]

    def set(self, key: str, value: Any, ttl_seconds: int):
        self._store[key] = {
            "value": value,
            "expires_at": datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds),
        }

cache = TTLCache()

def _to_b3(ticker: str) -> str:
    tk = (ticker or "").upper().strip()
    if not tk:
        return tk
    if tk.endswith(".SA"):
        return tk
    # Heuristic for B3 tickers like PETR4, VALE3, ITUB4, BOVA11
    if any(tk.endswith(suf) for suf in ("3","4","5","6","7","8","9","10","11")) and 4 <= len(tk) <= 6:
        return tk + ".SA"
    return tk

def _safe_last_close(tk: str) -> Optional[float]:
    # Try fast_info first, then fall back to recent history
    t = yf.Ticker(tk)
    try:
        fi = getattr(t, "fast_info", None)
        if fi and getattr(fi, "last_price", None) is not None:
            return float(fi.last_price)
    except Exception:
        pass
    # Fallback: last non-NaN close in recent days
    try:
        hist = t.history(period="5d", interval="1d")
        if not hist.empty and "Close" in hist.columns:
            closes = hist["Close"].dropna()
            if not closes.empty:
                return float(closes.iloc[-1])
    except Exception:
        pass
    return None

# ---------- Schemas ----------
class Quote(BaseModel):
    ticker: str
    price: float
    currency: Optional[str] = None
    as_of: Optional[str] = None

class Candle(BaseModel):
    datetime: str
    open: float
    high: float
    low: float
    close: float
    volume: float

class TimeSeries(BaseModel):
    ticker: str
    period: str
    interval: str
    data: List[Candle]

class Fundamentals(BaseModel):
    ticker: str
    pe: Optional[float] = None
    pb: Optional[float] = None
    dividendYield: Optional[float] = None
    marketCap: Optional[float] = None
    currency: Optional[str] = None
    updated: Optional[str] = None

class GrahamCheck(BaseModel):
    ticker: str
    ok_pe: Optional[bool] = None
    ok_pb: Optional[bool] = None
    rule_225: Optional[bool] = None
    score: int
    verdict: str
    details: Fundamentals

@app.get("/health")
def health():
    return {"ok": True, "service": "Graham Data API", "version": "1.0.0"}

@app.get("/quote", response_model=Quote)
def get_quote(ticker: str):
    tk = _to_b3(ticker)
    if not tk:
        raise HTTPException(status_code=400, detail="ticker required")
    cache_key = f"q:{tk}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    price = _safe_last_close(tk)
    if price is None:
        raise HTTPException(status_code=404, detail=f"price not found for {tk}")

    # Currency best-effort from fast_info
    currency = None
    try:
        fi = yf.Ticker(tk).fast_info
        currency = getattr(fi, "currency", None)
    except Exception:
        pass

    payload = {
        "ticker": tk,
        "price": price,
        "currency": currency or ("BRL" if tk.endswith(".SA") else None),
        "as_of": datetime.now(timezone.utc).isoformat(),
    }
    cache.set(cache_key, payload, ttl_seconds=20)
    return payload

@app.get("/timeseries", response_model=TimeSeries)
def timeseries(ticker: str, period: str = "1y", interval: str = "1d"):
    tk = _to_b3(ticker)
    if not tk:
        raise HTTPException(status_code=400, detail="ticker required")
    cache_key = f"ts:{tk}:{period}:{interval}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        t = yf.Ticker(tk)
        hist = t.history(period=period, interval=interval)
        if hist.empty:
            raise HTTPException(status_code=404, detail=f"no data for {tk}")
        records = []
        for idx, row in hist.iterrows():
            # Normalize datetime to ISO string
            dt = idx.to_pydatetime()
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            records.append({
                "datetime": dt.isoformat(),
                "open": float(row["Open"]),
                "high": float(row["High"]),
                "low": float(row["Low"]),
                "close": float(row["Close"]),
                "volume": float(row.get("Volume", 0.0)),
            })
        out = {"ticker": tk, "period": period, "interval": interval, "data": records}
        cache.set(cache_key, out, ttl_seconds=600)
        return out
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/fundamentals", response_model=Fundamentals)
def fundamentals(ticker: str):
    tk = _to_b3(ticker)
    if not tk:
        raise HTTPException(status_code=400, detail="ticker required")
    cache_key = f"f:{tk}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    t = yf.Ticker(tk)
    info = {}
    # yfinance changed over time; try both
    try:
        info = t.get_info()  # newer
    except Exception:
        info = getattr(t, "info", {})  # legacy

    out = {
        "ticker": tk,
        "pe": _try_float(info.get("trailingPE")),
        "pb": _try_float(info.get("priceToBook")),
        "dividendYield": _try_float(info.get("dividendYield")),
        "marketCap": _try_float(info.get("marketCap")),
        "currency": info.get("currency"),
        "updated": str(info.get("lastFiscalYearEnd") or ""),
    }
    cache.set(cache_key, out, ttl_seconds=1800)
    return out

def _try_float(v):
    try:
        if v is None:
            return None
        return float(v)
    except Exception:
        return None

def graham_rule(details: Fundamentals) -> GrahamCheck:
    pe = details.get("pe") if isinstance(details, dict) else details.pe
    pb = details.get("pb") if isinstance(details, dict) else details.pb
    ok_pe = (pe is not None and pe <= 15)
    ok_pb = (pb is not None and pb <= 1.5)
    rule_225 = (pe is not None and pb is not None and (pe * pb) <= 22.5)
    score = int(ok_pe) + int(ok_pb) + int(rule_225)
    verdict = "Possível acordo com Graham (simplificado)" if score >= 2 else "Fora dos critérios básicos"
    return GrahamCheck(ticker="", ok_pe=ok_pe, ok_pb=ok_pb, rule_225=rule_225, score=score, verdict=verdict, details=details)  # ticker set later

@app.get("/graham_check", response_model=GrahamCheck)
def graham_check(ticker: str):
    f = fundamentals(ticker)
    check = graham_rule(f)
    check.ticker = f["ticker"] if isinstance(f, dict) else f.ticker
    return check
