import os

# --- Límites de la API (mejoras 12, 17, 19) ---
MAX_SOURCE_BYTES = 50 * 1024          # 50 KB de código fuente máximo por request
DEFAULT_TIMEOUT_SECONDS = 5.0
MAX_TIMEOUT_SECONDS = 10.0            # tope duro: el cliente nunca puede pedir más que esto
RATE_LIMIT_WINDOW_SECONDS = 60
RATE_LIMIT_MAX_REQUESTS = 30          # por IP, por ventana

# --- Concurrencia del motor (mejora 16) ---
MAX_CONCURRENT_EXECUTIONS = 4

# --- Límites del proceso hijo vía rlimit (mejoras 3-7) ---
CPU_TIME_LIMIT_SECONDS = 5
MEMORY_LIMIT_BYTES = 256 * 1024 * 1024    # 256 MB
MAX_CHILD_PROCESSES = 16                  # RLIMIT_NPROC — evita fork bombs
MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024     # 5 MB — evita llenar disco
MAX_OPEN_FILES = 64

# --- Salida (mejora 13) ---
MAX_OUTPUT_BYTES = 64 * 1024

# --- Auth (mejora 18) ---
API_KEY = os.environ.get("ESPEJO_API_KEY", "")   # vacío = sin auth (solo para desarrollo local)

# --- Lenguajes soportados ---
ALLOWED_LANGUAGES = {"python", "javascript"}

# --- Prefiltro estático Python: AST (mejora 11) ---
PYTHON_BLOCKED_IMPORTS = {
    "os", "subprocess", "socket", "shutil", "ctypes", "multiprocessing",
    "threading", "sys", "importlib", "pty", "signal", "resource", "pickle",
    "pathlib",
}
PYTHON_BLOCKED_NAMES = {"__import__", "eval", "exec", "compile", "open", "input"}

# --- Multi-archivo y batch ---
MAX_FILES_PER_REQUEST = 8
MAX_TOTAL_SOURCE_BYTES = 200 * 1024   # suma de todos los archivos de un request
MAX_BATCH_JOBS = 10

# --- Prefiltro por patrones para JavaScript (mejora 11, variante texto) ---
# Nota: require() en sí NO se bloquea (permite módulos locales: require('./helper')),
# solo se bloquean nombres de módulo específicos vía _check_js_patterns + require whitelist.
JS_BLOCKED_MODULES = {
    "fs", "child_process", "net", "http", "https", "os", "dgram", "cluster",
    "worker_threads", "vm", "module", "repl", "dns", "tls", "v8", "inspector",
    "process",
}
JS_BLOCKED_PATTERNS = [
    r"\bprocess\s*\.",
    r"import\s*\(",   # dynamic import puede cargar lo mismo que require
]

