"""Local test page for the agent: ask questions, see every tool call, rate answers (not the product UI).

    python -m streamlit run src/agent/playground.py

Each answer shows the tool calls (arguments and full results), tokens, cost and time. Ratings and notes are
appended to data/processed/agent_feedback.jsonl, raw material for the evaluation set.
"""
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # streamlit runs this file as a script
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from src import config  # noqa: E402
from src.agent.chat import Agent  # noqa: E402

FEEDBACK = config.DB_PATH.parent / "agent_feedback.jsonl"
EXAMPLES = [
    "比较一下 Revolve、Fivetwo at Highland 和 Medina Highlands,哪个更适合研究生一个人住?",
    "想走路去学校,预算 1500 以内,一个人住。",
    "The Castilian 过去主要被投诉哪些问题?",
    "Fivetwo at Highland 包裹会被偷吗?",
    "AMLI Mueller 附近有超市吗?",
    "Villas on Rio 走路到 PCL 图书馆要多久?",
    "UT 学生一般住在哪些区域?每个区域通勤怎么样?",
    "我想租房。",
    "我是研究生,Overture Domain 适合我吗?",
]
TOOL_LABELS = {"resolve_property": "查找公寓名称", "search_properties": "筛选公寓", "get_property": "查询公寓详情",
               "research_property": "调研公寓优缺点", "compare_properties": "对比公寓",
               "get_review_evidence": "查找相关评论", "search_reviews": "检索评论", "get_nearby": "查询周边",
               "run_sql": "统计查询"}

st.set_page_config(page_title="Agent playground", layout="wide")
state = st.session_state
if "agent" not in state:
    state.agent = Agent()
    state.turns = []  # {"question", "turn", "saved"}


def new_conversation() -> None:
    state.agent.reset()
    state.turns = []


def save_feedback(i: int, rating: str, note: str) -> None:
    t = state.turns[i]
    record = {"at": datetime.now().isoformat(timespec="seconds"), "session": state.agent.session,
              "model": state.agent.model, "turn_index": i,
              "previous_questions": [x["question"] for x in state.turns[:i]],
              "question": t["question"], "answer": t["turn"]["answer"], "rating": rating, "note": note,
              "tool_calls": [{"tool": c["tool"], "arguments": c["arguments"],
                              "error": c["result"].get("error") if isinstance(c["result"], dict) else None}
                             for c in t["turn"]["tool_calls"]],
              "cost_usd": round(t["turn"]["cost_usd"], 5), "seconds": t["turn"]["seconds"]}
    with open(FEEDBACK, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    t["saved"] = rating


def show_turn(i: int, t: dict) -> None:
    turn = t["turn"]
    with st.chat_message("user"):
        st.markdown(t["question"])
    with st.chat_message("assistant"):
        st.markdown(turn["answer"])
        tok = turn["tokens"]
        st.caption(f"{len(turn['tool_calls'])} tool calls · {turn['seconds']} s · ${turn['cost_usd']:.4f} · "
                   f"tokens in {tok['input']:,} (cached {tok['cached']:,}) / out {tok['output']:,} · "
                   f"properties {', '.join(turn['property_ids']) or '-'}")
        with st.expander(f"工具调用 ({len(turn['tool_calls'])})"):
            for n, c in enumerate(turn["tool_calls"], 1):
                err = c["result"].get("error") if isinstance(c["result"], dict) else None
                st.markdown(f"**{n}. {c['tool']}**" + (f"  :red[ERROR: {err}]" if err else ""))
                st.code(json.dumps(c["arguments"], ensure_ascii=False, indent=1), language="json")
                if c["tool"] == "compare_properties" and not err:
                    st.markdown(c["result"]["table_markdown"])
                st.json(c["result"], expanded=False)
        if t.get("saved"):
            st.caption(f"已保存评价: {t['saved']}")
        else:
            with st.form(f"fb{i}", border=False):
                cols = st.columns([2, 5, 1])
                rating = cols[0].radio("评价", ["好", "一般", "差"], horizontal=True, key=f"r{i}",
                                       label_visibility="collapsed")
                note = cols[1].text_input("备注", key=f"n{i}", label_visibility="collapsed",
                                          placeholder="备注:哪里不对 / 应该怎么答")
                if cols[2].form_submit_button("保存"):
                    save_feedback(i, rating, note)
                    st.rerun()


with st.sidebar:
    st.header("Agent playground")
    st.caption(f"model: {state.agent.model}")
    st.button("新对话", on_click=new_conversation, use_container_width=True)
    total = sum(t["turn"]["cost_usd"] for t in state.turns)
    st.metric("本次对话费用", f"${total:.4f}")
    example = st.selectbox("示例问题", [""] + EXAMPLES, index=0)
    ask_example = st.button("提问这个示例", disabled=not example, use_container_width=True)
    st.caption(f"评价保存在 {FEEDBACK.relative_to(config.ROOT)}")

for i, t in enumerate(state.turns):
    show_turn(i, t)

question = st.chat_input("向 agent 提问(同一对话内可追问)")
if ask_example and example:
    question = example
if question:
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.status("思考中...", expanded=True) as status:
            def on_event(e: dict) -> None:
                if e["type"] == "tool_start":
                    args = json.dumps(e["arguments"], ensure_ascii=False)
                    status.write(f"{TOOL_LABELS.get(e['tool'], e['tool'])}: `{args[:150]}`")
            try:
                turn = state.agent.ask_turn(question, on_event=on_event)
                status.update(label="完成", state="complete", expanded=False)
            except Exception as e:  # noqa: BLE001 - show API / network errors on the page
                status.update(label="出错", state="error")
                st.error(f"{type(e).__name__}: {e}")
                st.stop()
    state.turns.append({"question": question, "turn": turn, "saved": None})
    st.rerun()
