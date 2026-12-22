"""公开网站的「我的账户」页：注册 / 登录 / 持仓盈亏 / 记账。数据存在 Supabase，每个用户只能看到自己的。"""
import hashlib
import html
import json
import secrets
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import cloud_api
import site_ui as ui
import market_data
import ledger

UP, DOWN = "#d62728", "#16a34a"
COOKIE = "ig_rt"
COOKIE_DAYS = 30


@st.cache_data(ttl=900, show_spinner=False)
def _closes(tickers, day):
    return market_data.account_closes(tickers, day)


def account_report(dep, tr):
    day = market_data.expected_session()
    _, trades = ledger.frames(dep, tr)
    held = trades.groupby("ticker")["shares"].sum()
    active = trades.loc[trades.date.astype(str) >= day.strftime("%F"), "ticker"]
    tickers = tuple(sorted(set(held[held.abs() > 1e-9].index) | set(active)))
    try:
        prices = _closes(tickers, day) if tickers else pd.DataFrame()
    except Exception:
        prices = pd.DataFrame()
    try:
        hkd, cny = _fx(day)
    except Exception:
        hkd = cny = None
    return ledger.report(dep, tr, prices, day, cny, hkd)


def _pnl_color(value):
    if value is None or pd.isna(value) or abs(value) < .005:
        return ui.INK
    return ui.UP if value > 0 else ui.DOWN


def show_overview(sm):
    money = ledger.amount
    u, mv = sm["unrealized"], sm["mv"]
    rate = sm["usdhkd"]
    floating = f'{u / sm["cost"]:+.2%}' if sm["cost"] and u is not None else ""
    if rate and mv is not None:
        hk_mv = "约 " + money(mv * rate, "HK$")
        hk_profit = "约 " + money(u * rate, "HK$", True)
    else:
        hk_mv, hk_profit = "按收盘价估值", "汇率暂缺" if mv is not None else "等待行情"
    stats = "".join(f'<section><small>{label}</small><strong style="color:{_pnl_color(sm[key])}">{value}</strong>'
                    f'<small>{hint}</small></section>' for key, label, value, hint in ledger.metrics(sm))
    latest = sm["latest"] or "暂无"
    st.markdown(f'<div class="ig-overview"><div class="ig-worth">'
                f'<section><span>持仓市值</span><strong>{money(mv)}</strong><small>{hk_mv}</small></section>'
                f'<section><span>持仓浮盈亏　{floating}</span><strong>{money(u, signed=True)}</strong>'
                f'<small>{hk_profit}</small></section></div><div class="ig-stats">{stats}</div>'
                f'<div class="ig-total"><small>美东收盘 {sm["day"]}</small><small>最近成交 {latest}</small></div></div>',
                unsafe_allow_html=True)
    if notes := ledger.warnings(sm):
        st.markdown('<div class="ig-alert">' + '<br>'.join(ui.esc(n) for n in notes) + '</div>', unsafe_allow_html=True)


def _positions(pos, sm):
    money = ledger.amount
    daily = {r["ticker"]: r["usd"] for r in sm["daily_rows"]}
    if len(pos):
        ui.section("持仓明细", "美元计价，按持仓市值排序。占比按股票市值计算。")
        palette = ["#184e91", "#23938d", "#7e69bb", "#d79c44", "#688cb6", "#9caebe"]
        bars, rows = [], []
        for i, (_, r) in enumerate(pos.sort_values("市值", ascending=False).iterrows()):
            t = r["代码"]
            color = palette[i % len(palette)]
            weight = r["市值"] / sm["mv"] if sm["mv"] else None
            if weight is not None:
                bars.append(f'<i style="width:{weight:.4%};background:{color}"></i>')
            pct = f'{r["盈亏%"]:+.2%}' if pd.notna(r["盈亏%"]) else "—"
            share = f"{weight:.1%}" if weight is not None else "—"
            rows.append(ui.grid_row([
                f'<span class="ig-dot" style="background:{color}"></span><span class="ig-ticker">{ui.esc(t)}</span>'
                f'<small>{r["股数"]:g} 股 · {share}</small>',
                f'{money(r["现价"])}<small>{money(r["平均成本"])}</small>',
                f'{money(r["市值"])}<small>{money(daily.get(t), signed=True)}</small>',
                f'<b style="color:{_pnl_color(r["盈亏"])}">{money(r["盈亏"], signed=True)}</b><small>{pct}</small>',
            ]))
        strip = '<div class="ig-alloc">' + "".join(bars) + '</div>' if bars else ""
        ui.card(strip + ui.grid_row(["股票 / 占比", "现价 / 成本", "市值 / 当日", "浮盈亏"], labels=True) + "".join(rows))
    else:
        st.caption("目前没有在持股票。")
    closed = [r for r in sm["daily_rows"] if abs(r["shares"]) < 1e-9]
    for r in closed:
        st.caption(f'{r["ticker"]} 已清仓，当日盈亏 {money(r["usd"], signed=True)} 已计入。')
    if sm["sales"] and not sm["invalid"]:
        with st.expander(f'已实现盈亏明细 · {len(sm["sales"])} 笔卖出'):
            st.dataframe([{"美东日期": r["date"], "代码": r["ticker"], "股数": r["shares"],
                           "已实现盈亏": money(r["realized"], signed=True)}
                          for r in sorted(sm["sales"], key=lambda r: r["date"], reverse=True)], hide_index=True)
    with st.expander("资金对账与盈亏算法", expanded=sm["cash"] < -.005):
        st.write(f"账面现金 **{money(sm['cash'])}**　账面净值 **{money(sm['total'])}**")
        st.caption(f"已记录入金 {money(sm['in_cny'], '¥')}，折合 {money(sm['in_usd'])}。账面现金按美元入金减买入、加卖出、扣费用计算，券商购买力需另行核对。")
        st.write("持仓浮盈亏按剩余股数的移动平均成本计算。买入费用计入成本，卖出费用从已实现盈亏中扣除。"
                 "已实现盈亏包括历史全部卖出，汇丰的“上 1 个月”只覆盖部分日期。")
        st.write("当日盈亏用前后两个交易日市值之差，扣除当日买入额和费用，加回卖出额。行情源可能对分红复权。股票累计按账本成交计算，未记入的股息不包含在内。")
        if sm["usdcny"] and sm["cny"] is not None:
            st.write(f'按 1 美元兑 {sm["usdcny"]:.4f} 元折算，股票盈亏 {money(sm["stock"]*sm["usdcny"],"¥",True)}'
                     f'，汇率及换汇影响 {money(sm["fx"],"¥",True)}，合计 {money(sm["cny"],"¥",True)}。')
        if sm["usdhkd"]:
            st.caption(f'港元金额按 {sm["day"]} 的日汇率折算，1 美元兑 {sm["usdhkd"]:.4f} 港元估算。银行的报价时点、换汇价和成本可能有差异。')


