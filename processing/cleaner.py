"""Conservative text normalization that preserves meaningful structure."""

import re
import unicodedata


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[\t\f\v ]+", " ", line).strip() for line in text.split("\n")]
    paragraphs: list[str] = []
    for line in lines:
        if not line:
            if paragraphs and paragraphs[-1] != "":
                paragraphs.append("")
            continue
        paragraphs.append(line)
    return "\n".join(paragraphs).strip()
