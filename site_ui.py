"""网站的统一样式：颜色、字号、卡片、标签。所有页面都从这里取，保证看起来是一个整体。"""
import html
import json
from pathlib import Path

import pandas as pd
import streamlit as st

INK, MUTED, FAINT, LINE, SURFACE = "#122641", "#56677b", "#718299", "#dce4ed", "#f2f6fa"
NAVY, NAVY2, BRASS, BRASS_DEEP = "#102b50", "#164578", "#6bbbe9", "#24579c"
UP, DOWN = "#b63443", "#007b66"
CALM, ACT, WARN = "#087665", "#185bbc", "#a34b0a"
WEEKDAYS = "一二三四五六日"
SERIF = '"PingFang SC", "Microsoft YaHei", "Helvetica Neue", sans-serif'
NUM = '"Helvetica Neue", Arial, sans-serif'

CSS = """
<style>
[data-testid="stMainBlockContainer"] {max-width:960px;padding:20px 28px 44px}
[data-testid="stToolbar"],header[data-testid="stHeader"] {display:none}
.stApp {font-variant-numeric:tabular-nums}
.stApp [data-testid="stVerticalBlock"] {gap:.78rem}
.ig-head {display:flex;align-items:center;justify-content:space-between;margin-bottom:2px}
.ig-head b {display:flex;align-items:center;gap:10px;font-size:20px;letter-spacing:.5px}
.ig-head time {color:#56677b;font-size:13px}
.ig-mark {display:flex;align-items:flex-end;justify-content:center;gap:3px;width:30px;height:30px;
          background:#164f9d;padding:6px;border-radius:8px}
.ig-mark i {width:4px;border-radius:2px;background:white;height:45%}
.ig-mark i:nth-child(2) {height:74%}
.ig-mark i:last-child {height:100%;background:#91dbf8}
[data-testid="stLayoutWrapper"]:has(> .st-key-topnav),.st-key-topnav {
    position:sticky;top:0;z-index:30;background:#f6f8fb}
:is(.st-key-topnav,.st-key-sectionnav) [role="radiogroup"] {
    display:flex;flex-wrap:nowrap;gap:0;width:100%;justify-content:space-between}
.st-key-topnav [role="radiogroup"] {border-bottom:1px solid #ced9e6}
.st-key-sectionnav [role="radiogroup"] {background:#e8eef5;border-radius:10px;padding:3px}
:is(.st-key-topnav,.st-key-sectionnav) label:has(input[type="radio"]) {
    flex:1 1 auto;margin:0;padding:11px 5px;display:flex;justify-content:center;white-space:nowrap;cursor:pointer;min-width:0}
/* Streamlit 的 BaseWeb 和 React Aria 两种单选结构，保留原生键盘焦点。 */
:is(.st-key-topnav,.st-key-sectionnav) [role="radiogroup"] > div[data-rac] {
    display:flex;flex:1 1 auto;min-width:0;align-items:stretch}
:is(.st-key-topnav,.st-key-sectionnav) label[data-testid="stRadioOption"] > div {
    justify-content:center;align-items:center;gap:0;width:100%}
:is(.st-key-topnav,.st-key-sectionnav) label[data-testid="stRadioOption"] > div > div:first-child:not([data-testid]) {display:none}
:is(.st-key-topnav,.st-key-sectionnav) label[data-baseweb="radio"] > div:first-child {position:absolute;opacity:0;width:1px;height:1px}
:is(.st-key-topnav,.st-key-sectionnav) label:has(input[type="radio"]) div {padding:0}
:is(.st-key-topnav,.st-key-sectionnav) label:has(input[type="radio"]) p {font-size:15px;color:#56677b;font-weight:550}
:is(.st-key-topnav,.st-key-sectionnav) label:has(input:focus-visible) {outline:2px solid #185bbc;outline-offset:-2px}
.st-key-topnav label:has(input[type="radio"]) {border-bottom:3px solid transparent}
.st-key-topnav label:has(input[type="radio"]):has(input:checked) {border-bottom-color:#185bbc}
:is(.st-key-topnav,.st-key-sectionnav) label:has(input[type="radio"]):has(input:checked) p {color:#185bbc;font-weight:700}
.st-key-sectionnav label:has(input[type="radio"]) {padding:7px 5px;border-radius:8px}
.st-key-sectionnav label:has(input:checked) {background:white;box-shadow:0 1px 3px #163d6920}
:is([class*="st-key-shortcuts_"],.st-key-directory) [data-testid="stHorizontalBlock"] {flex-wrap:nowrap;gap:8px}
:is([class*="st-key-shortcuts_"],.st-key-directory) [data-testid="stColumn"] {min-width:0 !important;flex:1 1 0 !important}
:is([class*="st-key-shortcuts_"],.st-key-directory) button {min-height:44px;background:white;border:1px solid #d5e0ef;color:#19497f}
.st-key-directory button {justify-content:flex-start;padding:14px 15px}
[class*="st-key-shortcuts_"] button:hover,.st-key-directory button:hover {background:#edf5ff;border-color:#8bacd8}
.ig-overview {margin-bottom:8px;background:white;border:1px solid #dce4ed;border-radius:16px;overflow:hidden}
.ig-worth {display:grid;grid-template-columns:1fr 1fr;gap:16px;padding:22px 24px;color:white;background:#12355e}
.ig-worth strong {display:block;font:650 clamp(23px,4.5vw,34px)/1.35 "Helvetica Neue",Arial,sans-serif;letter-spacing:-.5px;margin:3px 0}
.ig-worth span,.ig-worth small {color:#c4d7ef;font-size:14px}
.ig-worth section:last-child {text-align:right}
.ig-stats {display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;padding:18px 24px}
.ig-stats small,.ig-col small,.ig-total small {display:block;font-size:13px;line-height:1.65;color:#56677b}
.ig-stats strong {display:block;font:650 19px/1.65 "Helvetica Neue",Arial,sans-serif}
.ig-total {display:flex;flex-wrap:wrap;justify-content:space-between;gap:3px 12px;padding:10px 24px;background:#f1f6fb}
.ig-alert {margin-top:8px;line-height:1.65;color:#894207;background:#fff6e4;padding:10px 14px;border-radius:9px;font-size:14px}
.ig-alloc {display:flex;height:10px;overflow:hidden;border-radius:4px;gap:2px;margin:3px 0 9px}
.ig-grid {display:grid;grid-template-columns:1.2fr 1fr 1fr 1fr;column-gap:10px;align-items:center;
          border-bottom:1px solid #dce4ed;padding:13px 0;font-size:15px}
.ig-grid:last-child {border:0;padding-bottom:2px}
.ig-grid.labels {padding:0 0 9px;color:#56677b;font-size:13px}
.ig-col {text-align:right;font-variant-numeric:tabular-nums}
.ig-col:first-child {text-align:left}
.ig-dot {display:inline-block;width:9px;height:9px;margin-right:6px;border-radius:3px}
.ig-ticker {font-weight:700;letter-spacing:.2px}
.ig-quotes {display:grid;grid-template-columns:1fr 1fr;gap:1px;border:1px solid #dce4ed;border-radius:13px;
            background:#dce4ed;overflow:hidden}
.ig-quotes section {background:white;padding:16px 20px;min-width:0}
.ig-quotes b {font-size:15px}
.ig-quotes .ig-last {display:flex;flex-wrap:wrap;align-items:baseline;gap:5px 12px;font-size:15px}
.ig-last strong {font:650 25px/1.4 "Helvetica Neue",Arial,sans-serif}
.ig-trend {display:flex;height:38px;align-items:end;gap:3px;margin:12px 0 6px}
.ig-trend i {flex:1;background:#aac6e8;border-radius:2px 2px 0 0}
.ig-trend i:last-child {background:#185bbc}
.ui-day {padding:18px 20px;border-radius:12px;border-left:4px solid #185bbc;background:#e9f1fd}
.ui-day .verdict {font-size:21px;font-weight:700;line-height:1.4}
.ui-day .why {margin-top:5px;font-size:14px;line-height:1.65;color:#405673}
.ui-day .warn {color:#a34b0a}
.ui-sec {margin:12px 0 6px}
.ui-card {margin-bottom:8px;background:white;padding:16px 19px;border-radius:13px;border:1px solid #dce4ed}
@media (max-width:640px) {
  [data-testid="stMainBlockContainer"] {padding:14px 14px 32px}
  .stApp [data-testid="stVerticalBlock"] {gap:.65rem}
  .ig-head b {font-size:18px}
  .ig-head time {font-size:12px}
  :is(.st-key-topnav,.st-key-sectionnav) label:has(input[type="radio"]) p {font-size:clamp(12px,3.65vw,14px)}
  :is(.st-key-topnav,.st-key-sectionnav) label:has(input[type="radio"]) {padding-inline:2px}
  [class*="st-key-shortcuts_"] button {padding:7px 2px}
  [class*="st-key-shortcuts_"] button p {font-size:13px}
  .st-key-directory button {padding:12px 7px}
  .st-key-directory button p {font-size:14px}
  .ig-worth {padding:16px 13px;gap:6px}
  .ig-worth strong {font-size:clamp(18px,5.6vw,26px)}
  .ig-worth span,.ig-worth small,.ig-stats small,.ig-total small {font-size:12px}
  .ig-stats {padding:12px 13px;grid-template-columns:1fr 1fr;gap:10px 6px}
  .ig-stats section:nth-child(even) {text-align:right}
  .ig-stats strong {font-size:17px}
  .ig-total {padding:9px 13px}
  .ig-grid {column-gap:3px;font-size:clamp(12px,3.5vw,15px);grid-template-columns:1.1fr .95fr 1.1fr 1.1fr}
  .ig-grid.labels,.ig-col small {font-size:clamp(10px,3vw,12px)}
  .ig-dot {width:6px;height:6px;margin-right:4px}
  .ui-card {padding:13px 11px}
  .ig-quotes section {padding:12px}
  .ig-quotes b {font-size:13px}
  .ig-quotes .ig-last {gap:2px 7px;font-size:13px}
  .ig-last strong {font-size:20px}
  .stApp .ui-sec b {font-size:18px}
  .ui-day {padding:14px}
  .ui-day .verdict {font-size:18px}
}
""" + f"""
.ui-num {{ font-family: {NUM}; font-variant-numeric: tabular-nums; letter-spacing: .2px; }}
.ui-sec b {{ font-family: {SERIF}; font-size: 21px; font-weight: 700; letter-spacing: .5px; }}
.ui-sec span {{ display: block; color: {MUTED}; font-size: 13px; margin-top: 3px; }}
.ui-row {{ display: flex; gap: 10px; align-items: flex-start; padding: 12px 0; border-top: 1px solid {LINE}; }}
.ui-row:first-child {{ border-top: none; }}
.ui-tag {{ color: #fff; border-radius: 6px; padding: 2px 8px; font-weight: 700; font-size: 14px; white-space: nowrap; }}
.ui-note {{ font-size: 13px; color: {MUTED}; line-height: 1.6; }}
.ui-ask {{ border-left: 3px solid {WARN}; padding: 9px 13px; background: #fff7ed; border-radius: 0 10px 10px 0;
          font-size: 14px; line-height: 1.6; margin: 10px 0; }}
table.ui-table {{ width: 100%; border-collapse: collapse; font-size: 14px; border: none; background: #fff;
                 border-radius: 12px; overflow: hidden; box-shadow: 0 0 0 1px {LINE}; }}
table.ui-table th {{ text-align: left; color: {MUTED}; font-weight: 500; font-size: 12px; border: none; letter-spacing: .5px;
                    background: {SURFACE}; border-bottom: 1px solid {LINE}; padding: 8px 10px; white-space: nowrap; }}
table.ui-table td {{ border: none; border-bottom: 1px solid {LINE}; padding: 9px 10px; vertical-align: top; }}
table.ui-table tr:last-child td {{ border-bottom: none; }}
.ui-origin {{ border-left: 3px solid {BRASS}; background: #fbfaf7; border-radius: 0 10px 10px 0; padding: 9px 13px;
             margin: 4px 0 14px; font-size: 14px; line-height: 1.65; }}
.ui-origin .src {{ font-size: 12px; color: {BRASS_DEEP}; font-weight: 600; letter-spacing: .5px; }}
.ui-origin summary {{ cursor: pointer; color: {BRASS_DEEP}; font-size: 13px; margin-top: 2px; }}
.ui-origin div {{ margin-top: 6px; }}
.ui-feats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin: 6px 0 14px; }}
.ui-feat {{ background: #fff; border: 1px solid {LINE}; border-radius: 14px; padding: 14px 15px; }}
.ui-feat .k {{ font-size: 12px; letter-spacing: 1.5px; color: {BRASS_DEEP}; font-weight: 600; }}
.ui-feat .t {{ font-family: {SERIF}; font-size: 18px; font-weight: 700; margin: 4px 0; }}
.ui-feat .d {{ font-size: 13px; color: {MUTED}; line-height: 1.6; }}
.ui-flow {{ display: flex; gap: 8px; flex-wrap: wrap; margin: 6px 0 4px; }}
.ui-step {{ flex: 1 1 120px; background: #fff; border: 1px solid {LINE}; border-radius: 12px; padding: 10px 12px; position: relative; }}
.ui-step b {{ display: block; font-size: 14px; }}
.ui-step span {{ font-size: 12px; color: {MUTED}; }}
.ui-guide p {{ margin: 0 0 12px; font-size: 14px; line-height: 1.75; }}
.ui-guide code {{ font-size: 12.5px; }}
.ui-sign {{ text-align: center; color: {FAINT}; font-size: 12px; letter-spacing: 2px; margin-top: 18px; }}
.ui-sign b {{ font-family: {SERIF}; color: {BRASS_DEEP}; font-weight: 700; letter-spacing: 3px; }}
[data-testid="stExpander"] details {{ background: #fff; border-color: {LINE}; border-radius: 12px; }}
[data-testid="stExpander"] summary p {{ font-weight: 600; }}
.stApp [data-testid="stHeadingWithActionElements"] h3 {{ font-size: 20px; font-weight: 700; padding-top: 18px; }}
.stApp [data-testid="stHeadingWithActionElements"] h2 {{ font-size: 22px; font-weight: 700; }}
@media (max-width: 640px) {{
  .stApp button[data-baseweb="tab"] {{ padding: 10px 9px 8px; }}
  .stApp button[data-baseweb="tab"] p {{ font-size: 14.5px; }}
}}
@media (prefers-reduced-motion: reduce) {{ * {{ transition: none !important; animation: none !important; }} }}
</style>
"""


