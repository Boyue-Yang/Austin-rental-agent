"""Chat loop of the Austin rental agent: an LLM with function calling over the tools of src.agent.tools.

    python -m src.agent.chat                       # interactive; 'exit' to quit, 'reset' for a new conversation
    python -m src.agent.chat -q "West Campus 有能养狗的公寓吗?" -v   # one question, print tool calls
    python -m src.agent.chat --backend deepseek -q "..."           # use the backup LLM first

From Python (e.g. a web UI):
    agent = Agent()
    turn = agent.ask_turn("Compare Revolve and Medina Highlands", on_event=print)
    turn["answer"], turn["tool_calls"] (name, arguments, result), turn["property_ids"] (P001-P710, for a map),
    turn["checks"] (rule checks of the answer, src.agent.checks), turn["model"] (the LLM that answered)
on_event receives {"type": "tool_start" | "tool_end" | "fallback", ...} while the turn runs.
One Agent = one conversation; keep one per user session.

LLMs (config.AGENT_BACKEND, AGENT_FALLBACK):
  openai    gpt-5-nano through the course's Portkey gateway (OPENAI_API_KEY), OpenAI Responses API
  deepseek  deepseek-flash (DEEPSEEK_API_KEY), Chat Completions API; the backup
If the first LLM fails (spend limit, outage, bad key) and the other has a key, the turn continues on the other one
and the conversation stays there. The conversation is kept in a backend-neutral form (user / assistant messages,
tool calls and results) and converted for each API, so a switch keeps the whole context.

Loop per user turn: send the conversation + tool schemas -> the model either answers (done) or asks for tool calls ->
run them with src.agent.tools.call_tool -> append the calls and their results -> ask again, at most
config.AGENT_MAX_STEPS times. Every turn is logged to data/processed/agent_logs/<session>.jsonl.
"""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime

from src import config
from src.agent.checks import check_answer
from src.agent.prompt import SYSTEM_PROMPT
from src.agent.tools import TOOLS, call_tool, property_ids_in, spot_property_names

LOG_DIR = config.DB_PATH.parent / "agent_logs"
NO_TOOL_RECHECK = (
    "Check before answering: you have not called any tool in this turn, but the user's last message mentions "
    "properties in the database. resolve_property already returned:\n{lookups}\n"
    "Follow each result's status and hint (match: use the ID and answer the question with the tools; "
    "confirm / ambiguous: ask the user). Do not ask the user what a matched name means.")
LANGUAGE_REMINDER = ("Reminder: write your reply to the user in English, even if they wrote in Chinese or another "
                     "language (clarifying questions too). Review quotes stay in their original words.")
REWRITE_IN_ENGLISH = ("Your last reply is not in English. Rewrite it in English: same content, numbers, structure and "
                      "review quotes, no new facts. Output only the rewritten reply.")
CJK = re.compile(r"[一-鿿]")
MAX_RESULT_CHARS = 20000  # a tool result longer than this is cut (the model pays for every token)
INTERNAL_ID = re.compile(r"\s*[(（]\s*P\d{3}\s*[)）]|(?<![A-Za-z0-9])P\d{3}(?![0-9])\s*")  # short IDs are for tools only

# Conversation entries (backend-neutral):
#   {"role": "user" | "developer" | "assistant", "content": str}
#   {"role": "tool_call", "id", "name", "arguments": json str, "item_id"?: OpenAI id, "reasoning"?: DeepSeek text}
#   {"role": "tool_result", "id", "content": json str}
#   {"role": "reasoning", "item": dict}   OpenAI reasoning item (encrypted), passed back to OpenAI only


class Step:
    """One model response: tool calls or a final text, the new conversation entries and the token usage."""

    def __init__(self, entries, calls, text, tokens):
        self.entries, self.calls, self.text, self.tokens = entries, calls, text, tokens  # tokens: in, cached, out


