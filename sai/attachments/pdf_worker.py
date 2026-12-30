"""PDF text extraction in a child process (RUNTIME-CHAT-003B).

Run by sai.attachments.extract as `python -I pdf_worker.py <blob> <max_pages>
<max_chars> <memory_bytes> <job_name>`: isolated mode, no Sai imports. The
parent owns the wall-clock timeout; this side owns the page and character caps
and caps its own memory before it opens the PDF. On Windows it enters the
parent's Job Object <job_name>, elsewhere it sets RLIMIT_AS and <job_name> is
empty. Then it checks the cap and writes MEMORY_LIMITED as the first line on
stdout, or it exits and reads nothing. The second line is one JSON object, always
ASCII. Nothing here runs scripts, follows links or fetches anything: pypdf only
decodes content streams into text.

With `<render_dir> <long_side_px>` after them it renders each page of a scanned
PDF instead, with pypdfium2, to <render_dir>/0001.png and on, the long side
<long_side_px> pixels, so a vision route can read its text (SAI-589).
"""

import json
import logging
import os
import sys
import warnings

MEMORY_LIMITED = b"memory limited"


def _emit(line):
    sys.stdout.buffer.write(line)
    sys.stdout.flush()


def _memory_limit(size, job_name):
    """Set the cap on this process and return the one in force. In a venv the parent starts a launcher that starts
    this process, so only this process can tell that it is the one with the cap."""
    if os.name != "nt":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (size, size))
        return resource.getrlimit(resource.RLIMIT_AS)[0]
    import win32api
    import win32job

    job = win32job.OpenJobObject(win32job.JOB_OBJECT_ASSIGN_PROCESS, False, job_name)
    win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
    job.Close()  # the parent's handle is then the last one, so this process ends when Sai does
    info = win32job.QueryInformationJobObject(None, win32job.JobObjectExtendedLimitInformation)
    capped = info["BasicLimitInformation"]["LimitFlags"] & win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
    return info["ProcessMemoryLimit"] if capped else None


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
    memory = int(sys.argv[4])
    if _memory_limit(memory, sys.argv[5]) != memory:
        sys.exit(1)
    _emit(MEMORY_LIMITED + b"\n")
    try:
        if len(sys.argv) > 6:
            result = render(sys.argv[1], int(sys.argv[2]), sys.argv[6], int(sys.argv[7]))
        else:
            result = main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
    except MemoryError:
        result = {"ok": False, "code": "PDF_TOO_COMPLEX"}
    except Exception:
        result = {"ok": False, "code": "PDF_INVALID"}
    _emit(json.dumps(result, ensure_ascii=True).encode("ascii"))
