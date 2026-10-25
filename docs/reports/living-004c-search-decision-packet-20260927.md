# LIVING-004C — Governed Search Discovery: Decision Packet (Phase A)

> Moved from `docs/content/` to `docs/reports/` on 2026-10-25 (DOCS-PRUNE-001). The decision is ADR-054 in `docs/source/DECISIONS.json`.

Status: **DECIDED 2026-09-27 → ADR-054**, with two owner changes to this
proposal: D6 is *Controlled Semantic Expansion* (translations, normalization and
research-derived sub-questions allowed; private-origin terms refused on the
exact outbound query) instead of strict lexical scope, and Brave results are
transient (only Sources Sai fetched itself are persisted). The text below is the
original Phase A proposal, kept for the record.

Provider facts verified 2026-09-26 against:

- Anthropic web search tool — https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool
- Anthropic server tools (ZDR, server-side loop, domain filtering) — https://platform.claude.com/docs/en/agents-and-tools/tool-use/server-tools
- Brave Search API, getting started — https://api-dashboard.search.brave.com/app/documentation/web-search/get-started
- Brave Search API plans and pricing — https://brave.com/search/api/

Claude.ai's own product internals are undisclosed and are not assumed here.

## Locked (already approved, not reopened)

- **I2** history is audit and reuse, never current evidence without governed re-inclusion.
- **I3** research starts from an explicit instruction or the one-shot switch;
  **starting research is not consent to outbound search**.
- **I4** legacy knowledge keeps `grounding_status` / 「來源尚未核驗」.
- **Timeout** `ABANDONED_NOT_TERMINATED`: after the deadline nothing new starts;
  a request already sent may still finish and still cost money.

## Provider facts that shape the decisions

| | Anthropic managed web search | Brave Search API (Sai-controlled) |
|---|---|---|
| Who writes and runs the query | Claude decides and the API runs searches "in a server-side agentic loop"; the client sees `server_tool_use.input.query` only in the response (or stream), with no approval hook before execution | Sai sends each exact query itself |
| Exact-query preflight | **Not possible** | Possible (Query Gateway) |
| Price | $10 per 1,000 searches plus tokens; "If an error occurs during web search, the web search will not be billed" | $5 per 1,000 requests; $5 free credit each month |
| Per-call limit | `max_uses` per request; a `pause_turn` continuation is a new request, so a run total must be enforced by Sai | one request = one query |
| Result content | url, title, page_age, `encrypted_content` (opaque); citations carry ≤150 chars of `cited_text` | title, url, description, optional extra_snippets, age |
| Org control | "Web search is enabled for your organization unless an administrator has disabled it" | separate key and subscription |
| Data retention | basic `web_search_20250305` is ZDR-eligible; `_20260209`+ only with `allowed_callers: ["direct"]` | "Zero Data Retention" is listed for Enterprise; storing results "in part or whole" needs a plan that grants storage rights |
| Portability | only inside a Claude Messages call; Sai's router, fallback and other providers cannot use it | any model can plan; search is independent |

## The six decisions

### D1 Search provider

- **A — Anthropic managed.** Least code, good results, reuses the key. But the
  model composes and sends queries before Sai can see them: the fail-closed
  query boundary (D6) and exact-query preview (D4) cannot hold. It also ties
  research to Claude models.
- **B — Brave behind a Sai Query Gateway.** Needs a new key and adapter; Sai's
  existing plan call proposes the queries. Every exact query is checked before
  it leaves. Results are leads that Sai then reads with SafeFetcher.
- **Proposal for v0.1: B.** It is the only option that keeps the approved I3
  separation and a real outbound boundary. A managed adapter can be added
  later, declared `exact_query_preflight = False`, only with the owner's
  explicit acceptance of the weaker privacy guarantee.

### D2 Keys and permissions

- `BRAVE_SEARCH_API_KEY` in env / `.env` / `.env.local` only. It never goes in
  YAML, the browser, ResearchRun history, logs or events.
- Proposed `config/sai.yaml`:

  ```yaml
  research:
    search:
      enabled: false
      provider: brave
      egress_host: api.search.brave.com
      max_searches_per_run: 5
      monthly_budget_usd: 5
      strict_query_scope: true
  ```

- Workspace permission defaults to off. Enabling it is a Settings action.
- A valid key alone never permits a search. A search needs all of:
  `enabled`, workspace permission, a key present, and a per-run consent
  receipt.
- If Anthropic is ever used, note that org-level web search is on by default,
  so Sai must still gate it itself.

### D3 Cost and usage

- Max searches per ResearchRun: **5 in total**, including retries, failures,
  continuations and provider switches.
  - Brave: at most $0.025 per run.
  - Anthropic: at most $0.05 per run, plus search results billed as input tokens.
