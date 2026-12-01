"""Account-scoped decisions and matched-capital, daily close-to-close valuation."""
from collections import defaultdict
from functools import lru_cache
import json
import math
from pathlib import Path
import re

import pandas as pd
import requests

KEY = "decision_journal"
SIDES = {"buy": "买入", "sell": "卖出", "hold": "持有 / 观察"}
CHOICES = ["继续持有", "保留现金", "买入或加仓", "卖出或减仓", "换买其他股票"]


def utc():
    return pd.Timestamp.now(tz="UTC").isoformat(timespec="seconds")


def today():
    return pd.Timestamp.now(tz="America/New_York").date().isoformat()


class NYSECalendar:
    def __init__(self):
        path = Path(__file__).resolve().parent / "public" / "nyse_calendar.json"
        self.rules = json.loads(path.read_text())
        self.days = pd.bdate_range(self.rules["start"], self.rules["end"]).difference(pd.to_datetime(self.rules["closed"]))

    def position(self, day):
        date = pd.Timestamp(day)
        if not pd.Timestamp(self.rules["start"]) <= date <= self.days[-1]:
            raise ValueError("该日期超出已核对的美股交易日历。")
        return self.days.searchsorted(date)

    def date_to_session(self, day):
        return self.days[self.position(day)]

    def session_offset(self, day, count):
        pos = self.position(day) + count
        if pos >= len(self.days):
            raise ValueError("复盘日超出已核对的美股交易日历。")
        return self.days[pos]

    def sessions_in_range(self, start, end):
        return self.days[self.position(start):self.position(end)+1]

    def session_open(self, day):
        clock = self.rules["special_open"].get(day, "09:30")
        return pd.Timestamp(f"{day} {clock}", tz="America/New_York").tz_convert("UTC")

    def session_close(self, day):
        clock = self.rules["special_close"].get(day, "16:00")
        return pd.Timestamp(f"{day} {clock}", tz="America/New_York").tz_convert("UTC")


@lru_cache(1)
def calendar():
    return NYSECalendar()


def session(date):
    return calendar().date_to_session(pd.Timestamp(date)).strftime("%F")


def effective_day(day, stamp=None):
    if stamp:
        et = pd.Timestamp(stamp).tz_convert("America/New_York")
        day = et.strftime("%F")
        if session(day) == day and et >= calendar().session_close(day):
            day = (et + pd.Timedelta(days=1)).strftime("%F")
    return session(day)


def default_due(day):
    return calendar().session_offset(session(day), 21).strftime("%F")


def journal(payload):
    return payload.setdefault(KEY, {"cases": {}})


def shares_before(trades, ticker, day):
    held, opened = 0., None
    for t in sorted(trades, key=lambda x: (str(x["date"]), x.get("id", 0))):
        if t["ticker"] != ticker or str(t["date"]) >= day:
            continue
        if held <= 1e-8 and float(t["shares"]) > 0:
            opened = str(t["date"])
        held += float(t["shares"])
        if held <= 1e-8:
            opened = None
    return max(0., held), opened


def instrument(text):
    value = text.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,12}", value):
        raise ValueError("请填美股代码。")
    return value


def make_signal(trades, ticker, day, side, qty, price, why, advice, purpose="", stamp=None, limit=False):
    ticker = instrument(ticker)
    first = effective_day(day, stamp)
    held, opened = shares_before(trades, ticker, first)
    if side == "sell" and not opened:
        intraday_buys = sum(float(t["shares"]) for t in trades if t["ticker"] == ticker and
                            str(t["date"]) == first and float(t["shares"]) > 0)
        if intraday_buys >= qty > 0:
            held, opened = float(qty), first
    # Recurring contributions and weekly rewards can be different decisions in the same holding.
    if side == "buy" and purpose in ("奖赏", "定投"):
        episode = (pd.Timestamp(first).to_period("W-SUN").start_time.strftime("%F") if purpose == "奖赏" else first)
        episode = purpose + episode
    else:
        last_exit = max((str(t["date"]) for t in trades if t["ticker"] == ticker and
                         str(t["date"]) < first and float(t["shares"]) < 0), default="初始")
        episode = opened or "空仓" + last_exit
    return {"id": f"{ticker}|{episode}|{side}", "ticker": ticker, "day": day,
            "start": first, "stamp": stamp, "advice": advice, "why": why, "side": side,
            "qty": float(qty), "price": float(price or 0), "limit": bool(limit),
            "held": held, "episode": opened, "purpose": purpose, "days": [day]}


