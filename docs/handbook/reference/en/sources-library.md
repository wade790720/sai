# Library

The library turns a batch of scattered documents into an organized, understandable, searchable and traceable body of knowledge. Once a person supplies material, Sai should understand, classify, connect and maintain it within the permission granted, so it can be found and used to answer real questions.

## Organization methods address different layers

Capture tools bring material in. Folders, names and numbering give documents a place. Tags and links connect content. Search makes it discoverable. Each helps, but tidy files alone do not establish understanding, explain how documents support or contradict each other, or keep information current.

Library design therefore covers the full information lifecycle. Classification, numbering and tagging are means toward understanding, judgment and reuse.

## Seven capabilities, one integrated experience

| Capability | Question it addresses | What it should preserve or produce |
| --- | --- | --- |
| Capture | How can different formats enter without losing context? | Originals, provenance and intake context |
| Understand | What does a document say, and what are its concepts, arguments and reasons? | Summaries, concepts, claims and their basis |
| Classify | Where does material belong, and how can it be identified? | Useful placements, names and codes |
| Connect | Which documents, topics and knowledge relate to it? | Topic links, supporting or conflicting relationships, traceable citations |
| Govern | Which version applies, who may use it, and how should it be retained? | Version history, permission boundaries and retention rules |
| Retrieve | How can material be found and used to answer a question? | Discoverable documents, relevant passages and checkable answers |
| Maintain | How does the library stay reliable as material changes? | Updates, deduplication, staleness notices and relationships to revisit |

These are not seven standalone features for a person to operate one by one. They are capabilities that a complete organization system needs.

## Sai's ideal end-to-end experience

```sai-flow
library
```

The person imports PDFs, HTML or a Collection. Sai understands, classifies and connects the material into an organized library. The result exposes placements, documents, topics, evidence and knowledge relationships rather than a sequence of processing gates the person must advance manually.

**Govern spans the entire flow.** Its separate card makes that responsibility visible; consent, version and provenance checks do not begin only when processing reaches that card.

**Retrieve and Maintain are continuing capabilities.** Material can be searched, questioned and reused at any time. New sources, changed content and discovered conflicts lead maintenance back to existing material and relationships. Completing seven steps once does not finish the work forever.

## Autonomous organization reduces management work

The intended interaction is to supply material and grant appropriate permission, then let Sai advance the work. When intervention is needed, the person can understand the reason, review suggestions or correct the result. They should not have to rename, shelve and tag every document or connect every processing step themselves.

Placements can follow topics, with codes helping identification and location. Changes to display names or placements should preserve originals and keep old names searchable. Sai must not override a location the person has chosen.

Autonomy operates within the permission granted. Continuing work needs visible progress, preserved completed results, and handling for interruption, failure, cancellation and recovery. A system is not reliable merely because one uninterrupted attempt succeeds.

## Understand relationships, not just individual documents

One summary per document is not enough. For a real question, the library should identify shared reasoning, each source's position, supporting evidence and conflicts, so the reader can understand how a conclusion was reached.

Important statements should lead back to their sources. Distinguish what a source directly states, what Sai infers and where evidence is insufficient. A matching quotation does not guarantee a correct interpretation. Duplicate copies of one document are not independent witnesses.

When sources change, summaries and relationships may become stale. Retained results should reveal which material they used, which question they answered and whether they need review.

## What makes the library useful

The test is whether a batch of scattered documents becomes organized, understandable, retrievable, reusable, traceable and maintainable under appropriate permission.

The diagram describes the intended integrated experience, not a claim that every capability is complete. The table below gives each capability its own status. "Built" means the code is merged and tested with a mock model in an isolated environment; it does not mean it has been accepted with a real model and real data.