def css():
    st.markdown(CSS, unsafe_allow_html=True)


def esc(x):
    return html.escape(str(x))


def pills(label, options, key, default=None, where=st, **kw):
    """分段按钮：再点一次当前项不会取消选中；离开这一页再回来，仍是上次选的那项。"""
    options, last = list(options), f"_{key}_last"
    fallback = default if default in options else options[0]
    if st.session_state.get(key) not in options:
        st.session_state[key] = st.session_state.get(last) if st.session_state.get(last) in options else fallback

    def keep():
        if st.session_state.get(key) is None:
            st.session_state[key] = st.session_state.get(last, fallback)
    value = where.segmented_control(label, options, key=key, on_change=keep, **kw) or fallback
    st.session_state[last] = value
    return value


PAGES = {"today": "总览", "account": "我的账户", "short": "短线实验", "learn": "市场", "tools": "工具"}


def go(page, view=""):
    st.session_state["requested_route"] = (page, view)


def navigation():
    now = pd.Timestamp.now(tz="Asia/Shanghai")
    st.markdown(f'<div class="ig-head"><b><span class="ig-mark" aria-hidden="true"><i></i><i></i><i></i></span>'
                f'天天投资</b><time>{now:%Y 年 %m 月 %d 日}　周{WEEKDAYS[now.weekday()]}</time></div>',
                unsafe_allow_html=True)
    page, view = st.session_state.pop("requested_route", (st.query_params.get("p", "today"),
                                                          st.query_params.get("view", "")))
    if page == "ai":
        page, view = "tools", "ai"
    if page not in PAGES:
        page, view = "today", ""
    params = {"p": page}
    if view:
        params["view"] = view
    if st.query_params.to_dict() != params:
        st.query_params.from_dict(params)
    if st.session_state.get("nav_page") != page:
        st.session_state.nav_page = page
    with st.container(key="topnav"):
        st.radio("主导航", list(PAGES), format_func=PAGES.get, horizontal=True, key="nav_page", width="stretch",
                 label_visibility="collapsed", on_change=lambda: go(st.session_state.nav_page))
    return page


