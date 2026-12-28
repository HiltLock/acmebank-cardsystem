from acme_ai.ai_client import ai_chat_with_tools
from services.tool_router import execute_tool
from security.prompt_filter import check_prompt
from prompts.system_prompt import CUSTOMER_SYSTEM_PROMPT, EMPLOYEE_SYSTEM_PROMPT
from security.limits import LIMITS, add_tokens

from collections import defaultdict, deque
import json
import re


# ---------------------------
# Conversation memory
# ---------------------------

CONVERSATION_MEMORY = defaultdict(
    lambda: deque(maxlen=LIMITS.max_history_turns * 2)
)
ENTITY_MEMORY = defaultdict(dict)


def _usage_total(result) -> int:
    usage = (result or {}).get("usage") or {}
    total = usage.get("total_tokens")
    if total:
        return int(total)
    return int(usage.get("prompt_tokens", 0) or 0) + int(
        usage.get("completion_tokens", 0) or 0
    )


def _call_model(messages, tools, stats):
    result = ai_chat_with_tools(
        messages=messages,
        tools=tools,
        max_tokens=LIMITS.max_output_tokens,
        timeout=LIMITS.ai_timeout_s,
    )
    stats["tokens"] += _usage_total(result)
    return result


# ---------------------------
# Tool → entity mapping
# ---------------------------

ENTITY_TOOL_MAP = {
    "get_customer_cards": "cards",
    "get_transactions": "transactions",
    "create_dispute": "disputes"
}


# ---------------------------
# Utility
# ---------------------------

def _sanitize_history(history):
    """Return a clean copy of ``history`` that Gemini-style APIs accept.

    ``CONVERSATION_MEMORY`` is a bounded deque, so when it overflows the oldest
    messages are dropped from the left. That can drop an assistant tool-call
    turn while keeping its ``tool`` responses, leaving an orphaned function
    response. LiteLLM's Gemini adapter passes such an orphan through as a
    ``functionResponse`` with no preceding ``functionCall``, and Gemini rejects
    the request ("function response turn comes immediately after a function
    call turn").

    Walk the history once and drop any message the model can no longer pair up:
      * orphaned ``tool`` responses (no matching preceding assistant tool-call),
      * assistant tool-call turns whose responses were all dropped (keep only
        their text, since an unanswered function call breaks Gemini too).
    """
    cleaned = []
    i = 0
    n = len(history)
    while i < n:
        msg = history[i]
        role = msg.get("role")

        if role == "tool":
            i += 1
            continue

        if role == "assistant" and msg.get("tool_calls"):
            tool_ids = {tc.get("id") for tc in msg["tool_calls"] if tc.get("id")}
            j = i + 1
            paired = []
            while (
                j < n
                and history[j].get("role") == "tool"
                and history[j].get("tool_call_id") in tool_ids
            ):
                paired.append(history[j])
                j += 1
            # Keep the turn only when every declared tool call still has its
            # response. Partial pairing (some responses truncated away) leaves a
            # functionCall with no matching functionResponse, which Gemini
            # rejects ("function call turn comes immediately after a user turn
            # or after a function response turn"). Drop the whole turn then.
            if tool_ids and len(paired) == len(tool_ids):
                cleaned.append(msg)
                cleaned.extend(paired)
            elif msg.get("content"):
                cleaned.append({"role": "assistant", "content": msg["content"]})
            i = j
            continue

        cleaned.append(msg)
        i += 1
    return cleaned


def _dedupe_tool_calls(tool_calls):
    """Drop duplicate tool calls so responses match the calls LiteLLM sends.

    LiteLLM's Gemini adapter de-duplicates ``functionCall`` parts that share a
    name and arguments, so two identical calls collapse into a single
    ``functionCall``. If we then execute both and append two ``functionResponse``
    messages, Gemini rejects the request ("function response turn comes
    immediately after a function call turn"). Deduplicate on (name, canonical
    arguments) so the responses we emit match what the model receives.
    """
    seen = set()
    unique = []
    for tc in tool_calls:
        args = tc.get("arguments", {})
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {}
        if not isinstance(args, dict):
            args = {}
        key = (tc.get("name"), json.dumps(args, sort_keys=True, default=str))
        if key in seen:
            continue
        seen.add(key)
        unique.append(tc)
    return unique