| Capability | Status |
| --- | --- |
| Intake, placements, source pages, search, aliases, summaries | Built; the Owner has not yet accepted it on real data |
| Sai places unplaced sources in regions | Built; with "Let Sai organize new material automatically" on, once the queue of notes to make drains Sai sends the unplaced sources it has not asked about to organize once. A source you turned on again, one that a stopped job held and one whose file can be read again are organized the same way, with no new import. A suggestion that puts a source in an existing region is applied by Sai: it is Sai's placement, ranks below yours, and a pair you detached is never put back. The weekly review lists these sources under "What Sai placed in a region this week", and "Move out" undoes one. Sai never moves a source that already has a primary region, never opens a region, never applies a suggested title, and never names or renames a region. Suggestions for new regions are listed under "New regions Sai suggests", grouped by region, and "Open this region for all of them" places the whole group. A manual Organize run works the same way; suggestions are no longer accepted one by one. Model calls go only to the service and host the standing grant names, moving only along that service's chain; with the switch off, a manual Organize still asks for your consent once. When a new region is past the limit or no code is left, the proposal is not dropped: it becomes a move into the nearest existing region, and its text says "merged into X, originally Y". Only the domain name is compared, never the topic, and a word every region carries (such as "basics") does not count; you can rename or move it back with the existing actions. With no close region, the proposal is marked "needs a region": it is never applied and never put in an unrelated region. The limit itself stays. A placement you made is never moved or emptied; real-model proposal quality is not yet accepted |
| Domains that growth creates | Built; after a source is activated, Sai first looks for an existing domain. A close name puts the item into that domain: the same concept, or every main word of the name shared, with at least two shared words. One shared word (such as "learning" or "management") is not close, so Machine Learning and Language Learning are two domains. When in doubt, Sai does not merge. Only when nothing is close does Sai create a new domain. When there are already 8 domains, neither growth nor a conversation creates one: the item is marked "needs a region", its source stays unclassified, and it forms once a slot frees. A domain you rejected never takes new items. A confirmed domain only gains support: its name stays and it is never merged. The match uses no model and no embeddings |
| Importing the same file again | Built; it counts as one source, never as a second independent witness |
| Which sources count as independent | Built; one document is one independent source, and its versions and exact copies count as that one source; a folder never counts, so two different documents in one folder are two sources; a same-author translation should count as the original, but Sai cannot tell one yet |
| Organizing as reliable long-running work | Built; the authorization expires, the work can be cancelled and retried, and it goes on after a restart, waiting while no model can answer or a source file cannot be read; sources that would be paid for again are named before you press; a request that was answered or has an unknown outcome is never resent automatically; real-model timing and cost are not yet measured |
| Evidence labels on synthesis | Built; each sentence is marked "quoted", "inferred" or "not enough evidence". "Quoted" only means the quote is in the source, not that the content is correct |
| Out-of-date notice for saved results | Built; results are marked out of date when a source, the topic's members or the processing version change, but they are not recomputed automatically |
| Source revision history, PDF page mapping | Built; a file at the same path imported again with new content becomes a new version of the same source, and older versions and their citations stay unchanged; PDF quotes show the page and paragraph; a scan with no text layer is not imported and the reason is shown; the Owner has not yet accepted it on real data |
| Understanding a long document across chapters | Built in the runtime, no screen yet; Sai reads a long document part by part, then links the parts. Each concept and claim cites its page and paragraph. Hedged, conditional, ambiguous and contradicted claims keep that mark. The numbers in a claim must appear in the source text the quote covers, written the same way, as often as in the claim, with the same words right after them; otherwise the claim shows "not enough evidence". The check reads the source, not the model's quote. A claim with any numeric character Sai cannot read (such as Ⅲ), or an English word that holds a number word (such as tenths or halves), shows "not enough evidence". 4-week and 4-month are different numbers, and so are s⁻² and s². Uppercase Roman numerals are numbers too, so Phase III and Phase II differ; a single I, V or X counts only after a word such as Phase, Type, Chapter or War. A concept's name is checked with its definition, so the numbers in the name must also be in the source. When a quote is not in the source text, the saved quote is empty and marked unmapped, and the claim shows "not enough evidence". Sai never saves the model's own quote as evidence. Items with different number text never merge; a concept's name and definition are compared separately, and both must hold the same numbers. The cost: a number written another way or followed by other words (三成 against 30%, 2024-10-29 against 2024年10月29日) shows "not enough evidence". A rerun sends only the parts that have no answer; an answer that was cut off or has the wrong format is never reused, so a rerun asks again. The result is never confirmed Knowledge. A run cannot be cancelled yet and has no call or token budget yet (LIB-IDEAL-007). Real-model quality is to be measured again after the LIB-IDEAL-001 baseline; you have not yet accepted it on real data |
| Which service growth uses | Built; growth from a chat turn uses only the service that answered that turn, and moves only along that service's model chain. When the whole chain cannot serve, growth fails with a recorded reason and the answer is unaffected. Growth never moves to another service and never falls back to the development mock. When every real service fails and the mock answers, growth is skipped. An older job or message that does not say which service answered also skips growth. Both record a reason and call no service. With "Let Sai organize new material automatically" on, growth of a new source uses the standing grant's service; with the switch off there is no grant, so it uses the normal routing. The growth receipt names the service and model that answered. World routing after a chat turn follows the same rules: only the service that answered, and the same skips. A timeout stops it; it does not try the next model. Real models are not yet accepted |
| Checking what a quote says about a claim | Built. On a region page you can press "Ask the model to check the claims…"; it uses the support label below. Claims from understanding a long document have no screen yet, and each has two labels. The quote label says the quote is in the source and holds the claim's numbers. The support label says what the quote says about the claim: entailed, contradicted, not said, or not checked. Neither label means "this is true". Sai first checks negation, direction (first half / second half, more than / less than, at least / at most), units (per kg / per day), conditions, hedges and numbers on this computer. These checks only find claims worth reading again and settle nothing: when they see a difference, the label is "not said" until a model has answered, and then the model's answer stands. Without your consent no model is called. Claims from understanding a long document are not sent to a model. When you agree on a region page, Sai sends the claims of that region, their quotes, the source sentence around each quote, and close claims of other regions. The model may answer only ids and labels; Sai keeps none of its other text. When that sentence cannot be found in the source, the model sees only the quote and can miss a hedge or a condition. Measured on hand-labelled pairs with the ChatGPT subscription: 16 and 13 of 145 misjudged in two runs, and 1 to 2 of another 162 in three runs, with none wrongly marked entailed. The cost is more pairs wrongly marked contradicted, such as 5 mg a month against 5 mg a day. The instructions about the source sentence were added after that and are not yet measured with ChatGPT |
| Cross-language library search | Not built |
| The short version of Cross-book notes as long-running work, asynchronous import | Not built |

Organization and Library Jobs use only the provider named in the consent or grant. When one model is out of quota, rate limited or unavailable, the request moves to the next model in that provider's chain and records the model that answered. When the whole chain cannot serve the request, the work fails or pauses and says why. It never sends material to another service and never falls back to the development mock. The short version of Cross-book notes needs no grant: it uses the provider that is answering now and also stays inside that provider's chain. Growth from a chat turn uses only the service that answered the turn, inside that service's chain. World routing after a chat turn does the same. Growth on source activation without a grant uses the normal routing and may move to another service when one fails. Strict provider pinning also applies in development mode; grant, expiry, call and token-budget checks still run before sending. Tests with synthetic adapters and isolated data verify this; real-model product acceptance is a separate step.
