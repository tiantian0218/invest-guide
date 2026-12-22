"""公开短线实验页，只读由模拟盘导出的快照。"""
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import site_ui as ui

SNAPSHOT = Path(__file__).resolve().parent / "public" / "short_term.json"
GROUPS = {"base": "原策略", "cap": "跳空 5%–20%", "stop": "10% 止损"}


def _groups(p):
    ui.section("三组模拟盘", f"美东 {p['asof']} 收盘")
    st.caption("每组最多 3 个仓位，每笔模拟投入 1,000 元，已扣 0.3% 往返成本。")
    cohort = st.radio("按信号日期查看", ["全部", "启用后新信号", "启用前重放"], horizontal=True)
    start = p["group_launch"]
    rows = [r for r in p["group_rows"] if cohort == "全部" or
            (r["date"] >= start) == (cohort == "启用后新信号")]
    values = []
    for key, label in GROUPS.items():
        taken = [r[key] for r in rows if (r.get(key) or {}).get("taken")]
        closed = [t for t in taken if t["phase"] != 2]
        total = sum(t["pnl"] for t in taken)
        realized = sum(t["pnl"] for t in closed)
        cells = [f'<b>{label}</b><small>持有 {len(taken)-len(closed)} · 平 {len(closed)}</small>',
                 f"{realized:+,.2f}" if taken else "—", f"{total-realized:+,.2f}" if taken else "—",
                 f'<b style="color:{ui.UP if total >= 0 else ui.DOWN}">{total:+,.2f}</b>' if taken else "—"]
        values.append(ui.grid_row(cells))
    ui.card(ui.grid_row(["策略", "已实现", "浮动", "合计（元）"], labels=True) + "".join(values))
    st.caption(f"{start} 起跟踪新信号。此前为历史重放，跨期持仓继续占用仓位。")
    with st.expander("仓位、止损和交易成本怎么算"):
        st.write("每组独立选股。亏损后仍按固定金额记账，实际资金可能提前用尽。跳空组只增加 20% 上限，"
                 "止损组没有跳空上限。两组均排除权证、身份待核和此前 21 根日线异常的品种。")
        st.write("止损组盘中触线按买入价的 90% 估算，隔夜跳过止损线按更低开盘价估算。盘中止损当天早盘不能腾出仓位。")
    if rows:
        detail = []
        for r in reversed(rows):
            line = {"日期": r["date"], "代码": r["ticker"], "跳空": f'{r["gap"]:+.1%}'}
            for key, label in GROUPS.items():
                t = r.get(key)
                if t and t["taken"]:
                    line[label] = f'{"持有" if t["phase"] == 2 else "平仓"} {t["pnl"]:+,.2f}'
                else:
                    line[label] = ("满仓" if t else "品种或行情排除" if r.get("excluded") else
                                   "超过上限" if key == "cap" and r["gap"] > .2 else "资料待核")
            detail.append(line)
        with st.expander("逐笔比较（人民币元）"):
            st.dataframe(detail, hide_index=True)