@st.cache_data(ttl=3600, show_spinner=False)
def _fx(day):
    return market_data.report_fx(day)


_cookie_bridge = components.declare_component("cookie_bridge", path=str(Path(__file__).parent / "cookie_bridge"))


def _set_tokens(tokens, remember=None):
    st.session_state["sb_tokens"] = tokens
    if remember is not None:
        st.session_state["sb_remember"] = remember
    st.session_state.pop("sb_logged_out", None)


def _read_cookie():
    """本机能从请求头读到；Streamlit Cloud 的代理会去掉自定义 cookie，只能等浏览器端组件回传。
    返回 None 表示浏览器还没回话，"" 表示确实没有。"""
    try:
        rt = st.context.cookies.get(COOKIE)
    except Exception:
        rt = None
    return rt or _cookie_bridge(name=COOKIE, key="cookie_bridge", default=None)


def _session():
    tok = st.session_state.get("sb_tokens")
    if not tok and not st.session_state.get("sb_logged_out"):
        rt = _read_cookie()
        if rt is None:
            st.session_state["sb_cookie_pending"] = True
        if rt:
            try:
                tok = cloud_api.refresh(rt)
                _set_tokens(tok, remember=True)
            except Exception:
                st.session_state["sb_logged_out"] = True
    if not tok:
        return None
    return cloud_api.Session(tok, on_refresh=_set_tokens)


def _sync_cookie():
    """Supabase 的续期令牌每次使用后都会换新，所以每次运行结束都把最新的写回浏览器。"""
    tok = st.session_state.get("sb_tokens")
    if tok and st.session_state.get("sb_remember"):
        value, age = tok["refresh_token"], COOKIE_DAYS * 86400
    elif st.session_state.get("sb_logged_out") or (tok and not st.session_state.get("sb_remember")):
        value, age = "", 0
    else:
        return
    if st.session_state.get("sb_cookie_written") == (value, age):
        return
    st.session_state["sb_cookie_written"] = (value, age)
    cookie = json.dumps(f"{COOKIE}={value}; path=/; max-age={age}; SameSite=Lax; Secure")
    components.html(f"<script>try{{parent.document.cookie={cookie}}}catch(e){{document.cookie={cookie}}}</script>", height=0)


def _reset_by_email():
    """接入自有发信服务（SMTP）并在邮件模板里加入 {{ .Token }} 后，在 Secrets 里设 reset_by_email = true。"""
    try:
        return bool(st.secrets["supabase"].get("reset_by_email"))
    except Exception:
        return False


def _login_box():
    st.caption("每个人只能看到自己的数据。请设置一个**新的**密码，不要和银行、邮箱的密码相同；"
               "本网站永远不会向你索要银行账号密码。")
    mode = st.radio("操作", ["登录", "注册新账号", "忘记密码"], horizontal=True, label_visibility="collapsed")
    if mode == "登录":
        with st.form("login"):
            email = st.text_input("邮箱")
            pw = st.text_input("密码", type="password")
            remember = st.checkbox(f"在这台设备上保持登录（{COOKIE_DAYS} 天）", value=True,
                                   help="公用电脑请不要勾选")
            if st.form_submit_button("登录", type="primary"):
                try:
                    _set_tokens(cloud_api.sign_in(email.strip(), pw), remember=remember)
                    st.rerun()
                except cloud_api.CloudError as e:
                    st.error(str(e))
    elif mode == "注册新账号":
        with st.form("signup"):
            email = st.text_input("邮箱")
            pw = st.text_input("密码（至少 8 位）", type="password")
            pw2 = st.text_input("再输一次密码", type="password")
            if st.form_submit_button("注册", type="primary"):
                if pw != pw2:
                    st.error("两次密码不一样")
                elif len(pw) < 8:
                    st.error("密码至少 8 位")
                else:
                    try:
                        r = cloud_api.sign_up(email.strip(), pw)
                        if r.get("access_token"):
                            st.session_state["sb_tokens"] = r
                            st.rerun()
                        st.success("注册成功！请切换到「登录」。如果提示邮箱未验证，请到邮箱点击确认链接（可能在垃圾邮件里）。")
                    except cloud_api.CloudError as e:
                        st.error(str(e))
    elif not _reset_by_email():
        st.info("忘记密码暂时需要联系网站管理员处理。请把密码记在手机备忘录或密码管理器里。")
    else:
        email = st.text_input("注册时用的邮箱", key="rs_email")
        if st.button("发送验证码"):
            try:
                cloud_api.reset_password(email.strip())
                st.success("如果这个邮箱注册过，验证码已发出（注意查看垃圾邮件）。")
            except cloud_api.CloudError as e:
                st.error(str(e))
        with st.form("reset"):
            code = st.text_input("邮件里的 6 位验证码")
            pw = st.text_input("新密码（至少 8 位）", type="password")
            if st.form_submit_button("重设密码"):
                try:
                    s = cloud_api.Session(cloud_api.verify_recovery(email.strip(), code))
                    s.update_password(pw)
                    st.session_state["sb_tokens"] = s.tokens
                    st.success("密码已更新，已为你登录。")
                    st.rerun()
                except cloud_api.CloudError as e:
                    st.error(str(e))


