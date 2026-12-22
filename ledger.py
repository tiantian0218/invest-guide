"""由入金 + 交易记录算持仓、现金和盈亏。网站“我的账户”页使用，不依赖任何本机文件。"""
from decimal import Decimal, ROUND_HALF_UP

import pandas as pd

DEP_COLS = ["date", "cny", "usd", "note"]
TRADE_COLS = ["date", "ticker", "shares", "price_usd", "fee_usd", "note"]


def frames(deposits, trades):
    dep = pd.DataFrame(deposits, columns=["id"] + DEP_COLS) if len(deposits) else pd.DataFrame(columns=["id"] + DEP_COLS)
    tr = pd.DataFrame(trades, columns=["id"] + TRADE_COLS) if len(trades) else pd.DataFrame(columns=["id"] + TRADE_COLS)
    for c in ("cny", "usd"):
        dep[c] = pd.to_numeric(dep[c]).astype(float)
    for c in ("shares", "price_usd", "fee_usd"):
        tr[c] = pd.to_numeric(tr[c]).astype(float)
    tr["ticker"] = tr["ticker"].astype(str).str.upper()
    return dep, tr


def trade_version(trades):
    """成交修订后让旧信号失效，忽略设备相关字段和文字备注。"""
    from hashlib import sha256
    _, tr = frames([], trades)
    fields = ("date", "ticker", "shares", "price_usd", "fee_usd")
    values = sorted(tuple(row) for row in tr[list(fields)].itertuples(index=False, name=None))
    return sha256(repr(values).encode()).hexdigest()


def pending(trades):
    return trades["note"].fillna("").astype(str).str.contains("暂记|待核|待结单|待成交|待月结")


def fee_only(trades):
    return pending(trades) & trades["note"].fillna("").str.contains("汇丰原信已核价量", regex=False)


def import_summary(info, now=None):
    """仅显示收件状态，不将无新增、收取失败和未核费用混为一谈。"""
    if not info:
        return False, ""
    now = pd.Timestamp.now(tz="Asia/Shanghai") if now is None else now
    last = pd.to_datetime(info.get("last"), utc=True, errors="coerce")
    ok = info.get("status") == "已核对"
    if pd.isna(last):
        return True, "汇丰成交邮件还没有成功核对记录。请检查 Mac 和 Outlook 登录。"
    last = last.tz_convert("Asia/Shanghai")
    stale = last.date() < now.date() and (now.hour >= 9 or now - last > pd.Timedelta(hours=26))
    review = int(info.get("review", 0))
    summary = f"汇丰成交邮件上次核对 {last:%m-%d %H:%M}（北京时间），检查 {int(info.get('count', 0))} 封，新增 {int(info.get('added', 0))} 笔。"
    if not ok:
        summary += "本次未完成，请检查 Outlook 登录和下载。"
    elif stale:
        summary += "今天尚未完成核对，请检查 Mac 和 Outlook。"
    if review:
        summary += f"本机有 {review} 份文件待核对。"
    return (not ok or stale or review > 0), summary


def performance(deposits, trades, prices, usdcny=None, usdhkd=None):
    """网站和日报共用一份移动平均成本账。成交按交易日排序，同日保留记账顺序。"""
    dep, tr = frames(deposits, trades)
    rows, sales, invalid = [], [], []
    for ticker, group in tr.groupby("ticker"):
        shares = cost = 0.0
        for r in group.sort_values("date", kind="stable").itertuples():
            qty, price, fee = r.shares, r.price_usd, r.fee_usd
            if qty > 0:
                cost += qty * price + fee
            elif qty < 0:
                if -qty > shares + 1e-9:
                    invalid.append(ticker)
                    break
                sold_cost = cost * (-qty / shares)
                sales.append({"date": str(r.date)[:10], "ticker": ticker, "shares": -qty,
                              "realized": -qty * price - fee - sold_cost})
                cost -= sold_cost
            shares += qty
            if abs(shares) < 1e-9:
                shares = cost = 0.0
        if not shares or ticker in invalid:
            continue
        px = prices.get(ticker)
        if pd.isna(px) or px <= 0:
            px = None
        value = shares * px if px is not None else None
        rows.append({"代码": ticker, "股数": shares, "平均成本": cost / shares, "现价": px,
                     "成本": cost, "市值": value, "盈亏": value - cost if value is not None else None,
                     "盈亏%": value / cost - 1 if value is not None and cost else None})
    hold = pd.DataFrame(rows, columns=["代码", "股数", "平均成本", "现价", "成本", "市值", "盈亏", "盈亏%"])
    spent = float((tr["shares"] * tr["price_usd"] + tr["fee_usd"]).sum())
    in_usd, in_cny = float(dep["usd"].sum()), float(dep["cny"].sum())
    cash = in_usd - spent
    missing = [r["代码"] for r in rows if r["现价"] is None]
    mv = None if missing or invalid else sum(r["市值"] for r in rows)
    cost = sum(r["成本"] for r in rows)
    total = mv + cash if mv is not None else None
    unrealized = mv - cost if mv is not None else None
    realized = None if invalid else sum(r["realized"] for r in sales)
    stock = realized + unrealized if unrealized is not None else None
    cny = total * usdcny - in_cny if total is not None and usdcny and in_cny > 0 else None
    provisional = pending(tr).sum()
    return hold, dict(mv=mv, cost=cost, cash=cash, total=total, in_usd=in_usd, in_cny=in_cny,
                      realized=realized, unrealized=unrealized, stock=stock, cny=cny,
                      fx=in_usd * usdcny - in_cny if usdcny and in_cny > 0 else None,
                      usdcny=usdcny, usdhkd=usdhkd, missing=missing, invalid=invalid, sales=sales,
                      provisional=int(provisional), fee_only=int(fee_only(tr).sum()), latest=str(tr.date.max())[:10] if len(tr) else None)