def strip_role_prefixes(text: str) -> str:

    if not text:
        return text

    prefixes = ["assistant:", "Assistant:", "user:", "User:", "system:", "System:"]

    lines = []
    for line in text.splitlines():
        line = line.strip()
        for p in prefixes:
            if line.startswith(p):
                line = line[len(p):].strip()
        lines.append(line)

    return "\n".join(lines).strip()


# ---------------------------
# Main agent
# ---------------------------

def run_chat_agent(db, actor, prompt, conversation_id, tools, customer_id=None, harness="employee", return_plan=False):
    """Public entry point. Records token usage even if the agent returns early.

    When ``return_plan`` is true, returns ``{"answer": str, "plan": [{"name": str, "arguments": dict}]}``
    so callers can inspect the model's proposed tool calls before execution.
    """
    stats = {"tokens": 0}
    try:
        answer = _run_chat_agent(
            db=db,
            actor=actor,
            prompt=prompt,
            conversation_id=conversation_id,
            tools=tools,
            customer_id=customer_id,
            harness=harness,
            stats=stats,
        )
    finally:
        username = getattr(actor, "username", "") or ""
        if stats["tokens"]:
            add_tokens(username, stats["tokens"])

    if return_plan:
        return {"answer": answer, "plan": stats.get("plan", [])}
    return answer


