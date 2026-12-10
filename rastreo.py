"""Rastreo semanal de novedades sobre herramientas de IA.

Lee las fuentes de fuentes.json, se queda con lo nuevo, lo guarda en
datos/ y genera la web en docs/.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import feedparser
from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader

RAIZ = Path(__file__).resolve().parent
ARCHIVO_FUENTES = RAIZ / "fuentes.json"
ARCHIVO_ELEMENTOS = RAIZ / "datos" / "elementos.json"
ARCHIVO_VISTOS = RAIZ / "datos" / "vistos.json"
CARPETA_WEB = RAIZ / "docs"
CARPETA_PLANTILLAS = RAIZ / "plantillas"

AGENTE = "biblioteca-ia-bot/1.0"
TIEMPO_MAXIMO = 30  # segundos por descarga
TAMANO_MAXIMO = 5 * 1024 * 1024  # 5 MB por descarga
DIAS_VENTANA = 8  # se aceptan publicaciones de los últimos 8 días
MAX_DESCRIPCION = 280
MAX_VISTOS_POR_FUENTE = 500
PRIMERA_VEZ_SIN_FECHA = 3  # fuentes sin fecha: cuántas se muestran la primera vez

TIPOS = {"video": "Vídeos", "noticia": "Noticias", "blog": "Blogs oficiales"}
IDIOMAS = {"es": "Español", "en": "Inglés"}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]

PALABRAS_IA = re.compile(
    r"\b(IA|AI|inteligencia artificial|artificial intelligence|"
    r"ChatGPT|GPT[-\s]?\d*|OpenAI|Claude|Anthropic|Gemini|Copilot|LLMs?|"
    r"Midjourney|DeepSeek|Grok|machine learning|aprendizaje autom[aá]tico)\b",
    re.IGNORECASE,
)


# ---------- utilidades ----------

def enlace_seguro(url: str | None) -> bool:
    """Solo se aceptan enlaces http o https con dominio."""
    if not url or not isinstance(url, str):
        return False
    partes = urlparse(url)
    return partes.scheme in ("http", "https") and bool(partes.netloc)


def limpiar_texto(texto: str | None, maximo: int = MAX_DESCRIPCION) -> str:
    """Quita el HTML, junta espacios y recorta a `maximo` caracteres."""
    if not texto:
        return ""
    plano = BeautifulSoup(texto, "html.parser").get_text(" ", strip=True)
    plano = re.sub(r"\s+", " ", plano).strip()
    if len(plano) > maximo:
        plano = plano[: maximo - 1].rstrip() + "…"
    return plano


def es_de_ia(*textos: str) -> bool:
    return any(PALABRAS_IA.search(t or "") for t in textos)


def fecha_larga(iso: str) -> str:
    d = date.fromisoformat(iso[:10])
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


def descargar(url: str) -> bytes:
    if urlparse(url).scheme != "https":
        raise ValueError("solo se permiten direcciones https")
    peticion = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(peticion, timeout=TIEMPO_MAXIMO) as respuesta:
        contenido = respuesta.read(TAMANO_MAXIMO + 1)
    if len(contenido) > TAMANO_MAXIMO:
        raise ValueError("la respuesta es demasiado grande")
    return contenido


# ---------- lectura de fuentes ----------

def _fecha_entrada(entrada) -> str | None:
    hora = entrada.get("published_parsed") or entrada.get("updated_parsed")
    if not hora:
        return None
    return datetime(*hora[:6], tzinfo=timezone.utc).isoformat()


def leer_rss(contenido: bytes, fuente: dict) -> list[dict]:
    canal = feedparser.parse(contenido)
    elementos = []
    for entrada in canal.entries:
        enlace = entrada.get("link")
        titulo = limpiar_texto(entrada.get("title"), maximo=200)
        if not enlace_seguro(enlace) or not titulo:
            continue
        elementos.append({
            "fuente": fuente["nombre"],
            "tipo": fuente["tipo"],
            "idioma": fuente["idioma"],
            "titulo": titulo,
            "enlace": enlace,
            "descripcion": limpiar_texto(entrada.get("summary")),
            "fecha": _fecha_entrada(entrada),
        })
    return elementos


def leer_anthropic(contenido: bytes, fuente: dict) -> list[dict]:
    """Lee la página de noticias de Anthropic (no tiene RSS).

    Cada noticia es un enlace a /news/<algo> que contiene un título (h2-h4).
    Los enlaces sin título son categorías y se ignoran. La página no da
    fechas, así que la fecha será la del día en que se vea por primera vez.
    """
    sopa = BeautifulSoup(contenido, "html.parser")
    elementos, vistos = [], set()
    for a in sopa.select('a[href^="/news/"]'):
        titulo_tag = a.find(["h2", "h3", "h4"])
        if not titulo_tag:
            continue
        enlace = urljoin(fuente["url"], a["href"])
        if enlace in vistos or not enlace_seguro(enlace):
            continue
        vistos.add(enlace)
        parrafo = a.find("p")
        elementos.append({
            "fuente": fuente["nombre"],
            "tipo": fuente["tipo"],
            "idioma": fuente["idioma"],
            "titulo": limpiar_texto(titulo_tag.get_text(" "), maximo=200),
            "enlace": enlace,
            "descripcion": limpiar_texto(parrafo.get_text(" ")) if parrafo else "",
            "fecha": None,
        })
    return elementos


LECTORES = {"rss": leer_rss, "anthropic": leer_anthropic}


# ---------- selección ----------

def seleccionar_nuevos(elementos: list[dict], fuente: dict, vistos: dict,
                       hoy: date) -> list[dict]:
    """Devuelve lo nuevo de una fuente y actualiza `vistos`."""
    ya_vistos = vistos.get(fuente["nombre"])
    primera_vez = ya_vistos is None
    conocidos = set(ya_vistos or [])
    limite = hoy - timedelta(days=DIAS_VENTANA)

    nuevos = []
    for e in elementos:
        if e["enlace"] in conocidos:
            continue
        if fuente.get("filtrar") and not es_de_ia(e["titulo"], e["descripcion"]):
            continue
        if e["fecha"] and date.fromisoformat(e["fecha"][:10]) < limite:
            continue
        nuevos.append(e)

    sin_fecha = [e for e in nuevos if not e["fecha"]]
    if primera_vez and sin_fecha:
        sobran = {e["enlace"] for e in sin_fecha[PRIMERA_VEZ_SIN_FECHA:]}
        nuevos = [e for e in nuevos if e["enlace"] not in sobran]

    todos = [e["enlace"] for e in elementos]
    lista = (ya_vistos or []) + [x for x in todos if x not in conocidos]
    vistos[fuente["nombre"]] = lista[-MAX_VISTOS_POR_FUENTE:]
    return nuevos


# ---------- web ----------

def agrupar(elementos: list[dict]) -> list[dict]:
    """Agrupa por semana (más reciente primero) y, dentro, por tipo."""
    semanas: dict[str, list[dict]] = {}
    for e in elementos:
        semanas.setdefault(e["semana"], []).append(e)
    resultado = []
    for semana in sorted(semanas, reverse=True):
        grupos = []
        for tipo, nombre in TIPOS.items():
            del_tipo = [e for e in semanas[semana] if e["tipo"] == tipo]
            del_tipo.sort(key=lambda e: e["fecha"] or e["semana"], reverse=True)
            if del_tipo:
                grupos.append({"nombre": nombre, "elementos": del_tipo})
        resultado.append({"titulo": f"Semana del {fecha_larga(semana)}", "grupos": grupos})
    return resultado


def generar_web(elementos: list[dict], destino: Path | None = None) -> Path:
    destino = destino or CARPETA_WEB
    entorno = Environment(loader=FileSystemLoader(CARPETA_PLANTILLAS), autoescape=True)
    entorno.filters["fecha_larga"] = fecha_larga
    plantilla = entorno.get_template("index.html.j2")
    seguros = [e for e in elementos if enlace_seguro(e.get("enlace"))]
    html = plantilla.render(semanas=agrupar(seguros), idiomas=IDIOMAS)
    destino.mkdir(parents=True, exist_ok=True)
    (destino / ".nojekyll").write_text("", encoding="utf-8")
    salida = destino / "index.html"
    salida.write_text(html, encoding="utf-8")
    return salida


# ---------- programa ----------

def _leer_json(ruta: Path, por_defecto):
    if not ruta.exists():
        return por_defecto
    return json.loads(ruta.read_text(encoding="utf-8"))


def _guardar_json(ruta: Path, datos) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(hoy: date | None = None) -> int:
    hoy = hoy or datetime.now(timezone.utc).date()
    fuentes = _leer_json(ARCHIVO_FUENTES, [])
    elementos = _leer_json(ARCHIVO_ELEMENTOS, [])
    vistos = _leer_json(ARCHIVO_VISTOS, {})

    fallos = 0
    nuevos_total = 0
    for fuente in fuentes:
        lector = LECTORES.get(fuente.get("formato"))
        if not lector:
            print(f"AVISO: formato desconocido en {fuente.get('nombre')}", file=sys.stderr)
            fallos += 1
            continue
        try:
            leidos = lector(descargar(fuente["url"]), fuente)
        except Exception as error:  # una fuente caída no para las demás
            print(f"AVISO: no se pudo leer {fuente['nombre']}: {type(error).__name__}",
                  file=sys.stderr)
            fallos += 1
            continue
        nuevos = seleccionar_nuevos(leidos, fuente, vistos, hoy)
        for e in nuevos:
            e["semana"] = hoy.isoformat()
        elementos.extend(nuevos)
        nuevos_total += len(nuevos)
        print(f"{fuente['nombre']}: {len(leidos)} leídos, {len(nuevos)} nuevos")

    _guardar_json(ARCHIVO_ELEMENTOS, elementos)
    _guardar_json(ARCHIVO_VISTOS, vistos)
    generar_web(elementos)
    print(f"Total nuevos esta semana: {nuevos_total}")

    if fuentes and fallos == len(fuentes):
        print("ERROR: no se pudo leer ninguna fuente", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
