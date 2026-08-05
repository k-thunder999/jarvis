import base64
import io
from typing import Optional
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from PIL import Image as PILImage
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Image
from ..schemas import GenerateRequest, ImageOut, ImageListOut

router = APIRouter()

# Free image generation, in priority order:
#   1. Cloudflare Workers AI (@cf/bytedance/stable-diffusion-xl-lightning) — 10,000
#      free neurons/day (~20-50 images), needs a free Cloudflare account + API token.
#   2. Pollinations.ai — no account, no key, ever. Used automatically whenever
#      Cloudflare isn't configured, or errors out (e.g. free daily neuron budget used up).
CLOUDFLARE_MODEL = "@cf/bytedance/stable-diffusion-xl-lightning"


def _to_out(img: Image) -> ImageOut:
    return ImageOut(
        id=img.id,
        filename=img.filename,
        prompt=img.prompt,
        source=img.source,
        width=img.width,
        height=img.height,
        created_at=img.created_at,
        url=f"/api/images/{img.id}/file",
    )


async def _generate_via_cloudflare(client: httpx.AsyncClient, prompt: str, width: int, height: int) -> bytes:
    """Returns raw image bytes, or raises httpx.HTTPStatusError / RuntimeError on failure."""
    url = f"https://api.cloudflare.com/client/v4/accounts/{config.CLOUDFLARE_ACCOUNT_ID}/ai/run/{CLOUDFLARE_MODEL}"
    resp = await client.post(
        url,
        headers={"Authorization": f"Bearer {config.CLOUDFLARE_API_TOKEN}"},
        json={"prompt": prompt, "width": width, "height": height, "num_steps": 20},
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Cloudflare Workers AI error ({resp.status_code}): {resp.text[:300]}")

    content_type = resp.headers.get("content-type", "")
    if content_type.startswith("image/"):
        # Some Workers AI image models return raw image bytes directly.
        return resp.content

    # Others (e.g. flux family) wrap a base64 string in JSON — handle both shapes
    # defensively since Cloudflare's per-model response format isn't fully uniform.
    data = resp.json()
    if not data.get("success", True):
        raise RuntimeError(f"Cloudflare Workers AI error: {data.get('errors')}")
    result = data.get("result")
    if isinstance(result, dict) and result.get("image"):
        return base64.b64decode(result["image"])
    raise RuntimeError(f"Unrecognized Cloudflare Workers AI response shape: {resp.text[:300]}")


async def _generate_via_pollinations(client: httpx.AsyncClient, prompt: str, width: int, height: int) -> bytes:
    url = f"https://image.pollinations.ai/prompt/{quote(prompt)}"
    resp = await client.get(url, params={"width": width, "height": height, "nologo": "true", "model": "flux"})
    if resp.status_code != 200:
        raise RuntimeError(f"Pollinations.ai error ({resp.status_code}): {resp.text[:300]}")
    return resp.content


@router.post("/generate", response_model=ImageListOut, status_code=201)
async def generate_image(payload: GenerateRequest, db: Session = Depends(get_db)):
    """Generate image(s) from a text prompt (free: Cloudflare Workers AI, falling back
    to Pollinations.ai) and store them."""
    width_str, _, height_str = payload.size.partition("x")
    width, height = int(width_str), int(height_str)

    cloudflare_configured = bool(config.CLOUDFLARE_ACCOUNT_ID and config.CLOUDFLARE_API_TOKEN)
    # Once Cloudflare fails once in this batch (e.g. daily neuron budget exhausted),
    # don't keep retrying it for the rest of the batch — go straight to Pollinations.
    cloudflare_available = cloudflare_configured

    saved = []
    async with httpx.AsyncClient(timeout=120) as client:
        for _ in range(payload.n):
            img_bytes: Optional[bytes] = None
            last_error: Optional[Exception] = None

            if cloudflare_available:
                try:
                    img_bytes = await _generate_via_cloudflare(client, payload.prompt, width, height)
                except Exception as exc:
                    last_error = exc
                    cloudflare_available = False  # fall back for the rest of this batch too

            if img_bytes is None:
                try:
                    img_bytes = await _generate_via_pollinations(client, payload.prompt, width, height)
                except Exception as exc:
                    detail = f"Image generation failed on both providers. Cloudflare: {last_error}. Pollinations: {exc}" \
                        if last_error else f"Pollinations.ai error: {exc}"
                    raise HTTPException(502, detail)

            pil_img = PILImage.open(io.BytesIO(img_bytes))

            record = Image(prompt=payload.prompt, source="generated", width=pil_img.width, height=pil_img.height)
            record.filename = f"{record.id}.png"
            db.add(record)
            db.commit()
            db.refresh(record)

            with open(config.STORAGE_DIR / record.filename, "wb") as f:
                f.write(img_bytes)

            saved.append(_to_out(record))

    return ImageListOut(total=len(saved), items=saved)


@router.post("/upload", response_model=ImageOut, status_code=201)
async def upload_image(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Upload and store an existing photo (e.g. a user-provided image)."""
    contents = await file.read()
    if len(contents) > config.MAX_UPLOAD_SIZE:
        raise HTTPException(413, "File too large")

    try:
        pil_img = PILImage.open(io.BytesIO(contents))
        pil_img.verify()
        pil_img = PILImage.open(io.BytesIO(contents))  # reopen after verify()
    except Exception:
        raise HTTPException(400, "Uploaded file is not a valid image")

    ext = (pil_img.format or "PNG").lower()
    record = Image(source="uploaded", width=pil_img.width, height=pil_img.height)
    record.filename = f"{record.id}.{ext}"
    db.add(record)
    db.commit()
    db.refresh(record)

    with open(config.STORAGE_DIR / record.filename, "wb") as f:
        f.write(contents)

    return _to_out(record)


@router.get("", response_model=ImageListOut)
def list_images(source: Optional[str] = None, limit: int = 50, offset: int = 0, db: Session = Depends(get_db)):
    query = db.query(Image)
    if source:
        query = query.filter(Image.source == source)
    total = query.count()
    items = query.order_by(Image.created_at.desc()).offset(offset).limit(limit).all()
    return ImageListOut(total=total, items=[_to_out(i) for i in items])


@router.get("/{image_id}", response_model=ImageOut)
def get_image_meta(image_id: str, db: Session = Depends(get_db)):
    record = db.query(Image).filter(Image.id == image_id).first()
    if not record:
        raise HTTPException(404, "Image not found")
    return _to_out(record)


@router.get("/{image_id}/file")
def get_image_file(image_id: str, db: Session = Depends(get_db)):
    record = db.query(Image).filter(Image.id == image_id).first()
    if not record:
        raise HTTPException(404, "Image not found")
    path = config.STORAGE_DIR / record.filename
    if not path.exists():
        raise HTTPException(404, "Image file missing from storage")
    return FileResponse(path)


@router.delete("/{image_id}", status_code=204)
def delete_image(image_id: str, db: Session = Depends(get_db)):
    record = db.query(Image).filter(Image.id == image_id).first()
    if not record:
        raise HTTPException(404, "Image not found")
    path = config.STORAGE_DIR / record.filename
    if path.exists():
        path.unlink()
    db.delete(record)
    db.commit()
    return None
