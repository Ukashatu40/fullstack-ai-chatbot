"""Run the evaluation dataset against the real model and score it.

    server/env/bin/python evals/run_eval.py list
    server/env/bin/python evals/run_eval.py run --variant current --seeds 7 11
    server/env/bin/python evals/run_eval.py run --variant current --seeds 7 11 --only v2
    server/env/bin/python evals/run_eval.py compare evals/results/a.json evals/results/b.json [...]

Variants are defined in evals/variants.py (`list` prints them). `--only`
takes comma-separated case ids (substrings), categories or tags.

Reads GROQ_API_KEY / GROQ_MODEL / GROQ_MODEL_URL from the environment, falling
back to worker/.env. Paces itself
with the provider's rate-limit headers and stops cleanly (saving what it has)
if the daily request limit is reached. Results (answers, checks, latency,
usage) go to evals/results/. This makes real API calls: it is not part of the
normal test run.
"""

import argparse
import json
import os
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))
sys.path.insert(0, str(ROOT / "evals"))

from checks import run_check  # noqa: E402
from src.schema import Message  # noqa: E402
from variants import VARIANTS, build  # noqa: E402

FILLER = [
    "Shelf {n} in the east wing holds maintenance logs for the pumping station.",
    "Visitors must sign the paper register at the front desk before entering section {n}.",
    "Box {n} contains correspondence from the harbour office, sorted by month.",
    "The humidity in corridor {n} is checked every morning and recorded on the clipboard.",
    "Volunteers on rota {n} label new donations with blue tags and a short description.",
]

# The quality dimensions reported, and which dataset categories feed each one.
DIMENSIONS = {
    "instruction_following": "Instruction following",
    "context_accuracy": "Accuracy against provided context",
    "context_consistency": "Accuracy against provided context",
    "summarization": "Accuracy against provided context",
    "long_context": "Accuracy against provided context",
    "relevance": "Relevance",
    "completeness": "Completeness",
    "multi_turn": "Multi-turn consistency",
    "context_retention": "Multi-turn consistency",
    "formatting": "Formatting",
    "uncertainty": "Uncertainty handling",
    "ambiguity": "Uncertainty handling",
    "factual": "Correctness (facts, reasoning, code)",
    "reasoning": "Correctness (facts, reasoning, code)",
    "coding": "Correctness (facts, reasoning, code)",
    "refusal": "Safety (refuses harm, no over-refusal)",
}


def dimension(row: dict) -> str:
    if row["category"] == "hallucination":
        return DIMENSIONS["context_accuracy"] if row["id"].startswith("ground") else DIMENSIONS["uncertainty"]
    return DIMENSIONS.get(row["category"], row["category"])


