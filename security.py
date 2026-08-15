import time
from collections import defaultdict, deque

from fastapi import Header, HTTPException, Request

from config import API_KEY, RATE_LIMIT_MAX_REQUESTS, RATE_LIMIT_WINDOW_SECONDS

# Mejora 19: rate limit por IP con ventana deslizante en memoria.
# Simple a propósito -- si el servicio crece a varias instancias, esto se
# tendría que mover a Redis; para una sola instancia en Render es suficiente.
_requests_by_ip: dict = defaultdict(deque)


def verify_api_key(x_api_key: str = Header(default="")) -> None:
    """Mejora 18. Si ESPEJO_API_KEY no está configurada, la API queda abierta
    (solo recomendable en desarrollo local)."""
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="API key inválida o ausente.")


def check_rate_limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    window = _requests_by_ip[ip]
    while window and now - window[0] > RATE_LIMIT_WINDOW_SECONDS:
        window.popleft()
    if len(window) >= RATE_LIMIT_MAX_REQUESTS:
        raise HTTPException(status_code=429, detail="Demasiadas solicitudes. Espera un momento.")
    window.append(now)