def merge_signal(cases, signal):
    original = cases.setdefault(signal["id"], signal.copy())
    original["days"] = sorted(set(original["days"]) | set(signal["days"]))
    changes = original.setdefault("reminders", {})
    if "reminders" in signal:
        changes.update(signal["reminders"])
    else:
        changes.setdefault(signal.get("stamp") or signal["day"],
                           [signal["advice"], signal["why"]])
    versions = original.setdefault("basis_history", {})
    if "basis_history" in signal:
        versions.update(signal["basis_history"])
    else:
        versions.setdefault(signal.get("stamp") or signal["day"], {
            k:signal[k] for k in ("day","start","stamp","advice","why","side","qty","price","limit","held")})
    return original


def terms(case, choice, reason, due, shares, cash, fee=0., alt="", stamp=None):
    due = session(due)
    if due < case["start"]:
        raise ValueError("复盘日不能早于首次可执行日。")
    if not all(math.isfinite(x) and x >= 0 for x in (shares, cash, fee)) or shares + cash <= 0:
        raise ValueError("两条路径需要同一笔正数起始资金或持股。")
    if shares > case["held"] + 1e-7:
        raise ValueError("起始股数超过该交易日前账本的已有持股，请先核对成交记录。")
    if case["side"] == "sell" and (case["qty"] <= 0 or shares < case["qty"]):
        raise ValueError("这条卖出建议需要足够的起始持股。")
    if case["side"] == "buy" and (cash <= 0 or case["qty"] <= 0):
        raise ValueError("请给买入建议分配现金和股数。")
    if choice not in CHOICES:
        raise ValueError("请选择实际做法。")
    alt = instrument(alt) if alt else ""
    if (choice == "换买其他股票" and not alt) or alt == case["ticker"]:
        raise ValueError("请填写换买股票的其他代码。")
    when = stamp or utc()
    return dict(choice=choice, reason=reason.strip(), due=due, shares=shares, cash=cash,
                fee=fee, alt=alt, recorded_at=when)


def related_fills(case, trades, through=None, all_rows=False):
    spec = case["plan"]
    case = {**case, **spec.get("basis", {})}
    end = min(through or spec["due"], spec["due"])
    assets = {case["ticker"], spec["alt"]}
    rows = sorted([{"date": str(t["date"]), "ticker": t["ticker"], "shares": float(t["shares"]),
                    "price": float(t["price_usd"]), "fee": float(t["fee_usd"] or 0), "id": t.get("id"),
                    "provisional": "暂记" in str(t.get("note", "")) or "待" in str(t.get("note", ""))}
                   for t in trades if t["ticker"] in assets and case["start"] <= str(t["date"]) <= end],
                  key=lambda r: (r["date"], r["id"] or 0))
    remaining = case["held"]
    exited = False
    scoped = []
    for r in rows:
        if r["ticker"] == case["ticker"]:
            if exited:
                continue
            remaining += r["shares"]
            exited = remaining <= 1e-8 and r["shares"] < 0
        scoped.append(r)
    return scoped if all_rows else [r for r in scoped if r["id"] not in case.get("omit", [])]


def prices_for(tickers, start, end):
    et = "America/New_York"
    params = {"period1": int(pd.Timestamp(start,tz=et).timestamp()),
              "period2": int((pd.Timestamp(max(today(),end),tz=et)+pd.DateOffset(days=1)).timestamp()),
              "interval":"1d","events":"splits"}
    frames = {}
    for t in sorted(set(tickers) - {""}):
        for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
            try:
                response = requests.get(f"https://{host}/v8/finance/chart/{instrument(t)}", params=params,
                                        headers={"User-Agent":"Mozilla/5.0"},timeout=10)
                response.raise_for_status()
                item = response.json()["chart"]["result"][0]
                dates = pd.to_datetime(item["timestamp"], unit="s", utc=True).tz_convert(et).tz_localize(None).normalize()
                frame = pd.DataFrame({"Close":item["indicators"]["quote"][0]["close"],"Stock Splits":0.},index=dates)
                for split in (item.get("events") or {}).get("splits",{}).values():
                    date = pd.Timestamp(split["date"],unit="s",tz="UTC").tz_convert(et).tz_localize(None).normalize()
                    frame.loc[date,"Stock Splits"] = 1.
                if frame.loc[frame.index > pd.Timestamp(end),"Stock Splits"].ne(0).any():
                    raise ValueError("截止日之后拆并股，历史价口径待核")
                if frame.Close.notna().any():
                    frames[t] = frame.loc[:end]
                    break
            except (requests.RequestException, KeyError, IndexError, TypeError, ValueError):
                continue
    return frames


