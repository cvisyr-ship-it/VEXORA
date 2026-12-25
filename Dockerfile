FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PIP_NO_CACHE_DIR=1

WORKDIR /app

# أدوات معالجة الفيديو والصوت + وسيط الخروج الآمن
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
    ffmpeg \
    squid \
    ca-certificates && \
    rm -rf /var/lib/apt/lists/*

# تثبيت مكتبات Python
COPY requirements.txt .

RUN pip install --upgrade pip && \
    pip install -r requirements.txt

# نسخ المشروع
COPY . .

# إزالة نهايات أسطر ويندوز إن وجدت
RUN sed -i 's/\r$//' start.sh squid.conf

# مستخدم غير root
RUN useradd --create-home appuser && \
    chown -R appuser:appuser /app

USER appuser

# يفشل البناء إذا كان إعداد الوسيط خاطئاً
RUN squid -k parse -f /app/squid.conf

EXPOSE 8000

CMD ["sh", "/app/start.sh"]