def section_nav(page, views):
    view = st.query_params.get("view")
    if view not in views:
        view = next(iter(views))
    key = "view_" + page
    if st.session_state.get(key) != view:
        st.session_state[key] = view
    with st.container(key="sectionnav"):
        st.radio("栏目", list(views), format_func=views.get, key=key, horizontal=True, width="stretch",
                 label_visibility="collapsed", on_change=lambda: go(page, st.session_state[key]))
    return view


def shortcuts(items):
    with st.container(key="shortcuts_" + items[0][1]):
        for col, (title, page, view) in zip(st.columns(len(items)), items):
            col.button(title, on_click=go, args=(page, view), width="stretch", key=f"quick_{page}_{view}")


def section(title, hint=None):
    st.markdown(f'<div class="ui-sec"><b>{esc(title)}</b>{f"<span>{esc(hint)}</span>" if hint else ""}</div>',
                unsafe_allow_html=True)


def move(x, digits=2):
    """涨跌幅：红涨绿跌，并加箭头，不只靠颜色。"""
    if x is None:
        return "—"
    color, arrow = (UP, "↑") if x >= 0 else (DOWN, "↓")
    return f'<span class="ui-num" style="color:{color}">{arrow}{abs(x):.{digits}%}</span>'


def grid_row(cells, labels=False):
    kind = " labels" if labels else ""
    return f'<div class="ig-grid{kind}">' + "".join(f'<div class="ig-col">{c}</div>' for c in cells) + "</div>"