def settle(case, trades, market, now=None):
    """Both sleeves start with the same stock and cash. Refuse incomplete or unfundable paths."""
    spec = case["plan"]
    case = {**case, **spec.get("basis", {})}
    start, end = case["start"], spec["due"]
    now = pd.Timestamp(now or utc())
    if now < calendar().session_close(end) + pd.Timedelta(minutes=30):
        raise ValueError("等待复盘日收盘行情。")
    dates = calendar().sessions_in_range(start, end).tz_localize(None)
    ticker = case["ticker"]
    fills = related_fills(case, trades)
    if case.get("stamp"):
        stamp = pd.Timestamp(case["stamp"])
        ambiguous = [f for f in fills if f["date"] == start and f["id"] not in case.get("after_signal", [])]
        if ambiguous and calendar().session_open(start) <= stamp < calendar().session_close(start):
            raise ValueError("首日有成交只有日期，请先核对它是否在盘中信号之后。")
    symbols = {ticker} | {f["ticker"] for f in fills}
    frames = {}
    for t in symbols:
        if t not in market:
            raise ValueError(f"{t} 的行情待补。")
        frame = market[t].reindex(dates)
        if not all(math.isfinite(v) and v > 0 for v in frame.Close):
            raise ValueError(f"{t} 有交易日缺少收盘价。")
        if "Stock Splits" in frame and frame["Stock Splits"].fillna(0).ne(0).any():
            raise ValueError(f"{t} 区间内发生拆并股，需核对股数口径。")
        frames[t] = frame
    if any(f["date"] not in {d.strftime("%F") for d in dates} for f in fills):
        raise ValueError("成交日期与交易日历不符，需核对账本。")
    first = frames[ticker].iloc[0].Close
    initial = spec["cash"] + spec["shares"] * first
    if initial <= 0:
        raise ValueError("起始资金为零。")
    choice = spec["choice"]
    if choice in ("买入或加仓", "卖出或减仓", "换买其他股票"):
        target = spec["alt"] if choice == "换买其他股票" else ticker
        sign = -1 if choice == "卖出或减仓" else 1
        if not any(f["ticker"] == target and sign*f["shares"] > 0 for f in fills):
            raise ValueError("实际操作的成交单尚未入账。")

    model_cash = actual_cash = spec["cash"]
    model_qty = spec["shares"]
    holdings = defaultdict(float, {ticker: spec["shares"]})
    fills_by_date = defaultdict(list)
    for f in fills:
        fills_by_date[f["date"]].append(f)
    side, qty = case["side"], case["qty"]
    order = "持仓与现金维持起点"
    if side in ("buy", "sell"):
        executable = not case["limit"] or (first <= case["price"] if side == "buy" else first >= case["price"])
        if executable:
            delta = qty if side == "buy" else -qty
            model_cash -= delta * first + spec["fee"]
            model_qty += delta
            if model_cash < -1e-6 or model_qty < -1e-6:
                order = "资金或持股不足，建议单未执行"
                model_cash, model_qty = spec["cash"], spec["shares"]
            else:
                order = f"{SIDES[side]} {qty:g} 股，模拟成交价 ${first:.2f}"
        else:
            order = "首个收盘价不满足限价，建议单失效"
    curve = []
    peaks = [initial, initial]
    drawdown = [0., 0.]
    for d in dates:
        day = d.strftime("%F")
        for f in fills_by_date[day]:
            actual_cash -= f["shares"] * f["price"] + f["fee"]
            holdings[f["ticker"]] += f["shares"]
            if actual_cash < -1e-6 or holdings[f["ticker"]] < -1e-6:
                raise ValueError(f"{day} 的实际成交超过本笔起始资金或持股，无法按约定本金比较。")
        nav = [actual_cash + sum(q * frames[t].loc[d,"Close"] for t,q in holdings.items()),
               model_cash + model_qty * frames[ticker].loc[d,"Close"]]
        curve.append([day, *map(float,nav)])
        for i, value in enumerate(nav):
            peaks[i] = max(peaks[i], value)
            drawdown[i] = max(drawdown[i], 1 - value/peaks[i])
    return {"initial": float(initial), "order": order, "fills": fills, "curve": curve,
            "actual": float(nav[0]-initial), "model": float(nav[1]-initial), "drawdowns": list(map(float,drawdown)),
            "settled_at": now.isoformat()}


def close_case(s, case, trades, market=None, revised=False):
    spec = case["plan"]
    if pd.Timestamp.now(tz="UTC") < calendar().session_close(spec["due"]) + pd.Timedelta(minutes=30):
        raise ValueError("等待到期收盘。")
    if market is None:
        market = prices_for([case["ticker"], spec["alt"]], spec.get("basis",case)["start"], spec["due"])
    result = settle(case, trades, market)
    def save(p):
        live = journal(p)["cases"][case["id"]]
        if live.get("plan") != spec:
            raise ValueError("记录已更新，请刷新。")
        if any(live.get(key) != case.get(key) for key in ("omit","after_signal")):
            raise ValueError("关联成交已更新，请刷新。")
        if live.get("result"):
            if not revised or live["result"] != case.get("result"):
                return
            live.setdefault("prior_results", []).append(live["result"])
        live["result"] = result
        live.pop("pending_reason", None)
    s.edit_paper(save)
