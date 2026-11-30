"""公开短线实验页，只读由模拟盘导出的快照。"""
import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import site_ui as ui

SNAPSHOT = Path(__file__).resolve().parent / "public" / "short_term.json"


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
    _paper(p)
    _rules(p)
    _history(p)