def _signed(x, unit, digits=2):
    return f"{'+' if x >= 0 else '−'}{unit}{abs(x):,.{digits}f}"


def _card(label, main, sub, color=None):
    style = f"color:{color};" if color else ""
    return (f'<div class="ui-card" style="height:100%;margin:0">'
            f'<div style="color:{ui.MUTED};font-size:14px">{label}</div>'
            f'<div class="ui-num" style="font-size:26px;font-weight:700;{style}line-height:1.3">{main}</div>'
            f'<div style="color:{ui.MUTED};font-size:13px">{sub}</div></div>')


def _logout(s=None):
    if s is not None:
        cloud_api.logout(s.tokens["access_token"])
    st.session_state.pop("sb_tokens", None)
    st.session_state["sb_logged_out"] = True


def current_session():
    """整页只调用一次（读 cookie 的组件每次运行只能出现一次），结果交给「总览」和「我的账户」共用。"""
    return _session() if cloud_api.enabled() else None


def account_tab(s):
    if not cloud_api.enabled():
        st.info("账户功能还在准备中，敬请期待。")
        return
    _account_body(s)
    _sync_cookie()


def _account_body(s):
    if s is None:
        if st.session_state.pop("sb_cookie_pending", False):
            st.caption("正在恢复登录…")
        ui.section("我的账户", "登录后可查看持仓、记录买卖和入金、复盘投资判断。")
        _login_box()
        return
    try:
        shares = s.shares()
    except cloud_api.CloudError:
        st.error("无法读取账户权限，请刷新或重新登录。")
        if st.button("重新登录"):
            _logout()
            st.rerun()
        return
    shared_to_me = [r for r in (shares or []) if r.get("viewer") == s.uid]
    owner = s.uid
    if shared_to_me:
        names = {s.uid: "我自己的账户"} | {r["owner"]: f"{r['owner_email']} 的账户（只读）" for r in shared_to_me}
        owner = st.selectbox("查看", list(names), format_func=names.get)
    readonly = owner != s.uid
    views = {"positions": "持仓", "book": "记账", "records": "流水", "review": "复盘", "settings": "设置"}
    if readonly:
        del views["book"]
        st.info("正在查看家人共享的只读账户。")
    view = ui.section_nav("account", views)
    if view == "settings":
        st.caption(f"当前登录　{s.email}")
        if st.button("退出登录"):
            _logout(s)
            st.rerun()
        _share_box(s, shares)
        _mail_guide()
        return
    try:
        dep, tr = s.rows("deposits", owner=owner), s.rows("trades", owner=owner)
    except cloud_api.CloudError:
        st.error("账本暂时无法读取，请刷新重试或在设置中重新登录。")
        return
    if message := st.session_state.pop("saved_record", None):
        st.success(message)
    if view == "positions":
        if not dep and not tr:
            st.info("账户里还没有记录。")
            if not readonly:
                st.button("记第一笔入金", on_click=ui.go, args=("account", "book"))
            return
        pos, sm = account_report(dep, tr)
        show_overview(sm)
        _positions(pos, sm)
        if readonly:
            _signal_box(s, owner)
    elif view == "review":
        import site_decisions
        try:
            review_payload = ((s.get_paper(owner) or {}).get("payload") or {})
        except cloud_api.CloudError:
            st.error("复盘记录读取失败，请刷新重试。")
            return
        site_decisions.render(s, owner, tr, readonly, review_payload)
        _whatif_box(review_payload)
        _monthly_box(s, owner)
    elif view == "records":
        _records(s, dep, tr, readonly)
    elif not readonly:
        _book(s, dep, tr)


