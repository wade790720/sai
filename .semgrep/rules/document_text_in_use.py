"""Examples for document_text_in_use.yaml. `semgrep --test .semgrep` reads the marks; nothing runs this file."""

from typing import Any

from sai.knowledge import taken_away
from sai.knowledge.taken_away import StillInUse
from sai.models import provider_chain
from sai.models.provider_chain import library_call, walk
from sai.models.provider_chain import library_call as send


def summarise_raw(core: Any, request: Any) -> Any:
    router = core.router
    # ruleid: document-text-in-use
    return library_call(router, request, task_type="essence")


def name_regions_raw(reorg: Any, request: Any) -> Any:
    # ruleid: document-text-in-use
    return reorg.router.generate_request(request)


def name_regions_walk_raw(reorg: Any, request: Any, models: list[str]) -> Any:
    # ruleid: document-text-in-use
    return walk(reorg.router, request, provider="mock", models=models, task_type="naming")


def summarise_raw_in_other_forms(core: Any, request: Any) -> list[Any]:
    return [
        # ruleid: document-text-in-use
        send(core.router, request, task_type="essence"),
        # ruleid: document-text-in-use
        provider_chain.library_call(core.router, request, task_type="essence"),
        # ruleid: document-text-in-use
        library_call(request=request, router=core.router, task_type="essence"),
        # ruleid: document-text-in-use
        core.router.generate("text of a source"),
    ]


def summarise_guarded(core: Any, request: Any, source_ids: list[str]) -> Any:
    router = StillInUse(core.router, core.library, source_ids)
    # ok: document-text-in-use
    return library_call(router, request, task_type="essence")


def summarise_guarded_by_module(core: Any, request: Any, source_ids: list[str]) -> Any:
    router = taken_away.StillInUse(core.router, core.library, source_ids)
    # ok: document-text-in-use
    return provider_chain.library_call(request=request, router=router, task_type="essence")


def send_with_the_callers_router(router: Any, request: Any) -> Any:
    # ok: document-text-in-use
    return router.generate_request(request)
