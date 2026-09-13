# Architecture Decisions

Lightweight ADR log for Sai. Do not fabricate decisions that were never made.

---

## ADR-001 — Python-first Sai Core

**Status:** Accepted

**Context:**  
Sai needs a durable Core that can run as a local cognitive OS, with Windows perception, memory, and orchestration. Multiple languages were possible.

**Decision:**  
Sai Core is **Python-first, not Python-only**. UI and future adapters may use other stacks; Core remains Python-centered for v0.1.

**Consequences:**  
- Shared schemas and CLI are Python-native  
- Non-Python surfaces must integrate via APIs/adapters, not by forking Core logic  

---

## ADR-002 — Replaceable models via Model Router / Provider abstraction

**Status:** Accepted

**Context:**  
Sai must not collapse into a single vendor wrapper.

**Decision:**  
All model access goes through **Model Router → Provider Adapter**, with capability-based routing and MOCK fallbacks.

**Consequences:**  
- Core must not hardcode vendor SDKs  
- Missing keys/endpoints must not prevent Sai from starting  

---

## ADR-003 — Universe isolation for domain expertise

**Status:** Accepted

**Context:**  
Domain knowledge (LOL, Coding, Marketing) would otherwise pollute Core.

**Decision:**  
Specialist expertise lives inside **Universes**. Core routes, orchestrates, interrupts, remembers, and learns.

**Consequences:**  
- New domains should add Universes, not rewrite Core  
- Router rules remain config-driven where possible  

---

## ADR-004 — Sai owns memory independently of the active model

**Status:** Accepted

**Context:**  
Conversation-context-only memory would be erased when models change.

**Decision:**  
Sai memory (working / episodic / semantic / procedural / personal) is Sai-owned storage under project `data/`.

**Consequences:**  
- Model swap must not erase Sai continuity  
- Transparent stores preferred in v0.1 (SQLite / JSON / JSONL)  

---

## ADR-005 — UI is a window into the cognitive system

**Status:** Accepted

**Context:**  
Generic SaaS dashboards obscure Sai’s cognitive structure.

**Decision:**  
Human Interface philosophy is **“Window into Sai’s mind”**, centered on a **Cognitive Map**, not an admin dashboard grid.

**Consequences:**  
- Graph-first UI; progressive disclosure  
- Current stack (React/Vite/@xyflow/react) is an implementation choice, not eternal SPEC law  

---

## ADR-006 — Conservative autonomy in v0.1

**Status:** Accepted

**Context:**  
Early Sai must not take high-risk actions autonomously.

**Decision:**  
v0.1 defaults to Guardian-style conservative autonomy: observe / analyze / suggest / record. WRITE / EXECUTE / EXTERNAL_ACTION are restricted.

**Consequences:**  
- Interrupt Manager gates interventions  
- No automatic game control, spending, or messaging in v0.1  


---

Legacy format. Canonical data moved to `docs/source/`.
