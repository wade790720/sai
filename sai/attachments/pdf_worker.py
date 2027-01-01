"""PDF text extraction in a child process (RUNTIME-CHAT-003B).

Run by sai.attachments.extract as `python -I pdf_worker.py <blob> <max_pages>
<max_chars> <memory_bytes> <owner>`: isolated mode, no Sai imports. With `-` for
<blob> the PDF comes on stdin, so that it is never a file. The parent owns the
wall-clock timeout; this side owns the page and character caps and caps its own
memory before it opens the PDF. On Windows it enters the parent's Job Object
<owner>, which ends it with the parent. Elsewhere it sets RLIMIT_AS and watches
the parent, whose PID is <owner>. Then it checks the cap and writes MEMORY_LIMITED
as the first line on stdout, or it exits and reads nothing. The second line is one
JSON object, always ASCII. Nothing here runs scripts, follows links or fetches
anything: pypdf only decodes content streams into text.

With `<render_dir> <long_side_px>` after them it renders each page of a scanned
PDF instead, with pypdfium2, to <render_dir>/0001.png and on, the long side
<long_side_px> pixels, so a vision route can read its text (SAI-589).
"""

import io
import json
import logging
import os
import runpy
import sys
import threading
import warnings
from pathlib import Path

MEMORY_LIMITED = b"memory limited"


def _emit(line):
    sys.stdout.buffer.write(line)
    sys.stdout.flush()


def _memory_limit(size, owner):
    """Set the cap on this process and return the one in force. In a venv the parent starts a launcher that starts
    this process, so only this process can tell that it is the one with the cap."""
    if os.name != "nt":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (size, size))
        return resource.getrlimit(resource.RLIMIT_AS)[0]
    import win32api
    import win32job

    job = win32job.OpenJobObject(win32job.JOB_OBJECT_ASSIGN_PROCESS, False, owner)
    win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
    job.Close()  # the parent's handle is then the last one, so this process ends when Sai does
    info = win32job.QueryInformationJobObject(None, win32job.JobObjectExtendedLimitInformation)
    capped = info["BasicLimitInformation"]["LimitFlags"] & win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
    return info["ProcessMemoryLimit"] if capped else None


def _end_with_sai(owner):
    """Off Windows, where no Job Object does it. By path, because isolated mode cannot import from Sai."""
    if os.name != "nt":
        watch = runpy.run_path(str(Path(__file__).parents[1] / "retrieval_server.py"))["_exit_with"]
        threading.Thread(target=watch, args=(int(owner),), daemon=True).start()


def main(path, max_pages, max_chars):
    logging.disable(logging.CRITICAL)
    warnings.simplefilter("ignore")
    try:
        from pypdf import PdfReader
        from pypdf.errors import DependencyError, PdfReadError
    except ImportError:
        return {"ok": False, "code": "PARSER_UNAVAILABLE"}
    try:
        reader = PdfReader(io.BytesIO(sys.stdin.buffer.read()) if path == "-" else path, strict=False)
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
    pages, used, failed, truncated, out_of_memory = [], 0, [], False, False
    for i in range(count):
        if used >= max_chars:
            truncated = True
            break
        try:
            text = reader.pages[i].extract_text() or ""
        except Exception as exc:
            text = ""
            failed.append(i + 1)
            out_of_memory |= isinstance(exc, MemoryError)
        if used + len(text) > max_chars:
            text, truncated = text[: max_chars - used], True
        used += len(text)
        pages.append(text)
    return {
        "ok": True,
        "page_count": count,
        "pages": pages,
        "failed_pages": failed,
        "truncated": truncated,
        "out_of_memory": out_of_memory,
    }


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
    _end_with_sai(sys.argv[5])
    memory = int(sys.argv[4])
    if _memory_limit(memory, sys.argv[5]) != memory:
        sys.exit(1)
    _emit(MEMORY_LIMITED + b"\n")
    try:
        if len(sys.argv) > 6:
            result = render(sys.argv[1], int(sys.argv[2]), sys.argv[6], int(sys.argv[7]))
        else:
            result = main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
        line = json.dumps(result, ensure_ascii=True).encode("ascii")
    except MemoryError:  # bytes that are ready: there can be no memory left to make them
        line = b'{"ok": false, "code": "PDF_TOO_COMPLEX"}'
    except Exception:
        line = b'{"ok": false, "code": "PDF_INVALID"}'
    _emit(line)
