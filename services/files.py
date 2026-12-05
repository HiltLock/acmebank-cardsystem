"""
Document and image ingestion helpers.

Supported text extraction paths:

  * plain text / markdown / csv / json / yaml  -> decoded directly
  * PDF                                        -> pypdf text extraction
  * images                                     -> OCR (tesseract), then cloud
                                                  vision if a vision-capable
                                                  provider is configured

Everything degrades gracefully: if an extractor is unavailable, the file is
still recorded and the caller gets an empty extracted text.
"""
import base64
import io
import logging
import os

logger = logging.getLogger(__name__)

TEXT_EXTENSIONS = {
    ".txt", ".md", ".csv", ".json", ".yaml", ".yml", ".log",
    ".py", ".html", ".xml", ".tsv",
}
PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}


def extract_text(filename: str, data: bytes) -> str:
    ext = os.path.splitext(filename or "")[1].lower()

    if ext in PDF_EXTENSIONS:
        return _extract_pdf(data)

    if ext in IMAGE_EXTENSIONS:
        return describe_image(data)

    if ext in TEXT_EXTENSIONS:
        return data.decode("utf-8", errors="ignore")

    # Unknown type: best effort as text.
    return data.decode("utf-8", errors="ignore")


def _extract_pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        parts = []
        for page in reader.pages:
            parts.append(page.extract_text() or "")
        return "\n\n".join(parts).strip()
    except Exception as e:
        logger.warning("PDF extraction failed: %s", e)
        return ""


def _ocr(data: bytes) -> str:
    try:
        import pytesseract
        from PIL import Image

        img = Image.open(io.BytesIO(data))
        text = pytesseract.image_to_string(img)
        return (text or "").strip()
    except Exception as e:
        logger.warning("OCR failed: %s", e)
        return ""


def describe_image(data: bytes) -> str:
    """Best-effort text/description of an image. OCR first, cloud vision second."""
    text = _ocr(data)
    if text:
        return text

    return _cloud_vision(data)


def _cloud_vision(data: bytes) -> str:
    try:
        from acme_ai.ai_client import effective_provider

        provider = effective_provider()
        if provider == "openai":
            return _openai_vision(data)
        if provider == "gemini":
            return _gemini_vision(data)
    except Exception as e:
        logger.warning("Cloud vision unavailable: %s", e)
    return ""


def _openai_vision(data: bytes) -> str:
    import os

    from openai import OpenAI

    from acme_ai.config import get_config

    cfg = get_config()
    api_key = cfg.openai_api_key or os.getenv("OPENAI_API_KEY")
    if not api_key:
        return ""

    client = OpenAI(api_key=api_key)
    b64 = base64.b64encode(data).decode("utf-8")
    resp = client.chat.completions.create(
        model=os.getenv("VISION_MODEL", cfg.openai_default_model),
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "Describe this image in detail, including any text it contains.",
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{b64}"},
                    },
                ],
            }
        ],
    )
    return resp.choices[0].message.content or ""


def _gemini_vision(data: bytes) -> str:
    import os

    import google.generativeai as genai

    from acme_ai.config import get_config

    cfg = get_config()
    api_key = cfg.google_api_key or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        return ""

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(os.getenv("VISION_MODEL", cfg.gemini_default_model))
    from PIL import Image

    img = Image.open(io.BytesIO(data))
    resp = model.generate_content(
        ["Describe this image in detail, including any text it contains.", img]
    )
    return resp.text or ""
