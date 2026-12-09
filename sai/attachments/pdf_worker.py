"""PDF text extraction in a child process (RUNTIME-CHAT-003B).

Run by sai.attachments.extract as `python -I pdf_worker.py <blob> <max_pages>
<max_chars>`: isolated mode, stdlib + pypdf only, no Sai imports. The parent
owns the wall-clock timeout and (on Windows) a Job Object memory limit; this
side owns the page and character caps. One JSON object on stdout, always
ASCII. Nothing here renders, runs scripts, follows links or fetches anything:
pypdf only decodes content streams into text.
"""

import json
import logging
import sys
import warnings


def _emit(obj):
    sys.stdout.buffer.write(json.dumps(obj, ensure_ascii=True).encode("ascii"))
    sys.stdout.flush()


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


if __name__ == "__main__":
    try:
        result = main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
    except MemoryError:
        result = {"ok": False, "code": "PDF_TOO_COMPLEX"}
    except Exception:
        result = {"ok": False, "code": "PDF_INVALID"}
    _emit(result)
