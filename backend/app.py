"""VM VIRA ALGO Yahoo Finance research scanner.

Yahoo Finance is an indicative third-party data source, not an exchange/broker feed.
This service is research-only and never places orders.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf
from fastapi import FastAPI, HTTPException, Query

IST = ZoneInfo("Asia/Kolkata")
app = FastAPI(title="VM VIRA ALGO Market Research API", version="0.1.0")
DEFAULT_SYMBOLS = [s.strip() for s in os.getenv("VIRA_SYMBOLS", "").split(",") if s.strip()]


def _normalise_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame is None or frame.empty:
        return pd.DataFrame()
    if isinstance(frame.columns, pd.MultiIndex):
        frame.columns = frame.columns.get_level_values(0)
    needed = ["Open", "High", "Low", "Close", "Volume"]
    if not set(needed).issubset(frame.columns):
        return pd.DataFrame()
    frame = frame[needed].copy().dropna(subset=["Open", "High", "Low", "Close"])
    idx = pd.to_datetime(frame.index)
    if idx.tz is None:
        idx = idx.tz_localize(IST)
    else:
        idx = idx.tz_convert(IST)
    frame.index = idx
    # Yahoo labels intraday bars by their start time. Exclude any bar not yet closed.
    cutoff = pd.Timestamp.now(tz=IST) - pd.Timedelta(minutes=5)
    return frame.loc[frame.index + pd.Timedelta(minutes=5) <= cutoff]


def _indicators(frame: pd.DataFrame) -> pd.DataFrame:
    d = frame.copy()
    close, high, low = d["Close"], d["High"], d["Low"]
    d["EMA20"] = close.ewm(span=20, adjust=False).mean()
    d["EMA200"] = close.ewm(span=200, adjust=False).mean()
    prev_close = close.shift(1)
    tr = pd.concat([(high-low), (high-prev_close).abs(), (low-prev_close).abs()], axis=1).max(axis=1)
    d["ATR14"] = tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    up, down = high.diff(), -low.diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)
    atr = d["ATR14"]
    plus_di = 100 * plus_dm.ewm(alpha=1/14, adjust=False, min_periods=14).mean() / atr
    minus_di = 100 * minus_dm.ewm(alpha=1/14, adjust=False, min_periods=14).mean() / atr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, pd.NA)
    d["PLUS_DI"] = plus_di
    d["MINUS_DI"] = minus_di
    d["ADX14"] = dx.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    return d


def scan_symbol(symbol: str) -> dict:
    ticker = symbol.strip().upper()
    if not ticker:
        return {"symbol": symbol, "status": "rejected", "reason": "Empty symbol"}
    try:
        raw = yf.download(ticker, period="60d", interval="5m", auto_adjust=True,
                          progress=False, threads=False)
        candles = _normalise_frame(raw)
        if candles.empty:
            return {"symbol": ticker, "status": "unavailable", "reason": "No completed 5-minute candles returned"}
        if len(candles) < 220:
            return {"symbol": ticker, "status": "insufficient_history",
                    "candles": len(candles), "required": 220}
        d = _indicators(candles).dropna()
        if len(d) < 2:
            return {"symbol": ticker, "status": "insufficient_history", "reason": "Indicators not ready"}
        prev, last = d.iloc[-2], d.iloc[-1]
        bull_cross = prev.EMA20 <= prev.EMA200 and last.EMA20 > last.EMA200
        bear_cross = prev.EMA20 >= prev.EMA200 and last.EMA20 < last.EMA200
        direction = None
        if bull_cross and last.ADX14 > 25 and last.PLUS_DI > last.MINUS_DI:
            direction = "BULLISH"
        elif bear_cross and last.ADX14 > 25 and last.MINUS_DI > last.PLUS_DI:
            direction = "BEARISH"
        result = {
            "symbol": ticker, "status": "evaluated", "signal": direction,
            "candle_time_ist": d.index[-1].isoformat(),
            "source": "Yahoo Finance", "timeframe": "5m",
            "close": round(float(last.Close), 2),
            "ema20": round(float(last.EMA20), 4),
            "ema200": round(float(last.EMA200), 4),
            "adx14": round(float(last.ADX14), 2),
            "plus_di": round(float(last.PLUS_DI), 2),
            "minus_di": round(float(last.MINUS_DI), 2),
        }
        if direction:
            # These are rule-derived research levels, not broker quotes or guaranteed fills.
            entry = float(last.Close)
            risk = float(last.ATR14)
            if risk > 0:
                stop = entry - risk if direction == "BULLISH" else entry + risk
                result.update({
                    "entry_reference": round(entry, 2),
                    "stop_loss_reference": round(stop, 2),
                    "target_1_reference": round(entry + (2*risk if direction == "BULLISH" else -2*risk), 2),
                    "target_method": "2 x ATR(14) from completed candle close",
                    "risk_method": "1 x ATR(14) from completed candle close",
                })
        return result
    except Exception as exc:
        return {"symbol": ticker, "status": "error", "reason": str(exc)[:240]}


@app.get("/health")
def health():
    return {"status": "ok", "service": "VM VIRA ALGO", "data_source": "Yahoo Finance",
            "mode": "research_only", "orders_enabled": False}


@app.get("/scan")
def scan(symbols: list[str] = Query(default=None, description="Yahoo tickers, e.g. RELIANCE.NS")):
    requested = symbols or DEFAULT_SYMBOLS
    if not requested:
        raise HTTPException(status_code=400,
            detail="No symbols configured. Set VIRA_SYMBOLS or pass repeated symbols query parameters.")
    if len(requested) > 500:
        raise HTTPException(status_code=400, detail="Maximum 500 symbols per request.")
    results = [scan_symbol(s) for s in requested]
    return {
        "source": "Yahoo Finance (indicative; not exchange-verified)",
        "timeframe": "5m", "generated_at_ist": datetime.now(IST).isoformat(),
        "universe_count": len(requested),
        "bullish": [r for r in results if r.get("signal") == "BULLISH"],
        "bearish": [r for r in results if r.get("signal") == "BEARISH"],
        "other": [r for r in results if r.get("signal") not in ("BULLISH", "BEARISH")],
        "note": "Signals use completed candles only. Yahoo availability, symbol coverage and timestamps must be checked before use."
    }
