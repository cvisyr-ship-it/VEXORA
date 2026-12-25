
import os
import re
import tempfile
import shutil
import logging
import ipaddress

from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from pydantic import BaseModel
import yt_dlp


# إعداد السجلات
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("vexora")

APP_DIR = Path(__file__).parent

app = FastAPI(
    title="VEXORA",
    docs_url=None,
    redoc_url=None
)

app.mount(
    "/static",
    StaticFiles(directory=APP_DIR / "static"),
    name="static"
)


class URLRequest(BaseModel):
    url: str


class DownloadRequest(BaseModel):
    url: str
    format_id: str = "best"
    audio_only: bool = False


def validate_url(raw: str):
    try:
        parsed = urlparse(raw.strip())

        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError()

        host = parsed.hostname.lower()

        if (
            host == "localhost"
            or host.endswith(".localhost")
            or host.endswith(".local")
        ):
            raise ValueError()

        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None

        if ip is not None and not ip.is_global:
            raise ValueError()

        return raw.strip()

    except Exception:
        raise HTTPException(
            400,
            "الرابط غير صالح. استخدم رابط فيديو عام يبدأ بـ http أو https."
        )


def ydl_base():
    return {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 1,
        "extractor_retries": 1,
        "cachedir": False,
        "http_headers": {
            "User-Agent": "Mozilla/5.0 (compatible; VEXORA/1.0)"
        },
        "max_filesize": 500 * 1024 * 1024
    }


def friendly_error(error):
    msg = str(error).lower()

    if (
        "sign in to confirm you're not a bot" in msg
        or "confirm you're not a bot" in msg
        or "not a bot" in msg
    ):
        return (
            "YouTube رفض طلب التنزيل من الخادم وطلب التحقق. "
            "جرّب رابطاً من موقع آخر أو حاول لاحقاً."
        )

    if "unsupported url" in msg:
        return "هذا الموقع أو الرابط غير مدعوم حالياً."

    if "private video" in msg:
        return "هذا الفيديو خاص ولا يمكن الوصول إليه."

    if "login required" in msg or "sign in" in msg:
        return "الفيديو يتطلب تسجيل دخول ولا يمكن جلبه من هنا."

    if "video unavailable" in msg:
        return "الفيديو غير متاح حالياً أو تم حذفه."

    if "http error 403" in msg or "403 forbidden" in msg:
        return "الموقع رفض الوصول إلى الفيديو."

    if "max-filesize" in msg or "file is larger than" in msg:
        return "حجم الفيديو يتجاوز الحد المسموح به."

    return "تعذّر معالجة الفيديو. تأكد من الرابط وحاول مرة أخرى."


@app.get("/", response_class=HTMLResponse)
def home():
    return (
        APP_DIR / "templates" / "index.html"
    ).read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"ok": True, "service": "VEXORA"}


@app.post("/api/info")
def info(req: URLRequest):
    url = validate_url(req.url)

    try:
        opts = ydl_base()

        with yt_dlp.YoutubeDL(opts) as ydl:
            data = ydl.extract_info(url, download=False)

        if data.get("_type") in ("playlist", "multi_video"):
            raise HTTPException(
                400,
                "روابط قوائم التشغيل غير مدعومة حالياً. أرسل رابط فيديو واحد."
            )

        formats = []

        for f in data.get("formats", []):
            if not f.get("url") or not f.get("format_id"):
                continue

            height = f.get("height")
            vcodec = f.get("vcodec")
            acodec = f.get("acodec")

            if vcodec in (None, "none"):
                continue

            has_audio = acodec not in (None, "none")

            if height:
                label = (
                    f"{height}p"
                    + (" • صوت وصورة" if has_audio else " • فيديو فقط")
                )
            else:
                label = "جودة تلقائية"

            formats.append({
                "id": str(f["format_id"]),
                "label": label,
                "height": height or 0,
                "filesize": (
                    f.get("filesize")
                    or f.get("filesize_approx")
                    or 0
                )
            })

        unique = {}

        for f in formats:
            key = (
                f["height"],
                "صوت وصورة" in f["label"]
            )

            if key not in unique:
                unique[key] = f

        formats = sorted(
            unique.values(),
            key=lambda x: (
                x["height"],
                "صوت وصورة" in x["label"]
            ),
            reverse=True
        )[:12]

        return {
            "title": data.get("title") or "فيديو",
            "thumbnail": data.get("thumbnail"),
            "duration": data.get("duration"),
            "formats": formats
        }

    except HTTPException:
        raise

    except Exception as e:
        logger.exception("VEXORA info extraction failed")
        raise HTTPException(422, friendly_error(e))


@app.post("/api/download")
def download(req: DownloadRequest):
    url = validate_url(req.url)

    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", req.format_id):
        raise HTTPException(400, "صيغة التنزيل غير صالحة.")

    tmpdir = tempfile.mkdtemp(prefix="vexora_")

    try:
        output = str(
            Path(tmpdir) / "%(title).100s.%(ext)s"
        )

        fmt = (
            "bestaudio/best"
            if req.audio_only
            else (
                req.format_id
                if req.format_id == "best"
                else f"{req.format_id}+bestaudio/best"
            )
        )

        opts = ydl_base() | {
            "format": fmt,
            "outtmpl": output,
            "merge_output_format": "mp4",
            "postprocessors": (
                [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192"
                }]
                if req.audio_only else []
            )
        }

        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])

        files = [
            p for p in Path(tmpdir).iterdir()
            if p.is_file()
        ]

        if not files:
            raise RuntimeError("No output file created")

        path = max(
            files,
            key=lambda p: p.stat().st_size
        )

        if path.stat().st_size > 500 * 1024 * 1024:
            raise HTTPException(
                413,
                "حجم الملف أكبر من الحد المسموح (500 ميغابايت)."
            )

        media = (
            "audio/mpeg"
            if path.suffix.lower() == ".mp3"
            else "video/mp4"
        )

        return FileResponse(
            path,
            media_type=media,
            filename=path.name,
            background=BackgroundTask(
                shutil.rmtree,
                tmpdir,
                ignore_errors=True
            )
        )

    except HTTPException:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise

    except Exception as e:
        logger.exception("VEXORA download failed")
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise HTTPException(422, friendly_error(e))
