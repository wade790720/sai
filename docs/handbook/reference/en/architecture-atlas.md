# Sai / Architecture Atlas

The Atlas walks from Sai's outer boundaries through nine systems, local architecture, end-to-end journeys and evidence. This page continues desktop diagram V3. V3 is a diagram revision, not Sai's product version.

Every view uses the Overview's content width and shows both what exists and what is still design. Capabilities, progress and state come from the same canonical records. Implementation on main, engineering verification and Owner product acceptance are separate records. A missing acceptance record does not mean approval.

```sai-atlas
architecture-atlas
```

## Reading the Atlas

- **L0 / L1 overview.** Trust, Workspace/Runtime boundaries and nine systems. Four models describe cognitive responsibilities; nine systems provide navigation. They do not require four databases or nine services.
- **L2 local architecture.** Enter a system for WHAT/HOW/WHY, invariants, guarding evidence and capability mappings.
- **L3 journeys.** Follow library import, personal understanding, conversation and Research, including their governance conditions.
- **L4 evidence.** Stable Atlas node ids map to Roadmap capability ids and then to Docs, code, tests and ADRs. Relationships may be many-to-many.

## V3 reading and evidence

The Atlas preserves the four understanding responsibilities, seven Library stages, three narrative layers for nine systems, all 27 invariants, version roadmap and design choices. The main reading path explains responsibilities and trade-offs first. Expand evidence to inspect capability progress, engineering verification and product acceptance; capability counts do not replace design intent.

LIB-IDEAL-001 through 010 retain their ticket goals. If canonical Roadmap has no link mapping, the Atlas says so without inferring live Notion status or reusing historical scheduling.

## State and limitations

ROADMAP progress, CURRENT_STATE engineering records and explicit acceptance fields remain separate. `shipped` does not imply Owner product acceptance. `fable_verified` records independent review, not necessarily the Owner's hands-on acceptance. PR-only needs explicit PR evidence; passing tests does not establish a merge into main.

ADR-084/085 are accepted designs. Their capabilities still show canonical implementation gaps; accepted design does not imply an implemented hypothesis contract or grant primitive. How feedback signals update judgments remains open. The Atlas shows V3 artifact-promotion rules as design context. They create no new accepted SPEC contract.

Old canonical Scenes and Legacy routes are not relabeled current. Tickets reuse canonical Roadmap references rather than the desktop V3's historical Notion states. No Notion records are changed. Original Chinese canonical details keep their language tag. The Atlas explanation and controls are bilingual.

## Continue reading

[Overview](../../how-sai-works.md) · [Personal Context](../how-sai-works/personal-context.md) · [Library](../how-sai-works/sources-library.md) · [Memory](../how-sai-works/memory-learning.md) · [Legacy](../architecture/legacy.md)
