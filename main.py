import asyncio
import hashlib
import logging
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator

from config import (
    ALLOWED_LANGUAGES,
    DEFAULT_TIMEOUT_SECONDS,
    MAX_BATCH_JOBS,
    MAX_CONCURRENT_EXECUTIONS,
    MAX_FILES_PER_REQUEST,
    MAX_SOURCE_BYTES,
    MAX_TIMEOUT_SECONDS,
    MAX_TOTAL_SOURCE_BYTES,
)
from sandbox import RejectedCode, run_sandboxed
from security import check_rate_limit, verify_api_key

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("espejo")

app = FastAPI(title="Espejo API", version="1.1")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # el frontend estático vive en otro dominio (GitHub Pages/Render static)
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# Mejora 16: nunca más de N ejecuciones corriendo a la vez en este contenedor.
_semaphore = asyncio.Semaphore(MAX_CONCURRENT_EXECUTIONS)

_DEFAULT_NAME = {"python": "main.py", "javascript": "main.js"}


class CodeFile(BaseModel):
    name: str
    content: str = Field(..., max_length=MAX_SOURCE_BYTES)


class ExecuteRequest(BaseModel):
    language: str
    code: Optional[str] = None                 # modo simple: un solo archivo
    files: Optional[List[CodeFile]] = None      # modo multi-archivo: main + módulos
    entrypoint: Optional[str] = None            # requerido si se manda "files"
    timeout: float = DEFAULT_TIMEOUT_SECONDS

    @model_validator(mode="after")
    def _check_shape(self):
        if not self.code and not self.files:
            raise ValueError("hay que mandar 'code' o 'files'")
        if self.files and len(self.files) > MAX_FILES_PER_REQUEST:
            raise ValueError(f"máximo {MAX_FILES_PER_REQUEST} archivos por ejecución")
        return self


class BatchJob(BaseModel):
    code: str = Field(..., max_length=MAX_SOURCE_BYTES)
    language: str
    timeout: float = DEFAULT_TIMEOUT_SECONDS


class BatchRequest(BaseModel):
    jobs: List[BatchJob]


def _resolve_files(body: ExecuteRequest):
    """Normaliza 'code' o 'files' al formato interno del motor: (files, entrypoint)."""
    default_name = _DEFAULT_NAME[body.language]
    if body.files:
        files = [{"name": f.name, "content": f.content} for f in body.files]
        entrypoint = body.entrypoint or files[0]["name"]
        total = sum(len(f["content"]) for f in files)
        if total > MAX_TOTAL_SOURCE_BYTES:
            raise HTTPException(400, "el total de los archivos excede el límite permitido")
        return files, entrypoint
    return [{"name": default_name, "content": body.code}], default_name


async def _run_one(files, entrypoint, language, timeout, code_hash):
    async with _semaphore:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None, run_sandboxed, files, entrypoint, language, timeout
        )


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post(
    "/execute",
    dependencies=[Depends(verify_api_key), Depends(check_rate_limit)],
)
async def execute(body: ExecuteRequest, request: Request):
    if body.language not in ALLOWED_LANGUAGES:
        raise HTTPException(400, f"lenguaje no soportado: {body.language}")

    timeout = min(body.timeout, MAX_TIMEOUT_SECONDS)  # mejora 17: tope duro del servidor
    files, entrypoint = _resolve_files(body)
    code_hash = hashlib.sha256("".join(f["content"] for f in files).encode()).hexdigest()[:12]

    try:
        result = await _run_one(files, entrypoint, body.language, timeout, code_hash)
    except RejectedCode as e:
        logger.info("rechazado lang=%s hash=%s razon=%s", body.language, code_hash, e)
        raise HTTPException(400, f"código rechazado por el prefiltro: {e}")

    # Mejora 20: log estructurado sin el código fuente completo (solo un hash)
    logger.info(
        "ejecucion lang=%s hash=%s archivos=%d ms=%.1f timeout=%s rc=%s",
        body.language, code_hash, len(files), result["elapsed_ms"], result["timed_out"], result["returncode"],
    )
    return result


@app.post(
    "/execute-batch",
    dependencies=[Depends(verify_api_key), Depends(check_rate_limit)],
)
async def execute_batch(body: BatchRequest):
    """Corre varios snippets independientes en una sola llamada. Cada uno
    pasa por el mismo semáforo de concurrencia que /execute -- un batch
    grande no se salta el límite de ejecuciones simultáneas del servidor."""
    if not body.jobs:
        raise HTTPException(400, "el lote no tiene trabajos")
    if len(body.jobs) > MAX_BATCH_JOBS:
        raise HTTPException(400, f"máximo {MAX_BATCH_JOBS} trabajos por lote")
    for job in body.jobs:
        if job.language not in ALLOWED_LANGUAGES:
            raise HTTPException(400, f"lenguaje no soportado: {job.language}")

    async def run_job(job: BatchJob):
        name = _DEFAULT_NAME[job.language]
        files = [{"name": name, "content": job.code}]
        timeout = min(job.timeout, MAX_TIMEOUT_SECONDS)
        code_hash = hashlib.sha256(job.code.encode()).hexdigest()[:12]
        try:
            result = await _run_one(files, name, job.language, timeout, code_hash)
            logger.info(
                "batch-item lang=%s hash=%s ms=%.1f timeout=%s rc=%s",
                job.language, code_hash, result["elapsed_ms"], result["timed_out"], result["returncode"],
            )
            return result
        except RejectedCode as e:
            logger.info("batch-item rechazado lang=%s hash=%s razon=%s", job.language, code_hash, e)
            return {"error": f"código rechazado por el prefiltro: {e}"}

    results = await asyncio.gather(*(run_job(j) for j in body.jobs))
    return {"results": results}
