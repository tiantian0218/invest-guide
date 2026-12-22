"""行情数据：Yahoo 为主，失败时依次改用纳斯达克官网接口、新浪财经，最后用本地缓存的上一次成功数据。"""
import time
from tempfile import NamedTemporaryFile
from pathlib import Path

import pandas as pd
import requests

import invest

CACHE = invest.CACHE / "closes_cache.csv"
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
SINA = {"Referer": "https://finance.sina.com.cn", "User-Agent": "Mozilla/5.0"}


def _yahoo(tickers, period):
    try:
        d = invest.yf.download(tickers, period=period, auto_adjust=True, progress=False)["Close"]
    except Exception:
        return pd.DataFrame()
    if isinstance(d, pd.Series):
        d = d.to_frame(tickers[0])
    return _norm(d[[t for t in d if d[t].notna().any()]])


def _norm(d):
    """统一成不带时区的日期索引，否则 Yahoo / 纳斯达克 / 缓存的数据拼在一起会变成混合索引。"""
    idx = pd.to_datetime(d.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    d.index = idx.normalize()
    return d[~d.index.duplicated(keep="last")]


def expected_session(holidays=()):
    """最近一个已经收盘的美股交易日（美东日期）。收盘后 30 分钟内仍算前一个交易日。"""
    et = pd.Timestamp.now(tz="America/New_York")
    d = et.normalize().tz_localize(None)
    from decision_journal import calendar
    cal = calendar()
    if cal.days[0] < d <= cal.days[-1]:
        if et < cal.session_close(d.strftime("%F")) + pd.Timedelta(minutes=30):
            d -= pd.Timedelta(days=1)
        return cal.days[cal.days.searchsorted(d, side="right") - 1]
    if (et.hour, et.minute) < (16, 30):
        d -= pd.Timedelta(days=1)
    while d.weekday() >= 5 or d in holidays:
        d -= pd.Timedelta(days=1)
    return d


def _nasdaq(ticker, days):
    """纳斯达克官网的日线（未按分红调整，作备用足够）。指数类代码（^VIX 等）不支持。"""
    if ticker.startswith("^"):
        return None
    start = (pd.Timestamp.today() - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    for cls in ("etf", "stocks"):
        try:
            j = requests.get(f"https://api.nasdaq.com/api/quote/{ticker}/historical",
                             params={"assetclass": cls, "fromdate": start, "limit": 9999},
                             headers=UA, timeout=20).json()
            rows = ((j.get("data") or {}).get("tradesTable") or {}).get("rows") or []
        except Exception:
            rows = []
        if rows:
            s = pd.Series({pd.Timestamp(r["date"]): float(r["close"].replace("$", "").replace(",", "")) for r in rows})
            return _norm(s.sort_index().rename(ticker).to_frame())[ticker]
    return None


def _chart(ticker, period):
    try:
        response = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}",
                                params={"range": period, "interval": "1d"}, headers=UA, timeout=8)
        response.raise_for_status()
        data = response.json()["chart"]["result"][0]
        dates = pd.to_datetime(data["timestamp"], unit="s", utc=True).tz_convert("America/New_York")
        values = data["indicators"]["adjclose"][0]["adjclose"]
        return _norm(pd.DataFrame({ticker: values}, index=dates))[ticker].dropna()
    except (requests.RequestException, KeyError, IndexError, TypeError, ValueError):
        return None