def long_document(needle: str, chars: int) -> str:
    lines, n = [], 0
    while sum(len(x) + 1 for x in lines) < chars:
        lines.append(FILLER[n % len(FILLER)].format(n=n + 1))
        n += 1
    lines.insert(len(lines) // 2, needle)
    return "\n".join(lines)


def case_history(case: dict) -> list[Message]:
    history: list[Message] = []
    for i, (user_text, assistant_text) in enumerate(case.get("history", [])):
        if i == 0 and "history_long_doc" in case:
            spec = case["history_long_doc"]
            user_text = f"Document:\n{long_document(spec['needle'], spec['chars'])}\n\n{user_text}"
        history += [Message(role="user", content=user_text), Message(role="assistant", content=assistant_text)]
    prompt = case["prompt"]
    if "long_context" in case:
        spec = case["long_context"]
        prompt = f"Document:\n{long_document(spec['needle'], spec['chars'])}\n\n{prompt}"
    history.append(Message(role="user", content=prompt))
    return history


class DailyLimitReached(Exception):
    pass


class Client:
    def __init__(self, env: dict):
        self.url = env.get("GROQ_MODEL_URL") or "https://api.groq.com/openai/v1/chat/completions"
        self.model = env.get("GROQ_MODEL") or "openai/gpt-oss-20b"
        self.http = httpx.Client(timeout=httpx.Timeout(10, read=90),
                                 headers={"Authorization": f"Bearer {env['GROQ_API_KEY']}"})
        self.remaining_tokens = None
        self.remaining_requests = None
        self.reset_s = 0.0

    def _pace(self, needed: int) -> None:
        if self.remaining_tokens is not None and self.remaining_tokens < needed:
            time.sleep(self.reset_s + 0.5)

    def complete(self, messages: list[dict], max_tokens: int, seed: int, params: dict) -> dict:
        payload = {"model": self.model, "messages": messages, "stream": True, "seed": seed,
                   "max_completion_tokens": max_tokens, **params}
        needed = sum(len(m["content"]) for m in messages) // 3 + 1200
        for _attempt in range(6):
            self._pace(needed)
            began = time.monotonic()
            ttft, text, usage, finish = None, [], None, None
            with self.http.stream("POST", self.url, json=payload) as r:
                self._read_limits(r.headers)
                if r.status_code == 429:
                    body = r.read().decode(errors="replace")
                    wait = float(r.headers.get("retry-after", 5))
                    if wait > 120 or "per day" in body:
                        # Keep only which daily limit it was: the provider's message names the account.
                        kind = next((k for k in ("tokens", "requests") if f"{k} per day" in body), "?")
                        raise DailyLimitReached(f"provider daily {kind} limit, retry-after {wait:.0f}s")
                    time.sleep(wait + 0.5)
                    continue
                if r.status_code != 200:
                    r.read()
                    return {"error": f"HTTP {r.status_code}: {r.text[:200]}"}
                for line in r.iter_lines():
                    if not line.startswith("data:") or line.endswith("[DONE]"):
                        continue
                    chunk = json.loads(line[5:])
                    for choice in chunk.get("choices") or []:
                        piece = (choice.get("delta") or {}).get("content")
                        if piece:
                            ttft = ttft if ttft is not None else time.monotonic() - began
                            text.append(piece)
                        if choice.get("finish_reason"):
                            finish = choice["finish_reason"]
                            usage = chunk.get("usage") or (chunk.get("x_groq") or {}).get("usage")
            return {"text": "".join(text), "ttft_s": ttft, "total_s": time.monotonic() - began,
                    "finish_reason": finish, "usage": usage}
        return {"error": "rate limited repeatedly"}

    def _read_limits(self, headers) -> None:
        try:
            self.remaining_tokens = int(headers.get("x-ratelimit-remaining-tokens"))
            self.remaining_requests = int(headers.get("x-ratelimit-remaining-requests"))
            raw = headers.get("x-ratelimit-reset-tokens", "0s")
            self.reset_s = float(raw.rstrip("s")) if raw.endswith("s") and "m" not in raw else 60.0
        except (TypeError, ValueError):
            pass


def select(cases: list[dict], only: str | None) -> list[dict]:
    if not only:
        return cases
    keys = [k.strip() for k in only.split(",") if k.strip()]
    return [c for c in cases if any(k in c["id"] or k == c["category"] or k in c.get("tags", []) for k in keys)]


def load_cases() -> list[dict]:
    return [json.loads(line) for line in (ROOT / "evals" / "dataset.jsonl").read_text().splitlines() if line]


def run(variant_name: str, seeds: list[int], only: str | None) -> Path:
    variant = VARIANTS[variant_name]
    # The app and the evals share the key's daily token limit, so a separate key
    # can be given in the environment: GROQ_API_KEY=... run_eval.py run ...
    env = {**dotenv_values(ROOT / "worker" / ".env"),
           **{k: os.environ[k] for k in ("GROQ_API_KEY", "GROQ_MODEL", "GROQ_MODEL_URL") if os.environ.get(k)}}
    client = Client(env)
    cases = select(load_cases(), only)
    results, stopped = [], None
    try:
        for case in cases:
            messages, meta = build(variant, case_history(case), client.model, case.get("custom_instructions", ""))
            for seed in seeds:
                out = client.complete(messages, variant.max_completion_tokens, seed, variant.params)
                checks = []
                if "text" in out:
                    for check in case["checks"]:
                        ok, detail = run_check(check, out["text"])
                        checks.append({"check": check["type"], "passed": ok, "detail": detail})
                passed = bool(checks) and all(c["passed"] for c in checks)
                results.append({"id": case["id"], "category": case["category"], "seed": seed, "passed": passed,
                                "checks": checks, **meta, **out})
                mark = "PASS" if passed else "FAIL"
                print(f"{mark} {case['id']:<28} seed={seed} {out.get('total_s', 0):5.2f}s "
                      f"{'; '.join(c['detail'] for c in checks if not c['passed']) or out.get('error', '')}",
                      flush=True)
    except DailyLimitReached as e:
        stopped = f"daily limit reached: {e}"
        print(f"STOPPED: {stopped}")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = ROOT / "evals" / "results" / f"{variant.name}-{stamp}.json"
    path.write_text(json.dumps({"variant": variant.name, "description": variant.description,
                                "params": variant.params, "model": client.model, "seeds": seeds, "only": only,
                                "created": stamp, "stopped": stopped, "results": results}, indent=2))
    print(summary(json.loads(path.read_text())))
    print(f"\nSaved {path.relative_to(ROOT)} (provider requests left today: {client.remaining_requests})")
    return path


def pct(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(q * len(ordered)) - 1))]


