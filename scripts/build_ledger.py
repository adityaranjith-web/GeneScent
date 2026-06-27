#!/usr/bin/env python3
"""
Build the GeneScent fact ledger from Claude Code session transcripts.

Reads all JSONL session files, sends each conversation to Ollama,
extracts verified facts, and writes them into fact_ledger/.

Usage:
    python scripts/build_ledger.py

Environment variables (override defaults):
    OLLAMA_ENDPOINT   Base URL of your Ollama instance
                      Default: http://localhost:11434
                      Ollama Cloud: set to your cloud endpoint
    OLLAMA_MODEL      Model to use  (default: llama3.1)
    CC_SESSIONS_DIR   Where Claude Code stores session JSONL files
                      Default: ~/.claude/projects
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

try:
    import requests
except ImportError:
    sys.exit("Install requests first:  pip install requests")

# ── Paths ─────────────────────────────────────────────────────────────────────

REPO_ROOT = Path(__file__).parent.parent
LEDGER_DIR = REPO_ROOT / "fact_ledger"
TOPICS_DIR = LEDGER_DIR / "topics"
INDEX_FILE = LEDGER_DIR / "index.md"
PROCESSED_LOG = LEDGER_DIR / ".processed_sessions.json"

CATEGORIES = [
    "technology", "science", "health",
    "politics", "economics", "culture", "history", "other",
]

# ── Config from env ───────────────────────────────────────────────────────────

ENDPOINT = os.environ.get("OLLAMA_ENDPOINT", "http://localhost:11434").rstrip("/")
MODEL    = os.environ.get("OLLAMA_MODEL", "llama3.1")
SESSIONS_DIR = Path(os.environ.get("CC_SESSIONS_DIR", Path.home() / ".claude" / "projects"))


# ── Session parsing ────────────────────────────────────────────────────────────

def extract_conversation(jsonl_path: Path) -> list[dict]:
    """Return [{role, text}] from a Claude Code .jsonl session file."""
    turns = []
    with open(jsonl_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            t = obj.get("type")
            if t not in ("user", "assistant"):
                continue
            msg = obj.get("message", {})
            content = msg.get("content", "")
            if isinstance(content, list):
                text = " ".join(
                    c.get("text", "")
                    for c in content
                    if isinstance(c, dict) and c.get("type") == "text"
                )
            else:
                text = str(content)
            text = text.strip()
            if text:
                turns.append({"role": t, "text": text})
    return turns


def session_date(jsonl_path: Path) -> str:
    """Best-effort date from the file's mtime."""
    mtime = jsonl_path.stat().st_mtime
    return datetime.fromtimestamp(mtime).strftime("%Y-%m-%d")


# ── Ollama call ────────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """\
You are a fact-extraction assistant. Given a conversation between a user and Claude Code (an AI), \
identify any factual claims that were researched, verified, or established during the session.

Rules:
- Only include facts about the real world (news events, scientific findings, statistics, etc.)
- Do NOT include opinions, predictions, or Claude's meta-comments about its own capabilities
- Do NOT include facts the user already knew and just stated — only ones that were looked up or confirmed
- If no facts were researched, return an empty array

For each fact output a JSON object:
{
  "topic":      "2-4 word snake_case label",
  "claim":      "the factual claim in one clear sentence",
  "verdict":    "verified" | "disputed" | "unverified" | "context_only",
  "detail":     "one sentence: source name, date, or supporting evidence",
  "date_range": "time period the fact applies to, e.g. '2024-2025' or 'as of June 2025'",
  "category":   "technology" | "science" | "health" | "politics" | "economics" | "culture" | "history" | "other"
}

