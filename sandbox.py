"""
Motor de ejecución del Espejo.

Corre código en un subproceso real del sistema operativo (por eso subprocess
SÍ funciona aquí, a diferencia del modo WASM/Pyodide del navegador). El
aislamiento no es un contenedor Docker por ejecución -- es aislamiento a
nivel de proceso: límites de recursos (rlimit), usuario sin privilegios
(heredado del proceso padre, ver Dockerfile), entorno mínimo, prefiltro
estático de código peligroso, y kill garantizado por grupo de procesos.

Soporta multi-archivo: una ejecución puede incluir varios módulos (ej.
main.py + helper.py) que se escriben juntos en el mismo directorio temporal
y se importan entre sí de forma normal.
"""

import ast
import os
import re
import resource
import shutil
import signal
import subprocess
import tempfile
import time

from config import (
    CPU_TIME_LIMIT_SECONDS,
    JS_BLOCKED_MODULES,
    JS_BLOCKED_PATTERNS,
    MAX_CHILD_PROCESSES,
    MAX_FILE_SIZE_BYTES,
    MAX_FILES_PER_REQUEST,
    MAX_OPEN_FILES,
    MAX_OUTPUT_BYTES,
    MEMORY_LIMIT_BYTES,
    PYTHON_BLOCKED_IMPORTS,
    PYTHON_BLOCKED_NAMES,
)

_SUFFIX = {"python": ".py", "javascript": ".js"}
_REQUIRE_RE = re.compile(r"require\s*\(\s*['\"]([^'\"]+)['\"]\s*\)")


class RejectedCode(Exception):
    """El prefiltro estático rechazó el código antes de tocar disco."""


# ---------- Mejora 11: prefiltro estático ----------

def _check_python_ast(source: str) -> None:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return  # deja que el intérprete real reporte errores de sintaxis
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in PYTHON_BLOCKED_IMPORTS:
                    raise RejectedCode(f"import bloqueado: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in PYTHON_BLOCKED_IMPORTS:
                raise RejectedCode(f"import bloqueado: {node.module}")
        elif isinstance(node, ast.Name) and node.id in PYTHON_BLOCKED_NAMES:
            raise RejectedCode(f"función bloqueada: {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in PYTHON_BLOCKED_NAMES:
            raise RejectedCode(f"función bloqueada: {node.attr}")


def _check_js_patterns(source: str) -> None:
    for pattern in JS_BLOCKED_PATTERNS:
        if re.search(pattern, source):
            raise RejectedCode(f"patrón bloqueado: {pattern}")
    for match in _REQUIRE_RE.finditer(source):
        module = match.group(1)
        root = module.split("/")[0]
        if root.startswith("node:"):
            root = root[len("node:"):]
        if root in JS_BLOCKED_MODULES:
            raise RejectedCode(f"módulo bloqueado: {module}")


def _check_source(source: str, language: str) -> None:
    if language == "python":
        _check_python_ast(source)
    else:
        _check_js_patterns(source)


# ---------- Nombres de archivo seguros (multi-archivo) ----------

def _safe_filename(name: str, suffix: str) -> str:
    """Solo nombre simple dentro del workdir -- nunca rutas ni '..'."""
    raw = (name or "").strip()
    base = os.path.basename(raw)
    if not base or base != raw or ".." in base:
        raise RejectedCode(f"nombre de archivo inválido: {name!r}")
    if not base.endswith(suffix):
        base += suffix
    return base


# ---------- Mejoras 3-7, 8: límites del hijo ----------

def _child_setup(language: str):
    """Se ejecuta DENTRO del proceso hijo, justo antes del exec real.

    RLIMIT_AS (memoria virtual) se aplica solo a Python: V8/Node reserva
    grandes rangos de memoria virtual al arrancar (parte de su diseño, no
    memoria real usada) y truena con OOM si RLIMIT_AS es estrecho -- probado
    en desarrollo. Para JS el límite de heap se pasa como flag de Node
    (--max-old-space-size) en vez de rlimit.
    """
    def _apply():
        os.setsid()  # mejora 8: nuevo grupo de proceso -> se puede matar todo junto
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_TIME_LIMIT_SECONDS, CPU_TIME_LIMIT_SECONDS))
        if language == "python":
            resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
        resource.setrlimit(resource.RLIMIT_NPROC, (MAX_CHILD_PROCESSES, MAX_CHILD_PROCESSES))
        resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE_SIZE_BYTES, MAX_FILE_SIZE_BYTES))
        resource.setrlimit(resource.RLIMIT_NOFILE, (MAX_OPEN_FILES, MAX_OPEN_FILES))
    return _apply


