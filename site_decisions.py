"""Authenticated account review UI."""
import pandas as pd
import streamlit as st

import cloud_api
import decision_journal as dj


def _save(s, edit):
    try:
        s.edit_paper(edit)
    except (cloud_api.CloudError, ValueError) as exc:
        st.error(str(exc))
    else:
        st.rerun()


def _new(s, trades, owner):
    with st.expander("补记一条建议或对话中的分歧"):
        with st.form("new_decision_" + owner):
            left, right = st.columns(2)
            ticker = left.text_input("股票代码")
            now = pd.Timestamp.now(tz="Asia/Shanghai")
            day = right.date_input("建议发出日期（北京时间）", value=now.date())
            clock = right.time_input("建议发出时间（北京时间）", value=now.floor("min").time())
            date_only = st.checkbox("历史建议仅知道对应的美股交易日期")
            action = left.selectbox("当时建议的方向", list(dj.SIDES), format_func=dj.SIDES.get)
            kind = right.selectbox("建议用途", ["持仓判断", "定投", "奖赏"])
            qty = left.number_input("建议交易股数（持有填 0）", min_value=0., step=1.)
            price = right.number_input("参考价或限价（美元）", min_value=0., step=.01)
            limit = st.checkbox("这是一笔限价建议")
            text = st.text_input("当时的建议原文", max_chars=1000)
            why = st.text_area("当时给这条建议的理由", max_chars=2000)
            if st.form_submit_button("保存建议并登记分歧"):
                try:
                    when = pd.Timestamp.combine(day,clock).tz_localize("Asia/Shanghai")
                    if not text.strip() or not why.strip() or (when > now if not date_only else day > now.date()):
                        raise ValueError("请填原建议、当时理由和已发生的日期。")
                    if (action != "hold" and qty <= 0) or (limit and price <= 0):
                        raise ValueError("交易建议需要正数股数，限价单还需要限价。")
                    signal = dj.make_signal(trades,ticker,day.isoformat(),action,qty,price,why.strip(),text.strip(),kind,
                                            None if date_only else when.tz_convert("UTC").isoformat(),limit)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    signal["manual_at"] = dj.utc()
                    st.session_state["review_pick_" + owner] = signal["id"]
                    _save(s, lambda p: dj.merge_signal(dj.journal(p)["cases"], signal))


def _confirm(s, case):
    key = case["id"]
    history = case.get("basis_history", {})
    if history:
        at = st.selectbox("从哪次提醒开始有分歧",sorted(history),key="basis_"+key)
        case = {**case, **history[at]}
        if len(history)>1:
            st.text(case["advice"]+" · "+case["why"])
    with st.form("confirm_" + key):
        choice = st.selectbox("你实际的选择", dj.CHOICES)
        reason = st.text_area("你当时的理由", max_chars=2000, placeholder="若当时没有记录，可以留空，之后会标为补记。")
        alt = st.text_input("换买的股票代码（仅换股时填）")
        due = st.date_input("复盘日（美东）", value=pd.Timestamp(dj.default_due(case["start"])).date(),
                            min_value=pd.Timestamp(case["start"]).date())
        a,b,c = st.columns(3)
        held = min(case["held"],case["qty"]) if case["side"] == "sell" else case["held"] if case["side"]=="hold" else 0.
        shares = a.number_input("双方起始持股", min_value=0., value=float(held), step=1.)
        cash = b.number_input("双方起始现金 $", min_value=0., value=round(case["qty"]*case["price"],2) if case["side"]=="buy" else 0., step=1.)
        fee = c.number_input("建议单估算费用 $", min_value=0., step=.01)
        st.caption("只划入这次判断涉及的持股和现金。确认后锁定双方起点与期限。若已过评估期，将标注事后补录。")
        submit, same = st.columns(2)
        confirmed = submit.form_submit_button("确认分歧", type="primary")
        agreed = same.form_submit_button("判断一致，移出待确认")
        if confirmed or agreed:
            try:
                plan = dj.terms(case,choice,reason,str(due),shares,cash,fee,alt.strip() if choice=="换买其他股票" else "") if confirmed else None
                if plan and history:
                    plan["basis"] = history[at]
            except ValueError as exc:
                st.error(str(exc))
                return
            def edit(p):
                live = dj.journal(p)["cases"][key]
                if live.get("plan") or live.get("agreed"):
                    raise ValueError("这笔持仓已经登记过，请刷新查看。")
                if plan:
                    live["plan"] = plan
                else:
                    live["agreed"] = dj.utc()
            _save(s, edit)