def _book(s, dep, tr):
    mode = ui.pills("记一笔", ["买入", "卖出", "入金"], key="book_kind", default="买入" if dep else "入金")
    if mode == "入金":
        with st.form("dep"):
            day = st.date_input("到账日期")
            a, b = st.columns(2)
            cny = a.number_input("转出人民币", min_value=0.0, step=500.0)
            usd = b.number_input("到账美元", min_value=0.0, step=1.0)
            note = st.text_input("备注（可选）")
            if st.form_submit_button("保存入金", type="primary"):
                if usd <= 0:
                    st.error("请填写到账美元。")
                    return
                s.insert("deposits", [{"date": str(day), "cny": cny, "usd": usd, "note": note}])
                st.session_state["_history_kind_last"] = "入金"
                st.session_state.saved_record = f"已记入 {day} 到账的 ${usd:,.2f}。"
                ui.go("account", "records")
                st.rerun()
        return
    with st.form("trade_" + mode):
        a, b = st.columns(2)
        day = a.date_input("成交日期（美东）", value=pd.Timestamp.now(tz="America/New_York").date())
        ticker = b.text_input("股票代码", placeholder="如 QQQM").strip().upper()
        a, b, c = st.columns(3)
        qty = a.number_input("成交股数", min_value=0.0, value=1.0, step=1.0, format="%.4f")
        price = b.number_input("成交均价（美元）", min_value=0.0, step=.01, format="%.4f")
        fee = c.number_input("费用（美元）", min_value=0.0, step=.01)
        note = st.text_input("备注（可选）")
        if st.form_submit_button("保存" + mode, type="primary"):
            import re
            if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", ticker) or price <= 0 or qty <= 0:
                st.error("请核对股票代码、正数股数和成交均价。")
                return
            if mode == "卖出":
                held = sum(float(r["shares"]) for r in tr if r["ticker"] == ticker and str(r["date"]) <= str(day))
                if qty > held + 1e-9:
                    st.error(f"截至当日账本持有 {held:g} 股，请核对股数或补录此前的买入。")
                    return
            s.insert("trades", [{"date": str(day), "ticker": ticker, "shares": qty if mode == "买入" else -qty,
                                 "price_usd": price, "fee_usd": fee, "note": note}])
            st.session_state["_history_kind_last"] = "全部成交"
            st.session_state.saved_record = f"已记入 {day} {mode} {ticker} {qty:g} 股。"
            ui.go("account", "records")
            st.rerun()


HSBC_SENDERS = ("HSBC@notification.hsbc.com.hk", "hsbc.notifications@message.hsbc.com.hk",
                "hsbc.communications@message.hsbc.com.hk", "donotreply@mail.hsbc.com.hk")


def _mail_guide():
    ui.section("汇丰成交自动记账", "配置完成且邮箱授权有效时，电脑每 10 分钟检查一次成交邮件。请用券商回单核对入账结果。")
    flow = "".join(f'<div class="ui-step"><b>{a}</b><span>{b}</span></div>' for a, b in (
        ("汇丰", "成交后发邮件到你的 Outlook"), ("Outlook 规则", "原样重定向到 QQ 邮箱"),
        ("你的 Mac", "每 10 分钟读一次 QQ 邮箱"), ("网站 + 微信", "写入记录、同步、推送确认")))
    st.markdown(f'<div class="ui-flow">{flow}</div>', unsafe_allow_html=True)
    senders = "".join(f"<code>{x}</code><br>" for x in HSBC_SENDERS)
    ui.card(f'''<div class="ui-guide">
<p><b>第 1 步 · 汇丰 App 打开成交邮件</b><br>「设定 → 通知 / 提示」里打开证券交易执行的电邮提示，并确认登记的电邮是你的 Outlook 地址。</p>
<p><b>第 2 步 · Outlook 新建规则</b>（网页版：设置 → 邮件 → 规则 → 添加规则）<br>
条件选 <b>From（发件人）</b>，一次填入下面四个汇丰地址（满足任意一个即可）：<br>{senders}
操作选 <b>Redirect to（重定向到）</b>你的 QQ 邮箱，勾选“停止处理更多规则”，保存。</p>
<p><b>第 3 步 · QQ 邮箱开启 IMAP</b><br>QQ 邮箱 → 设置 → 账户 → 开启 IMAP/SMTP，生成<b>授权码</b>；在 Mac 上运行
<code>python hsbc_mail.py setup</code>，授权码由你自己输入，只存在 Mac 的钥匙串里。</p>
<p><b>第 4 步 · 验证</b><br>下一笔成交后 10 分钟内应收到“已自动记账”的微信，并在「记账」里看到这笔记录。</p></div>''')
    with st.expander("常见问题"):
        st.markdown(
            "- **为什么要“重定向”而不是“转发”？** 重定向会保留汇丰原来的发件人，程序靠它认出这是汇丰邮件。\n"
            "- **规则里“立即运行”是灰色的？** 正常。Outlook 不允许对带转发 / 重定向的规则手动运行，它只处理之后新到的邮件。\n"
            "- **漏了一笔怎么办？** 在 Outlook 里把那封成交邮件手动转发到 QQ 邮箱，标题保持原样；程序会从正文里取汇丰原邮件的时间，交易日期不会记错。\n"
            "- **只填 `hsbc` 关键字行不行？** 不行。“From” 条件需要完整地址；关键字要用“Sender address includes”，"
            "而且多个条件之间是“并且”关系，混用容易一封都不匹配。\n"
            "- **会不会记重？** 不会。同一个交易编号只记一次。\n"
            "- **佣金呢？** 邮件里没有佣金，先记 0，月结单出来后在记录里补上。")
    st.caption("这套流程依赖你自己电脑上的记账程序，目前只对网站作者本人的账户生效。")


def _features(items):
    width = 300 if len(items) % 2 == 0 else 180
    st.markdown(f'<div class="ui-feats" style="grid-template-columns:repeat(auto-fit,minmax(min(100%,{width}px),1fr))">' + "".join(
        f'<div class="ui-feat"><div class="k">{a}</div><div class="t">{b}</div><div class="d">{c}</div></div>'
        for a, b, c in items) + "</div>", unsafe_allow_html=True)


