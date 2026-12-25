
import os
import json
import subprocess
import asyncio
import re
import time
import shutil
import socket
import tempfile
import logging
import ipaddress
import threading

from collections import deque

from pathlib import Path
from urllib.parse import urlparse
from typing import Literal

import yt_dlp

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, HttpUrl, Field


# ==========================================
# VEXORA - SMART MEDIA ENGINE
# ==========================================

APP_DIR = Path(__file__).parent
TEMPLATE_DIR = APP_DIR / "templates"
STATIC_DIR = APP_DIR / "static"

MAX_FILE_SIZE = 500 * 1024 * 1024
MAX_DOWNLOADS = int(os.getenv("VEXORA_MAX_DOWNLOADS", "3"))
MAX_INFO_REQUESTS = 4
MAX_DOWNLOAD_SECONDS = 10 * 60
MAX_SEND_SECONDS = 30 * 60

# (عدد الطلبات المسموح، خلال كم ثانية) لكل زائر
RATE_LIMITS = {
    "info": (10, 60),
    "download": (4, 60),
}

# أنواع الاتصال التي تمر عبر وسيط الخروج
ALLOWED_PROTOCOLS = {
    "http", "https", "m3u8", "m3u8_native", "http_dash_segments"
}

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

DOWNLOAD_LIMIT = threading.BoundedSemaphore(MAX_DOWNLOADS)
INFO_LIMIT = threading.BoundedSemaphore(MAX_INFO_REQUESTS)


# ==========================================
# RATE LIMITING
# ==========================================

_hits = {}
_hits_lock = threading.Lock()


def client_key(request: Request):
    # على Render يضبط Cloudflare هذا الترويسة بعنوان الزائر الحقيقي
    raw = request.headers.get("cf-connecting-ip") or (
        request.client.host if request.client else ""
    )

    try:
        address = ipaddress.ip_address(raw.strip())
    except ValueError:
        return "unknown"

    if address.version == 6:
        return str(ipaddress.ip_network(f"{address}/64", strict=False))

    return str(address)


def check_rate_limit(request: Request, action: str):
    limit, window = RATE_LIMITS[action]
    now = time.monotonic()
    key = (action, client_key(request))

    with _hits_lock:
        # منع تضخم الذاكرة
        if len(_hits) > 5000:
            for old_key in list(_hits):
                if now - _hits[old_key][-1] > 60:
                    del _hits[old_key]

        queue = _hits.setdefault(key, deque())

        while queue and now - queue[0] >= window:
            queue.popleft()

        if len(queue) >= limit:
            wait = int(window - (now - queue[0])) + 1
            raise HTTPException(
                429,
                f"طلبات كثيرة. حاول بعد {wait} ثانية.",
                headers={"Retry-After": str(wait)}
            )

        queue.append(now)


def check_protocol(info, *, incomplete=False):
    protocol = info.get("protocol")

    if protocol and any(
        part not in ALLOWED_PROTOCOLS
        for part in protocol.split("+")
    ):
        raise yt_dlp.utils.DownloadError("VEXORA_PROTOCOL")

    return None


# ==========================================
# REQUEST MODELS
# ==========================================

class URLRequest(BaseModel):
    url: HttpUrl


class DownloadRequest(BaseModel):
    url: HttpUrl
    format_id: str = Field(default="best", max_length=80)
    audio_only: bool = False
    audio_quality: Literal["128", "192", "320"] = "192"


# ==========================================
# SECURE OUTBOUND PROXY
# ==========================================

def get_secure_proxy():
    proxy = os.getenv("VEXORA_EGRESS_PROXY", "").strip()

    if not proxy:
        raise HTTPException(
            503,
            "خدمة الاتصالات الآمنة غير مهيأة على الخادم."
        )

    parsed = urlparse(proxy)

    if parsed.scheme not in ("http", "https", "socks5", "socks5h"):
        raise HTTPException(
            503,
            "إعداد وسيط الاتصالات غير صالح."
        )

    if not parsed.hostname:
        raise HTTPException(
            503,
            "إعداد وسيط الاتصالات غير مكتمل."
        )

    return proxy


# ==========================================
# URL SECURITY - INITIAL VALIDATION
# ==========================================

BLOCKED_SUFFIXES = (
    "localhost",
    "local",
    "internal",
    "test",
    "invalid",
    "localdomain",
)

