from dataclasses import dataclass
from typing import Protocol, Dict, Any

@dataclass
class OcrResult:
    text: str
    meta: Dict[str, Any]

class OcrProvider(Protocol):
    def recognize(self, image_path: str) -> OcrResult:
        ...

class StubOcrProvider:
    def recognize(self, image_path: str) -> OcrResult:
        # Use this for development if you don't want OCR dependency yet
        return OcrResult(text="", meta={"provider": "stub", "image_path": image_path})

class TesseractOcrProvider:
    def __init__(self, tesseract_cmd: str = "", lang: str = "eng"):
        self.tesseract_cmd = tesseract_cmd
        self.lang = lang or "eng"

    def recognize(self, image_path: str) -> OcrResult:
        try:
            import pytesseract
            from PIL import Image
        except Exception as e:
            raise RuntimeError(
                "OCR dependencies missing. Install: pip install pytesseract Pillow"
            ) from e

        if self.tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = self.tesseract_cmd

        # Try configured languages; if missing traineddata, fallback to English
        try:
            text = pytesseract.image_to_string(Image.open(image_path), lang=self.lang)
            meta = {"provider": "tesseract", "lang": self.lang}
        except Exception:
            text = pytesseract.image_to_string(Image.open(image_path), lang="eng")
            meta = {"provider": "tesseract", "lang": "eng", "fallback": True}

        return OcrResult(text=text, meta=meta)
