"""Local OCR service. Binds to 127.0.0.1 only: documents never leave your machine."""
import io

import numpy as np
import pypdfium2 as pdfium
from fastapi import FastAPI, File, HTTPException, UploadFile
from PIL import Image, ImageOps
from rapidocr_onnxruntime import RapidOCR

app = FastAPI(title="Form Filler OCR")
engine = RapidOCR()
MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 5


def split_words(crop: np.ndarray):
    """Cut a text-line crop at its blank column gaps (the real spaces)."""
    gray = crop.mean(axis=2)
    lo, hi = gray.min(), gray.max()
    if hi - lo < 40:  # no usable contrast
        return [crop]
    ink = gray < (lo + hi) / 2
    cols = np.flatnonzero(ink.any(axis=0))
    rows = np.flatnonzero(ink.any(axis=1))
    if len(cols) == 0:
        return [crop]
    min_gap = max(4, int((rows[-1] - rows[0] + 1) * 0.34))
    breaks = np.flatnonzero(np.diff(cols) > min_gap)
    starts = [cols[0], *cols[breaks + 1]]
    ends = [*cols[breaks], cols[-1]]
    pad = max(3, min_gap // 2)
    return [crop[:, max(0, a - pad): b + pad + 1] for a, b in zip(starts, ends)]


def restore_spaces(image: np.ndarray, box, text: str) -> str:
    """The PP-OCR recogniser often drops spaces in English. Re-read word by word and
    accept the result only when it spells exactly the same characters."""
    xs, ys = [int(p[0]) for p in box], [int(p[1]) for p in box]
    crop = image[max(0, min(ys)): max(ys) + 1, max(0, min(xs)): max(xs) + 1]
    words = split_words(crop) if crop.size else []
    if len(words) < 2:
        return text
    parts = []
    for word in words:
        word = np.pad(word, ((4, 4), (8, 8), (0, 0)), mode="edge")
        res, _ = engine(word, use_det=False, use_cls=False, use_rec=True)
        parts.append(res[0][0].strip() if res else "")
    joined = " ".join(p for p in parts if p)
    squash = lambda s: "".join(s.split()).lower()
    if squash(joined) == squash(text):
        return joined
    # Characters differ slightly: keep the trusted full-line characters, borrow only the space positions.
    if len(squash(joined)) == len(squash(text)):
        chars, out = iter(squash_keep(text)), []
        for part in joined.split():
            out.append("".join(next(chars) for _ in part))
        return " ".join(out)
    return text


def squash_keep(s: str) -> str:
    return "".join(s.split())


def to_lines(result):
    """Group OCR boxes that sit on the same row, so 'Label :' and 'Value' stay together."""
    boxes = []
    for box, text, score in result or []:
        ys = [p[1] for p in box]
        boxes.append((sum(ys) / 4, min(p[0] for p in box), max(ys) - min(ys), text, float(score)))
    boxes.sort()
    rows = []
    for b in boxes:
        if rows and abs(b[0] - rows[-1][0][0]) < max(b[2], rows[-1][0][2]) * 0.5:
            rows[-1].append(b)
        else:
            rows.append([b])
    return [
        {"text": "  ".join(b[3] for b in sorted(r, key=lambda b: b[1])),
         "score": min(b[4] for b in r)}
        for r in rows
    ]


def pages(data: bytes):
    if data[:5] == b"%PDF-":
        pdf = pdfium.PdfDocument(data)
        for i in range(min(len(pdf), MAX_PAGES)):
            yield pdf[i].render(scale=2.5).to_pil()
    else:
        yield ImageOps.exif_transpose(Image.open(io.BytesIO(data)))


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/ocr")
def ocr(file: UploadFile = File(...)):
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 10 MB")
    lines = []
    try:
        for image in pages(data):
            pixels = np.array(image.convert("RGB"))
            result, _ = engine(pixels)
            result = [(box, restore_spaces(pixels, box, text), score) for box, text, score in result or []]
            lines += to_lines(result)
    except Exception as exc:  # unreadable or corrupt upload
        raise HTTPException(400, f"Could not read this file: {type(exc).__name__}")
    return {"text": "\n".join(l["text"] for l in lines), "lines": lines}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8001)