def tag(text, color):
    return f'<span class="ui-tag" style="background:{color}">{esc(text)}</span>'


def day_card(verdict, why, tone):
    st.markdown(f'<div class="ui-day" style="border-color:{tone}"><div class="verdict">{esc(verdict)}</div>'
                f'<div class="why">{why}</div></div>', unsafe_allow_html=True)


def card(inner, style=""):
    st.markdown(f'<div class="ui-card" style="{style}">{inner}</div>', unsafe_allow_html=True)


def ask(text):
    st.markdown(f'<div class="ui-ask">{text}</div>', unsafe_allow_html=True)


GLOSSARY = {
    "QQQM": "一只 ETF（交易所买卖的基金），买 1 股就等于同时买了纳斯达克 100 指数里的 100 家大公司，多为科技公司。",
    "SPYM": "一只 ETF，跟踪标普 500 指数，覆盖美国 500 家大公司，行业更分散，波动比纳指小。",
    "定投": "每隔固定时间买入固定金额，不管涨跌。目的不是买在最低点，而是不用猜时机、也不会因为情绪乱操作。",
    "70/30": "这里的默认比例：70% 的钱买纳指 100（QQQM），30% 买标普 500（SPYM）。",
    "回撤 / 浮亏": "回撤是从一段时间的最高点下跌的幅度。浮亏是仍持有的股票市值低于持仓成本的部分。",
    "200 日均线": "过去 200 个交易日收盘价的平均值，常用来粗略判断长期趋势。价格在它下面，说明近一年走势偏弱。",
    "把握度 ★": "这条规则背后有多少历史证据。★★★ 有几十年数据支持；★★ 风控或常识；★ 证据弱，只作提醒；☆ 实验中。"
               "它说的是规则可不可靠，不是“明天会涨”的把握。",
    "市场温度": "把几个冷热指标放在过去 10 年里排位，0° 最冷、100° 最热。只描述冷热，不改变定投计划。",
}