def _quotes(p):
    start = p["group_launch"]
    ui.section("权证与报价核查")
    flagged = []
    for r in reversed(p["group_rows"]):
        flags = r.get("flags", [])
        if not flags and not r.get("instrument"):
            continue
        kind = "权证" if "权证" in flags else "待核" if "品种待核" in flags else r.get("instrument", "—")
        flagged.append({"日期": r["date"], "代码": r["ticker"], "品种": kind,
                        "行情标记": "、".join(x for x in flags if "日线" in x) or "—",
                        "原始日线": r.get("quote_note", "—")})
    if flagged:
        st.dataframe(flagged, hide_index=True)
    else:
        st.caption("当前未发现需单列的记录。")
    st.caption("信号日的高低价到收盘后才能完整核查。优先股和或有价值权仅作标注，不改变各组原有选股规则。")
    ui.section("信号出现后的可买报价")
    events = p.get("observed_quotes", [])
    event_keys = {(e["date"], e["ticker"]) for e in events}
    quotes = []
    for e in events:
        def et(key):
            return pd.Timestamp(e[key]).tz_convert("America/New_York").strftime("%H:%M:%S") if key in e else "—"
        quotes.append({"日期": e["date"], "代码": e["ticker"], "识别时间（美东）": et("signal_at"),
                      "读取时间（美东）": et("observed_at"), "状态": "已观察" if "ask" in e else "缺有效卖盘",
                      "识别后等待（秒）": int((pd.Timestamp(e["observed_at"]) - pd.Timestamp(e["signal_at"])).total_seconds()) if "observed_at" in e else None,
                      "开盘价 $": e["open"], "买一 $": e.get("bid"), "卖一 $": e.get("ask"),
                      "卖一股数": e.get("ask_size"), "相对开盘": f'{e["ask"]/e["open"]-1:+.2%}' if "ask" in e else "—"})
    for r in p["group_rows"]:
        if r["date"] >= start and (r["date"], r["ticker"]) not in event_keys:
            quotes.append({"日期": r["date"], "代码": r["ticker"], "状态": "缺同期观测"})
    if quotes:
        quotes.sort(key=lambda x: x["日期"], reverse=True)
        absent = [q["代码"] for q in quotes if q["日期"] == p["asof"] and q["状态"] == "缺同期观测"]
        if absent:
            st.caption("、".join(absent) + " 未记录到信号后同期报价，不能据开盘价认定实际可成交。")
        st.dataframe(pd.DataFrame(quotes), hide_index=True)
    else:
        st.info(f"自 {start} 起记录。当前快照尚无信号后的实时报价。")
    st.caption("本机在美股常规交易时段每分钟检查。识别开盘信号后，记录首次读到的 Nasdaq 实时买一、卖一和挂量，"
               "网站随次晨模拟盘更新。时间为本机读到报价的时间。挂量、价差与网络延迟会影响实际成交，模型盈亏仍按开盘价计算。")


def _paper(p):
    ui.section("模拟盘表现", f"美东 {p['asof']} 收盘数据")
    trades = pd.DataFrame(p["trades"])
    if trades.empty:
        st.info(f"自 {p['start']} 开始跟踪，目前还没有触发模拟成交。")
        return

    stats = p["stats"]
    taken = trades[trades["real"]]
    closed = taken[taken["exit_date"].notna()]
    total = stats["实际账盈亏"]
    realized = stats["实际账已实现"]
    st.markdown(f"每笔模拟投入 **{p['stake']:,} 元**，同时最多持有 **{p['slots']} 只**。"
                f"记录到 {len(trades)} 个信号，其中 {len(taken)} 笔进入限仓模拟盘。")
    a, b, c = st.columns(3)
    a.metric("模拟总盈亏（元）", f"{total:+,.2f}")
    b.metric("已平仓盈亏（元）", f"{realized:+,.2f}")
    c.metric("持仓浮盈亏（元）", f"{total - realized:+,.2f}")
    wins = int((closed["pnl"] > 0).sum())
    st.caption(f"已平仓 {len(closed)} 笔，其中盈利 {wins} 笔。仍持有 {len(taken) - len(closed)} 笔。"
               f"若每个信号都投入相同金额，全部信号合计盈亏为 {stats['理论账盈亏']:+,.2f} 元。")
    if not closed.empty:
        daily = closed.groupby("exit_date")["pnl"].sum().sort_index().cumsum()
        fig = go.Figure(go.Scatter(
            x=[p["start"], *daily.index], y=[0, *daily.values], mode="lines+markers",
            line=dict(shape="hv", color=ui.NAVY2, width=2), marker=dict(color=ui.BRASS, size=6),
            hovertemplate="%{x|%Y-%m-%d}<br>已实现 %{y:+,.2f} 元<extra></extra>",
        ))
        fig.update_layout(title="按平仓日累计的已实现盈亏", height=255, margin=dict(l=5, r=8, t=45, b=5),
                          xaxis=dict(type="date"), yaxis=dict(title="元", zeroline=True, zerolinecolor=ui.FAINT))
        st.plotly_chart(fig, config={"displayModeBar": False})

    with st.expander(f"模拟成交明细（{len(trades)} 个信号）"):
        table = trades.rename(columns={"date": "买入日", "ticker": "代码", "entry": "买入价（美元）",
                                      "exit_date": "卖出日", "exit": "卖出价（美元）", "status": "状态"})
        table["纳入限仓模拟盘"] = table["real"].map({True: "已纳入", False: "满仓跳过"})
        table["收益率"] = table["ret"].map("{:+.1%}".format)
        st.dataframe(table[["买入日", "代码", "纳入限仓模拟盘", "买入价（美元）", "卖出日",
                            "卖出价（美元）", "状态", "收益率"]], hide_index=True)


