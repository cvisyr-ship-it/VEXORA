
import os
import re
import shutil
import socket
import tempfile
import logging
import ipaddress

from pathlib import Path
from urllib.parse import urlparse

import yt_dlp

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, HttpUrl, Field
from starlette.background import BackgroundTask

# ==========================================
# VEXORA - SMART MEDIA ENGINE
# ==========================================

APP_DIR = Path(__file__).parent
TEMPLATE_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"

MAX_FILE_SIZE = 500 * 1024 * 1024
MAX_DOWNLOADS = 2

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("VEXORA")

app = FastAPI(
    title="VEXORA",
    docs_url=None,
    redoc_url=None
)

app.mount(
    "/static",
    StaticFiles(directory=str(STATIC_DIR)),
    name="static"
)

DOWNLOAD_LIMIT = __import__("threading").BoundedSemaphore(
    MAX_DOWNLOADS
)


# ==========================================
# REQUEST MODELS
# ==========================================

class URLRequest(BaseModel):
    url: HttpUrl


class DownloadRequest(BaseModel):
    url: HttpUrl
    format_id: str = Field(default="best", max_length=80)
    audio_only: bool = False


# ==========================================
# URL SECURITY
# ==========================================

def validate_url(url: str):
    parsed = urlparse(url)

    if parsed.scheme not in ("http", "https"):
        raise HTTPException(
            400,
            "يسمح فقط بروابط HTTP وHTTPS."
        )

    if not parsed.hostname:
        raise HTTPException(
            400,
            "الرابط غير صالح."
        )

    if parsed.username or parsed.password:
        raise HTTPException(
            400,
            "الروابط التي تحتوي بيانات دخول غير مسموحة."
        )

    if parsed.port not in (None, 80, 443):
        raise HTTPException(
            400,
            "منفذ الاتصال غير مسموح."
        )

    host = parsed.hostname.lower().rstrip(".")

    blocked_names = (
        "localhost",
        "local",
        "internal",
        "test",
        "invalid"
    )

    if host == "localhost" or any(
        host.endswith("." + name)
        for name in blocked_names
    ):
        raise HTTPException(
            400,
            "هذا العنوان غير مسموح."
        )

    try:
        addresses = socket.getaddrinfo(
            host,
            None,
            type=socket.SOCK_STREAM
        )

        if not addresses:
            raise ValueError("No DNS addresses")

        for address in addresses:
            ip = ipaddress.ip_address(
                address[4][0].split("%")[0]
            )

            if not ip.is_global:
                raise HTTPException(
                    400,
                    "عنوان الخادم غير مسموح."
                )

    except HTTPException:
        raise

    except Exception:
        raise HTTPException(
            400,
            "تعذر التحقق من عنوان الموقع."
        )

    return url


# ==========================================
# YT-DLP ENGINE
# ==========================================

def ydl_base():
    return {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 2,
        "fragment_retries": 2,
        "cachedir": False,
        "ignoreerrors": False,
        "max_filesize": MAX_FILE_SIZE,
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 "
                "(Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 "
                "(KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        }
    }


# ==========================================
# ERROR HANDLING
# ==========================================

def friendly_error(error):
    text = str(error).lower()

    if "sign in to confirm" in text or "not a bot" in text:
        return (
            "الموقع رفض طلب الخادم. "
            "جرّب رابطاً آخر أو أعد المحاولة لاحقاً."
        )

    if "unsupported url" in text:
        return "هذا الموقع أو الرابط غير مدعوم حالياً."

    if "private video" in text:
        return "هذا الفيديو خاص ولا يمكن الوصول إليه."

    if "login required" in text or "authentication" in text:
        return "هذا المحتوى يتطلب تسجيل دخول."

    if "video unavailable" in text:
        return "الفيديو غير متاح حالياً."

    if "http error 403" in text:
        return "الموقع رفض طلب التنزيل."

    if "max filesize" in text or "file is larger" in text:
        return "حجم الفيديو يتجاوز الحد المسموح به."

    if "ffmpeg" in text:
        return "تعذرت معالجة الملف. تحقق من أدوات معالجة الفيديو."

    return "تعذر إكمال العملية. جرّب رابطاً آخر."


# ==========================================
# VIDEO FORMAT EXTRACTION
# ==========================================

def extract_formats(info):
    formats = info.get("formats") or []

    selected = {}

    for item in formats:
        if item.get("vcodec") in (None, "none"):
            continue

        format_id = str(item.get("format_id", ""))

        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", format_id):
            continue

        height = item.get("height") or 0
        has_audio = item.get("acodec") not in (None, "none")
        filesize = (
            item.get("filesize")
            or item.get("filesize_approx")
            or 0
        )

        if not height:
            continue

        key = (height, has_audio)

        candidate = {
            "id": format_id,
            "height": height,
            "has_audio": has_audio,
            "filesize": filesize,
            "ext": item.get("ext") or "video",
            "label": (
                f"{height}p"
                + (" • فيديو وصوت" if has_audio else " • فيديو فقط")
            )
        }

        previous = selected.get(key)

        if previous is None:
            selected[key] = candidate

        elif filesize > previous["filesize"]:
            selected[key] = candidate

    result = list(selected.values())

    result.sort(
        key=lambda item: (
            item["height"],
            item["has_audio"]
        ),
        reverse=True
    )

    return result[:12]


