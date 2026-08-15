# Espejo

Sandbox de ejecución de código. `backend/` corre el motor real (subprocess
aislado con rlimits). `frontend/` es la interfaz web, instalable como PWA.

## 1. Desplegar el backend (Render)

1. Sube la carpeta `backend/` a un repo de GitHub (puede ser el mismo repo,
   en una subcarpeta, o uno separado).
2. En Render: **New → Blueprint**, apunta al repo. Detecta `render.yaml`
   automáticamente (`type: web`, `runtime: docker`).
3. Antes de desplegar, define la variable de entorno `ESPEJO_API_KEY` con
   una clave tuya (cualquier string largo). Si la dejas vacía, la API queda
   sin autenticación — solo recomendable mientras pruebas.
4. Deploy. La primera build tarda unos minutos (instala Node + Python).
5. Verifica: `https://tu-servicio.onrender.com/health` debe responder
   `{"status":"ok"}`.

Nota sobre el plan gratuito de Render: el contenedor se duerme tras
inactividad y la primera petición después de dormir tarda ~30-50s en
despertar (arranque en frío) — igual que en tu scanner de URLs.

## 2. Desplegar el frontend (estático)

1. Sube la carpeta `frontend/` a GitHub Pages, Netlify o Render (static
   site con `render.yaml` propio si quieres blueprint también).
2. Abre el sitio, ve a "Backend Python" y pega la URL de Render del paso 1
   (ej. `https://espejo-api.onrender.com`) y tu `ESPEJO_API_KEY` si la
   configuraste.
3. JavaScript sigue corriendo 100% local (Web Worker) — no necesita
   backend ni red.

## 3. Instalar como PWA

Desde Chrome Android: menú (⋮) → "Instalar app" o "Agregar a pantalla de
inicio". El manifest y el service worker ya están incluidos en
`frontend/`.

## API del backend

`POST /execute` — un archivo:
```json
{"language": "python", "code": "print(2+2)"}
```

`POST /execute` — multi-archivo (main + módulos que se importan entre sí):
```json
{
  "language": "python",
  "files": [
    {"name": "main.py", "content": "from helper import saluda\nprint(saluda('Tarek'))"},
    {"name": "helper.py", "content": "def saluda(n):\n    return f'Hola, {n}'"}
  ],
  "entrypoint": "main.py"
}
```
Máximo 8 archivos, 200 KB en total. En JS, `require('./helper')` funciona
igual; solo se bloquean módulos peligrosos por nombre (`fs`, `child_process`,
`net`, etc.), no `require()` en sí.

`POST /execute-batch` — varios snippets independientes en una llamada:
```json
{"jobs": [
  {"code": "print(1)", "language": "python"},
  {"code": "console.log(2)", "language": "javascript"}
]}
```
Máximo 10 trabajos por lote. Cada uno respeta el mismo semáforo de
concurrencia que `/execute` — un lote grande no se salta el límite de
ejecuciones simultáneas del servidor.

## Frontend: tres modos

- **JavaScript** — Web Worker local, gratis, sin red. Soporta multi-archivo
  con un `require()` local propio (solo resuelve archivos que tú agregaste
  con "+ archivo", bloquea módulos de Node reales como `fs`).
- **Python** — llama al backend real, con o sin multi-archivo.
- **HTML** — se renderiza en un `<iframe sandbox="allow-scripts allow-modals">`
  aislado de la página, sin acceso a red autenticada ni cookies. No ejecuta
  código ni captura stdout — es una vista previa visual, no un lenguaje del
  motor.

## Motor: 20 mejoras sobre la versión inicial

1. Directorio temporal exclusivo por ejecución
2. Nombre de archivo aleatorio (uuid4)
3. Límite de CPU real (`RLIMIT_CPU`)
4. Límite de memoria en Python (`RLIMIT_AS`)
5. Límite de procesos hijos — anti fork-bomb (`RLIMIT_NPROC`)
6. Límite de tamaño de archivo escribible (`RLIMIT_FSIZE`)
7. Límite de descriptores abiertos (`RLIMIT_NOFILE`)
8. Kill por grupo de procesos completo al vencer el timeout, no solo el padre
9. Entorno (env) mínimo — no hereda variables del servidor
10. `python3 -I -S` — modo aislado, ignora `PYTHONPATH`/site
11. Prefiltro estático: AST en Python (bloquea `os`, `subprocess`, `socket`,
    `eval`, etc.), patrones de texto en JS (`require`, `child_process`, `fs`)
12. Límite de tamaño del código fuente de entrada (50 KB)
13. Truncado de salida (64 KB máx, nunca más)
14. Usuario de sistema sin privilegios — el proceso de la API nunca es root
15. Directorio con permisos restringidos + limpieza garantizada (`finally`)
16. Semáforo de concurrencia — máximo N ejecuciones simultáneas
17. Tope duro de timeout del servidor (el cliente no puede pedir más)
18. Autenticación por API key (`X-API-Key`)
19. Rate limiting por IP (ventana deslizante)
20. Logging estructurado sin exponer el código fuente completo (solo hash)

Límite conocido: esto es aislamiento a nivel de proceso (rlimits + usuario
sin privilegios), no un contenedor Docker nuevo por cada ejecución. Para
aislamiento de kernel completo (gVisor/Firecracker) se necesitaría
infraestructura con privilegios que el plan gratuito de Render no da.
