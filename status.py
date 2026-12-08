#!/usr/bin/env python3
"""Render Antigravity CLI status payloads from stdin."""
import codecs
import json
import math
import os
import queue
import re
import shutil
import sys
import tempfile
import threading
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

# ── ANSI Colors ────────────────────────────────────────────────────────────────
RESET        = "\033[0m"
BOLD         = "\033[1m"
GRAY         = "\033[90m"
WHITE        = "\033[37m"
GREEN        = "\033[32m"
YELLOW       = "\033[33m"
ORANGE       = "\033[38;5;208m"
LIGHT_ORANGE = "\033[38;5;214m"
RED          = "\033[31m"
MAGENTA      = "\033[35m"
CYAN         = "\033[36m"
PURPLE       = "\033[38;5;141m"

# ── Responsive & Width Helpers ─────────────────────────────────────────────────
ANSI_ESCAPE_RE = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\|$)"  # OSC, e.g. title or hyperlink
    r"|\x1b\[[0-?]*[ -/]*[@-~]"               # CSI, including colors
    r"|\x1b[@-Z\\-_]"
)


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text)


def label(value) -> str:
    if not isinstance(value, str):
        return ""
    return "".join(ch for ch in strip_ansi(value) if unicodedata.category(ch) not in {"Cc", "Cf", "Cs", "Zl", "Zp"}).strip()


def columns(ch: str) -> int:
    if unicodedata.category(ch) in {"Mn", "Me", "Cf"}:
        return 0
    return 2 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1


def visible_length(text: str) -> int:
    return sum(map(columns, strip_ansi(text)))


def fit(text: str, width: int) -> str:
    if visible_length(text) <= width:
        return text
    # Preserve complete color sequences when truncating a styled segment.
    result = []
    used = 0
    i = 0
    while i < len(text):
        escape = ANSI_ESCAPE_RE.match(text, i)
        if escape:
            result.append(escape.group())
            i = escape.end()
            continue
        used += columns(text[i])
        if used >= width:
            break
        result.append(text[i])
        i += 1
    return "".join(result) + "…" + RESET


def number(value):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return n if math.isfinite(n) else None


def get_terminal_width(data: dict) -> int:
    for key in ("terminal_width", "columns"):
        width = data.get(key)
        if type(width) is int and width > 0:
            return width
    return max(1, shutil.get_terminal_size().columns)


SNAPSHOT_VERSION = 2
QUOTA_CACHE_FILE = os.environ.get(
    "AGY_QUOTA_CACHE",
    os.path.expanduser("~/.antigravity/quota-cache.json"),
)
STATUS_STATE_FILE = os.environ.get(
    "AGY_STATUS_STATE",
    os.path.expanduser("~/.antigravity/status-state.json"),
)
STATUS_DEBUG_FILE = os.environ.get(
    "AGY_STATUS_DEBUG_FILE",
    os.path.expanduser("~/.antigravity/latest-payload.json"),
)