- Model calls stay at **6** (the plan call proposes the queries). The deadline
  stays at **180 s**. Discovered URLs share the existing **8-URL** acquisition
  cap, with the person's own links first.
- Tokens: record actual input and output tokens per run in v0.1. Enforce a
  per-run ceiling only after the owner picks a number from measured runs. No
  number is invented here.
- Monthly ceiling, **proposal: USD 5 of search spend.** That is 1,000 Brave
  searches, about 200 full runs, and equals Brave's monthly free credit.
  - This is a **local** ceiling: an atomic reservation before each search,
    settled afterwards.
  - Reserved, billed and unknown outcomes (abandoned or timed out) count as
    spent. Only a provider-confirmed unbilled error releases the reservation.
  - It cannot stop a provider from billing a request already sent.

### D4 Query preview

- **Option A: approve every exact query.** Possible only with Brave. It needs
  the run to pause mid-way for approval, which breaks the single-turn 180 s
  run. Impossible with the managed tool.
- **Option B: consent once per run, audit every query afterwards.** Possible
  with both providers. With Brave, the Gateway still enforces the scope
  mechanically before sending.
- **Proposal for v0.1: B.** The UI must not imply that the person saw the exact
  queries before they left.

### D5 Outbound consent

When Research is armed, the UI offers:

- 「只用現有資料」 — the default; existing material only.
- 「允許本次網路搜尋」 — search allowed for this run.

The consent card shows:

- the provider;
- the scope (the question as written);
- what leaves Sai: only query text built from the question, plus the request's
  IP and metadata seen by the provider;
- a maximum of 5 searches, about $0.025 at most;
- the duration: this ResearchRun only.

How the grant is handled:

- The request carries a top-level `search_consent`. The server accepts it only
  if the provider and egress host match the configured route exactly, as in
  ADR-049. Otherwise there is no consent and no search.
- The receipt is stored on the ResearchRun.
- A same `client_turn_id` retry replays the stored run: no new consent and no
  new search.
- A text instruction ("幫我上網查") alone never grants consent. Neither does
  a model, a background job or a schedule.

**Alternative: the Research switch itself authorizes search.** It needs a new
ADR amending I3. Not recommended for v0.1: the switch is also used for
local-only research, and merging the two would make every research run a
paid, outbound one.

### D6 Privacy boundary

- The planner already sees only the request and its links (004B). Queries are
  proposed from that alone.
- The Query Gateway checks the **exact outbound string**, fail closed:
  - at most 200 characters;
  - no secret pattern, email, phone number, local path, or URL with a query
    string or fragment;
  - strict scope (proposed default): every Latin word and every CJK run must
    occur in the consented question. Personal Context, memory, knowledge,
    history, excerpts and attachment text cannot leave even if a model tried to
    add them.
- Trade-off: strict scope blocks translated or synonym queries (for example a
  Chinese question searched in English). Relaxing it is an owner decision.
- Prompt instructions are never counted as protection.
- With a managed tool this boundary does not exist before execution. That needs
  explicit owner acceptance.

## Architecture (Phase B target)

```
research request ─► trigger (I3) ─► plan (proposes ≤5 queries; no extra call)
   ─► search consent receipt? ── no ──► existing-material research (004B)
                 │ yes
   ─► SearchSession: stop()? run cap? QueryGateway? monthly reserve?
   ─► SearchAdapter.search(exact query) ─► leads (URL only; not evidence)
   ─► governed acquisition: Read-Now / SafeFetcher (read_now.enabled, SSRF,
      DNS, redirects, size, timeout, untrusted text), 8-URL cap shared
   ─► current-run catalog [S#] ─► ledger (quote / MODEL_DERIVED relation /
      independence / external_verification NOT_PERFORMED) ─► synthesis
   ─► ResearchRun history + search audit (only executed searches)
```

- Search calls run inside `ResearchCoordinator.bounded()`: a late search
  response is dropped exactly like a late fetch (004B.1).
- A lead that cannot be read is recorded as unavailable or unsupported. Its
  content is never guessed. Search results never raise a source's authority.

## Mock-only contracts (built in Phase A)

- `sai/runtime/search.py` provides `SearchConsent`, `consent_from_request`,
  `check_query`, `SearchBudget`, `SearchAdapter` (Protocol), `SearchLead`,
  `MockSearchAdapter` and `SearchSession`.
- There is no HTTP client in the module and SaiCore does not import it.
- Tests: `tests/test_living_004c_contracts.py`.

## ADR changes required

- **ADR-054 (to draft on approval):** external search requires a per-run
  explicit consent receipt, separate from the research trigger; exact outbound
  queries pass a Sai Query Gateway; the provider is Brave; there is a local
  monthly ceiling.
- **I3 amendment:** needed only if the owner chooses "switch = consent".
- **Terms check before persisting anything from Brave results.** The draft
  audit stores lead URLs only, not titles or snippets.