def ai_tab(s):
    ui.section("AI 研究", "查看个股研究、问答和历史体检。请核对每份报告的日期和数据来源。")
    if s is None:
        _features([("个股研究", "输入名字就能查", "英伟达、AAPL、SpaceX 都行。技术面、基本面、消息面三份报告，多空辩论后给出买入 / 观望 / 卖出和仓位上限。"),
                   ("问一个问题", "像问老师一样", "“利率涨了为什么纳指跌？”结合你的持仓用大白话回答。"),
                   ("每日持仓体检", "成绩公开", "每天早上给你持有的个股做一次多空体检，1 周 / 1 个月后和纳指比，判断对不对一目了然。")])
        ui.origin("research")
        st.button("前往我的账户登录", on_click=ui.go, args=("account",))
        return
    _ai_desk(s)
    _review_box(s, s.uid)
    ui.origin("research")


def _records(s, dep, tr, readonly=False):
    category = ui.pills("流水类型", ["全部成交", "待核成交", "入金"], key="history_kind", label_visibility="collapsed")
    deposits = category == "入金"
    raw = dep if deposits else tr
    if not raw:
        st.info("暂无相关记录。")
        return
    df = pd.DataFrame(raw).sort_values(["date", "id"], ascending=False)
    if deposits:
        cols = {"date": "日期", "usd": "到账美元", "cny": "转出人民币", "note": "备注"}
    else:
        if category == "待核成交":
            df = df[ledger.pending(df)]
        symbols = sorted(df["ticker"].unique())
        if symbols:
            selected = st.selectbox("按股票筛选", ["全部股票"] + symbols)
            if selected != "全部股票":
                df = df[df.ticker == selected]
        df = df.copy()
        df["方向"] = df["shares"].apply(lambda qty: "买入" if qty > 0 else "卖出")
        df["股数"] = df["shares"].abs()
        cols = {"date": "美东日期", "ticker": "股票", "方向": "方向", "股数": "股数",
                "price_usd": "价格 $", "fee_usd": "费用 $", "note": "备注"}
    if df.empty:
        st.info("暂无相关记录。")
        return
    st.caption(f"共 {len(df)} 笔，最近一笔在 {df.iloc[0]['date']}。")
    st.dataframe(df[list(cols)].rename(columns=cols), hide_index=True, width="stretch")
    if not readonly:
        with st.expander("删除记错的记录"):
            table = "deposits" if deposits else "trades"
            pick = st.multiselect("选择要删除的记录", df["id"], key=f"del_{table}",
                                  format_func=lambda i: " · ".join(str(v) for v in df.loc[df["id"] == i, list(cols)[:-1]].iloc[0]))
            if pick and st.button("确认删除", key=f"btn_{table}"):
                s.delete(table, pick)
                st.rerun()


INVITE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _hash(code):
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def _share_box(s, shares):
    with st.expander("家人共享（只读查看）"):
        if shares is None:
            st.info("家人共享功能还没开通：管理员需要先在数据库里运行 cloud/share.sql。")
            return
        now = pd.Timestamp.now(tz="UTC")
        mine = [r for r in shares if r["owner"] == s.uid]
        viewers = [r for r in mine if r.get("viewer")]
        pending = [r for r in mine if not r.get("viewer") and r.get("code_hash") and pd.Timestamp(r["expires_at"]) > now]
        to_me = [r for r in shares if r.get("viewer") == s.uid]

        st.markdown("**让家人查看我的账户**：家人用**自己的账号**登录，输入你给的邀请码，就能看到你的持仓和盈亏，"
                    "但不能记账、不能删除。你的密码不需要告诉任何人，随时可以取消。")
        for r in viewers:
            a, b = st.columns([4, 1])
            a.markdown(f"✅ {html.escape(r.get('viewer_email') or '家人')} 可以查看")
            if b.button("取消授权", key=f"rm_{r['id']}"):
                s.remove_share(r["id"])
                st.rerun()
        for r in pending:
            a, b = st.columns([4, 1])
            exp = pd.Timestamp(r["expires_at"]).tz_convert("Asia/Shanghai")
            a.markdown(f"⏳ 一个邀请码还没被使用（{exp:%m-%d %H:%M} 前有效）")
            if b.button("作废", key=f"rm_{r['id']}"):
                s.remove_share(r["id"])
                st.rerun()
        shown = st.session_state.pop("sb_new_invite", None)
        if shown:
            st.success(f"邀请码：**{shown}**  \n24 小时内有效，只能用一次。请当面或用微信发给家人，不要发到群里。")
        with st.form("invite", clear_on_submit=True):
            pw = st.text_input("为了确认是你本人，请再输入一次你的登录密码", type="password")
            if st.form_submit_button("生成邀请码"):
                try:
                    cloud_api.sign_in(s.email, pw)
                except cloud_api.CloudError:
                    st.error("密码不对，没有生成邀请码")
                else:
                    code = "".join(secrets.choice(INVITE_CHARS) for _ in range(8))
                    s.create_invite(_hash(code))
                    st.session_state["sb_new_invite"] = code
                    st.rerun()

        st.divider()
        st.markdown("**查看家人的账户**：输入家人给你的邀请码。")
        for r in to_me:
            a, b = st.columns([4, 1])
            a.markdown(f"👀 你可以查看 {html.escape(r['owner_email'])} 的账户（在页面最上方切换）")
            if b.button("不再查看", key=f"rm_{r['id']}"):
                s.remove_share(r["id"])
                st.rerun()
        with st.form("redeem", clear_on_submit=True):
            code = st.text_input("邀请码（8 位）")
            if st.form_submit_button("确认"):
                try:
                    who = s.redeem(code.strip().upper())
                    st.session_state["sb_redeemed"] = who
                    st.rerun()
                except cloud_api.CloudError as e:
                    st.error(str(e))
        who = st.session_state.pop("sb_redeemed", None)
        if who:
            st.success(f"成功！现在可以在页面最上方切换查看 {who} 的账户。")