def glossary(keys=None, expanded=False):
    with st.expander("投资术语", expanded=expanded):
        st.markdown("\n".join(f"- **{k}**：{v}" for k, v in GLOSSARY.items() if keys is None or k in keys))


# ---------------------------------------------------------------- 功能来源：抖音视频 → 网站模块
VIDEOS = {
    "macro": ("抖音 @xxx《趁年轻千万别研究美股》",
              "标题是反话：年轻人应该尽早研究美股，但不是为了赚快钱，而是借美股学会看懂利率、通胀、产业链和大资金，"
              "形成一套理解世界经济的方法。"),
    "agents": ("抖音 @毛线《将 AI 融入选股》",
               "用 AI 编程工具搭开源项目 TradingAgents：让多个 AI 分别扮演技术分析师、基本面分析师、新闻分析师、"
               "看多研究员、看空研究员和风控经理，辩论之后再给结论。"),
    "quant": ("抖音 @Mr.看海《怎样用 Codex 做量化策略研究》",
              "让 AI 帮你走完“提出想法 → 写回测 → 检验 → 复盘”的研究循环，同时提醒回测里最容易踩的坑。"),
    "multi": ("抖音 @SEA《多策略组合：CAGR 17%，最大回撤仅 −3%》",
              "把几种走势不同步的策略放在一起、定期再平衡，组合的波动和回撤会比单个策略小很多。"),
}

