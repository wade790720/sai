"""The JSON bytes of anything that leaves the runtime over HTTP."""

from __future__ import annotations

import json
from typing import Any

from sai.models.secrets import scrub_secrets
from sai.runtime.safe_source import outward


def encode_json(payload: Any, *, scrub: bool = True) -> bytes:
    """A location that is not an http(s) link leaves as null, in records stored before the catalog
    stopped carrying paths too. scrub=False is only for two Google Drive responses: the picker
    token, and the sign-in address, whose random code can look like a key."""
    return json.dumps(outward(scrub_secrets(payload) if scrub else payload), ensure_ascii=False, default=str).encode(
        "utf-8"
    )