def _outcome(s, c, trades, readonly):
    spec = c["plan"]
    if basis := spec.get("basis"):
        st.caption(f'本次比较采用 {basis["day"]} 的建议：{basis["advice"]} · {basis["why"]}')
    st.markdown("**你的实际选择**")
    st.text(spec["choice"] + (" · " + spec["alt"] if spec["alt"] else ""))
    st.text(spec["reason"] or "当时理由待补")
    for note in c.get("notes", []):
        st.caption(f'{note["at"][:10]} 补记 · {note["text"]}')
    st.caption(f'起点为 {spec["shares"]:g} 股 {c["ticker"]} 加 ${spec["cash"]:,.2f} 现金，'
               f'双方均使用此起点。复盘日 {spec["due"]}；登记时间 {spec["recorded_at"][:10]}（UTC）。')
    if pd.Timestamp(spec["recorded_at"]) >= dj.calendar().session_close(spec["due"]):
        st.caption("事后补录 · 复盘期限在结果已可知后登记。")
    elif pd.Timestamp(spec["recorded_at"]) > dj.calendar().session_close(spec.get("basis",c)["start"]):
        st.caption("首次比较日收盘后补录，登记时已可见一部分区间行情。")
    live_fills = dj.related_fills(c, trades)
    res = c.get("result")
    available = dj.related_fills(c,trades,all_rows=True)
    if not readonly and available and not res:
        with st.expander("核对哪些成交属于这次判断"):
            with st.form("match_"+c["id"]):
                options = {f["id"]:f for f in available}
                chosen = st.multiselect("纳入的成交",list(options),default=[f["id"] for f in live_fills],
                    format_func=lambda i:f'{options[i]["date"]} · {options[i]["ticker"]} · {options[i]["shares"]:+g} 股 @ ${options[i]["price"]:.2f}')
                st.caption("若建议在盘中发出，仅勾选信号之后的成交。较早成交或另行投入的资金可以排除。")
                if st.form_submit_button("确认成交归属和时序"):
                    def match(p):
                        record = dj.journal(p)["cases"][c["id"]]
                        if record.get("result"):
                            raise ValueError("记录已经结算，请刷新。")
                        record.update(omit=sorted(set(options)-set(chosen)),after_signal=chosen,matched_at=dj.utc())
                    _save(s,match)
    fills = res["fills"] if res else live_fills
    if fills:
        st.dataframe([{"成交日": f["date"],"代码":f["ticker"],"股数":f["shares"],"成交价 $":f["price"],
                       "费用 $":f["fee"],"账本标注":"待核" if f["provisional"] else "已入账"} for f in fills], hide_index=True)
    else:
        st.caption("账本在这个区间尚无关联成交。")
    if res:
        st.markdown(f'**到期比较**　共同起始价值 ${res["initial"]:,.2f}')
        rows = []
        for i,(key,name) in enumerate((("actual","你的实际"),("model","当时建议"))):
            rows.append({"路径":name,"到期盈亏 $":round(res[key],2),"收益率":f'{res[key]/res["initial"]:+.2%}',
                         "最大回撤":f'{res["drawdowns"][i]:.2%}'})
        st.dataframe(rows, hide_index=True)
        st.caption(f'实际减建议 ${res["actual"]-res["model"]:+,.2f}。建议路径：{res["order"]}。')
        if len(res["curve"]) > 1:
            curve = pd.DataFrame(res["curve"], columns=["美东日期","你的实际","当时建议"]).set_index("美东日期")
            st.line_chart(curve, y_label="每日收盘权益（美元）", height=200)
        if live_fills != fills:
            st.warning("账本成交在结算后有改动。当前展示的是原结算版本。")
            if not readonly and st.button("用修订的账本重新结算并留存原版本", key="redo_"+c["id"]):
                _settle(s,c,trades,True)
        for prior in c.get("prior_results", []):
            st.caption(f'历史结算 {prior["settled_at"][:10]} · 实际 ${prior["actual"]:+.2f}，建议 ${prior["model"]:+.2f}')
    elif not readonly and pd.Timestamp.now(tz="UTC") >= dj.calendar().session_close(spec["due"]):
        st.caption("已到复盘日。本机任务会在收盘行情齐备后结算。")
        if c.get("pending_reason"):
            st.warning(c["pending_reason"])
        if st.button("获取到期行情并结算", key="settle_"+c["id"]):
            _settle(s,c,trades)
    if not readonly:
        with st.form("note_"+c["id"],clear_on_submit=True):
            note = st.text_input("补记你的理由或执行情况", max_chars=2000)
            if st.form_submit_button("追加补记") and note.strip():
                item = {"at":dj.utc(), "text":note.strip()}
                _save(s, lambda p: dj.journal(p)["cases"][c["id"]].setdefault("notes", []).append(item))


def _settle(s,c,trades,revised=False):
    try:
        dj.close_case(s,c,trades,revised=revised)
    except Exception as exc:
        st.warning(f"尚未结算。{exc}")
    else:
        st.rerun()