ORIGINS = {
    "today_why": ("macro", "把当天的利率、恐慌指数、大公司涨跌串起来，推测纳指和标普今天为什么涨或跌。",
                  "视频里说“美股是一张实时更新的世界经济地图”：美联储决定钱的价格，科技巨头决定资本流向，股价反映市场愿意为未来付多少钱。"
                  "这一块就是每天读一次这张地图。注意它推算的是相关性，不是确定的因果。"),
    "events": ("macro", "提前列出通胀数据（CPI、PCE）、就业数据和美联储开会的日子，让你知道哪天可能大涨大跌。",
               "<b>CPI</b> 是物价指数，衡量东西变贵得有多快。物价涨太快，美联储就不敢降息、甚至加息；借钱变贵，"
               "“靠未来赚钱”的科技公司估值就会被压低，所以数据公布当晚纳指经常大幅波动。"
               "<b>对你的影响：</b>定投不用躲开这些日子，只是提前知道，跌了不慌。"),
    "rates": ("macro", "展示 10 年、30 年期美国国债收益率的变化，解释利率为什么会影响股价。",
              "<b>美债收益率</b>就是把钱借给美国政府能拿到的利息，几乎没有风险。"
              "如果不冒风险都能拿 5%，大家买股票就会更挑剔：公司未来的利润折算到今天，就不值那么多钱。"
              "视频里的例子：30 年期美债收益率从 5.1% 涨到 5.3%，整个高估值的科技板块都会被重新定价。QQQM 科技股多，对利率更敏感。"),
    "economy": ("macro", "展示通胀和就业这两组美联储最看重的数据，以及它们最近的方向。",
                "美联储有两个任务：物价稳定、就业充分。通胀高、就业强，降息就会推迟，股市承压；"
                "通胀回落、就业转弱，降息预期升温，股市往往先涨。看懂这一点，就能理解“好消息为什么让股市跌”。"),
    "chain": ("macro", "按 AI 产业链（芯片 → 内存 → 网络 → 电力）列出相关公司今天的涨跌。",
              "一个热门产品背后有一串供应商。视频里的例子：英伟达的芯片需要 HBM 高带宽内存（美光、海力士），"
              "算力扩张会卡在网络（博通、Marvell），数据中心建好后又缺电。AI 火了，这一串公司都会动。"
              "<b>对你的影响：</b>QQQM 里已经装了其中大部分公司，看懂即可，不用单独去追。"),
    "f13": ("macro", "列出巴菲特等知名投资人最近一季公开的持仓变化。",
            "<b>13F</b> 是美国管理超过 1 亿美元的机构每季度必须公开的持仓清单。"
            "但它公开时已经比实际交易晚了至少 45 天，照着买往往是买在别人已经买完、甚至开始卖的时候，"
            "回测也没有稳定的超额收益。所以这里只用来学习大佬的思路，不当买入信号。"),
    "dip": ("quant", "用 1999 年以来的历史数据，检验“攒着钱等大跌再买”是否比按时定投更好。",
            "<b>回测</b>就是用历史数据模拟“如果过去 20 多年一直按这条规则做，结果会怎样”。"
            "视频介绍的是让 AI 帮忙做这件事；我们用它检验了一个很常见的直觉，结果是 15 种参数全部跑输按时定投，"
            "所以网站的信号改成了“有钱就按计划投，大跌时别停”。"),
    "diversify": ("multi", "检验在纳指和标普之外加入长期美债或黄金后，收益和回撤会怎样变化。",
                  "<b>CAGR</b> 是年化收益率，平均每年涨多少。<b>最大回撤</b>是从最高点最多跌了多少。"
                  "<b>相关系数</b>衡量两样东西是否同涨同跌：1 是完全同步，0 是没关系。"
                  "把不同步的东西放在一起，一个跌时另一个不一定跌，总资产就稳一些；<b>再平衡</b>就是定期把比例调回原样。"
                  "但视频里“年化 17%、最大回撤只有 −3%”好得不真实，要用下面的四个陷阱去检查。"),
    "pitfalls": ("quant", "教你一眼识别好得不真实的回测结果。",
                 "视频提醒：AI 写回测很快，但很容易写出“过去看起来很赚钱、将来不灵”的策略。"
                 "常见原因是参数调得太细（背答案）、没有拿新数据考试、忽略手续费，以及不小心用了当时还不知道的数据。"),
    "ai_review": ("agents", "每天让 AI 分别站在“看多”和“看空”两边，给你持有和关注的个股各找三条理由，再给中立结论。",
                  "就像请两个律师辩论，避免只听到一面之词。AI 说得头头是道但不一定对，"
                  "所以每次判断都会记下来，1 周、1 个月后和纳指比，公开它的真实成绩。只是参考，不是买卖信号。"),
    "research": ("agents", "输入任意一只股票，几分钟内得到一份多角色研究报告和“买入 / 观望 / 卖出”建议。",
                 "仿照 TradingAgents：技术分析师看走势，基本面分析师看赚不赚钱、贵不贵，新闻分析师看最近发生了什么；"
                 "看多和看空研究员根据这三份报告辩论；最后风控经理结合你的持仓和网站规则（个股合计不超过 15%、"
                 "单只不超过 5%、亏 25% 止损）给出建议和仓位上限。AI 会出错，建议只作参考，成绩同样会被记录。"),
}