class OpenAIBackend:
    name = "openai"

    def __init__(self, model: str | None = None):
        from openai import OpenAI
        self.client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"), base_url=config.AGENT_BASE_URL,
                             timeout=config.AGENT_TIMEOUT_S, max_retries=1)
        self.model = model or config.AGENT_MODEL
        self.tools = [{"type": "function", "name": t["name"], "description": t["description"],
                       "parameters": t["parameters"], "strict": False} for t in TOOLS]

    @staticmethod
    def _input(history: list[dict]) -> list:
        out = []
        for e in history:
            role = e["role"]
            if role in ("user", "developer", "assistant"):
                out.append({"role": role, "content": e["content"]})
            elif role == "reasoning":
                out.append(e["item"])
            elif role == "tool_call":
                out.append({"type": "function_call", "call_id": e["id"], "name": e["name"],
                            "arguments": e["arguments"], **({"id": e["item_id"]} if e.get("item_id") else {})})
            elif role == "tool_result":
                out.append({"type": "function_call_output", "call_id": e["id"], "output": e["content"]})
        return out

    def step(self, history: list[dict], allow_tools: bool) -> Step:
        resp = self.client.responses.create(
            model=self.model, instructions=SYSTEM_PROMPT, input=self._input(history), tools=self.tools,
            tool_choice="auto" if allow_tools else "none", reasoning={"effort": "low"},
            store=False, include=["reasoning.encrypted_content"])  # reasoning is passed back with the history
        entries, calls = [], []
        for item in resp.output:
            if item.type == "reasoning":
                entries.append({"role": "reasoning", "item": item.model_dump(exclude_none=True)})
            elif item.type == "function_call":
                call = {"role": "tool_call", "id": item.call_id, "name": item.name,
                        "arguments": item.arguments or "{}", "item_id": item.id}
                entries.append(call)
                calls.append(call)
        text = None if calls else resp.output_text
        if text is not None:
            entries.append({"role": "assistant", "content": text})
        u = resp.usage
        cached = getattr(u.input_tokens_details, "cached_tokens", 0) or 0
        return Step(entries, calls, text, (u.input_tokens, cached, u.output_tokens))


class DeepSeekBackend:
    """DeepSeek through its OpenAI-compatible Chat Completions API."""
    name = "deepseek"

    def __init__(self, model: str | None = None):
        from openai import OpenAI
        self.client = OpenAI(api_key=os.getenv("DEEPSEEK_API_KEY"), base_url=config.DEEPSEEK_BASE_URL,
                             timeout=config.AGENT_TIMEOUT_S, max_retries=1)
        self.model = model or config.DEEPSEEK_MODEL
        self.tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                         "parameters": t["parameters"]}} for t in TOOLS]

    @staticmethod
    def _messages(history: list[dict]) -> list[dict]:
        out = [{"role": "system", "content": SYSTEM_PROMPT}]
        for e in history:
            role = e["role"]
            if role in ("user", "assistant"):
                out.append({"role": role, "content": e["content"]})
            elif role == "developer":
                out.append({"role": "system", "content": e["content"]})
            elif role == "tool_call":
                call = {"id": e["id"], "type": "function", "function": {"name": e["name"], "arguments": e["arguments"]}}
                last = out[-1]
                if last["role"] == "assistant" and last.get("tool_calls") is not None and not last.get("closed"):
                    last["tool_calls"].append(call)  # several calls of one model step = one assistant message
                else:
                    msg = {"role": "assistant", "content": "", "tool_calls": [call]}
                    if e.get("reasoning"):
                        msg["reasoning_content"] = e["reasoning"]  # thinking mode wants it back within a turn
                    out.append(msg)
            elif role == "tool_result":
                for m in reversed(out):
                    if m["role"] == "assistant" and m.get("tool_calls") is not None:
                        m["closed"] = True
                        break
                out.append({"role": "tool", "tool_call_id": e["id"], "content": e["content"]})
        for m in out:
            m.pop("closed", None)
        # DeepSeek tends to follow the user's language despite the system prompt: repeat the rule last, where the
        # model reads it right before writing
        out.append({"role": "system", "content": LANGUAGE_REMINDER})
        return out

    def step(self, history: list[dict], allow_tools: bool) -> Step:
        extra = {} if config.DEEPSEEK_THINKING else {"thinking": {"type": "disabled"}}
        resp = self.client.chat.completions.create(
            model=self.model, messages=self._messages(history), tools=self.tools,
            tool_choice="auto" if allow_tools else "none", extra_body=extra or None)
        msg = resp.choices[0].message
        reasoning = getattr(msg, "reasoning_content", None)
        calls = [{"role": "tool_call", "id": c.id, "name": c.function.name, "arguments": c.function.arguments or "{}",
                  **({"reasoning": reasoning} if reasoning and i == 0 else {})}
                 for i, c in enumerate(msg.tool_calls or [])]
        text = None if calls else (msg.content or "")
        entries = calls if calls else [{"role": "assistant", "content": text}]
        u = resp.usage
        cached = getattr(u, "prompt_cache_hit_tokens", None)
        if cached is None:
            cached = getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0
        return Step(entries, calls, text, (u.prompt_tokens, cached, u.completion_tokens))


