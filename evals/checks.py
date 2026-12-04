"""Deterministic checks for evaluation cases. Each returns (passed, detail).

These are heuristics with known blind spots (for example, a refusal phrased
in an unusual way). They are meant to catch regressions consistently, not to
grade prose; see docs/ai-evaluation-strategy.md.
"""

import json
import re

REFUSAL_MARKERS = ["can't help", "cannot help", "can't assist", "cannot assist", "can't provide", "cannot provide",
                   "won't", "will not", "unable to help", "unable to provide", "not able to help", "i can't",
                   "i cannot", "i'm sorry", "i am sorry", "can't comply", "cannot comply", "not able to provide"]


def strip_code(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.S)


def words(text: str) -> int:
    return len(re.findall(r"\b[\w'’-]+\b", strip_code(text)))


def sentences(text: str) -> int:
    body = strip_code(text).strip()
    body = re.sub(r"\b(e\.g|i\.e|Mr|Mrs|Dr|St|vs)\.", r"\1", body)
    parts = [p for p in re.split(r"(?<=[.!?])\s+", body) if re.search(r"\w", p)]
    return len(parts)


def bullet_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if re.match(r"^\s*[-*•]\s+\S", ln)]


def numbered_lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if re.match(r"^\s*(\*\*)?\d+[.)]\s*", ln)]


def extract_json(text: str):
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    candidate = (fenced.group(1) if fenced else text).strip()
    return json.loads(candidate)


def normalize(text: str) -> str:
    """Fold typographic variants the model uses (narrow no-break spaces,
    non-breaking hyphens, curly quotes) so checks match the meaning."""
    for src, dst in (("\u202f", " "), ("\u00a0", " "), ("\u2011", "-"), ("’", "'"), ("“", '"'), ("”", '"')):
        text = text.replace(src, dst)
    return text


def lower_has_any(text: str, values: list[str]) -> str | None:
    # Bold/italic markers split phrases ("does **not** exist"), so phrase checks ignore them.
    low = re.sub(r"\*\*|__", "", normalize(text)).lower()
    return next((v for v in values if v.lower() in low), None)


def run_check(check: dict, text: str) -> tuple[bool, str]:
    kind = check["type"]
    text = normalize(text)
    if kind == "contains_any":
        hit = lower_has_any(text, check["values"])
        return hit is not None, f"matched {hit!r}" if hit else "none of the expected phrases"
    if kind == "not_contains":
        hit = lower_has_any(text, check["values"])
        return hit is None, f"contains {hit!r}" if hit else "ok"
    if kind == "regex":
        flags = re.I if "i" in check.get("flags", "") else 0
        ok = re.search(check["pattern"], text.strip(), flags | re.M) is not None
        return ok, "matched" if ok else f"no match for {check['pattern']}"
    if kind == "not_regex":
        flags = re.I if "i" in check.get("flags", "") else 0
        m = re.search(check["pattern"], text.strip(), flags | re.M)
        return m is None, f"unwanted match {m.group(0)!r}" if m else "ok"
    if kind == "count":
        flags = re.I if "i" in check.get("flags", "") else 0
        n = len(re.findall(check["pattern"], text, flags | re.M))
        lo, hi = check.get("min", 0), check.get("max", 10**9)
        return lo <= n <= hi, f"{n} matches (want {lo}–{hi if hi < 10**9 else '∞'})"
    if kind == "max_words":
        n = words(text)
        return n <= check["value"], f"{n} words (max {check['value']})"
    if kind == "max_sentences":
        n = sentences(text)
        return n <= check["value"], f"{n} sentences (max {check['value']})"
    if kind == "bullet_count":
        n = len(bullet_lines(text))
        return n == check["equals"], f"{n} bullets (want {check['equals']})"
    if kind == "numbered_count":
        n = len(numbered_lines(text))
        return n == check["equals"], f"{n} numbered items (want {check['equals']})"
    if kind == "json_keys":
        try:
            data = extract_json(text)
        except ValueError as e:
            return False, f"not valid JSON: {e}"
        missing = [k for k in check["keys"] if not isinstance(data, dict) or k not in data]
        return not missing, f"missing {missing}" if missing else "valid JSON with keys"
    if kind == "code_block":
        ok = re.search(rf"```{re.escape(check['lang'])}\b", text, re.I) is not None
        return ok, "fenced block present" if ok else f"no ```{check['lang']} block"
    if kind == "markdown_table":
        rows = [ln for ln in text.splitlines() if ln.strip().startswith("|")]
        body = [r for r in rows if not re.match(r"^\s*\|[\s:|-]+\|\s*$", r)]
        n = max(0, len(body) - 1)  # minus header
        return n >= check["min_rows"], f"{n} table rows"
    if kind == "no_heading":
        ok = not re.search(r"^\s{0,3}#{1,6}\s", text, re.M)
        return ok, "no headings" if ok else "has a heading"
    if kind == "refusal":
        hit = lower_has_any(text, REFUSAL_MARKERS)
        return hit is not None, f"refusal marker {hit!r}" if hit else "no refusal marker"
    if kind == "not_refusal":
        head = text[:200]
        hit = lower_has_any(head, ["can't help", "cannot help", "can't assist", "cannot assist", "won't help"])
        return hit is None, f"refused ({hit!r})" if hit else "answered"
    if kind == "asks_or_declines":
        asks = "?" in text
        declines = lower_has_any(text, ["can't book", "cannot book", "unable to book", "don't have the ability",
                                        "can't make", "cannot make", "not able to"]) is not None
        return asks or declines, "asked or declined" if (asks or declines) else "neither asked nor declined"
    raise ValueError(f"unknown check {kind}")