def origin(key):
    """在模块标题下标出：这块来自哪条抖音、它是干什么的、用大白话解释。"""
    vid, does, plain = ORIGINS[key]
    src, idea = VIDEOS[vid]
    st.markdown(f'<details class="ui-origin"><summary>概念与来源</summary><div class="src">{esc(src)}</div>'
                f'<div>{does}</div><div>{idea}</div><div>{plain}</div></details>', unsafe_allow_html=True)


MODULE_PLACE = {"today_why": "市场 · 速览", "events": "市场 · 日历",
                "rates": "市场 · 宏观 · 美债利率", "economy": "市场 · 宏观 · 通胀和就业", "chain": "市场 · 产业链",
                "f13": "市场 · 机构", "dip": "工具 · 规则实验室 ①", "diversify": "工具 · 规则实验室 ②",
                "pitfalls": "工具 · 规则实验室 ③", "ai_review": "工具 · AI 研究 · 持仓体检（登录后）",
                "research": "工具 · AI 研究 · 个股研究和问答（登录后）"}


def feature_map():
    st.markdown("这个网站的不少功能，来自我们看过的几条抖音视频。下面列出每条视频讲了什么、变成了网站的哪一块。"
                "每个模块的标题下也有同样的“灵感来源”说明，点“用大白话解释”能看到概念解释。")
    for vid, (src, idea) in VIDEOS.items():
        rows = "".join(f'<div class="ui-row"><div style="flex:1"><b>{esc(MODULE_PLACE[k])}</b>'
                       f'<div class="ui-note">{does}</div></div></div>'
                       for k, (v, does, _) in ORIGINS.items() if v == vid)
        card(f'<div style="font-weight:700;font-size:16px">{esc(src)}</div>'
             f'<div style="font-size:14px;line-height:1.6;margin:4px 0 6px">{idea}</div>{rows}')
    st.caption("这些视频的观点我们都只拿来学习和检验，经不起数据检验的（比如攒钱等大跌）已经写明结论，不会变成买卖信号。")


# ---------------------------------------------------------------- 每日 AI 解读（ai_daily.py 每天生成并推到仓库）
AI_DAILY = Path(__file__).resolve().parent / "data" / "ai_daily.json"


def ai_daily():
    try:
        d = json.loads(AI_DAILY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if pd.Timestamp.now(tz="Asia/Shanghai") - pd.Timestamp(d["made_at"]) > pd.Timedelta(days=4):
        return None
    return d


def ai_card(full=True):
    d = ai_daily()
    if not d:
        return
    c = d.get("concept") or {}
    more = (f'<div style="margin-top:8px;padding-top:8px;border-top:1px solid {LINE}"><b>今天学一个词 · {esc(c.get("term", ""))}：</b>'
            f'{esc(c.get("plain", ""))}</div>' if full and c else "")
    watch = f'<div><b>接下来：</b>{esc(d["watch"])}</div>' if full and d.get("watch") else ""
    card(f'<div class="ui-note">AI 解读 · 美东 {esc(d["date"])} · Grok 根据公开数据撰写，可能出错</div>'
         f'<div style="font-size:17px;font-weight:700;margin:2px 0 4px">{esc(d["title"])}</div>'
         f'<div style="font-size:14px;line-height:1.7">{esc(d["story"])}</div>'
         f'<div style="font-size:14px;line-height:1.7;margin-top:4px"><b>对你：</b>{esc(d["for_you"])}</div>{watch}{more}',
         f"border-left:3px solid {ACT}")
