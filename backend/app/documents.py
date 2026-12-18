"""Bounded rasterization, preprocessing and horizontal line segmentation."""
from pathlib import Path
import warnings
import cv2
import pymupdf as fitz
import numpy as np
from PIL import Image, ImageOps
from fastapi import HTTPException, UploadFile
from .config import settings

Image.MAX_IMAGE_PIXELS = 25_000_000


def validate_document(path: Path, max_pages: int | None = None):
    try:
        if path.suffix == '.pdf':
            with fitz.open(path) as doc:
                if doc.needs_pass:
                    raise ValueError('PDF is encrypted or password-protected')
                if len(doc) < 1:
                    raise ValueError('PDF has no pages')
                page_limit = settings.max_pages if max_pages is None else max_pages
                if len(doc) > page_limit:
                    raise ValueError(f'PDF has {len(doc)} pages; the limit is {page_limit}')
                for page in doc:
                    if not page.rect.width or not page.rect.height:
                        raise ValueError('Invalid PDF page dimensions')
        else:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(path) as im:
                    if im.format not in {'JPEG', 'PNG'} or im.width * im.height > Image.MAX_IMAGE_PIXELS:
                        raise ValueError('Only valid JPEG and PNG images are supported')
                    im.verify()
    except Exception as exc:
        raise HTTPException(422, f'Cannot read document: {exc}') from exc


async def save_upload(upload: UploadFile, folder: Path, max_pages: int | None = None):
    from uuid import uuid4
    suffix = Path(upload.filename or '').suffix.lower()
    suffix = '.jpg' if suffix == '.jpeg' else suffix
    if suffix not in {'.pdf', '.jpg', '.png'}:
        raise HTTPException(415, 'Upload a PDF, JPEG, or PNG document')
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{uuid4().hex}{suffix}'
    size = 0
    try:
        with path.open('wb') as out:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > settings.max_upload_mb * 1024 * 1024:
                    raise HTTPException(413, f'File exceeds {settings.max_upload_mb} MB')
                out.write(chunk)
        validate_document(path, max_pages=max_pages)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()
    return path


def render_pages(path: str, folder: str):
    target = Path(folder)
    target.mkdir(parents=True, exist_ok=True)
    images = []
    if Path(path).suffix == '.pdf':
        with fitz.open(path) as doc:
            for page in doc:
                scale = min(2, (4_000_000 / (page.rect.width * page.rect.height)) ** .5)
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                images.append(Image.frombytes('RGB', [pix.width, pix.height], pix.samples))
    else:
        with Image.open(path) as im:
            image = ImageOps.exif_transpose(im).convert('RGB')
            image.thumbnail((2400, 3200))
            images.append(image.copy())
    paths = []
    for index, image in enumerate(images):
        dest = target / f'page-{index + 1}.png'
        image.save(dest)
        paths.append(str(dest))
    return paths


def preprocess(image, enhanced=False):
    gray = cv2.cvtColor(np.array(image.convert('RGB')), cv2.COLOR_RGB2GRAY)
    # Crop a detected four-corner page when photographed against a background.
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
        poly = cv2.approxPolyDP(contour, .02 * cv2.arcLength(contour, True), True)
        if len(poly) == 4 and cv2.contourArea(poly) > gray.size * .55:
            points = poly.reshape(4, 2).astype('float32')
            sums, diffs = points.sum(axis=1), np.diff(points, axis=1).ravel()
            rect = np.array([points[sums.argmin()], points[diffs.argmin()], points[sums.argmax()], points[diffs.argmax()]])
            h, w = gray.shape
            transform = cv2.getPerspectiveTransform(rect, np.array([[0, 0], [w-1, 0], [w-1, h-1], [0, h-1]], dtype='float32'))
            gray = cv2.warpPerspective(gray, transform, (w, h), borderValue=255)
            break
    binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    coords = np.column_stack(np.where(binary > 0))[:, ::-1].astype('float32')
    if len(coords) > 10:
        angle = cv2.minAreaRect(coords)[-1]
        angle = angle - 90 if angle > 45 else angle
        if .3 < abs(angle) < 12:
            h, w = gray.shape
            matrix = cv2.getRotationMatrix2D((w/2, h/2), angle, 1)
            gray = cv2.warpAffine(gray, matrix, (w, h), borderValue=255)
    if enhanced:
        gray = cv2.createCLAHE(clipLimit=2, tileGridSize=(8, 8)).apply(gray)
        gray = cv2.fastNlMeansDenoising(gray, h=12)
    return gray


def segment_page(path: str, enhanced=False):
    with Image.open(path) as image:
        gray = preprocess(image, enhanced)
    mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    # Remove long ruled lines without passing printed OCR off as handwriting OCR.
    ruled = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, max(50, gray.shape[1]//3)), np.uint8))
    mask = cv2.subtract(mask, ruled)
    projection = (mask > 0).sum(axis=1)
    active = (projection > max(3, gray.shape[1] * .004)).astype('uint8')
    active = cv2.morphologyEx(active.reshape(-1, 1), cv2.MORPH_CLOSE, np.ones((7, 1), np.uint8)).ravel()
    starts = np.where(np.diff(np.r_[0, active, 0].astype(int)) == 1)[0]
    ends = np.where(np.diff(np.r_[0, active, 0].astype(int)) == -1)[0]
    lines = []
    for y1, y2 in zip(starts, ends):
        if y2-y1 < 7:
            continue
        columns = np.where(mask[y1:y2].sum(axis=0) > 0)[0]
        if not len(columns):
            continue
        x1, x2 = max(0, int(columns[0])-8), min(gray.shape[1], int(columns[-1])+9)
        y1, y2 = max(0, int(y1)-5), min(gray.shape[0], int(y2)+5)
        lines.append((Image.fromarray(gray[y1:y2, x1:x2]).convert('RGB'), [x1, y1, x2, y2]))
    return lines
