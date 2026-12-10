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
from urllib.parse import parse_qs, quote, urljoin, urlparse

import feedparser
from bs4 import BeautifulSoup
from jinja2 import Environment, FileSystemLoader

RAIZ = Path(__file__).resolve().parent
ARCHIVO_FUENTES = RAIZ / "fuentes.json"
ARCHIVO_CATEGORIAS = RAIZ / "categorias.json"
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

TIPOS = {"video": "Vídeo", "noticia": "Noticia", "blog": "Blog oficial"}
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


def _imagen_entrada(entrada) -> str | None:
    """Miniatura que trae el RSS, si la hay y es https."""
    for clave in ("media_thumbnail", "media_content"):
        for medio in entrada.get(clave) or []:
            url = medio.get("url")
            tipo = medio.get("type", "image")
            if url and urlparse(url).scheme == "https" and tipo.startswith("image"):
                return url
    return None


def id_youtube(enlace: str) -> str | None:
    partes = urlparse(enlace)
    if partes.netloc.endswith("youtube.com"):
        if partes.path == "/watch":
            valor = parse_qs(partes.query).get("v", [None])[0]
        elif partes.path.startswith("/shorts/"):
            valor = partes.path.split("/")[2]
        else:
            valor = None
    elif partes.netloc == "youtu.be":
        valor = partes.path.lstrip("/")
    else:
        valor = None
    if valor and re.fullmatch(r"[A-Za-z0-9_-]{6,20}", valor):
        return valor
    return None


def es_short(elemento: dict) -> bool:
    """Los Shorts de YouTube (vídeos cortos) no se muestran."""
    ruta = urlparse(elemento.get("enlace", "")).path
    return ruta.startswith("/shorts/") or "#shorts" in elemento.get("titulo", "").lower()


def miniatura(elemento: dict) -> str | None:
    vid = id_youtube(elemento.get("enlace", ""))
    if vid:
        return f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
    imagen = elemento.get("imagen")
    if imagen and urlparse(imagen).scheme == "https":
        return imagen
    return None


# ---------- categorías ----------

def compilar_categorias(categorias: list[dict]) -> list[dict]:
    """Convierte las palabras de cada categoría en una búsqueda.

    Las palabras se buscan enteras y sin distinguir mayúsculas.
    Un asterisco al final (\"hacker*\") acepta cualquier terminación.
    """
    compiladas = []
    for c in categorias:
        if not re.fullmatch(r"[a-z0-9-]{1,30}", str(c.get("id", ""))) or c.get("id") == "otros":
            print(f"AVISO: categoría con id no válido: {c.get('id')!r}", file=sys.stderr)
            continue
        trozos = [re.escape(p).replace(r"\*", r"\w*") for p in c.get("palabras", [])]
        patron = re.compile(r"(?<!\w)(" + "|".join(trozos) + r")(?!\w)", re.IGNORECASE) if trozos else None
        compiladas.append({"id": c["id"], "nombre": c["nombre"],
                           "fuentes": set(c.get("fuentes", [])), "patron": patron})
    return compiladas


def clasificar(elemento: dict, categorias: list[dict]) -> list[str]:
    """Devuelve los ids de las categorías del elemento (mirando el título)."""
    ids = []
    for c in categorias:
        if elemento.get("fuente") in c["fuentes"] or (
                c["patron"] and c["patron"].search(elemento.get("titulo", ""))):
            ids.append(c["id"])
    return ids or ["otros"]


# ---------- lectura de fuentes ----------

def _fecha_entrada(entrada) -> str | None:
    hora = entrada.get("published_parsed") or entrada.get("updated_parsed")
    if not hora:
        return None
    return datetime(*hora[:6], tzinfo=timezone.utc).isoformat()


def _vistas_entrada(entrada) -> int | None:
    """Visualizaciones que publica YouTube en su RSS (otras fuentes no las dan)."""
    valor = (entrada.get("media_statistics") or {}).get("views")
    if isinstance(valor, str) and valor.isdigit():
        return int(valor)
    return None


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
            "imagen": _imagen_entrada(entrada),
            "vistas": _vistas_entrada(entrada),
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
        if e["enlace"] in conocidos or es_short(e):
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

    # Se recuerda todo lo que hay ahora en la fuente y, después, lo anterior.
    todos = list(dict.fromkeys(e["enlace"] for e in elementos))
    actuales = set(todos)
    lista = todos + [x for x in (ya_vistos or []) if x not in actuales]
    vistos[fuente["nombre"]] = lista[:max(MAX_VISTOS_POR_FUENTE, len(todos))]
    return nuevos


def actualizar_vistas(guardados: list[dict], leidos: list[dict]) -> None:
    """Pone al día las visualizaciones de lo que ya estaba guardado."""
    por_enlace = {e["enlace"]: e["vistas"] for e in leidos if e.get("vistas") is not None}
    for e in guardados:
        if e["enlace"] in por_enlace:
            e["vistas"] = por_enlace[e["enlace"]]


