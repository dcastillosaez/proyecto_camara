"""Contrato mecanico del refactor a modulos ES (Fase 28, OPS-01/OPS-02/OPS-03).

No hay framework de test JS en el repo (sin package.json). Este fichero cubre solo las
propiedades mecanicas verificables desde Python: ficheros locked por 28-CONTEXT.md, limite de
300 lineas, ausencia de logica inline en index.html, y el tipo MIME real servido por la app
ASGI. La paridad funcional completa (video, PTZ, zonas, grabaciones, etc.) es un checklist
manual firmado en el SUMMARY de la puerta de fase (28-09-PLAN.md), igual que 27-10.

La Fase 30 anade al contrato los modulos de la linea temporal (views/timeline*.js) y el
centro de alertas (components/alertCenter.js): mismo limite de 300 lineas, misma exigencia
de existir en disco.

La Fase 31 anade el conmutador de vistas (nav.js) y los cinco modulos de la vista de
analitica (views/analytics*.js) al mismo contrato mecanico. Ademas incorpora una comprobacion
que no es mecanica sino de politica: la prohibicion de agregar en el navegador (OPS-14/D-07).
No hay framework de test JS que ejecute esos modulos, asi que se verifica por `grep` sobre el
codigo fuente — igual de auditable, sin depender de instalar nada nuevo — buscando las llamadas
que resolverian en cliente un dato que el servidor de 31-04/31-05 ya entrega calculado
(porcentaje de variacion, hora pico, orden del ranking, orden de zonas).

La mayoria de estos tests estan en rojo hasta que 28-08-PLAN.md termina la fase: es el estado
esperado mientras 28-02..28-07 van creando los modulos uno a uno.
"""
import re
from pathlib import Path

from starlette.testclient import TestClient

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
LINE_LIMIT = 300

LOCKED_CSS = ["base.css", "layout.css", "components.css"]

LOCKED_JS = [
    "app.js",
    "api.js",
    "websocket.js",
    "views/dashboard.js",
    "views/dashboard-ptz.js",
    "views/dashboard-events.js",
    "views/dashboard-observability.js",
    "components/videoCanvas.js",
    "components/zoneEditor.js",
    "components/eventCard.js",
    "components/detectionClasses.js",
    "components/personGallery.js",
    # Fase 30: linea temporal y centro de alertas entran en el mismo contrato mecanico.
    "views/timeline.js",
    "views/timeline-row.js",
    "views/timeline-virtualize.js",
    "views/timeline-filters.js",
    "components/alertCenter.js",
    "components/markPerson.js",
    # Fase 31: conmutador de vistas y modulos de la vista de analitica.
    "nav.js",
    "views/analytics.js",
    "views/analytics-charts.js",
    "views/analytics-range.js",
    "views/analytics-ranking.js",
    "views/analytics-export.js",
    # Fase 32: vistas Camara y Ajustes.
    "views/camera.js",
    "views/camera-quick.js",
    "views/settings.js",
    "views/settings-section.js",
    "views/settings-field.js",
    "views/settings-save.js",
    # Fase 33: editores visuales de zonas/lineas/reglas
    "components/lineEditor.js",
    "views/rules-form.js",
    "views/rules-editor.js",
    # Fase 36: selector/mosaico multi-camara y CRUD de camaras
    "components/activeCamera.js",
    "views/camera-mosaic.js",
    "views/cameras-crud.js",
]


def TEST_css_modules_exist():
    missing = [n for n in LOCKED_CSS if not (FRONTEND / "css" / n).is_file()]
    assert not missing, f"faltan CSS locked por 28-CONTEXT.md: {missing}"


def TEST_js_modules_exist():
    missing = [rel for rel in LOCKED_JS if not (FRONTEND / "js" / rel).is_file()]
    assert not missing, f"faltan modulos JS locked por 28-CONTEXT.md: {missing}"


def TEST_line_limit():
    offenders = []
    paths = list((FRONTEND / "js").rglob("*.js")) + list((FRONTEND / "css").glob("*.css"))
    for path in paths:
        n = len(path.read_text(encoding="utf-8").splitlines())
        if n > LINE_LIMIT:
            offenders.append(f"{path.relative_to(FRONTEND)}: {n} lineas")
    assert not offenders, f"modulos por encima de {LINE_LIMIT} lineas: {offenders}"


