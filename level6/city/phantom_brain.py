"""Phantom brain driver — R53 wired into city tickets (GEN 18).

Kaream ordered the remaining installs finished (2026-12-15), which
is the fresh Proceed for this checkpoint-load batch. The graduated
brain is Round 53 (promoted brain + permanent Copy-Lock / Form
Guard doorway equipment; judged as brain + lock together). This
module is the home-only driver that lets a city ticket reach him:

    raw ticket text
      -> hub.prepare_turn (string-like values deposited; the brain
         only ever carries tickets)
      -> length gate: the formatted prompt must fit the 512-token
         context, else an honest refusal (nothing is generated,
         nothing is truncated silently)
      -> greedy generation (temperature 0.01, top_k 1) under the
         citable gate, copylock_generation.ProseCopyLock.from_turn,
         so any ⟦...⟧ span the pen opens can only close as one of
         this turn's citable deposits
      -> a TOOL: / ARGS: reply is parsed for all 19 registered hub
         tools (dict_args is the inverse of hub._args_string) and
         walked through hub.call_tool — registry, Choice Guard,
         Foreman, Relay, Data Gate, contracts, treasury, dispatch,
         in city-law order, untouched
      -> a prose reply walks hub.check_reply (redemption, citable
         check, Foreman manifest, Form Guard) before it may ship
      -> a bounce (call refusal or prose bounce) gets exactly ONE
         retry: foreman.retry_context() is appended to the turn and
         the retry is generated with
         copylock_generation.generate_prose; a second bounce ships
         as an honest refusal, never as the bounced words
      -> a successful tool result is fed back in the taught scalar
         form "[result <tool>: <value>]" (cards in their taught
         result-line form, result-voice turns verbatim, deposit
         lines appended) and the brain answers again, capped at
         3 tool steps; a fourth call is refused by the cap, not run

Loading is lazy and serialized: importing this module loads no
checkpoint and no torch. The first real generation loads the
weights-only sibling (checkpoint_weights_only.pt, ~38.5 MB) with
weights_only=True — never the full checkpoint pickle — after
verifying the full checkpoint's md5 on disk and the sibling's
step / loss / vocab against the graduated record. A mismatch is
an honest BrainLoadError; there is no fallback brain.

Home-only: the checkpoint lives on this machine and the brain
path runs under the project venv interpreter
(~/workspace/purple-phantom-model/.venv, torch CPU). The CLI is
system python (no torch), so apex_cli reaches this driver through
run_brain_subprocess() below. Nothing here is pushed to the hosted
daemon; a hosted ticket cannot load this brain.

No training, no scored exam: generation is inference only, greedy,
and the smoke tickets that prove the wiring are not an exam.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL_ROOT = HERE.parents[1]
LEVEL5 = MODEL_ROOT / "level5"
RUN53 = LEVEL5 / "runs_level5_round53"
CHECKPOINT = RUN53 / "checkpoint.pt"
WEIGHTS_ONLY = RUN53 / "checkpoint_weights_only.pt"
VOCAB = RUN53 / "subword_vocab_v2.json"
VENV_PYTHON = MODEL_ROOT / ".venv" / "bin" / "python"

# The graduated record (Kaream, 2026-12-06: R53 official brain +
# permanent doorway equipment; brain + lock judged together).
BRAIN_RECORD = {
    "citizen": "phantom",
    "round": 53,
    "step": 136000,
    "loss": 0.4018,
    "vocab_size": 6144,
    "checkpoint": "level5/runs_level5_round53/checkpoint.pt",
    "checkpoint_md5": "4f5da6f7bef747554903655cb601db68",
    "weights_only": "level5/runs_level5_round53/"
                    "checkpoint_weights_only.pt",
    "graduated": "brain+lock (R53 + Copy-Lock + Form Guard, "
                 "Kaream 2026-12-06)",
    "home_only": True,
}

MAX_CONTEXT = 512          # the model's context; the length gate
MAX_TOOL_STEPS = 3         # tool-result feedback cap
DEFAULT_MAX_NEW = 128
TEMPERATURE = 0.01         # greedy, as examined
TOP_K = 1

sys.path.insert(0, str(HERE))
sys.path.insert(0, str(LEVEL5))


class BrainLoadError(RuntimeError):
    """The checkpoint could not be verified / loaded honestly."""


# ------------------------------------------------------------- call parse

_CALL_RE = re.compile(r"TOOL: (\w+)(?: ARGS: (.*))?$", re.S)

# The 19 registered hub tools (registry.json). dict_args below is
# the inverse of hub._args_string for every one of them; a test
# pins this list against the live registry so it cannot drift.
HUB_TOOLS = (
    "get_time", "get_date", "calculate", "list_files",
    "read_text_file", "remember_note", "read_note", "list_notes",
    "run_diagnostics", "tavily_search", "neon_query",
    "upstash_scratch", "firecrawl_fetch", "translate_text",
    "get_weather", "define_word", "wiki_lookup", "music_lookup",
    "scale_image",
)


def parse_call(reply):
    """(tool, args_string) for a TOOL: reply, else (None, None)."""
    if not isinstance(reply, str):
        return None, None
    match = _CALL_RE.match(reply.strip())
    if not match:
        return None, None
    return match.group(1), (match.group(2) or "").strip()


def _split_pipe(args):
    return [part.strip() for part in args.split("|")]


def dict_args(tool, args):
    """His ARGS string back into the hub's dict shape, per tool.

    The exact inverse of hub._args_string's canonical forms for
    all 19 registered tools (almanac slot forms included for
    get_date). Unknown tools return {"args": args} so the hub's
    own registry check denies them by name.
    """
    args = (args or "").strip()
    if tool == "get_time":
        return {"place": args} if args else {}
    if tool == "get_date":
        match = re.fullmatch(r"(WEEKDAY|DAY_OF_YEAR|WEEK|UNTIL)"
                             r"\(([^)]*)\)", args)
        if match:
            return {"op": match.group(1).lower(),
                    "date": match.group(2).strip()}
        match = re.fullmatch(r"ADD\(([^,]*),\s*([^,]*),\s*([^)]*)\)",
                             args)
        if match:
            return {"op": "add", "date": match.group(1).strip(),
                    "n": match.group(2).strip(),
                    "unit": match.group(3).strip()}
        match = re.fullmatch(r"DIFF\(([^,]*),\s*([^)]*)\)", args)
        if match:
            return {"op": "diff", "a": match.group(1).strip(),
                    "b": match.group(2).strip()}
        match = re.fullmatch(r"NEXT\(([^)]*)\)", args)
        if match:
            return {"op": "next", "weekday": match.group(1).strip()}
        return {"args": args} if args else {}
    if tool == "calculate":
        return {"expression": args}
    if tool in ("list_files", "read_text_file"):
        return {"path": args}
    if tool == "remember_note":
        if "|" in args:
            title, text = _split_pipe(args)[0], \
                args.split("|", 1)[1].strip()
            return {"title": title, "text": text}
        return {"title": args, "text": ""}
    if tool == "read_note":
        return {"title": args}
    if tool == "list_notes":
        return {"topic": args} if args else {}
    if tool == "run_diagnostics":
        return {"scope": args} if args else {}
    if tool in ("tavily_search", "neon_query"):
        return {"query": args}
    if tool == "upstash_scratch":
        match = re.match(r"(get|set|delete|del)\s+(\S+)"
                         r"(?:\s*\|\s*(.*))?$", args, re.S)
        if match:
            out = {"op": match.group(1), "key": match.group(2)}
            if match.group(3) is not None:
                out["value"] = match.group(3).strip()
            return out
        return {"args": args}
    if tool == "firecrawl_fetch":
        return {"url": args}
    if tool == "translate_text":
        parts = _split_pipe(args)
        if len(parts) == 3:
            return {"text": parts[0], "source": parts[1],
                    "target": parts[2]}
        if len(parts) == 2:
            return {"text": parts[0], "target": parts[1]}
        return {"text": args}
    if tool == "get_weather":
        return {"place": args}
    if tool == "define_word":
        return {"word": args}
    if tool == "wiki_lookup":
        return {"query": args}
    if tool == "music_lookup":
        match = re.match(r"(artist|release|album|track|song):\s*(.*)$",
                         args, re.S)
        if match:
            return {"kind": match.group(1),
                    "query": match.group(2).strip()}
        return {"query": args}
    if tool == "scale_image":
        if "|" in args:
            path, target = args.split("|", 1)
            return {"path": path.strip(), "target": target.strip()}
        return {"path": args}
    return {"args": args}


# ---------------------------------------------------------- result voice

def _card_line(tool, result):
    """The taught result-line form for a card dict, or None."""
    if not isinstance(result, dict):
        return None
    if tool == "list_files" and "entries" in result:
        folder = result.get("path") or "sandbox"
        entries = "; ".join(
            f"{e.get('n')}. {e.get('name')} "
            f"({e.get('descriptor')}, {e.get('size')} B) "
            f"{e.get('stamp')}"
            for e in result.get("entries") or [])
        line = (f"[result list_files: census of the {folder} "
                f"folder, taken {result.get('taken_at')}: {entries}")
        gone = result.get("gone") or []
        if gone:
            line += "; gone since the last survey: " + ", ".join(
                f"{g.get('name')} (was #{g.get('was_n')})"
                for g in gone)
        return line + "]"
    if tool == "read_note" and result.get("title"):
        return (f"[result read_note: {result['title']} — status: "
                f"{result.get('status')}; stamp: "
                f"{result.get('stamp')}; the note says: "
                f"{result.get('note')}]")
    if tool == "list_notes" and result.get("verdict"):
        return f"[result list_notes: {result['verdict']}]"
    if tool == "run_diagnostics" and result.get("verdict"):
        issues = "; ".join(
            f"issue: the {i.get('check')} check — {i.get('status')}"
            for i in result.get("issues") or [])
        body = result["verdict"] + (f"; {issues}" if issues else "")
        return f"[result run_diagnostics: {body}]"
    return None


def render_result(tool, dispatch):
    """The turn text fed back after a successful tool call.

    Result-voice turns ride verbatim; cards ride in their taught
    result-line form; scalars ride as "[result <tool>: <value>]";
    any other dict rides as compact JSON. The hub's deposit line,
    when it attached one, rides after the result so the brain can
    cite by ticket instead of re-typing a value.
    """
    dispatch = dispatch or {}
    if dispatch.get("result_turn"):
        line = dispatch["result_turn"]
    else:
        result = dispatch.get("result")
        line = _card_line(tool, result)
        if line is None:
            if isinstance(result, (str, int, float, bool)) \
                    or result is None:
                line = f"[result {tool}: {result}]"
            else:
                body = json.dumps(result, sort_keys=True,
                                  default=str)
                if len(body) > 400:
                    body = body[:400] + "…"
                line = f"[result {tool}: {body}]"
    deposits = dispatch.get("deposits")
    if deposits and deposits not in line:
        line = f"{line}\n{deposits}"
    return line


# ------------------------------------------------------------------ brain

class PhantomBrain:
    """The R53 driver. Lazy load, serialized turns.

    generate_fn / hub_module / tokenizer are injectable so the
    checkpoint-free tests can drive the whole loop (prepare,
    parse, doorway, bounce, feedback, cap) with a scripted pen
    and no checkpoint. With no injection, generation loads the
    real brain on first use.
    """

    def __init__(self, generate_fn=None, hub_module=None,
                 tokenizer=None, max_tool_steps=MAX_TOOL_STEPS):
        self._generate_fn = generate_fn
        self._hub = hub_module
        self._tokenizer = tokenizer
        self.max_tool_steps = max_tool_steps
        self._lock = threading.Lock()
        self._model = None
        self._loaded_record = None
        self.load_seconds = None

    # ------------------------------------------------------------ parts
    @property
    def hub(self):
        if self._hub is None:
            import hub as hub_module
            self._hub = hub_module
        return self._hub

    def tokenizer(self):
        """The v2 tokenizer (cheap; not the checkpoint)."""
        if self._tokenizer is None:
            from subword_tokenizer_v2 import SubwordTokenizerV2
            self._tokenizer = SubwordTokenizerV2.load(str(VOCAB))
        return self._tokenizer

    def prompt_tokens(self, prompt):
        return len(self.tokenizer().encode(prompt))

    def loaded(self):
        return self._model is not None

    def _ensure_loaded(self):
        """Verify + load R53 once. Caller holds the lock."""
        if self._model is not None:
            return self._loaded_record
        load_started = time.monotonic()
        try:
            import torch
        except ImportError as exc:
            raise BrainLoadError(
                "torch is not available in this interpreter; the "
                "brain path runs under the project venv "
                f"({VENV_PYTHON})") from exc
        if not CHECKPOINT.exists() or not WEIGHTS_ONLY.exists():
            raise BrainLoadError(
                f"R53 checkpoint missing on disk: {CHECKPOINT} / "
                f"{WEIGHTS_ONLY}")
        md5 = hashlib.md5()
        with open(CHECKPOINT, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                md5.update(chunk)
        if md5.hexdigest() != BRAIN_RECORD["checkpoint_md5"]:
            raise BrainLoadError(
                f"checkpoint md5 {md5.hexdigest()} does not match "
                f"the graduated record "
                f"{BRAIN_RECORD['checkpoint_md5']}; refusing to "
                "load an unverified brain")
        checkpoint = torch.load(str(WEIGHTS_ONLY),
                                map_location="cpu",
                                weights_only=True)
        step = checkpoint.get("step")
        loss = float(checkpoint.get("loss", 0.0))
        config = checkpoint.get("config") or {}
        if step != BRAIN_RECORD["step"] \
                or abs(loss - BRAIN_RECORD["loss"]) >= 1e-3 \
                or config.get("vocab_size") \
                != BRAIN_RECORD["vocab_size"]:
            raise BrainLoadError(
                f"weights-only sibling does not match the R53 "
                f"record: step {step} (expected "
                f"{BRAIN_RECORD['step']}), loss {loss:.4f} "
                f"(expected {BRAIN_RECORD['loss']}), vocab "
                f"{config.get('vocab_size')} (expected "
                f"{BRAIN_RECORD['vocab_size']})")
        tok = self.tokenizer()
        if len(tok) != BRAIN_RECORD["vocab_size"]:
            raise BrainLoadError(
                f"tokenizer vocab {len(tok)} does not match the "
                f"R53 record {BRAIN_RECORD['vocab_size']}")
        from model_moe import MoEModelConfig, PurplePhantomMoE
        model = PurplePhantomMoE(MoEModelConfig(**config))
        model.load_state_dict(checkpoint["model"])
        model.eval()
        self._model = model
        self._loaded_record = {
            **BRAIN_RECORD,
            "step": step,
            "loss": loss,
            "config": config,
            "tensors": len(checkpoint.get("model") or {}),
        }
        self.load_seconds = round(time.monotonic() - load_started, 3)
        return self._loaded_record

    def _generate(self, prompt, max_new, prose_retry=False):
        """One greedy generation under the citable gate.

        Returns (reply_text, generated_token_count,
        generation_seconds) — load time excluded, so tok/s is
        decode speed, not subprocess startup. The first
        generation builds ProseCopyLock.from_turn directly; the
        bounce retry goes through generate_prose (the same gate,
        built at generation time from the retry turn's citable
        set). A scripted generate_fn (tests) replaces the pen
        only — every doorway check still runs for real.
        """
        if self._generate_fn is not None:
            started = time.monotonic()
            reply = self._generate_fn(prompt, prose_retry)
            return (reply,
                    len(self.tokenizer().encode(reply or "")),
                    time.monotonic() - started)
        self._ensure_loaded()
        started = time.monotonic()
        import torch
        tok = self.tokenizer()
        ids = tok.encode(prompt)
        idx = torch.tensor([ids], dtype=torch.long)
        with torch.no_grad():
            if prose_retry:
                from copylock_generation import generate_prose
                out, _lock = generate_prose(
                    self._model, tok, idx, max_new,
                    temperature=TEMPERATURE, top_k=TOP_K,
                    eos_id=tok.eos_id)
            else:
                from copylock_generation import ProseCopyLock
                lock = ProseCopyLock.from_turn(tok)
                out = lock.generate_locked(
                    self._model, idx, max_new,
                    temperature=TEMPERATURE, top_k=TOP_K,
                    eos_id=tok.eos_id)
        generated = out[0][len(ids):].tolist()
        return (tok.decode(generated), len(generated),
                time.monotonic() - started)

    # --------------------------------------------------------------- ask
    def ask(self, text, max_new=DEFAULT_MAX_NEW):
        """One brain ticket: text in, guarded reply out.

        Returns a dict: ok, reply (the shipped, redeemed words —
        or the honest refusal), raw generations, tool_calls with
        their dispatch outcomes, bounce/retry bookkeeping, timing
        (seconds, generated tokens, tokens_per_second), and the
        brain record. Serialized under the lock: the hub desk,
        the Foreman cards, and the model are one-at-a-time state.
        """
        with self._lock:
            return self._ask_locked(text, max_new=max_new)

    def _ask_locked(self, text, max_new=DEFAULT_MAX_NEW):
        started = time.monotonic()
        base = {
            "ok": False,
            "tool": "phantom_brain",
            "brain": dict(BRAIN_RECORD),
            "tool_calls": [],
            "generations": [],
            "bounces": [],
            "retry_used": False,
            "generated_tokens": 0,
            "generation_seconds": 0.0,
        }

        def finish(result):
            result["seconds"] = round(time.monotonic() - started, 3)
            result["generation_seconds"] = round(
                result.get("generation_seconds") or 0.0, 3)
            result["load_seconds"] = self.load_seconds
            generated = result.get("generated_tokens") or 0
            gen_seconds = result["generation_seconds"]
            result["tokens_per_second"] = (
                round(generated / gen_seconds, 2)
                if gen_seconds > 0 and generated else None)
            return result

        if not isinstance(text, str) or not text.strip():
            return finish({**base, "status": "empty_ticket",
                           "reply": "I need words on the ticket — "
                                    "that one arrived empty, so "
                                    "nothing ran."})
        hub = self.hub
        ticketed, mapping = hub.prepare_turn(text.strip())
        base["ticketed_text"] = ticketed
        base["deposits"] = {f"⟦{code}⟧": value
                            for code, value in mapping.items()}
        turn_text = ticketed
        tool_steps = 0
        retry_used = False
        retry_pending = False   # next generation is the bounce retry

        while True:
            prompt = f"User: {turn_text}\nPhantom:"
            prompt_len = self.prompt_tokens(prompt)
            if prompt_len > MAX_CONTEXT:
                return finish({
                    **base, "status": "prompt_too_long",
                    "prompt_tokens": prompt_len,
                    "reply": f"That ticket is {prompt_len} tokens "
                             f"formatted, over my {MAX_CONTEXT}-"
                             "token context, so I refused it "
                             "whole instead of truncating it "
                             "silently. Shorten it and resend."})
            base["prompt_tokens"] = prompt_len
            is_retry = retry_pending
            retry_pending = False
            try:
                raw, generated, gen_seconds = self._generate(
                    prompt, max_new, prose_retry=is_retry)
            except BrainLoadError as exc:
                return finish({**base, "status": "brain_load_failed",
                               "reply": f"I could not load my R53 "
                                        f"brain honestly: {exc}"})
            base["generated_tokens"] += generated
            base["generation_seconds"] += gen_seconds
            reply = (raw or "").strip()
            # A leak marker ends the reply; nothing past it ships.
            for marker in ("\nUser:", "\nPhantom:"):
                if marker in reply:
                    reply = reply.split(marker, 1)[0].strip()
            generation = {"raw": raw, "reply": reply,
                          "prompt_tokens": prompt_len,
                          "generated_tokens": generated,
                          "retried": is_retry}
            base["generations"].append(generation)

            tool, args_string = parse_call(reply)
            if tool is not None:
                if tool_steps >= self.max_tool_steps:
                    return finish({
                        **base, "status": "tool_step_cap",
                        "reply": f"I already ran {tool_steps} tool "
                                 "steps on this ticket, which is "
                                 "the cap, so the next call "
                                 f"({tool}) did not run."})
                args = dict_args(tool, args_string)
                dispatch = hub.call_tool(tool, args)
                base["tool_calls"].append({
                    "tool": tool, "args_string": args_string,
                    "args": args, "dispatch": dispatch})
                if dispatch.get("ok"):
                    tool_steps += 1
                    turn_text = (f"{turn_text}\n"
                                 f"{render_result(tool, dispatch)}")
                    continue
                # Bounce: one retry with the Foreman's context.
                base["bounces"].append(dispatch)
                if retry_used:
                    return finish({
                        **base, "status": "bounced_twice",
                        "reply": "That call was refused twice at "
                                 "the doorway, so it did not "
                                 "run: "
                                 + str(dispatch.get("error")
                                       or dispatch.get("status")
                                       or "refused")})
                retry_used = True
                retry_pending = True
                base["retry_used"] = True
                context = self._retry_context(dispatch)
                turn_text = f"{turn_text}\n{context}"
                continue

            # Prose: the doorway judges before anything ships.
            verdict = hub.check_reply(reply)
            if verdict.get("ok"):
                shipped = verdict.get("text", reply)
                return finish({**base, "ok": True,
                               "status": "shipped",
                               "reply": shipped,
                               "redeemed": bool(
                                   verdict.get("redeemed"))})
            base["bounces"].append(verdict)
            if retry_used:
                return finish({
                    **base, "status": "bounced_twice",
                    "reply": "That reply was refused twice at "
                             "the doorway, so it did not ship: "
                             + str(verdict.get("error")
                                   or verdict.get("status")
                                   or "refused")})
            retry_used = True
            retry_pending = True
            base["retry_used"] = True
            context = self._retry_context(verdict)
            turn_text = f"{turn_text}\n{context}"

    def _retry_context(self, refusal):
        """foreman.retry_context(), with an honest fallback line
        built from the refusal when the desk holds no pending
        retry (e.g. an unregistered-tool denial, which the
        Second-Chance Desk never records)."""
        try:
            import foreman
            context = foreman.retry_context()
        except Exception:
            context = None
        if context:
            return context
        reason = (refusal.get("error") or refusal.get("denied")
                  or refusal.get("status") or "refused")
        return (f"[foreman: the last reply was refused — {reason}]")


# One shared brain per process; the lock serializes its tickets.
_BRAIN = PhantomBrain()


def ask(text, max_new=DEFAULT_MAX_NEW):
    """Ask the shared R53 brain one ticket (lazy load)."""
    return _BRAIN.ask(text, max_new=max_new)


def run_brain_subprocess(text, max_new=DEFAULT_MAX_NEW, timeout=600):
    """Run one brain ticket under the venv interpreter.

    The CLI / daemon side is system python with no torch; the
    brain path must invoke the venv interpreter, so the ticket
    crosses as JSON on stdin and the guarded result returns as
    JSON on stdout. A subprocess failure is an honest refusal
    dict, never a fabricated reply.
    """
    if not VENV_PYTHON.exists():
        return {"ok": False, "tool": "phantom_brain",
                "status": "venv_missing",
                "reply": f"the brain venv interpreter is missing "
                         f"({VENV_PYTHON}), so the ticket did "
                         "not run"}
    payload = json.dumps({"text": text, "max_new": max_new})
    try:
        proc = subprocess.run(
            [str(VENV_PYTHON), str(HERE / "phantom_brain.py"),
             "ask", "--json"],
            input=payload, capture_output=True, text=True,
            timeout=timeout, cwd=str(HERE))
    except subprocess.TimeoutExpired:
        return {"ok": False, "tool": "phantom_brain",
                "status": "brain_timeout",
                "reply": f"the brain ticket timed out after "
                         f"{timeout}s and did not ship"}
    # Exit 1 with JSON on stdout is an honest brain refusal
    # (bounced twice, step cap, load failure) — the result dict
    # is the answer, not a subprocess failure.
    try:
        return json.loads(proc.stdout)
    except ValueError:
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "").strip()[-500:]
            return {"ok": False, "tool": "phantom_brain",
                    "status": "brain_subprocess_failed",
                    "reply": f"the brain subprocess failed "
                             f"(exit {proc.returncode}): {tail}"}
        return {"ok": False, "tool": "phantom_brain",
                "status": "brain_bad_output",
                "reply": "the brain subprocess returned output that "
                         "was not JSON, so nothing shipped: "
                         + proc.stdout.strip()[-300:]}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["ask"] and "--json" in argv:
        payload = json.loads(sys.stdin.read() or "{}")
        result = ask(payload.get("text", ""),
                     max_new=int(payload.get("max_new")
                                 or DEFAULT_MAX_NEW))
        print(json.dumps(result, default=str))
        return 0 if result.get("ok") else 1
    if argv[:1] == ["ask"]:
        text = " ".join(a for a in argv[1:] if not a.startswith("--"))
        result = ask(text)
        print(result["reply"])
        print(f"[{result['status']} · {result['seconds']}s · "
              f"{result['generated_tokens']} tokens · "
              f"{result['tokens_per_second']} tok/s · "
              f"tools: {[c['tool'] for c in result['tool_calls']]}]",
              file=sys.stderr)
        return 0 if result.get("ok") else 1
    print("usage: phantom_brain.py ask [--json] <ticket text>",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