def top_videos(elementos: list[dict], cantidad: int = 10) -> list[dict]:
    """Los vídeos más vistos de la última semana guardada."""
    if not elementos:
        return []
    ultima = max(e["semana"] for e in elementos)
    videos = [e for e in elementos if e["semana"] == ultima and e["tipo"] == "video"
              and isinstance(e.get("vistas"), int)]
    videos.sort(key=lambda e: e["vistas"], reverse=True)
    return videos[:cantidad]


def vistas_texto(n: int) -> str:
    return f"{n:,}".replace(",", ".") + (" vista" if n == 1 else " vistas")


# ---------- web ----------

def url_traduccion(enlace: str) -> str:
    """Abre el artículo con el traductor de Google (inglés a español)."""
    return "https://translate.google.com/translate?sl=en&tl=es&u=" + quote(enlace, safe="")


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
        resultado.append({"fecha": semana, "titulo": f"Semana del {fecha_larga(semana)}",
                          "total": len(semanas[semana]), "grupos": grupos})
    return resultado


def _filtros(elementos: list[dict], compiladas: list[dict]) -> list[dict]:
    filtros = [{"id": c["id"], "nombre": c["nombre"],
                "total": sum(c["id"] in e["categorias"] for e in elementos)}
               for c in compiladas]
    otros = sum("otros" in e["categorias"] for e in elementos)
    if otros:
        filtros.append({"id": "otros", "nombre": "Otros", "total": otros})
    return filtros


def generar_web(elementos: list[dict], destino: Path | None = None,
                categorias: list[dict] | None = None) -> Path:
    """Genera la web: esta semana, una página por semana, archivo, favoritos y datos del buscador."""
    destino = destino or CARPETA_WEB
    if categorias is None:
        categorias = _leer_json(ARCHIVO_CATEGORIAS, [])
    compiladas = compilar_categorias(categorias)

    preparados = []
    for e in elementos:
        if not enlace_seguro(e.get("enlace")) or es_short(e):
            continue
        traduccion = url_traduccion(e["enlace"]) if e.get("idioma") == "en" and e.get("tipo") != "video" else None
        preparados.append(dict(e, categorias=clasificar(e, compiladas), miniatura=miniatura(e),
                               traduccion=traduccion))

    nombres = {c["id"]: c["nombre"] for c in compiladas}
    nombres["otros"] = "Otros"
    semanas = agrupar(preparados)

    entorno = Environment(loader=FileSystemLoader(CARPETA_PLANTILLAS), autoescape=True)
    entorno.filters["fecha_larga"] = fecha_larga
    entorno.filters["vistas_texto"] = vistas_texto
    plantilla = entorno.get_template("index.html.j2")
    comun = {"idiomas": IDIOMAS, "nombres": nombres}

    def escribir(ruta: Path, **contexto) -> None:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(plantilla.render(**comun, **contexto), encoding="utf-8")

    destino.mkdir(parents=True, exist_ok=True)
    (destino / ".nojekyll").write_text("", encoding="utf-8")
    for estatico in ("estilos.css", "app.js"):
        (destino / estatico).write_text((CARPETA_PLANTILLAS / estatico).read_text(encoding="utf-8"),
                                        encoding="utf-8")

    # Portada: solo la última semana, con el Top 10.
    ultima = semanas[:1]
    de_la_ultima = [e for e in preparados if ultima and e["semana"] == ultima[0]["fecha"]]
    escribir(destino / "index.html", pagina="inicio", raiz="", titulo_pagina="Esta semana",
             semanas=ultima, filtros=_filtros(de_la_ultima, compiladas), total=len(de_la_ultima),
             top=top_videos(preparados))

    # Una página por semana, para el archivo.
    for semana in semanas:
        de_esta = [e for e in preparados if e["semana"] == semana["fecha"]]
        escribir(destino / "semanas" / f"{semana['fecha']}.html", pagina="semana", raiz="../",
                 titulo_pagina=semana["titulo"], semanas=[semana],
                 filtros=_filtros(de_esta, compiladas), total=len(de_esta), top=[])

    escribir(destino / "archivo.html", pagina="archivo", raiz="", titulo_pagina="Archivo",
             archivo=semanas, semanas=[], filtros=[], total=0, top=[])
    escribir(destino / "favoritos.html", pagina="favoritos", raiz="", titulo_pagina="Favoritos",
             semanas=[], filtros=[], total=0, top=[])

    # Datos para el buscador (solo lo necesario).
    busqueda = [{"titulo": e["titulo"], "enlace": e["enlace"], "descripcion": e.get("descripcion", ""),
                 "fuente": e["fuente"], "idioma": e["idioma"], "tipo": e["tipo"],
                 "semana_texto": f"Semana del {fecha_larga(e['semana'])}"}
                for e in sorted(preparados, key=lambda e: (e["semana"], e["fecha"] or ""), reverse=True)]
    (destino / "datos.json").write_text(json.dumps(busqueda, ensure_ascii=False), encoding="utf-8")
    return destino / "index.html"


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
        actualizar_vistas(elementos, leidos)
        guardados = {e["enlace"] for e in elementos}
        nuevos = [e for e in seleccionar_nuevos(leidos, fuente, vistos, hoy)
                  if e["enlace"] not in guardados]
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