def _signal_box(s, owner):
    try:
        snap = s.get_paper(owner)
    except cloud_api.CloudError:
        return
    sig = ((snap or {}).get("payload") or {}).get("signals")
    if sig:
        signal_card(sig, snap["updated_at"])


def signal_card(sig, updated_at, confidence=None, stars=None):
    updated = pd.Timestamp(updated_at).tz_convert("Asia/Shanghai")
    age = (pd.Timestamp.now(tz="Asia/Shanghai").normalize() - pd.Timestamp(sig["date"]).tz_localize("Asia/Shanghai")).days
    rows = ""
    for r in sig["rows"]:
        chg = f'<span style="color:{UP if r["chg"] >= 0 else DOWN}"> {r["chg"]:+.2%}</span>' if r.get("chg") is not None else ""
        conf = ""
        if confidence:
            n, basis = confidence(r["asset"], r["signal"])
            conf = (f'<div style="font-size:12px;color:#6b7280;margin-top:2px">把握度 {stars(n)} · {html.escape(basis)}</div>')
        rows += (f'<div style="display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-top:1px solid #eef0f3">'
                 f'<span style="background:{r["color"]};color:#fff;border-radius:6px;padding:2px 8px;font-weight:700;'
                 f'white-space:nowrap;font-size:14px">{html.escape(r["signal"])}</span>'
                 f'<div><div style="font-weight:600">{html.escape(r["asset"])}{chg}</div>'
                 f'<div style="font-size:14px;line-height:1.5">{html.escape(r["why"])}</div>'
                 f'<div style="font-size:12px;color:#9ca3af">规则：{html.escape(r["rule"])}</div>{conf}</div></div>')
    stale = (f'<div style="color:#d97706;font-size:13px">这是 {age} 天前的信号（电脑当天可能没开机），以汇丰 App 的价格为准。</div>'
             if age > 0 else "")
    st.markdown(
        f'<div style="padding:14px 16px;border-radius:12px;background:#f9fafb;margin:6px 0 12px">'
        f'<div style="display:flex;justify-content:space-between;align-items:baseline">'
        f'<b style="font-size:18px">今日信号</b><span style="color:#6b7280;font-size:12px">更新于 {updated:%m-%d %H:%M}</span></div>'
        f'<div style="font-size:20px;font-weight:700;margin:6px 0 2px">{html.escape(sig["headline"])}</div>{stale}'
        f'{rows}</div>', unsafe_allow_html=True)
    st.caption("红色标签 = 买入 / 加码，绿色 = 卖出 / 考虑卖出，蓝色 = 持有不动，灰色 = 只观察。"
               "信号全部来自写死的规则，不构成投资建议；工具不会替你下单。")


def _whatif_box(payload):
    w = payload.get("whatif") or {}
    advice = [r for r in w.get("rows", []) if r["kind"] == "建议"]
    if not advice:
        return
    with st.expander(f"原始提醒日志 · {w['since']} 至 {w['asof']}", expanded=False):
        st.markdown("**当时给过哪些建议，价格后来怎么走？**")
        st.caption("旧版“全部照做”把同一持仓的重复提醒逐条计入，还可能让模拟卖出超过持股数。"
                   "组合排名已撤下。下表保留原始建议，收益栏是从提醒对应交易日收盘算起的标的涨跌。")
        rows = []
        for r in advice:
            row = {"提醒日期": r["date"], "对应交易日": r.get("session"), "原始建议": r["advice"]}
            for key, label in (("1天", "1 日后"), ("1周", "5 日后"), ("1月", "21 日后")):
                value = (r.get("h") or {}).get(key)
                row[label] = "—" if value is None else f"{value:+.2%}"
            rows.append(row)
        st.dataframe(rows, hide_index=True)
        st.caption("同一交易日或同一持仓可能有多条提醒。可选退出、分周买入和风险控制各有目的，单笔执行请以成交单核实。")