def format_tokens(n: int) -> str:
    if n >= 1_000_000:
        whole, fraction = divmod(round(n, -5) // 100_000, 10)
        return f"{whole}.{fraction}M"
    if n >= 1_000:
        return f"{round(n, -3) // 1000}k"
    return str(n)


def context_color(pct: float) -> str:
    if pct >= 50:
        return GREEN
    elif pct >= 20:
        return ORANGE
    else:
        return RED


def normalize_model_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def quota_color(pct: float) -> str:
    if pct >= 50:
        return PURPLE
    if pct >= 20:
        return LIGHT_ORANGE
    return RED


def format_seconds(diff: int) -> str:
    if diff <= 0:
        return "now"
    minutes = (diff + 59) // 60
    if minutes < 60:
        return f"{minutes}m"
    hours, mins = divmod(minutes, 60)
    if hours >= 24:
        days, rem_hours = divmod(hours, 24)
        return f"{days}d {rem_hours}h" if rem_hours else f"{days}d"
    return f"{hours}h {mins}m" if mins else f"{hours}h"


def format_reset_time(reset_time: str) -> str:
    try:
        reset = datetime.fromisoformat(reset_time.replace("Z", "+00:00"))
        if reset.tzinfo is None:
            reset = reset.replace(tzinfo=timezone.utc)
        # Unix epoch sentinel (e.g. 1970-01-01T00:00:00Z) means no active reset window.
        if reset.timestamp() <= 0:
            return ""
        diff = int((reset - datetime.now(timezone.utc)).total_seconds())
        return format_seconds(diff)
    except Exception:
        return ""


def read_json_file(path) -> dict:
    try:
        with open(path, encoding="utf-8-sig") as stream:
            data = json.load(stream)
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json_atomic(path, payload: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, delete=False) as stream:
            temp = stream.name
            json.dump(payload, stream, ensure_ascii=True, indent=2)
            stream.write("\n")
        os.replace(temp, target)
    finally:
        if temp:
            Path(temp).unlink(missing_ok=True)


def quota_scope(data: dict) -> dict:
    return {key: label(data.get(key)) for key in ("email", "plan_tier")}


def save_state(data: dict) -> None:
    scope = quota_scope(data)
    if read_json_file(STATUS_STATE_FILE) != scope:
        write_json_atomic(STATUS_STATE_FILE, scope)


THIRD_PARTY_MODEL_RE = re.compile(
    r"(?<![a-z0-9])(?:claude|sonnet|haiku|opus|anthropic|gpt|openai|codex|deepseek|llama|mistral|"
    r"qwen|grok|kimi|glm|3p|o[134])(?![a-z])",
    re.IGNORECASE,
)

GENERIC_MODEL_TOKENS = {
    "gemini", "claude", "gpt", "oss", "pro", "flash", "ultra", "nano", "mini",
    "low", "medium", "high", "xhigh", "max", "thinking", "preview", "exp",
    "experimental", "latest", "default", "orchestrator", "model", "3p",
    "5h", "weekly", "wtu", "agy",
}

# Recognize complete window suffixes, including established spelling variants.
WINDOW_SUFFIX = re.compile(r"(?:^|-)(5h|5-?hour|five-?hour|weekly|7d|7-?day|seven-?day)$")


def split_tokens(text: str) -> list[str]:
    return [tok for tok in re.split(r"[^a-z0-9]+", (text or "").lower()) if tok]


def is_third_party_model(model_name: str, model_id: str = "") -> bool:
    combined = f"{model_name or ''} {model_id or ''}".strip()
    return bool(combined and THIRD_PARTY_MODEL_RE.search(combined))


def parse_quota_entry(q, elapsed_seconds=0) -> dict | None:
    if not isinstance(q, dict) or q.get("disabled"):
        return None

    raw_fraction = q.get("remaining_fraction")
    raw_amount = q.get("remaining_amount")
    pct = None
    amount = None
    if raw_fraction is not None:
        fraction = number(raw_fraction)
        if fraction is None:
            return None
        pct = max(0.0, min(1.0, fraction)) * 100
    elif raw_amount is not None:
        amount = number(raw_amount)
        if amount is None:
            return None
        amount = max(0.0, amount)
    else:
        return None

    reset_time = q.get("reset_time")
    reset_time_str = reset_time if isinstance(reset_time, str) else ""
    refreshes_in = format_reset_time(reset_time_str) if reset_time_str else ""
    if not refreshes_in and q.get("reset_in_seconds") is not None:
        try:
            secs = int(q["reset_in_seconds"])
            if secs > 0:
                refreshes_in = format_seconds(secs - elapsed_seconds)
        except (TypeError, ValueError, OverflowError):
            pass

    entry = {
        "reset_time": reset_time_str,
        "refreshes_in": refreshes_in,
    }
    if pct is not None:
        entry["remaining_percentage"] = pct
    else:
        entry["remaining_amount"] = amount
    return entry


def select_payload_buckets(quotas: dict, model_name: str, model_id: str = "") -> tuple[dict | None, dict | None, bool]:
    """Select (5h_bucket, weekly_bucket, saw_disabled) for the active model without cross-family leakage."""
    is_3p = is_third_party_model(model_name, model_id)
    tokens = set(split_tokens(f"{model_name} {model_id}"))
    if not is_3p and tokens.isdisjoint({"gemini", "orchestrator"}):
        return None, None, False
    family = "3p" if is_3p else "gemini"
    variants = {
        token for token in tokens
        if len(token) >= 3 and not token.isdigit() and token not in GENERIC_MODEL_TOKENS
    }
    # A dedicated bucket set is authoritative even when its only window is disabled.
    dedicated = {}
    shared = {}
    for key, value in quotas.items():
        if not isinstance(value, dict):
            continue
        normalized = "-".join(split_tokens(key))
        suffix = WINDOW_SUFFIX.search(normalized)
        if not suffix:
            continue
        qualifiers = set(split_tokens(normalized[:suffix.start()]))
        qualified_family = family in qualifiers
        qualifiers -= {family, "wtu"}
        if not qualified_family and not qualifiers:
            continue
        if qualifiers - variants:
            continue
        group = dedicated if qualifiers else shared
        window = "5h" if suffix[1].startswith(("5", "five")) else "weekly"
        # Prefer canonical family keys over aliases for the same window.
        if window not in group or normalized == f"{family}-{window}":
            group[window] = value
    selected = dedicated or shared
    disabled = any(q.get("disabled") is True for q in selected.values())
    return selected.get("5h"), selected.get("weekly"), disabled


def load_quota_for_model(model_name: str, data: dict, model_id: str = "", elapsed_seconds: int = 0) -> dict:
    """Extract quota for active model: prefer data['quota'] if present, else fallback to cache."""
    # 1. Prefer direct quota dictionary from Antigravity CLI payload
    quotas = data.get("quota")
    if isinstance(quotas, dict) and quotas:
        q_5h, q_weekly, saw_disabled = select_payload_buckets(quotas, model_name, model_id)
        entry_5h = parse_quota_entry(q_5h, elapsed_seconds)
        entry_weekly = parse_quota_entry(q_weekly, elapsed_seconds)

        if entry_5h or entry_weekly:
            result = {
                "name": model_name,
                "source": "payload",
                "5h": entry_5h,
                "weekly": entry_weekly,
            }
            primary = entry_5h or entry_weekly
            if (
                entry_weekly
                and entry_5h
                and "remaining_percentage" in entry_weekly
                and entry_weekly["remaining_percentage"] < 10.0
            ):
                primary = entry_weekly
            if "remaining_percentage" in primary:
                result["remaining_percentage"] = primary["remaining_percentage"]
            elif "remaining_amount" in primary:
                result["remaining_amount"] = primary["remaining_amount"]
            result["reset_time"] = primary.get("reset_time", "")
            result["refreshes_in"] = primary.get("refreshes_in", "")
            return result

        if saw_disabled:
            return {"disabled": True, "source": "payload"}

    email = label(data.get("email")).casefold()
    if not email or not model_name:
        return {}
    cache = read_json_file(QUOTA_CACHE_FILE)
    version = cache.get("snapshot_version")
    if type(version) is not int or version != SNAPSHOT_VERSION:
        return {}
    scope = cache.get("scope")
    if not isinstance(scope, dict) or label(scope.get("email")).casefold() != email:
        return {}
    plan = label(data.get("plan_tier")).casefold().removeprefix("google ai ")
    cached_plan = label(scope.get("plan_tier")).casefold().removeprefix("google ai ")
    if plan and cached_plan and cached_plan != plan:
        return {}
    ts = number(cache.get("timestamp"))
    max_age = number(os.environ.get("AGY_QUOTA_MAX_AGE_SECONDS", "900"))
    if ts is None or not 0 <= time.time() - ts <= (900 if max_age is None else max_age):
        return {}
    models = cache.get("models")
    if isinstance(models, dict):
        for name in (model_id, model_name):
            key = normalize_model_name(name)
            if not key:
                continue
            entry = models.get(key)
            if not isinstance(entry, dict) or entry.get("source") != "/usage":
                continue
            pct = number(entry.get("remaining_percentage"))
            if pct is not None and 0 <= pct <= 100:
                return {"remaining_percentage": pct, "refreshes_in": label(entry.get("refreshes_in"))}
    return {}


# ── Rendering ──────────────────────────────────────────────────────────────────
SEP = f" {GRAY}│{RESET} "


def format_quota_window(label: str, entry: dict) -> str:
    if "remaining_percentage" in entry:
        pct = float(entry["remaining_percentage"])
        color = quota_color(pct)
        value_str = f"{pct:.0f}%"
    else:
        amt = float(entry.get("remaining_amount", 0.0))
        color = PURPLE if amt > 0 else RED
        value_str = f"{amt:g}"
    reset_str = f" {GRAY}({entry['refreshes_in']}){RESET}" if entry.get("refreshes_in") else ""
    return f"{color}{label}: {value_str}{RESET}{reset_str}"


def display_path(path: str, width: int) -> str:
    home = os.path.expanduser("~")
    normalized = os.path.normcase(os.path.normpath(path))
    base = os.path.normcase(os.path.normpath(home))
    if normalized == base:
        path = "~"
    elif normalized.startswith(base.rstrip(os.sep) + os.sep):
        path = os.path.join("~", os.path.relpath(path, home))
    if width < 80 and visible_length(path) > 28:
        parts = path.split(os.sep)
        if len(parts) > 3:
            path = os.sep.join([parts[0], "…", *parts[-2:]])
    return path


def quota_segment(quota: dict) -> str:
    if quota.get("disabled"):
        return f"{GRAY}⬡ Quota: disabled{RESET}"
    parts = []
    for key, title in (("5h", "5h"), ("weekly", "Wk")):
        if quota.get(key):
            parts.append(format_quota_window(("" if parts else "⬡ ") + title, quota[key]))
    if parts:
        return f" {GRAY}·{RESET} ".join(parts)
    if "remaining_percentage" in quota:
        return format_quota_window("⬡ Quota", quota)
    return ""


STATE_COLORS = {
    "working": CYAN, "thinking": CYAN, "tool_use": CYAN, "reviewing": LIGHT_ORANGE,
    "waiting": LIGHT_ORANGE, "idle": GRAY, "authenticating": YELLOW,
    "initializing": GRAY, "error": RED,
}


def count(value) -> int:
    return value if type(value) is int and value > 0 else 0


def render(data: dict, elapsed_seconds: int = 0) -> str:
    width = get_terminal_width(data)
    segments = []
    if data.get("tool_confirmation_pending") is True:
        # On extremely small terminals give the alert its own wrapped rows.
        alert = "Confirm tool"
        for i in range(0, len(alert), width):
            segments.append(f"{LIGHT_ORANGE}{BOLD}{alert[i:i + width]}{RESET}")
    model = data.get("model")
    model_id = effort = ""
    if isinstance(model, dict):
        model_id = label(model.get("id"))
        name = label(model.get("display_name")) or label(model.get("displayName")) or model_id
        effort = label(model.get("effort"))
    else:
        name = label(model)
    title = name or "AGY"
    if effort and not re.search(r"(?<!\w)" + re.escape(effort) + r"(?!\w)", title, re.I):
        title += f" ({effort})"
    segments.append(f"{YELLOW}{BOLD}{title}{RESET}")
    state = label(data.get("agent_state")) or "idle"
    segments.append(f"{STATE_COLORS.get(state, WHITE)}{state.replace('_', ' ').capitalize()}{RESET}")
    vim = data.get("vim")
    segments.extend([label(data.get("cycle_mode")), label(vim.get("mode")) if isinstance(vim, dict) else ""])

    path = label(data.get("cwd"))
    if path:
        segments.append(f"{GREEN}{display_path(path, width)}{RESET}")
    vcs = data.get("vcs")
    if isinstance(vcs, dict):
        ref = label(vcs.get("branch")) or label(vcs.get("type"))
        if ref:
            dirty = f"{YELLOW}*{RESET}" if vcs.get("dirty") is True else ""
            segments.append(f"{MAGENTA} {ref}{RESET}{dirty}")
    sandbox = data.get("sandbox")
    if isinstance(sandbox, dict) and sandbox.get("enabled") is True:
        segments.append(f"{ORANGE}[sandbox]{RESET}")

    cw = data.get("context_window")
    cw = cw if isinstance(cw, dict) else {}
    pct = number(cw.get("remaining_percentage"))
    if pct is not None and 0 <= pct <= 100:
        segments.append(f"{context_color(pct)}Context {pct:.0f}% left{RESET}")
    if name:
        segments.append(quota_segment(load_quota_for_model(name, data, model_id, elapsed_seconds)))

    agents = data.get("subagents")
    running = 0
    if isinstance(agents, list):
        running = sum(isinstance(a, dict) and a.get("status") == "running" for a in agents)
    tasks = count(data.get("task_count"))
    activity = []
    if running:
        activity.append(f"Agents {running}")
    if tasks:
        activity.append(f"Tasks {tasks}")
    segments.append(" · ".join(activity))
    inputs, outputs = (cw.get(key) for key in ("total_input_tokens", "total_output_tokens"))
    if any(type(n) is int and n >= 0 for n in (inputs, outputs)):
        total = format_tokens(count(inputs) + count(outputs))
        detail = ""
        if width >= 80:
            detail = " ".join(
                symbol + format_tokens(value) for symbol, value in (("↑", inputs), ("↓", outputs))
                if type(value) is int and value >= 0
            ) + "  "
        segments.append(f"{GRAY}{detail}{total} tok{RESET}")

    rows = []
    row = ""
    for segment in filter(None, segments):
        segment = fit(segment, width)
        if row and visible_length(row + SEP + segment) > width:
            rows.append(row)
            row = ""
        row = row + SEP + segment if row else segment

    if width >= 100:
        artifacts = count(data.get("artifact_count"))
        cost = data.get("cost")
        usd = number(cost.get("total_usd")) if isinstance(cost, dict) else None
        tails = (f"Artifacts {artifacts}" if artifacts else "",
                 f"≈${usd:.2f}" if usd is not None and usd >= 0 else "")
        for tail in tails:
            if tail and visible_length(row + SEP + tail) <= width:
                row += SEP + tail
    return "\n".join([*rows, row])


def run(stream):
    utf8 = codecs.getincrementaldecoder("utf-8-sig")(errors="replace")
    decoder = json.JSONDecoder()
    buffer = ""
    interval = number(os.environ.get("AGY_STATUS_REFRESH_SECONDS", "10"))
    if interval is None or not 0 < interval <= threading.TIMEOUT_MAX:
        interval = 10

    # Windows anonymous pipes cannot be polled with select. A bounded queue
    # lets both platforms wake immediately on either input or EOF.
    chunks = queue.Queue(maxsize=8)

    def read_chunks():
        try:
            while chunk := stream.read1(8192):
                chunks.put(chunk)
        except (OSError, ValueError) as exc:
            chunks.put(exc)
        else:
            chunks.put(b"")

    threading.Thread(target=read_chunks, daemon=True).start()
    last_data = None
    received_at = next_refresh = 0.0
    while True:
        timeout = None if last_data is None else max(0, next_refresh - time.monotonic())
        try:
            raw = chunks.get(timeout=timeout)
        except queue.Empty:
            print(render(last_data, int(time.monotonic() - received_at)), flush=True)
            next_refresh = time.monotonic() + interval
            continue
        if isinstance(raw, Exception):
            raise raw
        buffer = (buffer + utf8.decode(raw, final=not raw)).lstrip()
        while buffer:
            try:
                data, end = decoder.raw_decode(buffer)
            except (ValueError, RecursionError):
                break
            buffer = buffer[end:].lstrip()
            if isinstance(data, dict):
                try:
                    save_state(data)
                except OSError:
                    pass  # A read-only home must still allow rendering.
                if os.environ.get("AGY_STATUS_DEBUG") == "1":
                    try:
                        write_json_atomic(STATUS_DEBUG_FILE, data)
                    except OSError:
                        pass
                last_data = data
                received_at = time.monotonic()
                print(render(data), flush=True)
                next_refresh = received_at + interval
        if not raw:
            return


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    run(sys.stdin.buffer)