def report(deposits, trades, closes, day, usdcny=None, usdhkd=None):
    """只用指定交易日的真实收盘价。保留已清仓标的的当日损益。"""
    from decision_journal import calendar

    day = pd.Timestamp(day)
    prev = calendar().session_offset(day, -1)
    observed = closes.attrs.get("last_observed", {})
    prices = {}
    if day in closes.index:
        prices = {t: closes.at[day, t] for t in closes if observed.get(t, day) >= day}
    pos, sm = performance(deposits, trades, prices, usdcny, usdhkd)
    sm.update(day=day.strftime("%F"), daily=None, daily_rows=[])
    if sm["latest"] and sm["latest"] > sm["day"]:
        sm.update(mv=None, unrealized=None, total=None, stock=None, cny=None)
        pos[["市值", "现价", "盈亏", "盈亏%"]] = None
        return pos, sm
    if sm["invalid"] or sm["missing"] or not len(trades):
        return pos, sm
    _, tr = frames(deposits, trades)
    tr["date"] = pd.to_datetime(tr["date"])
    daily = []
    for ticker, g in tr.groupby("ticker"):
        old = float(g.loc[g.date < day, "shares"].sum())
        today = g[g.date == day]
        if abs(old) < 1e-9 and today.empty:
            continue
        qty = old + today.shares.sum()
        p0 = closes.at[prev, ticker] if prev in closes.index and ticker in closes else None
        p1 = prices.get(ticker)
        no_prev = pd.isna(p0) or p0 <= 0 or prev in closes.attrs.get("missing_dates", {}).get(ticker, ())
        if (old and no_prev) or (abs(qty) > 1e-9 and (pd.isna(p1) or p1 <= 0)):
            sm["daily_gap"] = ticker
            return pos, sm
        flow = (today.shares * today.price_usd + today.fee_usd).sum()
        change = (qty * p1 if abs(qty) > 1e-9 else 0.) - (old * p0 if old else 0.) - flow
        daily.append(dict(ticker=ticker, shares=qty, usd=change, price=p1,
                          chg=p1 / p0 - 1 if pd.notna(p1) and pd.notna(p0) and p0 else None))
    sm["daily_rows"] = sorted(daily, key=lambda r: -abs(r["usd"]))
    sm["daily"] = sum(r["usd"] for r in daily)
    return pos, sm


def warnings(sm):
    notes = []
    if sm["invalid"]:
        notes.append("、".join(sm["invalid"]) + " 的卖出股数超过已记持仓，请检查历史成交。")
    if sm.get("day") and sm["latest"] and sm["latest"] > sm["day"]:
        notes.append("存在收盘日之后的成交，组合估值等待下一次收盘。")
    elif sm["missing"]:
        notes.append("、".join(sm["missing"]) + " 缺收盘价，组合估值待更新。")
    if sm.get("daily_gap"):
        notes.append(f"{sm['daily_gap']} 缺少对比行情，当日盈亏暂缺。")
    if sm["cash"] < -0.005:
        notes.append(f"账面现金 {amount(sm['cash'])}，请核对入金、换汇与成交。人民币结果暂估。")
    if sm["provisional"]:
        verified = sm.get("fee_only", 0)
        if verified:
            notes.append(f"{verified} 笔成交已按原信核对价格和股数，费用待结单核对。")
        if sm["provisional"] > verified:
            notes.append(f"{sm['provisional'] - verified} 笔成交的价格或费用待核，盈亏按账本估算。")
    return notes


def amount(value, unit="$", signed=False):
    if value is None or pd.isna(value):
        return "—"
    cents = Decimal(str(round(abs(float(value)), 8))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = ("−" if value < 0 else "+" if signed else "") if cents else ""
    return f"{sign}{unit}{cents:,.2f}"


def metrics(sm):
    """供网站和推送以相同顺序显示的账户指标。"""
    return [
        ("daily", "当日盈亏", amount(sm["daily"], signed=True), sm["day"][5:] + " 美东"),
        ("realized", "已实现盈亏", amount(sm["realized"], signed=True), "全部卖出记录"),
        ("stock", "股票累计", amount(sm["stock"], signed=True), "浮盈亏 + 已实现"),
        ("cny", "人民币累计", amount(sm["cny"], "¥", True), "含汇率 · 暂估" if sm["cash"] < 0 or sm["provisional"] else "含汇率变化"),
    ]


def summary(dep, tr, prices):
    hold, sm = performance(dep, tr, prices)
    return hold, {"入金美元": sm["in_usd"], "入金人民币": sm["in_cny"], "现金": sm["cash"],
                  "持仓成本": sm["cost"], "持仓市值": sm["mv"], "总资产": sm["total"],
                  "持仓盈亏": sm["unrealized"], "总盈亏": sm["stock"]}
