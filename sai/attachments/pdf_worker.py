"""PDF text extraction in a child process (RUNTIME-CHAT-003B).

Run by sai.attachments.extract as `python -I pdf_worker.py <blob> <max_pages>
<max_chars> <memory_bytes>`: isolated mode, stdlib + pypdf only, no Sai imports.
The parent owns the wall-clock timeout and (on Windows) a Job Object memory
limit; this side owns the page and character caps and, elsewhere, caps its own
memory before it opens the PDF, or exits with NO_MEMORY_LIMIT. One JSON object
on stdout, always ASCII. Nothing here runs scripts, follows links or fetches
anything: pypdf only decodes content streams into text.

With `<render_dir> <long_side_px>` after them it renders each page of a scanned
PDF instead, with pypdfium2, to <render_dir>/0001.png and on, the long side
<long_side_px> pixels, so a vision route can read its text (SAI-589).
"""

import json
import logging
import os
import sys
import warnings

NO_MEMORY_LIMIT = 4


def _emit(obj):
    sys.stdout.buffer.write(json.dumps(obj, ensure_ascii=True).encode("ascii"))
    sys.stdout.flush()


def _limit_memory(size):
    import resource

    try:
        resource.setrlimit(resource.RLIMIT_AS, (size, size))
    except (OSError, ValueError, OverflowError):
        sys.exit(NO_MEMORY_LIMIT)


def main(path, max_pages, max_chars):
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    try:
        from pypdf import PdfReader
        from pypdf.errors import DependencyError, PdfReadError
    except ImportError:
        return {"ok": False, "code": "PARSER_UNAVAILABLE"}
    try:
        reader = PdfReader(path, strict=False)
        if reader.is_encrypted:
            # A PDF with only owner restrictions has an empty user password,
            # which every viewer tries. No other password is tried.
            try:
                if not reader.decrypt(""):
                    return {"ok": False, "code": "PDF_ENCRYPTED"}
            except (NotImplementedError, ValueError, DependencyError, PdfReadError):  # an encryption pypdf cannot open
                return {"ok": False, "code": "PDF_ENCRYPTED"}
        count = len(reader.pages)
    except (PdfReadError, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError):
        return {"ok": False, "code": "PDF_INVALID"}
    if count > max_pages:
        return {"ok": False, "code": "PDF_TOO_MANY_PAGES", "page_count": count}
    pages, used, failed, truncated = [], 0, [], False
    for i in range(count):
        if used >= max_chars:
            truncated = True
            break
        try:
            text = reader.pages[i].extract_text() or ""
        except Exception:
            text = ""
            failed.append(i + 1)
        if used + len(text) > max_chars:
            text, truncated = text[: max_chars - used], True
        used += len(text)
        pages.append(text)
    return {"ok": True, "page_count": count, "pages": pages, "failed_pages": failed, "truncated": truncated}


def render(path, max_pages, out_dir, long_side):
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return {"ok": False, "code": "RENDERER_UNAVAILABLE"}
    try:
        pdf = pdfium.PdfDocument(path)
    except pdfium.PdfiumError:
        return {"ok": False, "code": "PDF_INVALID"}
    count = len(pdf)
    if count > max_pages:
        return {"ok": False, "code": "PDF_TOO_MANY_PAGES", "page_count": count}
    pages = []
    for i in range(count):
        page = pdf[i]
        width, height = page.get_size()
        name = f"{i + 1:04d}.png"
        page.render(scale=long_side / max(width, height, 1)).to_pil().save(f"{out_dir}/{name}")
        pages.append(name)
    return {"ok": True, "page_count": count, "pages": pages}


if __name__ == "__main__":
    if os.name != "nt":
        _limit_memory(int(sys.argv[4]))
    try:
        if len(sys.argv) > 5:
            result = render(sys.argv[1], int(sys.argv[2]), sys.argv[5], int(sys.argv[6]))
        else:
            result = main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
    except MemoryError:
        result = {"ok": False, "code": "PDF_TOO_COMPLEX"}
    except Exception:
        result = {"ok": False, "code": "PDF_INVALID"}
    _emit(result)
