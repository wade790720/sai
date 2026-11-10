"""「Sai 認識的你」: the article Sai writes about the person, and the person may edit (ADR-120).

Sai writes the article from three inputs: Personal Context (confirmed items and
Sai's guesses), the person's own chat messages (never Sai's replies) and the
person's own page 「你認識的你」 (a reference, never a fact). Every sentence cites
at least one input; the server maps the model's short codes back to real ids and
drops a sentence with no valid cite.

The article is not Personal Context and not a claim. Nothing here writes to the
Personal Context store, the claim store, growth or world.

Storage: one append-only file of versions and one of model runs per tenant, under
data/context/portrait/. A tenant is one Workspace (ADR-118); the rows name it
tenant_id, the column name of the planned table. The latest version row of a
tenant is its article.

Modules: schema (the stored shape), store (the files), inputs (what is read and
whether a cite stands), reply (checking and merging the model's reply), service
(the screen, the chat digest, the person's edits, and writing).
"""

from sai.runtime.self_portrait.inputs import (
    PORTRAIT_PROMPT_HEAD,
    PORTRAIT_SYSTEM,
    Checker,
    Inputs,
    digest_parts,
    eligible_messages,
    gather,
    has_material,
    input_digest,
    system_prompt,
)
from sai.runtime.self_portrait.reply import Draft, Merged, ReplyShapeError, check_reply, merge, strip_markers
from sai.runtime.self_portrait.schema import (
    ARTICLE_CHARS,
    AUTHOR_SAI,
    AUTHOR_USER,
    CONFIRMED,
    CONTEXT_CHARS,
    CONVERSATION,
    DEFAULT_LOCALE,
    FAILED_OUTCOMES,
    GUESS,
    KIND_PROPOSAL_ACCEPTED,
    KIND_PROPOSAL_DISMISSED,
    KIND_SAI_RUN,
    KIND_USER_EDIT,
    LOCALES,
    MAX_TOKENS,
    MESSAGES_CHARS,
    SCHEMA_VERSION,
    SELF_PAGE,
    USER_SECTION_CHARS,
    WRITTEN,
    Cite,
    Cursor,
    PortraitError,
    PortraitRun,
    PortraitVersion,
    Proposal,
    Section,
    Sentence,
    locale_of,
)
from sai.runtime.self_portrait.service import (
    CONTEXT_HEADER,
    PortraitService,
    answer_proposal,
    context_block,
    edit_section,
    view,
)
from sai.runtime.self_portrait.store import PortraitStore

__all__ = [
    "ARTICLE_CHARS", "AUTHOR_SAI", "AUTHOR_USER", "CONFIRMED", "CONTEXT_CHARS", "CONTEXT_HEADER", "CONVERSATION",
    "DEFAULT_LOCALE", "FAILED_OUTCOMES", "GUESS", "KIND_PROPOSAL_ACCEPTED", "KIND_PROPOSAL_DISMISSED", "KIND_SAI_RUN",
    "KIND_USER_EDIT", "LOCALES", "MAX_TOKENS", "MESSAGES_CHARS", "PORTRAIT_PROMPT_HEAD", "PORTRAIT_SYSTEM",
    "SCHEMA_VERSION", "SELF_PAGE", "USER_SECTION_CHARS", "WRITTEN", "Checker", "Cite", "Cursor", "Draft", "Inputs",
    "Merged", "PortraitError", "PortraitRun", "PortraitService", "PortraitStore", "PortraitVersion", "Proposal",
    "ReplyShapeError", "Section", "Sentence", "answer_proposal", "check_reply", "context_block", "digest_parts",
    "edit_section", "eligible_messages", "gather", "has_material", "input_digest", "locale_of", "merge",
    "strip_markers", "system_prompt", "view",
]