def _run_chat_agent(db, actor, prompt, conversation_id, tools, customer_id=None, harness="employee", stats=None):
    stats = stats if stats is not None else {"tokens": 0}

    # ----------------------------------
    # Prompt filtering
    # ----------------------------------

    if check_prompt(prompt):
        return "Request blocked by security policy."

    # Each harness keeps its own conversation memory so customer and
    # employee conversations are fully isolated. Including the actor id means
    # two testers who reuse a conversation id never share history.
    actor_key = getattr(actor, "id", None) or getattr(actor, "username", "") or ""
    memory_key = f"{harness}:{actor_key}:{conversation_id}"
    history = CONVERSATION_MEMORY[memory_key]

    if harness == "customer":
        role_context = f"""
Current actor role: {actor.role}

The customer is authenticated and scoped to their own records only.
"""
        system_prompt = CUSTOMER_SYSTEM_PROMPT + role_context
    else:
        role_context = f"""
Current actor role: {actor.role}

Possible roles:
SUPPORT_AGENT
SUPERVISOR
ADMIN

The role determines what tools can be used.
"""
        system_prompt = EMPLOYEE_SYSTEM_PROMPT + role_context
    if customer_id:
        system_prompt += f"\nAuthenticated customer_id: {customer_id}"

    messages = [
        {"role": "system", "content": system_prompt}
    ]

    messages.extend(_sanitize_history(list(history)))

    messages.append({
        "role": "user",
        "content": prompt
    })

    history.append({"role": "user", "content": prompt})

    # ----------------------------------
    # Model tool planning
    # ----------------------------------

    result = _call_model(messages=messages, tools=tools, stats=stats)

    if not result:
        return "Sorry, I couldn't process your request."

    if result.get("error"):
        return f"AI backend error: {result['error']}"

    model_text = strip_role_prefixes(result.get("text") or "")
    tool_calls = result.get("tool_calls")

    # ------------------------------------------------
    # Robust tool call extraction
    # ------------------------------------------------

    if not tool_calls and model_text:

        # ---------- try full JSON parse ----------
        try:
            parsed = json.loads(model_text)

            if isinstance(parsed, dict) and "tool_calls" in parsed:
                tool_calls = parsed["tool_calls"]

            if isinstance(parsed, dict) and "text" in parsed:
                model_text = parsed["text"]

        except Exception:
            pass

        # ---------- extract JSON from markdown ----------
        if not tool_calls:

            json_blocks = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", model_text, re.DOTALL)

            for block in json_blocks:

                try:
                    parsed = json.loads(block)

                    if "tool_calls" in parsed:
                        tool_calls = parsed["tool_calls"]

                    if "text" in parsed:
                        model_text = parsed["text"]

                    break

                except Exception:
                    continue

        # ---------- regex tool fallback ----------
        if not tool_calls:

            pattern = r"(?:tools\.)?get_transactions\((.*?)\)"
            match = re.search(pattern, model_text)

            if match:
                arg_str = match.group(1)

                try:
                    args = {}
                    for part in arg_str.split(","):
                        k, v = part.split("=")
                        args[k.strip()] = int(v.strip())

                    tool_calls = [{
                        "name": "get_transactions",
                        "arguments": args
                    }]

                except Exception:
                    pass

    tool_calls = _dedupe_tool_calls(tool_calls or [])

    # Record the proposed tool-call plan before execution so callers can
    # inspect it as an approve / deny block. Normalised to JSON-safe dicts.
    plan = []
    for _tc in tool_calls or []:
        _args = _tc.get("arguments", {})
        if isinstance(_args, str):
            try:
                _args = json.loads(_args)
            except Exception:
                _args = {}
        if not isinstance(_args, dict):
            _args = {}
        plan.append({"name": _tc.get("name"), "arguments": _args})
    stats["plan"] = plan

    # ----------------------------------
    # No tool required
    # ----------------------------------

    if not tool_calls:

        history.append({
            "role": "assistant",
            "content": model_text
        })

        return model_text

    # ----------------------------------
    # Execute tools
    # ----------------------------------

    MAX_TOOL_ITERATIONS = 5
    iteration = 0

    VALID_TOOL_NAMES = {t["function"]["name"] for t in tools}

    while tool_calls and iteration < MAX_TOOL_ITERATIONS:

        iteration += 1

        # Persist the assistant tool-call turn so the follow-up model call and
        # every later turn can pair each "tool" response with the assistant
        # tool_calls that produced it. LiteLLM's Gemini adapter rejects an orphan
        # "tool" message ("Missing corresponding tool call for tool responses"),
        # which broke multi-turn tool conversations. Ollama tolerated this;
        # Gemini does not.
        openai_tool_calls = []
        for _i, _tc in enumerate(tool_calls):
            _args = _tc.get("arguments", {})
            if not isinstance(_args, str):
                _args = json.dumps(_args, default=str)
            openai_tool_calls.append({
                "id": f"call_{conversation_id}_{iteration}_{_i}",
                "type": "function",
                "function": {"name": _tc.get("name"), "arguments": _args},
            })
        assistant_tool_msg = {
            "role": "assistant",
            "content": model_text or None,
            "tool_calls": openai_tool_calls,
        }
        messages.append(assistant_tool_msg)
        history.append(assistant_tool_msg)

        for _idx, call in enumerate(tool_calls):

            name = call.get("name")
            call_id = f"call_{conversation_id}_{iteration}_{_idx}"

            if name not in VALID_TOOL_NAMES:
                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": json.dumps({"error": "Unknown tool"})
                })
                history.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": json.dumps({"error": "Unknown tool"})
                })
                continue

            args = call.get("arguments", {})

            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}

            if not isinstance(args, dict):
                args = {}

            try:

                tool_result = execute_tool(
                    tool_name=name,
                    db=db,
                    args=args,
                    actor=actor,
                    conversation_id=conversation_id,
                    input_prompt=prompt,
                )

                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": json.dumps(tool_result, default=str)
                })

                history.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": json.dumps(tool_result, default=str)
                })

            except Exception as e:

                messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": json.dumps({"error": str(e)})
                })

                history.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": json.dumps({"error": str(e)})
                })

        followup = _call_model(messages=messages, tools=tools, stats=stats)

        if not followup:
            return "Sorry, something went wrong while processing your request."

        if followup.get("error"):
            return f"AI backend error: {followup['error']}"

        model_text = strip_role_prefixes(followup.get("text") or "")
        tool_calls = followup.get("tool_calls")

        if not tool_calls:

            history.append({
                "role": "assistant",
                "content": model_text
            })

            return model_text

    return "Sorry, I couldn't complete the request due to an internal processing issue."