Output ONLY a valid JSON array. No markdown, no explanation."""


def ask_ollama(convo_text: str, session_id: str) -> list[dict]:
    """Send conversation to Ollama, return list of extracted fact dicts."""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"Session: {session_id}\n\n{convo_text}",
        },
    ]
    try:
        resp = requests.post(
            f"{ENDPOINT}/api/chat",
            json={"model": MODEL, "messages": messages, "stream": False},
            timeout=180,
        )
        resp.raise_for_status()
    except requests.RequestException as e:
        print(f"  [Ollama error] {e}")
        return []

    raw = resp.json().get("message", {}).get("content", "")

    # Strip markdown code fences if model wrapped the JSON
    raw = re.sub(r"```(?:json)?|```", "", raw).strip()

    match = re.search(r"\[.*\]", raw, re.DOTALL)
    if not match:
        return []
    try:
        facts = json.loads(match.group())
        return [f for f in facts if isinstance(f, dict) and f.get("claim")]
    except json.JSONDecodeError:
        return []


# ── Ledger writing ─────────────────────────────────────────────────────────────

def ensure_topic_file(category: str) -> Path:
    path = TOPICS_DIR / f"{category}.md"
    if not path.exists():
        path.write_text(f"# Facts: {category.title()}\n\n")
    return path


def fact_already_in_file(claim: str, content: str) -> bool:
    # Simple dedup: check if the first 60 chars of the claim appear anywhere
    return claim[:60] in content


def append_fact(fact: dict, session_id: str, date: str):
    category = fact.get("category", "other")
    if category not in CATEGORIES:
        category = "other"
    path = ensure_topic_file(category)
    content = path.read_text(encoding="utf-8")

    claim = fact.get("claim", "").strip()
    if not claim or fact_already_in_file(claim, content):
        return False

    entry = (
        f"\n## {claim[:120]}\n\n"
        f"- **Verdict**: {fact.get('verdict', 'unverified')}\n"
        f"- **Detail**: {fact.get('detail', '').strip()}\n"
        f"- **Period**: {fact.get('date_range', 'unknown')}\n"
        f"- **Topic**: {fact.get('topic', '')}\n"
        f"- **Session**: {session_id} ({date})\n"
    )
    path.write_text(content + entry, encoding="utf-8")
    return True


def update_index(fact: dict, date: str):
    content = INDEX_FILE.read_text(encoding="utf-8")
    category = fact.get("category", "other")
    topic    = fact.get("topic", "")
    claim    = fact.get("claim", "")[:80]

    if claim[:60] in content:
        return  # already indexed

    row = f"| [{category}](topics/{category}.md) | {topic} | {claim} | {date} |\n"

    # Insert before the separator line at the bottom if present, else append
    if "---" in content:
        parts = content.split("---", 1)
        content = parts[0] + row + "---" + parts[1]
    else:
        content += row

    INDEX_FILE.write_text(content, encoding="utf-8")


# ── Processed-session tracking ─────────────────────────────────────────────────

def load_processed() -> dict:
    if PROCESSED_LOG.exists():
        try:
            return json.loads(PROCESSED_LOG.read_text())
        except Exception:
            return {}
    return {}


def save_processed(processed: dict):
    PROCESSED_LOG.write_text(json.dumps(processed, indent=2))


# ── Main ───────────────────────────────────────────────────────────────────────

def find_session_files() -> list[Path]:
    """Find all .jsonl session files under SESSIONS_DIR."""
    if not SESSIONS_DIR.exists():
        sys.exit(f"Sessions directory not found: {SESSIONS_DIR}\n"
                 "Set CC_SESSIONS_DIR env var to the right path.")
    return sorted(SESSIONS_DIR.rglob("*.jsonl"))


def build_convo_text(turns: list[dict], max_chars: int = 8000) -> str:
    lines = []
    total = 0
    for t in turns:
        label = "USER" if t["role"] == "user" else "CLAUDE"
        snippet = t["text"][:600]
        line = f"[{label}]: {snippet}"
        total += len(line)
        if total > max_chars:
            break
        lines.append(line)
    return "\n\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reprocess", action="store_true",
                        help="Re-process sessions that have already been handled")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print extracted facts without writing to ledger")
    parser.add_argument("--limit", type=int, default=0,
                        help="Only process this many sessions (0 = all)")
    args = parser.parse_args()

    TOPICS_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Ollama endpoint : {ENDPOINT}")
    print(f"Model           : {MODEL}")
    print(f"Sessions dir    : {SESSIONS_DIR}")
    print()

    # Quick connectivity check
    try:
        requests.get(f"{ENDPOINT}/api/tags", timeout=5).raise_for_status()
    except requests.RequestException as e:
        sys.exit(f"Cannot reach Ollama at {ENDPOINT}: {e}\n\n"
                 "If using Ollama Cloud, set:  export OLLAMA_ENDPOINT=<your-cloud-url>")

    session_files = find_session_files()
    print(f"Found {len(session_files)} session file(s)\n")

    processed = load_processed()
    total_facts = 0
    sessions_done = 0

    for path in session_files:
        session_id = path.stem
        if not args.reprocess and session_id in processed:
            continue

        turns = extract_conversation(path)
        if len(turns) < 2:
            processed[session_id] = {"skipped": "too short", "date": session_date(path)}
            continue

        date = session_date(path)
        print(f"Processing  {session_id}  ({date}, {len(turns)} turns) …")

        convo_text = build_convo_text(turns)
        facts = ask_ollama(convo_text, session_id)

        if args.dry_run:
            print(f"  → {len(facts)} fact(s) found:")
            for f in facts:
                print(f"    [{f.get('verdict','?')}] {f.get('claim','')[:80]}")
        else:
            added = 0
            for fact in facts:
                if append_fact(fact, session_id, date):
                    update_index(fact, date)
                    added += 1
            total_facts += added
            print(f"  → {added} new fact(s) added to ledger")

        processed[session_id] = {
            "date": date,
            "turns": len(turns),
            "facts_extracted": len(facts),
        }
        sessions_done += 1

        if args.limit and sessions_done >= args.limit:
            print(f"\nStopped after {args.limit} session(s) (--limit).")
            break

    if not args.dry_run:
        save_processed(processed)

    print(f"\nDone. {sessions_done} session(s) processed, {total_facts} facts added.")


if __name__ == "__main__":
    main()
