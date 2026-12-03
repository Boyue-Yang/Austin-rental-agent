"""Chat loop of the Austin rental agent (OpenAI Responses API with function calling).

    python -m src.agent.chat                       # interactive; 'exit' to quit, 'reset' for a new conversation
    python -m src.agent.chat -q "West Campus 有能养狗的公寓吗?" -v   # one question, print tool calls

From Python (e.g. a web UI):
    agent = Agent()
    turn = agent.ask_turn("Compare Revolve and Medina Highlands", on_event=print)
    turn["answer"], turn["tool_calls"] (name, arguments, result), turn["property_ids"] (P001-P710, for a map)
on_event receives {"type": "tool_start" | "tool_end", "tool": ..., "arguments": ...} while the turn runs.
One Agent = one conversation; keep one per user session.

Loop per user turn: send the conversation + tool schemas -> the model either answers (done) or asks for tool calls ->
run them with src.agent.tools.call_tool -> append the calls and their results -> ask again, at most
config.AGENT_MAX_STEPS times. The conversation (including tool calls and results) is kept for follow-up questions.
Every turn is logged to data/processed/agent_logs/<session>.jsonl (question, tool calls, answer, tokens, cost).
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime

from src import config
from src.agent.prompt import SYSTEM_PROMPT
from src.agent.tools import TOOLS, call_tool, property_ids_in, spot_property_names

LOG_DIR = config.DB_PATH.parent / "agent_logs"
NO_TOOL_RECHECK = (
    "Check before answering: you have not called any tool in this turn, but the user's last message mentions "
    "properties in the database. resolve_property already returned:\n{lookups}\n"
    "Follow each result's status and hint (match: use the ID and answer the question with the tools; "
    "confirm / ambiguous: ask the user). Do not ask the user what a matched name means.")
MAX_RESULT_CHARS = 20000  # a tool result longer than this is cut (the model pays for every token)
INTERNAL_ID = re.compile(r"\s*[(（]\s*P\d{3}\s*[)）]|(?<![A-Za-z0-9])P\d{3}(?![0-9])\s*")  # short IDs are for tools only


class Agent:
    def __init__(self, model: str = config.AGENT_MODEL, verbose: bool = False):
        from openai import OpenAI
        if not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY is not set: put it in .env at the project root")
        self.client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"), base_url=config.AGENT_BASE_URL)
        self.model = model
        self.verbose = verbose
        self.tools = [{"type": "function", "name": t["name"], "description": t["description"],
                       "parameters": t["parameters"], "strict": False} for t in TOOLS]
        self.history: list = []
        self.session = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.cost = 0.0

    def reset(self) -> None:
        self.history = []

    def _create(self, allow_tools: bool = True):
        return self.client.responses.create(
            model=self.model, instructions=SYSTEM_PROMPT, input=self.history, tools=self.tools,
            tool_choice="auto" if allow_tools else "none", reasoning={"effort": "low"},
            store=False, include=["reasoning.encrypted_content"])  # reasoning is passed back with the history

    def _price(self, usage) -> float:
        p_in, p_cached, p_out = config.AGENT_PRICES.get(self.model.split("/")[-1], (0, 0, 0))
        cached = getattr(usage.input_tokens_details, "cached_tokens", 0) or 0
        return ((usage.input_tokens - cached) * p_in + cached * p_cached + usage.output_tokens * p_out) / 1e6

    def ask(self, question: str) -> str:
        return self.ask_turn(question)["answer"]

    def ask_turn(self, question: str, on_event=None) -> dict:
        """Answer one user message; returns the answer plus every tool call with its full result.
        If the turn fails (network, API error), the conversation is left as it was before the question."""
        n = len(self.history)
        try:
            return self._turn(question, on_event)
        except BaseException:
            del self.history[n:]
            raise

    def _turn(self, question: str, on_event=None) -> dict:
        t0 = time.time()
        emit = on_event or (lambda event: None)
        results = []
        self.history.append({"role": "user", "content": question})
        calls_log, tokens = [], {"input": 0, "cached": 0, "output": 0}
        cost = 0.0
        answer = None
        allow_recheck = True
        for step in range(config.AGENT_MAX_STEPS + 1):
            resp = self._create(allow_tools=step < config.AGENT_MAX_STEPS)  # last step: must answer
            u = resp.usage
            tokens["input"] += u.input_tokens
            tokens["cached"] += getattr(u.input_tokens_details, "cached_tokens", 0) or 0
            tokens["output"] += u.output_tokens
            cost += self._price(u)
            calls = [item for item in resp.output if item.type == "function_call"]
            spotted = spot_property_names(question) if not calls and not calls_log and allow_recheck and \
                step < config.AGENT_MAX_STEPS else []
            if spotted:
                # answered without looking anything up although code finds property names in the message (e.g. asked
                # what a misspelled name means): drop that answer and hand over the lookups so they cannot be skipped.
                # Without names (greetings, other cities, general questions) the direct answer stands.
                allow_recheck = False
                self.history.append({"role": "developer", "content": NO_TOOL_RECHECK.format(
                    lookups=json.dumps(spotted, ensure_ascii=False))})
                continue
            self.history += resp.output
            if not calls:
                answer = INTERNAL_ID.sub("", resp.output_text)
                break
            for c in calls:
                t = time.time()
                emit({"type": "tool_start", "tool": c.name, "arguments": json.loads(c.arguments or "{}")})
                result = call_tool(c.name, c.arguments)
                results.append({"tool": c.name, "arguments": json.loads(c.arguments or "{}"), "result": result})
                emit({"type": "tool_end", "tool": c.name, "error": result.get("error") if isinstance(result, dict)
                      else None})
                text = json.dumps(result, ensure_ascii=False, default=str)
                if len(text) > MAX_RESULT_CHARS:
                    text = text[:MAX_RESULT_CHARS] + ' ... [result cut: ask for fewer rows]'
                self.history.append({"type": "function_call_output", "call_id": c.call_id, "output": text})
                calls_log.append({"tool": c.name, "arguments": json.loads(c.arguments or "{}"),
                                  "error": result.get("error") if isinstance(result, dict) else None,
                                  "result_chars": len(text), "seconds": round(time.time() - t, 2)})
                if self.verbose:
                    print(f"  -> {c.name}({c.arguments}) {len(text)} chars"
                          + (f" ERROR {result['error']}" if isinstance(result, dict) and "error" in result else ""),
                          flush=True)
        self.cost += cost
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_DIR / f"{self.session}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "model": self.model,
                                "question": question, "tool_calls": calls_log, "answer": answer, "tokens": tokens,
                                "cost_usd": round(cost, 5), "seconds": round(time.time() - t0, 1)},
                               ensure_ascii=False) + "\n")
        if self.verbose:
            print(f"  [{len(calls_log)} tool calls, {tokens['input']} in ({tokens['cached']} cached) / "
                  f"{tokens['output']} out tokens, ${cost:.4f}, {time.time() - t0:.0f}s]", flush=True)
        return {"answer": answer or "(no answer)", "tool_calls": results,
                "property_ids": property_ids_in(results),
                "tokens": tokens, "cost_usd": cost, "seconds": round(time.time() - t0, 1)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-q", "--question", help="ask one question and exit")
    ap.add_argument("-v", "--verbose", action="store_true", help="print tool calls, tokens and cost")
    ap.add_argument("--model", default=config.AGENT_MODEL)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to GBK
    agent = Agent(a.model, a.verbose)
    if a.question:
        print(agent.ask(a.question))
        return
    print(f"Austin rental agent ({a.model}). Type 'reset' for a new conversation, 'exit' to quit.")
    while True:
        try:
            q = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if q.lower() in ("exit", "quit"):
            break
        if q.lower() == "reset":
            agent.reset()
            print("(new conversation)")
            continue
        if q:
            print("\n" + agent.ask(q))
    print(f"\nsession cost ${agent.cost:.4f}")


if __name__ == "__main__":
    main()
