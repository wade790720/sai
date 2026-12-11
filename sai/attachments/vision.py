"""Vision acquisition for image attachments (RUNTIME-CHAT-003C).

    scoped 003A image -> safe re-encode (orientation applied, EXIF / GPS / ICC
    and every other metadata dropped, bounded pixels and bytes)
    -> ONE declared vision route (disclosed egress host) -> two separate
    MODEL_DERIVED representations:
        visible_text  (模型文字辨識), a transcription; may misread
        description   (模型視覺解析), an interpretation; never evidence
    -> the existing Snapshot cache, keyed by blob + prompt + preprocessing +
       provider/model.

The original image stays USER_SUPPLIED; neither representation is the image,
and nothing here claims the pixels were read correctly.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageOps

from sai.attachments.extract import EXTRACTOR, FAILED, READY, Snapshot, _finish, normalize
from sai.models.schema import ImageInput, ModelRequest

VISION_VERSION = "003c.1"
PREP_VERSION = "prep1"

PROMPT = (
    "You are extracting what is in ONE image for another assistant. Reply with ONLY a JSON object:\n"
    '{"image_kind": "screenshot|photo|chart|document|other",\n'
    ' "visible_text": "every piece of text visible in the image, transcribed exactly as shown — original '
    'language, line breaks, numbers and punctuation; empty string if there is no readable text",\n'
    ' "description": "a neutral description of what the image shows (layout, objects, scene; for a chart: its '
    'type, axes, series and labels); do not identify real people by name; do not guess what is not visible",\n'
    ' "uncertain": "text or numbers you could not read reliably; empty string if none"}\n'
    "Never invent text that is not visible. For charts, transcribe labels and numbers exactly as printed; "
    "do not compute, estimate or infer values that are not printed."
)

# A chat image needs a short answer; a Library image or scanned page is a whole document's text.
CHAT_MAX_TOKENS = 1500
LIBRARY_MAX_TOKENS = 4096
_REJECTED = {"QUOTA_EXHAUSTED", "BILLING_REQUIRED", "AUTH_FAILED", "INVALID_MODEL", "INVALID_REQUEST"}


def version_for_route(route: dict[str, Any]) -> str:
    return f"{EXTRACTOR}+vision-{VISION_VERSION}+{PREP_VERSION}+{route['provider']}:{route['model']}"


def sanitize(blob: Path, kind: str, cfg: dict[str, Any]) -> tuple[ImageInput, dict[str, Any]]:
    """Decode, apply EXIF orientation, drop all metadata, bound size, re-encode.
    Raises ValueError("IMAGE_UNREADABLE") for anything the decoder refuses."""
    max_side = int(cfg.get("max_side_px") or 1600)
    max_pixels = int(cfg.get("max_pixels") or 2_400_000)
    max_bytes = int(cfg.get("max_payload_bytes") or 3_500_000)
    try:
        with Image.open(blob) as im:
            src_w, src_h = im.size
            scale = min(1.0, max_side / max(src_w, src_h), math.sqrt(max_pixels / (src_w * src_h)))
            if im.format == "JPEG":  # draft() is JPEG-only in Pillow: it decodes at a reduced DCT scale
                im.draft("RGB", (max(1, int(src_w * scale)), max(1, int(src_h * scale))))
            im.load()
            im = ImageOps.exif_transpose(im)
            w, h = im.size
            scale = min(1.0, max_side / max(w, h), math.sqrt(max_pixels / (w * h)))
            target = (max(1, int(w * scale)), max(1, int(h * scale)))
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                flat = Image.new("RGB", im.size, "white")
                flat.paste(im, mask=im.getchannel("A"))
                im = flat
            elif im.mode != "RGB":
                im = im.convert("RGB")
            if im.size != target:
                im = im.resize(target, Image.LANCZOS)
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ValueError("IMAGE_UNREADABLE") from exc
    fmt, mime = ("PNG", "image/png") if kind == "png" else ("JPEG", "image/jpeg")
    quality = 88
    while True:
        buf = io.BytesIO()
        # Image.frombytes starts with an empty info dict, so save() copies no EXIF or ICC data.
        clean = Image.frombytes("RGB", im.size, im.tobytes())
        if fmt == "PNG":
            clean.save(buf, "PNG", optimize=True)
        else:
            clean.save(buf, "JPEG", quality=quality, optimize=True)
        data = buf.getvalue()
        if len(data) <= max_bytes:
            break
        if fmt == "PNG":
            fmt, mime = "JPEG", "image/jpeg"
        elif quality > 70:
            quality -= 8
        else:
            im = im.resize((max(1, int(im.width * 0.8)), max(1, int(im.height * 0.8))), Image.LANCZOS)
    with Image.open(io.BytesIO(data)) as check:
        if check.getexif() or set(check.info) & {"exif", "icc_profile", "xmp", "comment"}:
            raise RuntimeError("image metadata survived re-encoding")
    meta = {"mime": mime, "width": im.width, "height": im.height, "bytes": len(data),
            "source_width": src_w, "source_height": src_h}
    return ImageInput(mime=mime, data=data, width=im.width, height=im.height), meta


def parse(text: str) -> Optional[dict[str, str]]:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    return {k: str(data.get(k) or "").strip() for k in ("image_kind", "visible_text", "description", "uncertain")}


class VisionExtractor:
    """Runs one image through the declared vision route(s) of a ModelRouter."""

    def __init__(self, router: Any) -> None:
        self.router = router

    @property
    def cfg(self) -> dict[str, Any]:
        return dict(self.router.config.get("vision") or {})

    def routes(self) -> list[dict[str, Any]]:
        return self.router.vision_routes()

    def versions(self) -> list[str]:
        return [version_for_route(r) for r in self.routes()]

    def eligible(self) -> list[dict[str, Any]]:
        """Every route that could receive an image now, in order (the first,
        then declared fallbacks when allow_fallback is on)."""
        return [{k: r[k] for k in ("provider", "model", "egress_host")} for r in self.routes() if r["eligible"]]

    def disclosure(self) -> Optional[dict[str, Any]]:
        """Where an image WOULD go now, shown before anything is sent."""
        routes = self.eligible()
        return routes[0] if routes else None

    @staticmethod
    def approved_routes(eligible: list[dict[str, Any]], consent: Any) -> list[dict[str, Any]]:
        """RUNTIME-CHAT-003D: the eligible routes the person approved for THIS
        message, matched on provider, model AND destination host, so a route
        change is never covered by an older approval."""
        if not isinstance(consent, list):
            return []
        keys = {(str(c.get("provider")), str(c.get("model")), str(c.get("egress_host")))
                for c in consent if isinstance(c, dict)}
        return [r for r in eligible if (r["provider"], r["model"], str(r["egress_host"])) in keys]

    def reader(self, approved: list[dict[str, Any]]) -> Callable[[Path], Snapshot]:
        """Library intake: one image file to its snapshot, over the routes the person approved for that import.
        Re-encoded as PNG, which keeps small print sharper than JPEG; sanitize falls back to JPEG past the byte cap."""
        return lambda path: self.extract(
            path, hashlib.sha256(path.read_bytes()).hexdigest(), "png", approved, max_tokens=LIBRARY_MAX_TOKENS
        )

    def extract(
        self,
        blob: Path,
        sha: str,
        kind: str,
        approved: Optional[list[dict[str, Any]]] = None,
        *,
        max_tokens: int = CHAT_MAX_TOKENS,
    ) -> Snapshot:
        started = time.monotonic()
        routes = self.routes()
        first = routes[0] if routes else {"provider": "none", "model": "none"}
        snap = Snapshot(blob_sha=sha, version=version_for_route(first), kind=kind, status=FAILED,
                        method="vision", vision={"prompt_version": VISION_VERSION, "prep_version": PREP_VERSION,
                                                 "attempts": []})
        try:
            image, meta = sanitize(blob, kind, self.cfg)
        except ValueError:
            snap.failure_code = "IMAGE_UNREADABLE"
            return _finish(snap, started)
        snap.vision["sanitized"] = meta
        attempts = snap.vision["attempts"]
        ok_keys = {(a["provider"], a["model"], str(a["egress_host"])) for a in (approved or [])}
        eligible = []
        for r in routes:
            reason = r["reason"] if not r["eligible"] else (
                None if (r["provider"], r["model"], str(r["egress_host"])) in ok_keys else "NOT_APPROVED")
            if reason:
                attempts.append({"provider": r["provider"], "model": r["model"], "egress_host": r["egress_host"],
                                 "sent": False, "outcome": "SKIPPED", "error_code": reason})
            else:
                eligible.append(r)
        if not eligible:
            any_route = any(r["eligible"] for r in routes)
            snap.failure_code = "VISION_CONSENT_REQUIRED" if any_route else "VISION_PROVIDER_UNAVAILABLE"
            return _finish(snap, started)
        for r in eligible:
            res = self.router.generate_vision(
                ModelRequest(prompt=PROMPT, images=[image], max_tokens=max_tokens, temperature=0.0),
                provider=r["provider"],
                model=r["model"],
            )
            ok = res.status == "ok" and not res.error
            cut = ok and res.truncated
            attempts.append(
                {
                    "provider": r["provider"],
                    "model": r["model"],
                    "egress_host": r["egress_host"],
                    "sent": True,
                    "outcome": "OK" if ok and not cut else "FAILED",
                    "error_code": "TRUNCATED" if cut else None if ok else res.error_code,
                    "latency_ms": int(res.latency_ms or 0),
                }
            )
            if not ok:
                code = res.error_code or ""
                snap.failure_code = (
                    "VISION_TIMEOUT"
                    if code == "TIMEOUT"
                    else "VISION_PROVIDER_REJECTED"
                    if code in _REJECTED
                    else "VISION_PROVIDER_ERROR"
                )
                continue
            snap.version = version_for_route(r)
            snap.method = f"vision:{r['provider']}/{r['model']}"
            snap.vision.update(
                {"provider": r["provider"], "model": r["model"], "egress_host": r["egress_host"], "usage": res.usage}
            )
            if cut:
                # A cut answer is unfinished JSON, or a closed one missing text; either way the text is incomplete.
                snap.failure_code = "VISION_OUTPUT_TRUNCATED"
                continue
            fields = parse(res.text)
            if fields is None or not (fields["visible_text"] or fields["description"]):
                snap.failure_code = "VISION_MALFORMED"
                continue
            snap.text = normalize(fields["visible_text"])
            snap.description = normalize(fields["description"])
            snap.vision.update(
                {
                    "image_kind": fields["image_kind"] or "other",
                    "ocr_state": "TEXT" if snap.text else "NO_VISIBLE_TEXT",
                    "description_state": "OK" if snap.description else "EMPTY",
                    "uncertain": fields["uncertain"][:500],
                }
            )
            snap.status, snap.failure_code = READY, None
            break
        return _finish(snap, started)


__all__ = ["PREP_VERSION", "PROMPT", "VISION_VERSION", "VisionExtractor", "parse", "sanitize", "version_for_route"]