# ==========================================
# MAIN PAGE
# ==========================================

@app.get("/", response_class=HTMLResponse)
def home():
    index_file = TEMPLATE_DIR / "index.html"

    if not index_file.exists():
        raise HTTPException(
            500,
            "ملف الواجهة غير موجود."
        )

    return index_file.read_text(encoding="utf-8")


# ==========================================
# HEALTH CHECK
# ==========================================

@app.get("/health")
def health():
    return {
        "status": "online",
        "engine": "VEXORA",
        "version": "2.0"
    }


# ==========================================
# VIDEO INFORMATION
# ==========================================

@app.post("/api/info")
def video_info(request: URLRequest):
    url = validate_url(str(request.url))

    try:
        options = ydl_base()

        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(
                url,
                download=False
            )

        if not info:
            raise HTTPException(
                400,
                "لم يتم العثور على معلومات الفيديو."
            )

        if info.get("_type") in ("playlist", "multi_video"):
            raise HTTPException(
                400,
                "قوائم التشغيل غير مدعومة حالياً."
            )

        formats = extract_formats(info)

        if not formats:
            raise HTTPException(
                400,
                "لم يتم العثور على جودة فيديو متاحة."
            )

        return {
            "title": info.get("title") or "Video",
            "thumbnail": info.get("thumbnail"),
            "duration": info.get("duration"),
            "formats": formats
        }

    except HTTPException:
        raise

    except Exception as error:
        logger.warning(
            "Info extraction failed: %s",
            type(error).__name__
        )

        raise HTTPException(
            400,
            friendly_error(error)
        )


# ==========================================
# DOWNLOAD ENGINE
# ==========================================

@app.post("/api/download")
def download_video(request: DownloadRequest):
    url = validate_url(str(request.url))

    format_id = request.format_id

    if format_id != "best" and not re.fullmatch(
        r"[A-Za-z0-9_-]{1,80}",
        format_id
    ):
        raise HTTPException(
            400,
            "اختيار الجودة غير صالح."
        )

    if not DOWNLOAD_LIMIT.acquire(blocking=False):
        raise HTTPException(
            429,
            "الخادم مشغول حالياً. حاول بعد قليل."
        )

    temp_dir = None

    try:
        temp_dir = tempfile.mkdtemp(
            prefix="vexora_"
        )

        output_template = str(
            Path(temp_dir) / "%(title).120s.%(ext)s"
        )

        options = ydl_base()

        options.update({
            "outtmpl": output_template,
            "windowsfilenames": True,
            "trim_file_name": 120,
            "overwrites": True
        })

        if request.audio_only:
            options.update({
                "format": "bestaudio/best",
                "postprocessors": [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192"
                }]
            })

        else:
            if format_id == "best":
                options["format"] = (
                    "bestvideo*+bestaudio/best"
                )

            else:
                # إعادة فحص الصيغة قبل التنزيل
                with yt_dlp.YoutubeDL(ydl_base()) as ydl:
                    info = ydl.extract_info(
                        url,
                        download=False
                    )

                available = {
                    str(item.get("format_id")): item
                    for item in (info.get("formats") or [])
                }

                chosen = available.get(format_id)

                if not chosen:
                    raise HTTPException(
                        400,
                        "الجودة المختارة لم تعد متاحة. أعد تحليل الرابط."
                    )

                has_audio = (
                    chosen.get("acodec") not in (None, "none")
                )

                if has_audio:
                    options["format"] = format_id
                else:
                    options["format"] = (
                        format_id + "+bestaudio/best"
                    )

            options["merge_output_format"] = "mp4"

        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.download([url])

        files = [
            path
            for path in Path(temp_dir).iterdir()
            if path.is_file()
            and not path.name.endswith((".part", ".ytdl"))
        ]

        if not files:
            raise HTTPException(
                500,
                "لم يتم إنشاء ملف التنزيل."
            )

        output_file = max(
            files,
            key=lambda path: path.stat().st_size
        )

        file_size = output_file.stat().st_size

        if file_size <= 0:
            raise HTTPException(
                500,
                "الملف الناتج فارغ."
            )

        if file_size > MAX_FILE_SIZE:
            raise HTTPException(
                413,
                "حجم الملف يتجاوز 500 ميجابايت."
            )

        media_type = (
            "audio/mpeg"
            if request.audio_only
            else "video/mp4"
        )

        return FileResponse(
            path=str(output_file),
            media_type=media_type,
            filename=(
                "VEXORA-audio.mp3"
                if request.audio_only
                else "VEXORA-video.mp4"
            ),
            background=BackgroundTask(
                shutil.rmtree,
                temp_dir,
                ignore_errors=True
            )
        )

    except HTTPException:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
        raise

    except Exception as error:
        logger.exception("Download failed")

        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)

        raise HTTPException(
            400,
            friendly_error(error)
        )

    finally:
        DOWNLOAD_LIMIT.release()