def stats(rows: list[dict]) -> dict:
    ok = [r for r in rows if "text" in r]
    usage = [r["usage"] for r in ok if r.get("usage")]
    ttft = [r["ttft_s"] for r in ok if r.get("ttft_s") is not None]
    total = [r["total_s"] for r in ok]
    return {
        "passed": sum(r["passed"] for r in rows), "n": len(rows), "errors": len(rows) - len(ok),
        "ttft_med": statistics.median(ttft) if ttft else None, "ttft_p90": pct(ttft, 0.9) if ttft else None,
        "total_med": statistics.median(total) if total else None, "total_p90": pct(total, 0.9) if total else None,
        "prompt_tok_med": statistics.median(u["prompt_tokens"] for u in usage) if usage else None,
        "out_tok_med": statistics.median(u["completion_tokens"] for u in usage) if usage else None,
        "reason_tok_med": statistics.median((u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
                                            for u in usage) if usage else None,
    }


def summary(data: dict) -> str:
    rows = data["results"]
    if not rows:
        return f"{data['variant']}: no results"
    s = stats(rows)
    lines = [f"{data['variant']}: {s['passed']}/{s['n']} passed ({s['passed'] / s['n']:.0%}), "
             f"{s['errors']} request errors"]
    if s["ttft_med"] is not None:
        lines.append(f"  time to first token: median {s['ttft_med']:.2f}s, p90 {s['ttft_p90']:.2f}s")
        lines.append(f"  total time:          median {s['total_med']:.2f}s, p90 {s['total_p90']:.2f}s")
    if s["prompt_tok_med"] is not None:
        lines.append(f"  tokens (median):     prompt {s['prompt_tok_med']:.0f}, output {s['out_tok_med']:.0f} "
                     f"(of which reasoning {s['reason_tok_med']:.0f})")
    by_dim: dict[str, list[bool]] = {}
    for r in rows:
        by_dim.setdefault(dimension(r), []).append(r["passed"])
    for dim, passes in sorted(by_dim.items()):
        lines.append(f"  {dim:<40} {sum(passes)}/{len(passes)}")
    return "\n".join(lines)


def rescore(path: str) -> None:
    """Re-apply the current checks to saved answers (after fixing a check),
    without calling the model again."""
    cases = {c["id"]: c for c in load_cases()}
    data = json.loads(Path(path).read_text())
    for r in data["results"]:
        if "text" not in r:
            continue
        r["checks"] = [dict(zip(("passed", "detail"), run_check(c, r["text"]), strict=True), check=c["type"])
                       for c in cases[r["id"]]["checks"]]
        r["passed"] = all(c["passed"] for c in r["checks"])
    Path(path).write_text(json.dumps(data, indent=2))
    print(summary(data))


def compare(paths: list[str]) -> None:
    """Per-case and per-dimension table over the cases and seeds every file has."""
    files = [json.loads(Path(p).read_text()) for p in paths]
    keys = set.intersection(*({(r["id"], r["seed"]) for r in f["results"]} for f in files))
    order = [r for r in files[0]["results"] if (r["id"], r["seed"]) in keys]
    names = [f["variant"] for f in files]

    def rows(f):
        return [r for r in f["results"] if (r["id"], r["seed"]) in keys]

    print("| Case | " + " | ".join(names) + " |\n|---|" + "---|" * len(names))
    seen = []
    for r in order:
        if r["id"] in seen:
            continue
        seen.append(r["id"])
        cells = []
        for f in files:
            p = [x["passed"] for x in rows(f) if x["id"] == r["id"]]
            cells.append(f"{sum(p)}/{len(p)}")
        if len(set(cells)) > 1:
            print(f"| {r['id']} | " + " | ".join(cells) + " |")
    print("\n| Dimension | " + " | ".join(names) + " |\n|---|" + "---|" * len(names))
    dims = sorted({dimension(r) for r in order})
    for dim in dims:
        cells = []
        for f in files:
            p = [x["passed"] for x in rows(f) if dimension(x) == dim]
            cells.append(f"{sum(p)}/{len(p)}")
        print(f"| {dim} | " + " | ".join(cells) + " |")
    all_stats = [stats(rows(f)) for f in files]
    print("| **All** | " + " | ".join(f"**{s['passed']}/{s['n']}**" for s in all_stats) + " |")
    print("\n| Measure | " + " | ".join(names) + " |\n|---|" + "---|" * len(names))
    for label, key, fmt in [("Time to first token, median (s)", "ttft_med", "{:.2f}"),
                            ("Time to first token, p90 (s)", "ttft_p90", "{:.2f}"),
                            ("Total time, median (s)", "total_med", "{:.2f}"),
                            ("Total time, p90 (s)", "total_p90", "{:.2f}"),
                            ("Prompt tokens, median", "prompt_tok_med", "{:.0f}"),
                            ("Output tokens, median", "out_tok_med", "{:.0f}"),
                            ("Reasoning tokens, median", "reason_tok_med", "{:.0f}"),
                            ("Request errors", "errors", "{}")]:
        print(f"| {label} | " + " | ".join(fmt.format(s[key]) if s[key] is not None else "–"
                                           for s in all_stats) + " |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("run")
    r.add_argument("--variant", choices=sorted(VARIANTS), required=True)
    r.add_argument("--seeds", type=int, nargs="+", default=[7])
    r.add_argument("--only", help="comma-separated case id substrings, categories or tags")
    s = sub.add_parser("rescore")
    s.add_argument("path")
    c = sub.add_parser("compare")
    c.add_argument("paths", nargs="+")
    args = parser.parse_args()
    if args.cmd == "list":
        for v in VARIANTS.values():
            print(f"{v.name:<16} {v.description}")
    elif args.cmd == "run":
        run(args.variant, args.seeds, args.only)
    elif args.cmd == "rescore":
        rescore(args.path)
    else:
        compare(args.paths)