def _monthly_box(s, owner):
    try:
        snap = s.get_paper(owner)
    except cloud_api.CloudError:
        return
    r = ((snap or {}).get("payload") or {}).get("monthly")
    if not r:
        return
    rate = r.get("usdcny") or 0
    partial = f"（截至 {r['asof'][5:]}）" if r["asof"][:7] == r["month"] else ""
    with st.expander(f"月度复盘 · {r['month']}{partial}", expanded=False):
        cols = st.columns(2)
        for col, (k, name) in zip(cols, (("actual", "你的实际"), ("dca", "按每笔买入金额配指数"))):
            v = r["pnl"][k]
            col.markdown(_card(f"{name} · 本月", _signed(v * rate, "¥", 0), _signed(v, "$", 2), UP if v >= 0 else DOWN),
                         unsafe_allow_html=True)
        if r.get("market"):
            st.caption("同期市场：" + "，".join(f"{t} {v:+.1%}" for t, v in r["market"].items())
                       + "。一个月的涨跌基本是运气，长期坚持才看得出差别。")
        if "follow" not in r["pnl"] and (c := r.get("coach")):
            ui.card(f'<div class="ui-note">AI 教练点评（Grok）</div>'
                    f'<div style="font-size:14px;line-height:1.8"><b>做得好：</b>{html.escape(c["good"])}'
                    + (f'<br><b>可以改进：</b>{html.escape(c["improve"])}' if c.get("improve") else "")
                    + f'<br><b>下个月记住：</b>{html.escape(c["next"])}</div>', f"border-left:3px solid {ui.ACT}")
        if r["n_advice"]:
            st.caption(f"原始日志共 {r['n_advice']} 条提醒。独立分歧笔数见上方分歧复盘。")
        for x in r.get("missed", []) + [f"计划外：{u}" for u in r.get("unplanned", [])]:
            st.markdown(f'<div style="font-size:14px;color:#4b5563">· {html.escape(x)}</div>', unsafe_allow_html=True)
        st.markdown("**仓位检查**")
        st.markdown("".join(
            f'<div style="font-size:14px;line-height:1.7">{"✅" if x["ok"] else "⚠️"} {html.escape(x["item"])}：'
            f'{html.escape(x["value"])}{"　" + html.escape(x["tip"]) if x["tip"] else ""}</div>' for x in r["risk"]),
            unsafe_allow_html=True)
        if len(r.get("history", [])) > 1:
            import plotly.graph_objects as go
            fig = go.Figure()
            for key, name, color in (("actual", "你的实际", "#2563eb"), ("dca", "按每笔买入金额配指数", "#9ca3af")):
                fig.add_bar(x=[h["month"] for h in r["history"]], y=[h[key] for h in r["history"]], name=name,
                            marker_color=color)
            fig.update_layout(height=240, margin=dict(l=0, r=0, t=30, b=0), barmode="group",
                              title=dict(text="每月浮动盈亏变化（美元）", font=dict(size=14)),
                              legend=dict(orientation="h", y=-0.25), yaxis=dict(tickprefix="$"))
            st.plotly_chart(fig, config={"displayModeBar": False})


STANCE_COLORS = {"偏多": UP, "中性": "#6b7280", "偏空": DOWN}


def _review_box(s, owner):
    try:
        snap = s.get_paper(owner)
    except cloud_api.CloudError:
        return
    data = ((snap or {}).get("payload") or {}).get("reviews")
    if not data or not data.get("items"):
        return
    latest = max(str(item.get("date", "")) for item in data["items"].values())
    with st.expander(f"持仓体检 · 最近行情 {latest}", expanded=False):
        if latest < market_data.expected_session().strftime("%F"):
            st.caption("本期尚未更新，以下为此前生成的分析。")
        ui.origin("ai_review")
        st.caption("由大模型根据行情、财务和新闻数据生成，**只是参考，不是信号**：今天该不该操作以上面的规则信号为准。")
        for t, r in data["items"].items():
            color = STANCE_COLORS.get(r["stance"], "#6b7280")
            st.markdown(
                f'<div style="display:flex;gap:10px;align-items:baseline;margin-top:8px">'
                f'<span style="background:{color};color:#fff;border-radius:6px;padding:2px 8px;font-weight:700">{html.escape(r["stance"])}</span>'
                f'<b style="font-size:17px">{html.escape(t)}</b><span style="color:#6b7280;font-size:13px">{html.escape(str(r.get("name", "")))} · '
                f'${r["price"]:,.2f} · 把握{html.escape(str(r.get("confidence", "")))} · 美东 {r["date"][5:]}</span></div>'
                f'<div style="font-size:15px;margin:4px 0 6px">{html.escape(str(r.get("summary", "")))}</div>', unsafe_allow_html=True)
            a, b = st.columns(2)
            a.markdown(f'<div style="padding:10px 12px;border-radius:10px;background:#fef2f2;height:100%">'
                       f'<b style="color:{UP}">看多理由</b><ul style="margin:4px 0 0;padding-left:18px;font-size:14px">'
                       + "".join(f"<li>{html.escape(x)}</li>" for x in r.get("bull") or []) + "</ul></div>", unsafe_allow_html=True)
            b.markdown(f'<div style="padding:10px 12px;border-radius:10px;background:#f0fdf4;height:100%">'
                       f'<b style="color:{DOWN}">看空理由</b><ul style="margin:4px 0 0;padding-left:18px;font-size:14px">'
                       + "".join(f"<li>{html.escape(x)}</li>" for x in r.get("bear") or []) + "</ul></div>", unsafe_allow_html=True)
            extra = []
            if r.get("risks"):
                extra.append("<b>接下来留意：</b>" + "；".join(html.escape(x) for x in r["risks"]))
            if r.get("rule"):
                extra.append(f"<b>规则信号：</b>{html.escape(r['rule'])}")
            if r.get("vs_rule"):
                extra.append(f"<b>AI 对规则的看法：</b>{html.escape(r['vs_rule'])}")
            if extra:
                st.markdown('<div style="font-size:14px;line-height:1.6;margin:6px 0 4px">' + "<br>".join(extra) + "</div>",
                            unsafe_allow_html=True)
        tr = data.get("track") or {}
        by = tr.get("by") or {}
        scored = {k: v for k, v in by.items() if v.get("n")}
        if scored:
            st.markdown("**AI 看法的成绩**（偏多后跑赢 QQQM 算对，偏空后跑输算对，中性不计）："
                        + "，".join(f"{k}后对了 {v['right']}/{v['n']}" for k, v in scored.items()))
        else:
            st.caption(f"AI 已给出 {tr.get('n', 0)} 次看法，满 1 周后开始打分。成绩差就说明它不值得听。")


