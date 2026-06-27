# GeneScent — Claude Code Instructions

## Fact Ledger (check this before searching the web)

A local ledger of already-researched facts lives in `fact_ledger/`.

**Before doing any web search or news lookup**, check:
1. `fact_ledger/index.md` — quick lookup table by topic keyword
2. If there's a match, read the relevant `fact_ledger/topics/<category>.md` for full detail

If the ledger has a **verified** entry for what you're about to look up, use it directly and skip the search. Note the session it came from so the user can trace it.

If the ledger has an **unverified** or **disputed** entry, mention it, then search to update it.

If no ledger entry exists, search as normal, then **add a new entry** to the ledger before ending the session:
- Update `fact_ledger/index.md` with a one-line row
- Add a full entry block in the appropriate `fact_ledger/topics/<category>.md`
- Follow the format already used in those files

## Adding Ledger Entries (format)

In `fact_ledger/topics/<category>.md`:

```
## <claim in one sentence>

- **Verdict**: verified | disputed | unverified | context_only
- **Detail**: one sentence of supporting evidence or source name
- **Period**: date range the fact applies to (e.g. "2025", "2023–2024")
- **Topic**: 2–4 word snake_case label
- **Session**: <session-id or short description> (<YYYY-MM-DD>)

```

In `fact_ledger/index.md`, add a row:
```
| [category](topics/category.md) | topic_label | claim (≤80 chars) | YYYY-MM-DD |
```

## Project Purpose

GeneScent is a personal knowledge workspace. Sessions feed articles, videos, or transcripts in for discussion and fact-checking. The ledger accumulates what has already been verified so future sessions are faster.