def validate_url(url: str):
    try:
        parsed = urlparse(url)

        if parsed.scheme not in ("http", "https"):
            raise HTTPException(
                400,
                "يسمح فقط بروابط HTTP وHTTPS."
            )

        if not parsed.hostname:
            raise HTTPException(400, "الرابط غير صالح.")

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

        if "%" in host:
            raise HTTPException(400, "اسم المضيف غير صالح.")

        if (
            host in BLOCKED_SUFFIXES
            or any(
                host.endswith("." + suffix)
                for suffix in BLOCKED_SUFFIXES
            )
        ):
            raise HTTPException(
                400,
                "هذا العنوان غير مسموح."
            )

        try:
            literal_ip = ipaddress.ip_address(host)
            addresses = [literal_ip]

        except ValueError:
            try:
                results = socket.getaddrinfo(
                    host,
                    None,
                    type=socket.SOCK_STREAM
                )

                addresses = [
                    ipaddress.ip_address(
                        item[4][0].split("%")[0]
                    )
                    for item in results
                ]

            except Exception:
                raise HTTPException(
                    400,
                    "تعذر التحقق من عنوان الموقع."
                )

        if not addresses:
            raise HTTPException(
                400,
                "لم يتم العثور على عنوان للموقع."
            )

        if any(not address.is_global for address in addresses):
            raise HTTPException(
                400,
                "عنوان الخادم غير مسموح."
            )

        return url

    except HTTPException:
        raise

    except ValueError:
        raise HTTPException(
            400,
            "الرابط أو منفذ الاتصال غير صالح."
        )


# ==========================================
# DOWNLOAD SIZE LIMIT
# ==========================================

def directory_size(path):
    total = 0

    for item in Path(path).rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            pass

    return total


def make_size_limit_hook(temp_dir):
    tracked = {}
    deadline = time.monotonic() + MAX_DOWNLOAD_SECONDS
    last_disk_check = 0.0

    def hook(data):
        nonlocal last_disk_check
        now = time.monotonic()

        if now > deadline:
            raise yt_dlp.utils.DownloadError("VEXORA_TIMEOUT")

        if data.get("status") != "downloading":
            return

        # فحص الحجم الفعلي على القرص مرة كل ثانية
        if now - last_disk_check >= 1:
            last_disk_check = now

            if directory_size(temp_dir) > MAX_FILE_SIZE:
                raise yt_dlp.utils.DownloadError(
                    "VEXORA_MAX_FILE_SIZE"
                )

        filename = data.get("filename")

        if not filename:
            return

        downloaded = data.get("downloaded_bytes", 0)

        try:
            downloaded = max(0, int(downloaded))
        except (TypeError, ValueError):
            return

        tracked[filename] = max(
            tracked.get(filename, 0),
            downloaded
        )

        total_downloaded = sum(tracked.values())

        if total_downloaded > MAX_FILE_SIZE:
            raise yt_dlp.utils.DownloadError(
                "VEXORA_MAX_FILE_SIZE"
            )

    return hook


# ==========================================
# YT-DLP ENGINE
# ==========================================

def ydl_base():
    proxy = get_secure_proxy()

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
        "extract_flat": "in_playlist",
        "hls_prefer_native": True,
        "match_filter": check_protocol,
        "proxy": proxy,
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

    if "vexora_max_file_size" in text:
        return "حجم التنزيل تجاوز الحد المسموح وهو 500 ميجابايت."

    if "sign in to confirm" in text or "not a bot" in text:
        return "الموقع رفض طلب الخادم. جرّب رابطاً آخر أو أعد المحاولة لاحقاً."

    if "vexora_timeout" in text:
        return "استغرق التنزيل وقتاً أطول من المسموح. جرّب جودة أقل."

    if "vexora_protocol" in text:
        return "نوع هذا البث غير مدعوم."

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

        protocol = item.get("protocol")

        if protocol and protocol not in ALLOWED_PROTOCOLS:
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

        if previous is None or filesize > previous["filesize"]:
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
# OUTPUT FILE VERIFICATION
# ==========================================

# الامتداد -> (نوع المحتوى، صيغ الحاوية المقبولة)
VIDEO_TYPES = {
    ".mp4": ("video/mp4", {"mp4", "mov", "mpegts"}),
    ".mov": ("video/quicktime", {"mov", "mp4"}),
    ".webm": ("video/webm", {"webm", "matroska"}),
    ".mkv": ("video/x-matroska", {"matroska", "webm"}),
    ".flv": ("video/x-flv", {"flv"}),
}


