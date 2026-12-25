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

exec uvicorn app:app --host 0.0.0.0 --port "${PORT:-8000}"