def render(s, owner, trades, readonly, payload):
    st.subheader("分歧复盘")
    book = payload.get(dj.KEY, {})
    cases = book.get("cases", {})
    confirmed = sum(bool(c.get("plan")) for c in cases.values())
    closed = sum(bool(c.get("result")) for c in cases.values())
    st.caption(f"已确认 {confirmed} 笔分歧，其中 {closed} 笔已到期结算。连续提醒归入首次判断。")
    if not readonly:
        board = payload.get("signals") or {}
        latest = []
        for r in board.get("rows", []):
            ticker = r["asset"].split(" · ")[0]
            try:
                dj.instrument(ticker)
            except ValueError:
                continue
            orders = r.get("orders") or ([{"side":"hold","shares":0,"price":r.get("price")}] if r["signal"] in ("持有","观察") else [])
            for o in orders:
                side = o["side"]
                headline = board.get("headline","")
                purpose = "奖赏" if "奖赏" in headline else "定投" if "定投" in headline else ""
                label = f'{ticker} · {r["signal"]}' + (f' {o["shares"]:g} 股' if o["shares"] else "")
                latest.append(dj.make_signal(trades,ticker,board["date"],side,o["shares"],o.get("price"),
                                             r.get("why",""),label,purpose,board.get("recorded_at"),
                                             side=="buy" and "限价" in r.get("why","")))
        if latest:
            with st.expander("从最近一次建议登记"):
                idx = st.selectbox("建议",range(len(latest)),format_func=lambda i: latest[i]["advice"],key="board_"+owner)
                signal = latest[idx]
                st.text(signal["why"])
                if st.button("记录我有不同判断",key="start_"+owner):
                    st.session_state["review_pick_"+owner] = signal["id"]
                    _save(s,lambda p: dj.merge_signal(dj.journal(p)["cases"],signal))
        _new(s,trades,owner)
    status = lambda c: "已结算" if c.get("result") else "跟踪中" if c.get("plan") else "一致" if c.get("agreed") else "待确认"
    if cases:
        ordered = sorted(cases, key=lambda k: ({"跟踪中":0,"已结算":1,"待确认":2,"一致":3}[status(cases[k])],
                                              -pd.Timestamp(cases[k]["day"]).value))
        key = "review_pick_"+owner
        active = st.selectbox("选择一笔持仓判断",ordered, key=key,
                              format_func=lambda k:f'{status(cases[k])} · {cases[k]["ticker"]} · {cases[k]["day"]} · {dj.SIDES[cases[k]["side"]]}')
        c = cases[active]
        st.markdown("**当时的建议**")
        st.text(c["advice"])
        st.text(c["why"])
        st.caption(f'首次建议 {c["day"]} · 合并 {len(c["days"])} 个提醒日 · ' +
                   (f'生成于 {c["stamp"]}。' if c.get("stamp") else "仅有日期记录。"))
        if len(c["days"])>1:
            with st.expander("查看重复提醒日期"):
                st.write("、".join(c["days"]))
                details = c.get("reminders", {})
                if details:
                    st.dataframe([{"日期或生成时间":at,"建议":v[0],"理由":v[1]} for at,v in sorted(details.items())],hide_index=True)
        if c.get("plan"):
            _outcome(s,c,trades,readonly)
        elif c.get("agreed"):
            st.caption("已确认判断一致，此提醒不计入分歧。")
            if not readonly and st.button("后续出现分歧，重新登记",key="reopen_"+c["id"]):
                _save(s,lambda p: dj.journal(p)["cases"][c["id"]].pop("agreed", None))
        elif not readonly:
            observed = [t for t in trades if t["ticker"]==c["ticker"] and c["start"]<=str(t["date"])<=dj.today()]
            if observed:
                t = observed[0]
                st.caption(f'账本中首次相关成交为 {t["date"]}，{float(t["shares"]):+g} 股 @ ${float(t["price_usd"]):.2f}；请确认它与本次判断的关系。')
            _confirm(s,c)
    else:
        st.caption("尚无已留档的判断。可从当天的建议或对话中补记第一笔。")
    with st.expander("收益和回撤如何比较"):
        st.write("每笔分歧独立计价。默认复盘日在首次交易日之后第 21 个美股交易日，可在确认时修改。"
                 "双方以首次交易日同样的现金和持股起步，持股按当日收盘估值。建议在首个可用收盘价模拟执行一次，"
                 "限价不满足、现金或持股不足即未成交。收盘后发的建议顺延到下一交易日。")
        st.write("实际路径使用区间内关联股票的账本成交价及费用，卖清后保留现金。两组均按每日收盘权益计算收益和峰谷最大回撤，"
                 "不计股息、利息与税费。缺报价、拆并股或实际用资超出约定时暂停结算。各笔可能共用资金，不累加成账户收益。")
    if audit := book.get("audit"):
        with st.expander("历史复盘 · 旧排名核查"):
            st.write(audit["explanation"])
            st.dataframe(audit["rows"], hide_index=True)
            st.caption(audit["footnote"])
            for section in audit.get("comparisons", []):
                st.markdown("**"+section["title"]+"**")
                st.dataframe(section["rows"],hide_index=True)
                st.caption(section["method"])