def verify_media(path, audio_only):
    """يتأكد من محتوى الملف الفعلي ويعيد نوعه، وإلا يرفضه."""
    rejected = HTTPException(500, "الملف الناتج ليس ملف وسائط صالحاً.")
    extension = path.suffix.lower()

    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                # لا يسمح لملف مشبوه بفتح اتصالات شبكة
                "-protocol_whitelist", "file",
                "-show_entries",
                "format=format_name:stream=codec_type:stream_disposition=attached_pic",
                "-of", "json", str(path)
            ],
            capture_output=True,
            timeout=30,
            check=True
        )

        data = json.loads(result.stdout)
        containers = set(data["format"]["format_name"].split(","))

        kinds = {
            stream.get("codec_type")
            for stream in data.get("streams", [])
            if not stream.get("disposition", {}).get("attached_pic")
        }

    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        raise rejected

    if audio_only:
        if extension == ".mp3" and "mp3" in containers and "audio" in kinds:
            return "audio/mpeg"

        raise rejected

    expected = VIDEO_TYPES.get(extension)

    if expected and containers & expected[1] and "video" in kinds:
        return expected[0]

    raise rejected


# ==========================================
# TEMP FILE CLEANUP
# ==========================================

def cleanup_download(temp_dir):
    try:
        shutil.rmtree(temp_dir, ignore_errors=True)
    finally:
        DOWNLOAD_LIMIT.release()


class CleanupFileResponse(FileResponse):
    """ينظف الملفات ويحرر خانة التنزيل حتى لو انقطع الإرسال."""

    def __init__(self, *args, temp_dir, **kwargs):
        super().__init__(*args, **kwargs)
        self.temp_dir = temp_dir

    async def __call__(self, scope, receive, send):
        try:
            await asyncio.wait_for(
                super().__call__(scope, receive, send),
                timeout=MAX_SEND_SECONDS
            )
        finally:
            cleanup_download(self.temp_dir)


def remove_old_temp_dirs():
    # بقايا تشغيل سابق توقف فجأة
    for path in Path(tempfile.gettempdir()).glob("vexora_*"):
        shutil.rmtree(path, ignore_errors=True)


remove_old_temp_dirs()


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
        "version": "2.0",
        "secure_proxy_configured": bool(
            os.getenv("VEXORA_EGRESS_PROXY", "").strip()
        )
    }


# ==========================================
# VIDEO INFORMATION
# ==========================================

@app.post("/api/info")
def video_info(request: URLRequest, http_request: Request):
    check_rate_limit(http_request, "info")
    url = validate_url(str(request.url))

    if not INFO_LIMIT.acquire(blocking=False):
        raise HTTPException(
            429,
            "الخادم مشغول حالياً. حاول بعد قليل."
        )

    try:
        with yt_dlp.YoutubeDL(ydl_base()) as ydl:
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

    finally:
        INFO_LIMIT.release()


# ==========================================
# DOWNLOAD ENGINE
# ==========================================

@app.post("/api/download")
def download_video(request: DownloadRequest, http_request: Request):
    check_rate_limit(http_request, "download")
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
    handed_to_response = False

    try:
        temp_dir = tempfile.mkdtemp(prefix="vexora_")

        output_template = str(
            Path(temp_dir) / "%(title).120s.%(ext)s"
        )

        # فحص الرابط قبل التنزيل: لا قوائم تشغيل ولا بث مباشر
        with yt_dlp.YoutubeDL(ydl_base()) as ydl:
            info = ydl.extract_info(url, download=False)

        if not info:
            raise HTTPException(400, "لم يتم العثور على معلومات الفيديو.")

        if info.get("_type") in ("playlist", "multi_video"):
            raise HTTPException(400, "قوائم التشغيل غير مدعومة حالياً.")

        if info.get("is_live"):
            raise HTTPException(400, "البث المباشر غير مدعوم.")

        options = ydl_base()
        size_hook = make_size_limit_hook(temp_dir)

        options.update({
            "outtmpl": output_template,
            "windowsfilenames": True,
            "trim_file_name": 120,
            "overwrites": True,
            "progress_hooks": [size_hook],
            "postprocessor_hooks": [size_hook]
        })

        if request.audio_only:
            options.update({
                "format": "bestaudio/best",
                "postprocessors": [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": request.audio_quality
                }]
            })

        else:
            if format_id == "best":
                options["format"] = "bestvideo*+bestaudio/best"

            else:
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

        extension = output_file.suffix.lower()

        media_type = verify_media(output_file, request.audio_only)

        if request.audio_only:
            download_name = "VEXORA-audio.mp3"
        else:
            download_name = "VEXORA-video" + extension

        response = CleanupFileResponse(
            path=str(output_file),
            media_type=media_type,
            filename=download_name,
            temp_dir=temp_dir
        )

        handed_to_response = True
        return response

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
        if not handed_to_response:
            DOWNLOAD_LIMIT.release()
