#!/bin/sh
set -e

# تشغيل الوسيط في الخلفية
squid -N -f /app/squid.conf &

# انتظار جاهزيته قبل تشغيل الموقع
python - <<'PY'
import socket, sys, time

for _ in range(30):
    try:
        socket.create_connection(("127.0.0.1", 3128), timeout=1).close()
        sys.exit(0)
    except OSError:
        time.sleep(0.5)

print("VEXORA: egress proxy failed to start", file=sys.stderr)
try:
    print(open("/tmp/squid-cache.log").read(), file=sys.stderr)
except OSError:
    pass
sys.exit(1)
PY

# فحص ذاتي للوسيط: تظهر نتيجته في Logs ولا يوقف التشغيل
python - <<'PY'
import http.client

checks = [
    ("http://example.com/", 200),
    ("http://127.0.0.1/", 403),
    ("http://10.0.0.1/", 403),
    ("http://169.254.169.254/", 403),
    ("http://[::1]/", 403),
    ("http://localtest.me/", 403),
]

for url, expected in checks:
    try:
        conn = http.client.HTTPConnection("127.0.0.1", 3128, timeout=8)
        conn.request("GET", url)
        status = conn.getresponse().status
        conn.close()
    except Exception as error:
        status = type(error).__name__
    result = "PASS" if status == expected else "FAIL"
    print(f"VEXORA-PROXY-TEST {result} {url} -> {status}", flush=True)
PY

exec uvicorn app:app --host 0.0.0.0 --port "${PORT:-8000}"
