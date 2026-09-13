# Sai System Specification

**Spec Version:** 0.1  
**Status:** Active  
**Authority:** Wade + Sai Architecture Review  
**Project Root:** `C:\Users\Wade_TPE\Documents\Sai`

---

## A. Product Identity

Sai is a **Personal Cognitive Operating System**.

Sai is **NOT** merely:

- a chatbot
- an LLM wrapper
- a dashboard
- a single AI agent
- a single model
- a game assistant
- a coding assistant

Sai is a persistent cognitive system capable of:

**Sense → Understand → Route → Reason → Decide → Intervene → Observe Outcome → Evaluate → Learn**

---

## B. Core Design Principles (NON-NEGOTIABLE)

### Model Independence

Sai must never depend directly on one model vendor.

```
Sai != Qwen
Sai != GPT
Sai != Claude
Sai != Gemini
Sai != Hermes
```

Models are replaceable cognitive engines.

All model access must eventually pass through:

**Model Router → Provider Adapter**

Core systems must not directly depend on model vendor SDK logic.

### Universe Isolation

Sai Core should not contain domain-specific expertise.

Specialist knowledge belongs inside Universes.

Examples: General, Coding, LOL, Marketing, Trading.

Each Universe owns its own:

- Knowledge
- Memory
- Skills
- Tools
- Specialists
- Evaluation

### Structured World State

Perception should convert raw signals into structured state.

Raw screen/app/API information should not directly become global reasoning prompts.

Canonical flow:

**Perception → WorldState → Router → Universe → Decision**

### Memory Belongs to Sai

Sai memory must not live only inside model conversation context.

Replacing a model must not erase Sai.

### Evidence-Based Learning

Sai does not automatically rewrite model weights.

Initial learning occurs through:

- Memory
- Evaluation
- Rules
- Skills
- Decision history
- Outcome analysis

### Controlled Intervention

Knowing something does not mean Sai should interrupt.

Every recommendation must eventually pass through an **Interrupt Manager**.

### Progressive Autonomy

Sai begins conservative.

Read and Suggest permissions are safer defaults.

Write / Execute / External Actions require stricter permission policies.

---

## C. Sai Core

Conceptual modules:

| Module | Role |
|--------|------|
| **Identity** | Who Sai is, active mode (assistant / guardian), principles |
| **Context Manager** | Short-horizon session context and change detection |
| **World State** | Typed canonical understanding of the environment |
| **Universe Router** | Selects active Universe from WorldState (deterministic rules first) |
| **Event Bus** | Lightweight pub/sub decoupling between modules |
| **Decision Orchestrator** | Runs the cognitive loop end-to-end |
| **Interrupt Manager** | Scores decisions; emits L0–L3 intervention levels |
| **Memory Manager** | Facade over working / episodic / semantic / procedural / personal |
| **Learning Engine** | Records decisions/outcomes; produces evaluation stats (no weight training in v0.1) |
| **Model Router** | Capability-based provider selection with fallbacks |
| **Permission Layer** | READ / SUGGEST / WRITE / EXECUTE / EXTERNAL_ACTION policy |
| **Guardian Engine** | Conservative autonomy gate; observe / analyze / suggest / record first |

Sai Core does **not** claim LOL, Coding, or Marketing expertise.

---

## D. Perception

Sources may eventually include:

- Active Window
- Processes
- Screen
- Audio
- Application APIs
- Browser
- Files
- External APIs
- System telemetry

Perception should normalize information rather than allowing every Universe to independently scrape the same environment.

---

## E. World State

**WorldState** is Sai's canonical current understanding of the environment.

It must be typed / structured (e.g. Pydantic / dataclass / equivalent schema).

It is the formal interface between Perception and Router / Universes.

---

## F. Universes

A Universe is an isolatable specialist domain with a consistent interface (load / activate / analyze / produce_decision, plus knowledge / memory / skills / tools / agents).

Initial planned Universes:

- General
- Coding
- LOL
- Marketing

Future Universes may be added without rewriting Sai Core.

---

## G. Model Routing

Capability-based model selection.

Example capabilities:

- vision
- low_latency
- reasoning
- coding
- long_context
- privacy
- offline
- tool_use

Universes request **capabilities**.

They should not request vendor names unless explicitly configured.

---

## H. Memory

| Category | Meaning |
|----------|---------|
| **Working Memory** | Short-term current work content |
| **Episodic Memory** | Event episodes (time, world state, decision, action, outcome) |
| **Semantic Memory** | Long-term knowledge |
| **Procedural Memory** | Skills / how-to procedures |
| **Personal Model** | Observations about the user |

v0.1 prefers transparent stores (SQLite / JSON / JSONL) under project `data/`.

---

## I. Interrupt Model

Levels:

- `L0_IGNORE`
- `L1_PASSIVE`
- `L2_SUGGEST`
- `L3_INTERRUPT`

Decisions may include:

- urgency
- impact
- confidence
- novelty

Scoring must be centralized in Interrupt Manager.

---

## J. Learning Loop

Operational loop:

**Observation → Decision → Advice → User Action → Outcome → Evaluation → Learning**

Research loop (where appropriate):

**Discovery → Understanding → Falsification → Selection → Outcome → Learning**

v0.1 does **not** require model fine-tuning.

---

## K. Human Interface

UI philosophy:

> **"Window into Sai's mind."**

Not:

> Generic AI SaaS dashboard.

Primary cognitive UI concept: **Sai Cognitive Map**.

The interface should help answer:

1. What is Sai observing?
2. Which Universe is active?
3. Which systems are involved?
4. What caused the current reasoning?
5. Is Sai observing or intervening?
6. What changed?
7. Why was a recommendation produced?

Current implementation choices (not eternal requirements):

- React / TypeScript / Vite
- Cognitive graph: `@xyflow/react`
- Motion: `motion/react`
- UI primitives: shadcn/ui selectively
- Icons: Lucide

---

## L. Safety / Permissions

Levels:

- `READ`
- `SUGGEST`
- `WRITE`
- `EXECUTE`
- `EXTERNAL_ACTION`

Initial policy:

- `READ` = allowed
- `SUGGEST` = allowed
- `WRITE` = restricted / explicit policy
- `EXECUTE` = restricted / explicit policy
- `EXTERNAL_ACTION` = restricted

Guardian Mode defaults to observe / analyze / suggest / record — not autonomous high-risk actions.

---

## M. Development Principles

Prefer:

- simple
- observable
- testable
- modular
- replaceable

Avoid premature complexity.

Do **not** introduce microservices, Kafka, Kubernetes, or large distributed architecture unless Sai actually requires them.

---

## N. Spec Change Policy

`SPEC.md` must not silently change.

Any architectural change must include:

1. Proposed Change
2. Reason
3. Impact
4. Migration
5. **User approval**

After approval:

- increment Spec Version (example: `0.1` → `0.2`)
- record the decision in `docs/DECISIONS.md`


---

Legacy format. Canonical data moved to `docs/source/`.