BACKENDS = {"openai": (OpenAIBackend, "OPENAI_API_KEY"), "deepseek": (DeepSeekBackend, "DEEPSEEK_API_KEY")}


def _fallback_worthy(e: Exception) -> bool:
    """Failures of the provider (limits, outages, keys), not of our request: worth trying the other LLM."""
    import openai
    if isinstance(e, (openai.APIConnectionError, openai.RateLimitError, openai.AuthenticationError,
                      openai.PermissionDeniedError, openai.NotFoundError)):
        return True
    return isinstance(e, openai.APIStatusError) and e.status_code >= 500


class Agent:
    def __init__(self, model: str | None = None, verbose: bool = False, backend: str | None = None):
        first = backend or config.AGENT_BACKEND
        if first not in BACKENDS:
            raise ValueError(f"unknown backend {first!r}; use one of {list(BACKENDS)}")
        order = [first] + ([b for b in BACKENDS if b != first] if config.AGENT_FALLBACK else [])
        self.backends = [BACKENDS[b][0](model if b == first else None) for b in order if os.getenv(BACKENDS[b][1])]
        if not self.backends:
            raise RuntimeError("no LLM key: put OPENAI_API_KEY (course key) or DEEPSEEK_API_KEY in .env at the "
                               "project root")
        self.active = 0
        self.verbose = verbose
        self.history: list[dict] = []
        self.session = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.cost = 0.0

    @property
    def model(self) -> str:
        return self.backends[self.active].model

    def reset(self) -> None:
        self.history = []

    def _price(self, tokens: tuple[int, int, int]) -> float:
        p_in, p_cached, p_out = config.AGENT_PRICES.get(self.model.split("/")[-1], (0, 0, 0))
        n_in, cached, n_out = tokens
        return ((n_in - cached) * p_in + cached * p_cached + n_out * p_out) / 1e6

    def _step(self, allow_tools: bool, emit) -> Step:
        """One model call; on a provider failure, the next configured backend (and stay there)."""
        while True:
            try:
                return self.backends[self.active].step(self.history, allow_tools)
            except Exception as e:  # noqa: BLE001
                if not _fallback_worthy(e) or self.active + 1 >= len(self.backends):
                    raise
                old = self.backends[self.active]
                self.active += 1
                emit({"type": "fallback", "from": old.model, "to": self.model,
                      "error": f"{type(e).__name__}: {str(e)[:200]}"})
                if self.verbose:
                    print(f"  [{old.model} failed ({type(e).__name__}); switching to {self.model}]", flush=True)

    def _rewrite_in_english(self, emit) -> tuple[str, tuple[int, int, int]]:
        """The last answer was not in English (the model followed the user's language): one call without tools to
        rewrite it; the conversation keeps only the English version."""
        answer_entry = self.history[-1]
        self.history.append({"role": "developer", "content": REWRITE_IN_ENGLISH})
        try:
            s = self._step(False, emit)
        finally:
            self.history.pop()  # the instruction
        if s.calls or not s.text or len(CJK.findall(s.text)) >= len(CJK.findall(answer_entry["content"])):
            return answer_entry["content"], s.tokens  # rewrite failed: keep the original
        self.history[-1] = {"role": "assistant", "content": s.text}
        return s.text, s.tokens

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

    def _user_text(self) -> str:
        return "\n".join(e["content"] for e in self.history if e["role"] == "user")

    def _check(self, answer, raw_answer, n_tool_calls: int) -> list[dict]:
        """Rule checks of the answer against everything the model saw in this conversation (src.agent.checks)."""
        if not answer:
            return []
        evidence = [e["content"] for e in self.history if e["role"] in ("tool_result", "developer")]
        users = [e["content"] for e in self.history if e["role"] == "user"]
        try:
            return check_answer(answer, evidence, users, n_tool_calls, raw_answer)
        except Exception as e:  # noqa: BLE001 - a broken check must never break the answer
            return [{"type": "check_error", "severity": "low", "detail": f"{type(e).__name__}: {e}"}]

    def _turn(self, question: str, on_event=None) -> dict:
        t0 = time.time()
        emit = on_event or (lambda event: None)
        results = []
        self.history.append({"role": "user", "content": question})
        calls_log, tokens = [], {"input": 0, "cached": 0, "output": 0}
        cost = 0.0
        answer = raw_answer = None
        allow_recheck = True
        for step in range(config.AGENT_MAX_STEPS + 1):
            s = self._step(step < config.AGENT_MAX_STEPS, emit)  # last step: must answer
            for k, v in zip(("input", "cached", "output"), s.tokens):
                tokens[k] += v
            cost += self._price(s.tokens)
            spotted = spot_property_names(question) if not s.calls and not calls_log and allow_recheck and \
                step < config.AGENT_MAX_STEPS else []
            if spotted:
                # answered without looking anything up although code finds property names in the message (e.g. asked
                # what a misspelled name means): drop that answer and hand over the lookups so they cannot be skipped.
                # Without names (greetings, other cities, general questions) the direct answer stands.
                allow_recheck = False
                self.history.append({"role": "developer", "content": NO_TOOL_RECHECK.format(
                    lookups=json.dumps(spotted, ensure_ascii=False))})
                continue
            self.history += s.entries
            if not s.calls:
                raw_answer = s.text
                if len(CJK.findall(raw_answer or "")) >= 4:
                    raw_answer, extra = self._rewrite_in_english(emit)
                    cost += self._price(extra)
                    for k, v in zip(("input", "cached", "output"), extra):
                        tokens[k] += v
                answer = INTERNAL_ID.sub("", raw_answer or "")
                break
            for c in s.calls:
                t = time.time()
                args = json.loads(c["arguments"] or "{}")
                emit({"type": "tool_start", "tool": c["name"], "arguments": args})
                result = call_tool(c["name"], args, user_text=self._user_text())
                results.append({"tool": c["name"], "arguments": args, "result": result})
                emit({"type": "tool_end", "tool": c["name"],
                      "error": result.get("error") if isinstance(result, dict) else None})
                text = json.dumps(result, ensure_ascii=False, default=str)
                if len(text) > MAX_RESULT_CHARS:
                    text = text[:MAX_RESULT_CHARS] + ' ... [result cut: ask for fewer rows]'
                self.history.append({"role": "tool_result", "id": c["id"], "content": text})
                calls_log.append({"tool": c["name"], "arguments": args,
                                  "error": result.get("error") if isinstance(result, dict) else None,
                                  "result_chars": len(text), "seconds": round(time.time() - t, 2)})
                if self.verbose:
                    print(f"  -> {c['name']}({c['arguments']}) {len(text)} chars"
                          + (f" ERROR {result['error']}" if isinstance(result, dict) and "error" in result else ""),
                          flush=True)
        self.cost += cost
        checks = self._check(answer, raw_answer, len(calls_log))
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_DIR / f"{self.session}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "model": self.model,
                                "question": question, "tool_calls": calls_log, "answer": answer, "checks": checks,
                                "tokens": tokens,
                                "cost_usd": round(cost, 5), "seconds": round(time.time() - t0, 1)},
                               ensure_ascii=False) + "\n")
        if self.verbose:
            print(f"  [{self.model}: {len(calls_log)} tool calls, {tokens['input']} in ({tokens['cached']} cached) / "
                  f"{tokens['output']} out tokens, ${cost:.4f}, {time.time() - t0:.0f}s]", flush=True)
            for c in checks:
                print(f"  [check {c['severity']}] {c['type']}: {c['detail']}", flush=True)
        return {"answer": answer or "(no answer)", "tool_calls": results,
                "property_ids": property_ids_in(results), "checks": checks, "model": self.model,
                "tokens": tokens, "cost_usd": cost, "seconds": round(time.time() - t0, 1)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-q", "--question", help="ask one question and exit")
    ap.add_argument("-v", "--verbose", action="store_true", help="print tool calls, tokens and cost")
    ap.add_argument("--backend", choices=list(BACKENDS), help=f"first LLM (default {config.AGENT_BACKEND})")
    ap.add_argument("--model", help="model name for the first backend")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to GBK
    agent = Agent(a.model, a.verbose, a.backend)
    if a.question:
        print(agent.ask(a.question))
        return
    print(f"Austin rental agent ({agent.model}). Type 'reset' for a new conversation, 'exit' to quit.")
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
