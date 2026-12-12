"""Phase 2: extract text from PDF/DOCX/PPTX/TXT, clean it and split it into passages."""
import hashlib
import io
import re
import unicodedata
from pathlib import Path

import database
from config import DATA_DIR

SUPPORTED_TYPES = {".pdf", ".docx", ".pptx", ".txt"}
MAX_WORDS = 120  # target passage size
UPLOAD_DIR = DATA_DIR / "uploaded_notes"


class ProcessingError(Exception):
    """A user-friendly reason why a file could not be processed."""


# ---------- cleaning and tokenization ----------

def clean_text(text):
    text = unicodedata.normalize("NFKC", text).replace("\x00", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)       # re-join words hyphenated at line ends
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def tokenize(text):
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower())


# ---------- extraction: each returns [(location_number or None, text)] ----------

def extract_pdf(data):
    import pymupdf  # PyMuPDF
    doc = pymupdf.open(stream=data, filetype="pdf")
    if doc.needs_pass:
        raise ProcessingError("The PDF is password-protected.")
    sections = []
    for page in doc:
        blocks = page.get_text("blocks", sort=True)
        text = "\n\n".join(b[4] for b in blocks if b[6] == 0)
        sections.append((page.number + 1, text))   # real page number
    return sections


def extract_docx(data):
    from docx import Document
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return [(None, "\n\n".join(parts))]            # Word has no fixed pages


def _shape_text(shape):
    if shape.shape_type == 6:                      # group shape
        return [t for s in shape.shapes for t in _shape_text(s)]
    if getattr(shape, "has_table", False) and shape.has_table:
        return [" | ".join(c.text for c in row.cells) for row in shape.table.rows]
    if shape.has_text_frame:
        return [shape.text_frame.text]
    return []


def extract_pptx(data):
    from pptx import Presentation
    prs = Presentation(io.BytesIO(data))
    sections = []
    for number, slide in enumerate(prs.slides, start=1):
        texts = [t for shape in slide.shapes for t in _shape_text(shape)]
        sections.append((number, "\n\n".join(texts)))
    return sections


def extract_txt(data):
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return [(None, data.decode(encoding))]
        except (UnicodeDecodeError, UnicodeError):
            continue
    raise ProcessingError("The text file encoding is not supported.")


EXTRACTORS = {".pdf": extract_pdf, ".docx": extract_docx, ".pptx": extract_pptx, ".txt": extract_txt}
LOCATION_TYPE = {".pdf": "page", ".pptx": "slide"}


# ---------- passage splitting ----------

def split_into_passages(text, max_words=MAX_WORDS):
    """Pack paragraphs (and sentences of long paragraphs) into passages of about max_words."""
    units = []
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = " ".join(paragraph.split())
        if not paragraph:
            continue
        if len(paragraph.split()) <= max_words:
            units.append(paragraph)
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
            words = sentence.split()
            units.extend(" ".join(words[i:i + max_words]) for i in range(0, len(words), max_words))

    passages, current, count = [], [], 0
    for unit in units:
        size = len(unit.split())
        if current and count + size > max_words:
            passages.append(" ".join(current))
            current, count = [], 0
        current.append(unit)
        count += size
    if current:
        passages.append(" ".join(current))
    return passages


def process_file(filename, data):
    """Return passages [{location_type, location_number, text}] or raise ProcessingError."""
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_TYPES:
        raise ProcessingError(f"Unsupported file type '{ext or 'unknown'}'. Use PDF, DOCX, PPTX or TXT.")
    if not data:
        raise ProcessingError("The file is empty.")
    try:
        sections = EXTRACTORS[ext](data)
    except ProcessingError:
        raise
    except Exception:
        raise ProcessingError("The file is corrupted or could not be read.")

    passages = []
    for number, raw in sections:
        for text in split_into_passages(clean_text(raw)):
            passages.append({"location_type": LOCATION_TYPE.get(ext) if number else None,
                             "location_number": number, "text": text})
    if not passages:
        raise ProcessingError("No readable text found (scanned or image-only files are not supported).")
    return passages


# ---------- ingest: validate, de-duplicate, store file, save to SQLite ----------

def _safe_name(filename):
    return re.sub(r"[^\w.\- ]", "_", Path(filename).name)


def ingest(filename, data, course="", upload_dir=UPLOAD_DIR):
    """Process one uploaded file. Returns {'status': 'ok'|'duplicate'|'error', 'message': str}."""
    filename = Path(filename).name
    file_hash = hashlib.sha256(data).hexdigest()
    existing = database.get_document_by_hash(file_hash)
    if existing:
        return {"status": "duplicate", "message": f"Already uploaded as '{existing['filename']}'."}
    try:
        passages = process_file(filename, data)
    except ProcessingError as err:
        return {"status": "error", "message": str(err)}

    upload_dir.mkdir(parents=True, exist_ok=True)
    stored = upload_dir / f"{file_hash[:12]}_{_safe_name(filename)}"
    stored.write_bytes(data)
    try:
        doc_id = database.add_document(filename, stored, file_hash, Path(filename).suffix.lower().lstrip("."),
                              course.strip(), passages)
    except Exception:
        stored.unlink(missing_ok=True)
        return {"status": "error", "message": "Could not save the document to the database."}
    return {"status": "ok", "message": f"{len(passages)} passages indexed.", "document_id": doc_id}
