"""The text of a CV, read on this computer to suggest skills. Nothing is stored or sent."""

import html
import io
import re
import zipfile

MAX_BYTES = 15_000_000
MIN_TEXT = 100  # less than this is a scanned page or an empty file


class CvError(ValueError):
    pass


def cv_text(data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise CvError("That file is too big")
    if data.startswith(b"%PDF"):
        text = _pdf(data)
    elif data.startswith(b"PK"):
        text = _docx(data)
    elif b"\0" in data:
        raise CvError("Choose a PDF, Word (.docx) or text file")
    else:
        text = data.decode("utf-8", errors="replace")
    if len(text.strip()) < MIN_TEXT:
        raise CvError("No text was found in that file. If it is a scan, add your skills by hand")
    return text


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader  # slow to import and seldom needed

    try:
        return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages[:20])
    except Exception as error:  # broken files fail in many ways
        raise CvError("That PDF could not be read") from error


def _docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if archive.getinfo("word/document.xml").file_size > MAX_BYTES:
                raise CvError("That file is too big")
            content = archive.read("word/document.xml").decode("utf-8", errors="replace")
    except (KeyError, zipfile.BadZipFile) as error:
        raise CvError("Choose a PDF, Word (.docx) or text file") from error
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</w:p>|<w:br/>|<w:tab/>", "\n", content)))