ACTION_COLORS = {"买入": UP, "小仓位试水": "#f97316", "观望": "#6b7280", "持有": "#6b7280", "减仓": "#0d9488", "卖出": DOWN}
VIEW_COLORS = {"偏多": UP, "中性": "#6b7280", "偏空": DOWN}


def _research_card(r):
    d = r["decision"]
    color = ACTION_COLORS.get(d.get("action"), "#6b7280")
    st.markdown(
        f'<div style="display:flex;gap:10px;align-items:baseline;flex-wrap:wrap">{ui.tag(d.get("action", ""), color)}'
        f'<b style="font-size:17px">{html.escape(r["ticker"])}</b><span class="ui-note">{html.escape(str(r.get("name", "")))} · '
        f'${r["price"]:,.2f} · 把握{html.escape(str(d.get("confidence", "")))} · 美东 {r["date"][5:]}</span></div>'
        f'<div style="font-size:16px;font-weight:600;margin:6px 0">{html.escape(str(d.get("summary", "")))}</div>',
        unsafe_allow_html=True)
    t1, t2, t3 = st.tabs(["结论和计划", "三位分析师", "多空辩论"])
    with t1:
        st.markdown("".join(f"- {html.escape(x)}\n" for x in d.get("reasons") or []))
        rows = [(k, d.get(v)) for k, v in (("仓位", "position"), ("怎么做", "plan"), ("认错离场", "stop"),
                                           ("会改变判断", "change"), ("适合持有", "horizon")) if d.get(v)]
        st.markdown('<table class="ui-table">' + "".join(
            f'<tr><td style="white-space:nowrap;color:{ui.MUTED}">{k}</td><td>{html.escape(str(v))}</td></tr>' for k, v in rows)
                    + "</table>", unsafe_allow_html=True)
    with t2:
        for k, rep in r["reports"].items():
            extra = [f"{label}：{rep[f]}" for f, label in (("valuation", "估值"), ("support", "支撑"), ("resistance", "压力"))
                     if rep.get(f)]
            st.markdown(f'{ui.tag(rep.get("view", ""), VIEW_COLORS.get(rep.get("view"), "#6b7280"))} <b>{k}分析师</b>',
                        unsafe_allow_html=True)
            st.markdown("".join(f"- {html.escape(x)}\n" for x in rep.get("points", []) + extra + rep.get("events", [])))
    with t3:
        a, b = st.columns(2)
        for col, key, label, bg, fg in ((a, "bull", "看多研究员", "#fef2f2", UP), (b, "bear", "看空研究员", "#f0fdf4", DOWN)):
            side = r["debate"][key]
            col.markdown(f'<div style="padding:10px 12px;border-radius:10px;background:{bg}"><b style="color:{fg}">{label}</b>'
                         f'<ul style="margin:4px 0 0;padding-left:18px;font-size:14px">'
                         + "".join(f"<li>{html.escape(x)}</li>" for x in side.get("points", []))
                         + f'</ul><div class="ui-note">反驳对方：{html.escape(str(side.get("rebut", "")))}</div></div>',
                         unsafe_allow_html=True)


def _ai_desk(s):
    try:
        snap = s.get_paper()
    except cloud_api.CloudError:
        st.caption("暂时连不上数据库，稍后再试。")
        return
    payload = (snap or {}).get("payload") or {}
    reqs, answers = payload.get("requests") or [], payload.get("answers") or {}
    with st.form("ai_ask", clear_on_submit=True):
        kind = st.radio("想做什么", ["个股研究", "问一个问题"], horizontal=True, label_visibility="collapsed")
        q = st.text_input("内容", placeholder="个股研究：输入名字或代码，如 英伟达、AAPL；问问题：如 为什么利率涨了纳指会跌？",
                          label_visibility="collapsed")
        if st.form_submit_button("提交", type="primary") and q.strip():
            entry = {"id": secrets.token_hex(4), "kind": "research" if kind == "个股研究" else "ask",
                     "q": q.strip()[:200], "at": pd.Timestamp.now(tz="Asia/Shanghai").isoformat()}
            s.edit_paper(lambda p: p.update(requests=(p.get("requests") or [])[-29:] + [entry]))
            st.rerun()
    st.caption("研究任务由已配置的电脑处理，需要电脑在线、网络连通和有效的 AI 服务授权。若长期排队，请检查这三项。")
    if not reqs:
        return
    if st.button("刷新结果"):
        st.rerun()
    for i, r in enumerate(reversed(reqs[-8:])):
        a = answers.get(r["id"]) or {}
        label = ("个股研究" if r["kind"] == "research" else "问答") + f" · {r['q']}"
        when = pd.Timestamp(r["at"]).tz_convert("Asia/Shanghai")
        if a.get("status") == "done":
            res = a["result"]
            head = f"{res['decision']['action']} · " if r["kind"] == "research" else ""
            with st.expander(f"{head}{label}（{when:%m-%d %H:%M}）", expanded=i == 0):
                if r["kind"] == "research":
                    _research_card(res)
                else:
                    st.markdown(res["answer"])
        else:
            state = {"running": "AI 正在研究…", "error": f"没成功：{a.get('error', '')}"}.get(a.get("status"), "排队中，等你的 Mac 接单")
            st.markdown(f'<div class="ui-row"><span class="ui-note">{when:%m-%d %H:%M}</span>'
                        f'<span style="flex:1">{html.escape(label)}</span><span class="ui-note">{html.escape(state)}</span></div>',
                        unsafe_allow_html=True)
    st.caption("AI 会出错。个股研究的每条建议都会被记录，1 周、1 个月后和纳指比，成绩显示在下面的「每日持仓体检」里。")
