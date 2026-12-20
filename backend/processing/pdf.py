from pathlib import Path
import math

import pymupdf


class InvalidPDF(ValueError):
    pass


def validate_pdf(path: Path, max_pages: int) -> list[dict]:
    try:
        data = path.read_bytes()
        if b"%PDF-" not in data[:1024]:
            raise InvalidPDF("The file is not a PDF.")
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if not pdf.is_pdf:
                raise InvalidPDF("The file is not a PDF.")
            if pdf.is_encrypted:
                raise InvalidPDF("Encrypted PDFs are not supported. Upload an unlocked copy.")
            if not len(pdf):
                raise InvalidPDF("The PDF contains no pages.")
            if len(pdf) > max_pages:
                raise InvalidPDF(f"The PDF exceeds the {max_pages}-page limit.")
            pages = []
            for num, page in enumerate(pdf, 1):
                width, height = page.rect.width, page.rect.height
                if not all(math.isfinite(n) and 0 < n <= 14400 for n in (width, height)):
                    raise InvalidPDF("The PDF contains an unsupported page size.")
                text = page.get_text().strip()
                chars = [char for char in text if not char.isspace()]
                bad = sum(char == "\ufffd" or ord(char) < 32 for char in chars)
                pages.append({
                    "page": num, "width": width, "height": height,
                    "needs_ocr": len(chars) < 32 or bad / max(1, len(chars)) > 0.1,
                    "image_url": "",
                })
            return pages
    except InvalidPDF:
        raise
    except (RuntimeError, ValueError, pymupdf.FileDataError) as exc:
        raise InvalidPDF("The PDF is corrupted or cannot be read.") from exc