def _truncate(text: str) -> str:
    """Mejora 13: nunca devolver más de MAX_OUTPUT_BYTES."""
    data = text.encode("utf-8", errors="replace")
    if len(data) <= MAX_OUTPUT_BYTES:
        return text
    return data[:MAX_OUTPUT_BYTES].decode("utf-8", errors="ignore") + "\n… [salida truncada]"


def run_sandboxed(files: list, entrypoint: str, language: str, timeout: float) -> dict:
    """files: [{'name': str, 'content': str}, ...]. entrypoint: nombre del
    archivo a ejecutar (los demás quedan disponibles para import/require)."""
    if language not in _SUFFIX:
        raise ValueError(f"lenguaje no soportado: {language}")
    if not files:
        raise RejectedCode("no se envió ningún archivo")
    if len(files) > MAX_FILES_PER_REQUEST:
        raise RejectedCode(f"máximo {MAX_FILES_PER_REQUEST} archivos por ejecución")

    suffix = _SUFFIX[language]
    workdir = tempfile.mkdtemp(prefix="espejo-")  # mejora 1: directorio exclusivo
    os.chmod(workdir, 0o700)                       # mejora 15: permisos restringidos

    try:
        written = {}
        for f in files:
            _check_source(f["content"], language)
            safe_name = _safe_filename(f["name"], suffix)
            path = os.path.join(workdir, safe_name)
            with open(path, "w") as fh:
                fh.write(f["content"])
            written[safe_name] = path

        entry_name = _safe_filename(entrypoint, suffix)
        if entry_name not in written:
            raise RejectedCode(f"entrypoint no encontrado entre los archivos: {entry_name}")
        entry_path = written[entry_name]

        if language == "python":
            # -S: sin site-packages/user packages. (Nota: -I se probó y se
            # descartó -- implica -P, que quita el directorio del script de
            # sys.path y rompe imports locales entre archivos del mismo
            # request. El aislamiento de variables de entorno que daba -I ya
            # lo cubre el env={} mínimo de abajo.)
            argv = ["python3", "-S", entry_path]
        else:
            heap_mb = MEMORY_LIMIT_BYTES // (1024 * 1024)
            argv = ["node", f"--max-old-space-size={heap_mb}", entry_path]

        t0 = time.monotonic()
        proc = subprocess.Popen(
            argv,
            cwd=workdir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={"PATH": "/usr/bin:/bin", "HOME": workdir, "LANG": "C.UTF-8"},  # mejora 9
            preexec_fn=_child_setup(language),
        )
        timed_out = False
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
            returncode = proc.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)  # mejora 8: mata todo el grupo
            except ProcessLookupError:
                pass
            stdout, stderr = proc.communicate()
            returncode = -1

        elapsed_ms = (time.monotonic() - t0) * 1000
        return {
            "stdout": _truncate(stdout),
            "stderr": "Tiempo límite excedido — proceso terminado." if timed_out else _truncate(stderr),
            "returncode": returncode,
            "timed_out": timed_out,
            "elapsed_ms": round(elapsed_ms, 1),
        }
    finally:
        shutil.rmtree(workdir, ignore_errors=True)  # mejora 15: limpieza garantizada