def _rules(p):
    r = p["rules"]
    ui.section("策略规则")
    st.markdown(
        f"1. **筛选股票**　更新股票池时，选取市值 3 亿至 45 亿美元、股价至少 2 美元的美股。"
        f"过去 {r['lookback']} 个交易日内至少一天上涨 {r['big']:.0%}，"
        f"且上一交易日成交量达到此前 20 日均量的 {r['vol_mult']:.0f} 倍，进入观察名单。\n"
        f"2. **模拟买入**　次日开盘价比前收盘高出至少 {r['gap']:.0%}，按开盘价记入模拟账。"
        f"同日信号按跳空幅度从高到低选取。\n"
        f"3. **模拟卖出**　买入日算第 0 天，在之后第 {p['hold']} 个交易日的开盘价卖出。"
        f"每笔收益扣除 {p['cost']:.1%} 的往返成本，未平仓头寸按最近收盘价估算。"
    )
    with st.expander(f"观察名单（{len(p['watch'])} 只）"):
        st.caption(f"数据截至美东 {p['asof']}。达到触发价才会记录模拟买入。")
        if p["watch"]:
            w = pd.DataFrame(p["watch"])
            st.dataframe(pd.DataFrame({"代码": w["ticker"], "收盘价（美元）": w["close"],
                                       "触发价（美元）": w["trigger"],
                                       "近三日最大单日涨幅": w["big_day"].map("{:+.1%}".format),
                                       "成交量倍数": w["vol_x"]}), hide_index=True)
        else:
            st.caption("该交易日没有股票符合观察条件。")


def _history(p):
    bt = p["backtest"]
    ui.section("历史回测", f"{bt['区间']} · {bt['股票数']:,} 只股票")
    if "group_history" in p:
        hist = []
        for key, name in GROUPS.items():
            h = p["group_history"][key]
            hist.append({"独立模拟规则": name, "笔数": h["n"], "胜率": f'{h["win"]:.1%}',
                         "全期盈亏（元）": round(h["pnl"]), "2026 年段盈亏（元）": round(h["late"]),
                         "最大回撤（元）": round(h["dd"]), "去掉最赚六笔（元）": round(h["ex_best6"])})
        st.dataframe(hist, hide_index=True)
        st.caption("每组最多三仓，2026 年段从空仓单独计算。两个变体是复盘后提出的规则，历史成绩包含选规则的影响。")
    st.markdown("**原策略全部信号（不限仓）**")
    st.markdown(f"策略共触发 **{bt['次数']} 次**，单笔平均收益 **{bt['平均']:+.1%}**，"
                f"中位数 **{bt['中位数']:+.1%}**。去掉收益最高的 6 笔，平均收益为"
                f" **{bt['去掉最好6笔后平均']:+.2%}**。")
    rows = []
    for label, x in p["comparison"].items():
        rows.append({"入场方式": "放量跳空" if label.startswith("R5") else "随机交易日",
                     "笔数": int(x["次数"]), "胜率": f"{x['胜率']:.1%}", "单笔平均": f"{x['平均']:+.2%}",
                     "中位数": f"{x['中位数']:+.2%}", "最差单笔": f"{x['最差一次']:+.1%}"})
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.caption("两组均持有五个交易日。策略按开盘价进出，对照组按收盘价进出。"
               "历史股票池取自回测时仍在交易的股票，已退市样本缺失，结果可能偏乐观。")


def render():
    try:
        p = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st.warning("短线实验数据暂时无法读取，请稍后刷新。")
        return
    views = {"groups": "模拟盘", "quotes": "报价核查", "rules": "策略规则", "history": "历史回测"}
    view = ui.section_nav("short", views)
    if view in ("groups", "quotes", "rules"):
        import market_data
        if pd.Timestamp(p["asof"]) < market_data.expected_session():
            st.warning(f'行情延迟，模拟盘仅更新至美东 {p["asof"]}。')
        if p.get("universe_date") and (pd.Timestamp(p["asof"]) - pd.Timestamp(p["universe_date"])).days >= 30:
            st.caption(f'沿用 {p["universe_date"]} 股票池，美东 {p["asof"]} 收到 {p["n_stocks"]:,} 只报价。')
    if view == "rules":
        _rules(p)
    elif view == "history":
        _history(p)
    elif view == "quotes":
        if "group_rows" in p:
            _quotes(p)
        else:
            st.info("当前快照尚无报价记录。")
    elif "group_rows" in p:
        _groups(p)
        if st.checkbox("查看原策略累计曲线与原始成交"):
            _paper(p)
    else:
        _paper(p)
