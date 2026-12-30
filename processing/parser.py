"""Text extraction for supported Google Drive document types."""

from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile, ZipFile
from xml.etree import ElementTree


class DocumentProcessingError(ValueError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class TextPage:
    text: str
    page_number: int | None = None


def _decode_text(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def extract_text(path: str | Path, mime_type: str) -> list[TextPage]:
    path = Path(path)
    if mime_type == "text/plain" or path.suffix.lower() in {".txt", ".text"}:
        return [TextPage(_decode_text(path.read_bytes()))]
    if mime_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document" or path.suffix.lower() == ".docx":
        try:
            with ZipFile(path) as archive:
                xml = ElementTree.fromstring(archive.read("word/document.xml"))
            namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            paragraphs = []
            for paragraph in xml.findall(".//w:p", namespace):
                pieces = []
                for node in paragraph.iter():
                    if node.tag.endswith("}t") and node.text:
                        pieces.append(node.text)
                    elif node.tag.endswith("}tab"):
                        pieces.append("\t")
                    elif node.tag.endswith("}br"):
                        pieces.append("\n")
                paragraphs.append("".join(pieces))
            return [TextPage("\n".join(paragraphs))]
        except (OSError, KeyError, BadZipFile, ElementTree.ParseError) as exc:
            raise DocumentProcessingError("corrupt_or_unreadable_docx") from exc
    if mime_type != "application/pdf" and path.suffix.lower() != ".pdf":
        raise DocumentProcessingError("unsupported_file_type")
    try:
        import pymupdf
    except ImportError as exc:
        raise DocumentProcessingError("pymupdf_not_installed") from exc
    try:
        document = pymupdf.open(path)
        if document.is_encrypted:
            document.close()
            raise DocumentProcessingError("encrypted_pdf_requires_authorized_password")
        pages = [TextPage(page.get_text("text"), index + 1) for index, page in enumerate(document)]
        document.close()
    except DocumentProcessingError:
        raise
    except Exception as exc:
        raise DocumentProcessingError("corrupt_or_unreadable_pdf") from exc
    if not any(page.text.strip() for page in pages):
        raise DocumentProcessingError("no_embedded_text_ocr_required")
    return pages