def TEST_no_inline_logic():
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert re.search(r"<style[\s>]", html) is None, "sigue habiendo un <style> inline en index.html"
    for tag in re.findall(r"<script\b[^>]*>", html):
        assert "src=" in tag, f"<script> inline sin src encontrado en index.html: {tag}"


def TEST_app_entry_point_is_real():
    app_js = FRONTEND / "js" / "app.js"
    content = app_js.read_text(encoding="utf-8")
    assert len(content.splitlines()) > 10, "frontend/js/app.js sigue pareciendo el stub de 2 lineas"
    assert "DOMContentLoaded" in content, "app.js debe orquestar el arranque en DOMContentLoaded"
    stub = FRONTEND / "app.js"
    assert not stub.exists(), "frontend/app.js (stub v1.2) debe eliminarse, no quedar huerfano junto al real"


def TEST_static_js_mime_type():
    from backend.main import app
    client = TestClient(app)
    res = client.get("/static/js/app.js")
    assert res.status_code == 200
    assert "javascript" in res.headers["content-type"]


def TEST_static_css_served():
    from backend.main import app
    client = TestClient(app)
    res = client.get("/static/css/base.css")
    assert res.status_code == 200
    assert "css" in res.headers["content-type"]


def TEST_root_serves_index_html():
    from backend.main import app
    client = TestClient(app)
    res = client.get("/")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]


ANALYTICS_JS = [
    "nav.js",
    "views/analytics.js",
    "views/analytics-charts.js",
    "views/analytics-range.js",
    "views/analytics-ranking.js",
    "views/analytics-export.js",
]

# OPS-14 / D-07: las agregaciones se calculan en la base de datos, no en el navegador.
# El porcentaje de variacion, la hora pico, el orden del ranking y el orden de las zonas
# llegan ya resueltos del servidor; en el cliente solo se permite aritmetica de FORMATO
# (separador de millares, simbolo de porcentaje, padStart de horas).
_FORBIDDEN = re.compile(r"\.reduce\(|\.sort\(|\.filter\(|Math\.max\(|Math\.min\(")


def TEST_analytics_no_client_aggregation():
    offenders = []
    for rel in ANALYTICS_JS:
        path = FRONTEND / "js" / rel
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if _FORBIDDEN.search(line):
                offenders.append(f"{rel}:{i}: {line.strip()}")
    assert not offenders, (
        "OPS-14: agregacion en el navegador. Estos datos los resuelve el servidor "
        "(ver 31-05: peak_index, chart, has_previous, truncated):\n" + "\n".join(offenders))


# ─── DIR-04: los sondeos pasan por poll() (pestaña visible, vista activa, 429) ──
def TEST_api_polling_goes_through_poll_helper():
    import re
    from pathlib import Path

    offenders = []
    for path in sorted(Path("frontend/js").rglob("*.js")):
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            m = re.search(r"setInterval\((\w+)", line)
            if m and m.group(1) not in {"tickClock", "tickCameraFooter"}:   # relojes, sin red
                offenders.append(f"{path}:{lineno} {line.strip()}")
    assert not offenders, "sondeos con setInterval en vez de poll():\n" + "\n".join(offenders)


def TEST_rtsp_card_requests_config_once():
    from pathlib import Path

    src = Path("frontend/js/views/camera.js").read_text(encoding="utf-8")
    assert "_rtspUrlLoaded ? Promise.resolve(null) : getConfig()" in src
    assert "poll(loadRtspCard, 5000, { view: 'camara' })" in src


def TEST_poll_helper_backs_off_on_429():
    from pathlib import Path

    src = Path("frontend/js/poll.js").read_text(encoding="utf-8")
    assert "res.status === 429" in src and "BACKOFF_MAX_MS" in src
    assert "document.visibilityState" in src


def TEST_config_get_is_shared_per_page():
    """DIR-04: una sola peticion GET /api/v2/config por pagina (api.js:getConfig)."""
    import re
    from pathlib import Path

    gets = []
    for path in sorted(Path("frontend/js").rglob("*.js")):
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if re.search(r"fetch\('/api/v2/config'\)", line):
                gets.append(f"{path.as_posix()}:{lineno}")
    assert len(gets) == 1 and gets[0].startswith("frontend/js/api.js:"), gets
