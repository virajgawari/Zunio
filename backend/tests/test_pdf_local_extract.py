import asyncio
import io

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.services import ingestion


def _pdf(lines):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = 780
    for ln in lines:
        c.drawString(60, y, ln)
        y -= 24
    c.save()
    return buf.getvalue()


def test_text_pdf_read_locally_without_gemini(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("Gemini must not be called for text PDFs")

    monkeypatch.setattr(ingestion, "_extract_media_sync", boom)
    data = _pdf(["Root canal treatment: Rs. 6,500", "Teeth whitening: Rs. 8,000", "Consultation: Rs. 300"] * 2)
    text = asyncio.run(ingestion.extract_text_from_media(data, "application/pdf"))
    assert "Rs. 6,500" in text and "Rs. 8,000" in text


def test_scanned_pdf_falls_back_to_gemini(monkeypatch):
    monkeypatch.setattr(ingestion, "_extract_media_sync", lambda d, m: ("OCR text", {"prompt_tokens": 1, "completion_tokens": 1}, "m"))

    async def noop(**k):
        return None

    monkeypatch.setattr(ingestion, "record_usage", noop)
    text = asyncio.run(ingestion.extract_text_from_media(_pdf([]), "application/pdf"))
    assert text == "OCR text"
