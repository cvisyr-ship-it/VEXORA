
<div align="center">

<img src="static/vexora-logo.png" width="190" alt="VEXORA">

# VEXORA
### SMART MEDIA ENGINE

**محرك ذكي لتحليل وتنزيل الوسائط من المواقع المدعومة.**

<br>

![Python](https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![yt-dlp](https://img.shields.io/badge/yt--dlp-Media_Engine-111827?style=for-the-badge)
![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?style=for-the-badge&logo=docker&logoColor=white)

</div>

---

## About VEXORA

VEXORA is a modern web-based media downloading engine built with Python, FastAPI and yt-dlp.

It provides a clean interface for analyzing supported media URLs, displaying available video formats, and downloading supported content.

Designed with a premium dark glass-inspired visual identity and a responsive user experience.

## Features

- Automatic media URL analysis.
- Video title and thumbnail extraction.
- Available quality selection.
- Video downloading.
- MP3 audio extraction.
- Responsive interface for mobile and desktop.
- Temporary file cleanup.
- Basic URL validation and download limits.
- Docker-based deployment.

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Core engine |
| FastAPI | API and web server |
| yt-dlp | Media extraction |
| FFmpeg | Audio/video processing |
| HTML & CSS | User interface |
| JavaScript | Frontend interactions |
| Docker | Deployment environment |

## Project Structure

```text
vexora/
│
├── static/
│   ├── vexora-logo.png
│   ├── style.css
│   └── app.js
│
├── templates/
│   └── index.html
│
├── app.py
├── requirements.txt
├── Dockerfile
├── render.yaml
└── README.md
```

## Local Development

### 1. Clone the repository

```bash
git clone YOUR_REPOSITORY_URL
cd vexora
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

Make sure FFmpeg is installed and available in your system PATH.

### 3. Start the server

```bash
uvicorn app:app --reload
```

### 4. Open VEXORA

```text
http://127.0.0.1:8000
```

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/` | Main interface |
| GET | `/health` | Service health |
| POST | `/api/info` | Analyze media URL |
| POST | `/api/download` | Download media |

## Deployment

VEXORA is designed to run using Docker.

The included Dockerfile installs FFmpeg and Python dependencies.

Deployment configuration is provided through `render.yaml`.

## Important Notes

- Supported websites and available formats depend on yt-dlp and the source platform.
- Some platforms may restrict automated access.
- Private or login-protected content may not be accessible.
- Download availability is not guaranteed for every URL.
- Respect copyright laws and each platform's terms of service.
- Do not use this service to bypass DRM or access controls.

## Project Identity

**VEXORA — SMART MEDIA ENGINE**

Built for a simple, clean and modern media experience.

---

<div align="center">

**VEXORA © 2026**

*Smart. Simple. Seamless.*

</div>