def closes(tickers, period="2y", through=None, required=None):
    """返回 (日收盘价 DataFrame, 是否用了旧缓存)。"""
    tickers = sorted(set(tickers))
    days = {"2y": 730, "1y": 365, "6mo": 183}.get(period, 730)
    got = pd.DataFrame()
    for attempt in range(3):
        missing = [t for t in tickers if t not in got]
        if not missing:
            break
        d = _yahoo(missing, period)
        if len(d.columns):
            got = pd.concat([got, d], axis=1)
        if [t for t in tickers if t not in got]:
            time.sleep(3 * (attempt + 1))
    got = _norm(got).sort_index().dropna(how="all")
    if through is not None:
        got = got.loc[:through]
    newest = through if through is not None else got.index.max()
    required = set(tickers if required is None else required)
    old = pd.read_csv(CACHE, index_col=0, parse_dates=True) if CACHE.exists() else pd.DataFrame()
    used_cache = False
    for t in tickers:
        current = got[t].dropna() if t in got else pd.Series(dtype=float)
        if len(current) and (t not in required or current.index[-1] >= newest):
            continue
        extra = _chart(t, period if current.empty else "5d")
        if extra is not None and through is not None:
            extra = extra.loc[:through]
        if extra is None or extra.empty or (pd.notna(newest) and extra.index.max() < newest):
            backup = _nasdaq(t, days)
            if backup is not None:
                extra = backup if extra is None else extra.combine_first(backup)
        if extra is not None:
            current = current.combine_first(extra)
        if t in old and (current.empty or (pd.notna(newest) and current.index.max() < newest)):
            cached = old[t].dropna()
            if through is not None:
                cached = cached.loc[:through]
            if len(cached) and (current.empty or cached.index[-1] > current.index[-1]):
                current = current.combine_first(cached)
                used_cache = True
        if through is not None:
            current = current.loc[:through]
        if len(current):
            got = got.reindex(got.index.union(current.index))
            got[t] = current
    observed = {t: got[t].last_valid_index() for t in got if got[t].notna().any()}
    stale = used_cache or any(t not in observed or observed[t] < newest for t in required)
    if len(observed) and not stale:
        merged = got.combine_first(old) if len(old) else got
        with NamedTemporaryFile(mode="w", dir=CACHE.parent, delete=False) as tmp:
            merged.sort_index().loc[:expected_session()].to_csv(tmp)
        Path(tmp.name).replace(CACHE)
    filled = got.sort_index().ffill()
    filled.attrs["last_observed"] = observed
    filled.attrs["missing_dates"] = {t: frozenset(got.index[got[t].isna()]) for t in got}
    return filled, stale


def account_closes(tickers, day):
    """持仓对账只需两个收盘日，不用重新下载已齐全的收盘价。"""
    from decision_journal import calendar
    prev = calendar().session_offset(day, -1)
    if CACHE.exists() and time.time() - CACHE.stat().st_mtime < 900:
        try:
            old = pd.read_csv(CACHE, index_col=0, parse_dates=True)
            recent = old.reindex(index=[prev, day], columns=list(tickers))
            if (recent > 0).all().all():
                return recent
        except (OSError, ValueError):
            pass
    return closes(tickers, "6mo", through=day)[0]


def sina_quotes(tickers):
    """新浪财经美股实时价（含盘前盘后）：{代码: 价格}。"""
    try:
        txt = requests.get("https://hq.sinajs.cn/list=" + ",".join("gb_" + t.lower() for t in tickers),
                           headers=SINA, timeout=10).content.decode("gbk", "ignore")
    except Exception:
        return {}
    out = {}
    for line in txt.splitlines():
        if "=\"" in line and line.split("=\"")[1].strip("\";"):
            sym = line.split("hq_str_gb_")[1].split("=")[0].upper()
            out[sym] = float(line.split("=\"")[1].split(",")[1])
    return out


def report_fx(day):
    """按同一美股收盘日折算对账数据，避免网站刷新后和晨报使用不同的盘中汇率。"""
    try:
        rates = invest.yf.download(["HKD=X", "CNY=X"], period="1mo", progress=False)["Close"]
        row = _norm(rates).loc[pd.Timestamp(day)]
        if row["HKD=X"] > 0 and row["CNY=X"] > 0:
            return float(row["HKD=X"]), float(row["CNY=X"])
    except Exception:
        pass
    return None, None


def fx():
    """(美元兑港币, 美元兑人民币)。Yahoo 失败时用新浪。"""
    try:
        d = invest.yf.download(["HKD=X", "CNY=X"], period="7d", progress=False)["Close"].ffill().iloc[-1]
        if pd.notna(d.get("HKD=X")) and pd.notna(d.get("CNY=X")):
            return float(d["HKD=X"]), float(d["CNY=X"])
    except Exception:
        pass
    txt = requests.get("https://hq.sinajs.cn/list=fx_susdhkd,fx_susdcny", headers=SINA, timeout=10).content.decode("gbk", "ignore")
    vals = [float(line.split("=\"")[1].split(",")[1]) for line in txt.splitlines() if "=\"" in line]
    return vals[0], vals[1]
