from datetime import date

import pytest

import rastreo

FUENTE_YT = {"nombre": "Canal", "tipo": "video", "idioma": "es", "formato": "rss",
             "filtrar": False, "url": "https://www.youtube.com/feeds/videos.xml?channel_id=X"}
FUENTE_FILTRADA = dict(FUENTE_YT, nombre="General", tipo="noticia", filtrar=True)
FUENTE_ANTHROPIC = {"nombre": "Anthropic", "tipo": "blog", "idioma": "en", "formato": "anthropic",
                    "filtrar": False, "url": "https://www.anthropic.com/news"}

ATOM_YOUTUBE = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/">
  <title>Canal</title>
  <entry>
    <title>Probamos la nueva IA de v&#237;deo</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=nuevo"/>
    <published>2026-12-09T10:00:00+00:00</published>
    <media:group><media:description>Un repaso a la herramienta &lt;b&gt;nueva&lt;/b&gt;.</media:description></media:group>
  </entry>
  <entry>
    <title>Video antiguo</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=viejo"/>
    <published>2026-10-01T10:00:00+00:00</published>
  </entry>
  <entry>
    <title>Enlace peligroso</title>
    <link rel="alternate" href="javascript:alert(1)"/>
    <published>2026-12-09T10:00:00+00:00</published>
  </entry>
</feed>"""

HTML_ANTHROPIC = b"""<html><body>
  <a href="/news/announcements">Announcements</a>
  <a href="/news/claude-nuevo"><h3>Introducing a new Claude</h3><p>Today we release...</p></a>
  <a href="/news/claude-nuevo"><h3>Introducing a new Claude</h3></a>
  <a href="/news/dos"><h4>Second post</h4></a>
  <a href="/news/tres"><h2>Third post</h2></a>
  <a href="/news/cuatro"><h2>Fourth post</h2></a>
  <a href="/careers"><h3>Not news</h3></a>
</body></html>"""

HOY = date(2026, 12, 11)


def test_leer_rss_extrae_campos_y_descarta_enlaces_no_web():
    elementos = rastreo.leer_rss(ATOM_YOUTUBE, FUENTE_YT)
    assert [e["enlace"] for e in elementos] == [
        "https://www.youtube.com/watch?v=nuevo", "https://www.youtube.com/watch?v=viejo"]
    primero = elementos[0]
    assert primero["titulo"] == "Probamos la nueva IA de vídeo"
    assert primero["descripcion"] == "Un repaso a la herramienta nueva ."
    assert primero["fecha"].startswith("2026-12-09")
    assert primero["tipo"] == "video" and primero["idioma"] == "es"


def test_seleccion_descarta_antiguos_y_repetidos():
    elementos = rastreo.leer_rss(ATOM_YOUTUBE, FUENTE_YT)
    vistos = {}
    nuevos = rastreo.seleccionar_nuevos(elementos, FUENTE_YT, vistos, HOY)
    assert [e["enlace"] for e in nuevos] == ["https://www.youtube.com/watch?v=nuevo"]
    # la semana siguiente, lo mismo ya no es nuevo
    assert rastreo.seleccionar_nuevos(elementos, FUENTE_YT, vistos, HOY) == []


def test_filtro_por_palabras_clave():
    assert rastreo.es_de_ia("Probamos ChatGPT")
    assert rastreo.es_de_ia("Novedades de la inteligencia artificial")
    assert rastreo.es_de_ia("", "Un vídeo sobre IA")
    assert not rastreo.es_de_ia("Curso de Python desde cero")
    assert not rastreo.es_de_ia("Diario de viaje a Asia")  # 'ia' dentro de palabra no cuenta


def test_fuente_filtrada_solo_deja_lo_de_ia():
    elementos = [
        {"titulo": "Nuevo móvil plegable", "descripcion": "", "enlace": "https://a.es/1",
         "fecha": "2026-12-10T00:00:00+00:00"},
        {"titulo": "Google lanza Gemini 4", "descripcion": "", "enlace": "https://a.es/2",
         "fecha": "2026-12-10T00:00:00+00:00"},
    ]
    nuevos = rastreo.seleccionar_nuevos(elementos, FUENTE_FILTRADA, {}, HOY)
    assert [e["enlace"] for e in nuevos] == ["https://a.es/2"]


def test_leer_anthropic_solo_noticias_con_titulo_sin_repetir():
    elementos = rastreo.leer_anthropic(HTML_ANTHROPIC, FUENTE_ANTHROPIC)
    assert [e["enlace"] for e in elementos] == [
        "https://www.anthropic.com/news/claude-nuevo",
        "https://www.anthropic.com/news/dos",
        "https://www.anthropic.com/news/tres",
        "https://www.anthropic.com/news/cuatro",
    ]
    assert elementos[0]["titulo"] == "Introducing a new Claude"
    assert elementos[0]["descripcion"] == "Today we release..."
    assert elementos[0]["fecha"] is None


def test_anthropic_primera_vez_solo_las_tres_primeras_y_luego_solo_nuevas():
    vistos = {}
    elementos = rastreo.leer_anthropic(HTML_ANTHROPIC, FUENTE_ANTHROPIC)
    primera = rastreo.seleccionar_nuevos(elementos, FUENTE_ANTHROPIC, vistos, HOY)
    assert len(primera) == 3
    assert len(vistos["Anthropic"]) == 4
    nueva = dict(elementos[0], enlace="https://www.anthropic.com/news/cinco")
    segunda = rastreo.seleccionar_nuevos([nueva] + elementos, FUENTE_ANTHROPIC, vistos, HOY)
    assert [e["enlace"] for e in segunda] == ["https://www.anthropic.com/news/cinco"]


def test_web_escapa_html_y_omite_enlaces_peligrosos(tmp_path):
    elementos = [
        {"fuente": "Canal", "tipo": "video", "idioma": "es", "titulo": "<script>alert(1)</script>",
         "enlace": "https://www.youtube.com/watch?v=a", "descripcion": "texto & más",
         "fecha": "2026-12-09T10:00:00+00:00", "semana": "2026-12-11"},
        {"fuente": "Malo", "tipo": "blog", "idioma": "en", "titulo": "Trampa",
         "enlace": "javascript:alert(1)", "descripcion": "", "fecha": None, "semana": "2026-12-11"},
    ]
    html = rastreo.generar_web(elementos, tmp_path).read_text(encoding="utf-8")
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html
    assert "javascript:" not in html
    assert "Semana del 11 de diciembre de 2026" in html
    assert "9 de diciembre de 2026" in html
    assert (tmp_path / ".nojekyll").exists()


def test_web_vacia_muestra_aviso(tmp_path):
    html = rastreo.generar_web([], tmp_path).read_text(encoding="utf-8")
    assert "Todavía no hay novedades" in html


def test_descargar_rechaza_http_sin_cifrar():
    with pytest.raises(ValueError):
        rastreo.descargar("http://ejemplo.com/rss")


def test_main_sigue_si_una_fuente_falla(tmp_path, monkeypatch):
    fuentes = [FUENTE_YT, dict(FUENTE_YT, nombre="Caido", url="https://caido.example/rss")]
    (tmp_path / "fuentes.json").write_text(__import__("json").dumps(fuentes), encoding="utf-8")
    monkeypatch.setattr(rastreo, "ARCHIVO_FUENTES", tmp_path / "fuentes.json")
    monkeypatch.setattr(rastreo, "ARCHIVO_ELEMENTOS", tmp_path / "datos" / "elementos.json")
    monkeypatch.setattr(rastreo, "ARCHIVO_VISTOS", tmp_path / "datos" / "vistos.json")
    monkeypatch.setattr(rastreo, "CARPETA_WEB", tmp_path / "docs")

    def falsa_descarga(url):
        if "caido" in url:
            raise OSError("sin conexión")
        return ATOM_YOUTUBE

    monkeypatch.setattr(rastreo, "descargar", falsa_descarga)
    assert rastreo.main(HOY) == 0
    datos = __import__("json").loads((tmp_path / "datos" / "elementos.json").read_text(encoding="utf-8"))
    assert len(datos) == 1 and datos[0]["semana"] == "2026-12-11"


CATEGORIAS = [
    {"id": "anthropic", "nombre": "Todo Anthropic", "fuentes": ["Anthropic"], "palabras": ["Claude"]},
    {"id": "ciberseguridad", "nombre": "Ciberseguridad e IA", "fuentes": [], "palabras": ["hacker*", "seguridad"]},
    {"id": "tutoriales", "nombre": "Tutoriales y guías", "fuentes": [], "palabras": ["how to", "guía*"]},
]


def test_clasificar_por_fuente_palabras_y_terminaciones():
    cats = rastreo.compilar_categorias(CATEGORIAS)
    assert rastreo.clasificar({"fuente": "Anthropic", "titulo": "Our new policy"}, cats) == ["anthropic"]
    assert rastreo.clasificar({"fuente": "X", "titulo": "Claude, los hackers y la seguridad"}, cats) == [
        "anthropic", "ciberseguridad"]
    assert rastreo.clasificar({"fuente": "X", "titulo": "How to use it: la Guía completa"}, cats) == ["tutoriales"]
    assert rastreo.clasificar({"fuente": "X", "titulo": "Nada que ver"}, cats) == ["otros"]
    # palabra dentro de otra no cuenta
    assert rastreo.clasificar({"fuente": "X", "titulo": "Claudette y la inseguridad"}, cats) == ["otros"]


def test_categoria_con_id_raro_se_ignora():
    cats = rastreo.compilar_categorias([{"id": "x\"><script>", "nombre": "Mala", "palabras": ["a"]}])
    assert cats == []


def test_miniaturas():
    assert rastreo.miniatura({"enlace": "https://www.youtube.com/watch?v=abc123XYZ_-"}) == \
        "https://i.ytimg.com/vi/abc123XYZ_-/hqdefault.jpg"
    assert rastreo.miniatura({"enlace": "https://www.youtube.com/shorts/abc123XYZ"}) == \
        "https://i.ytimg.com/vi/abc123XYZ/hqdefault.jpg"
    assert rastreo.miniatura({"enlace": "https://a.es/1", "imagen": "https://a.es/foto.jpg"}) == "https://a.es/foto.jpg"
    assert rastreo.miniatura({"enlace": "https://a.es/1", "imagen": "http://a.es/foto.jpg"}) is None
    assert rastreo.miniatura({"enlace": "https://a.es/1"}) is None


def test_web_con_filtros_y_tarjetas(tmp_path):
    elementos = [
        {"fuente": "Canal", "tipo": "video", "idioma": "es", "titulo": "Claude para hackers",
         "enlace": "https://www.youtube.com/watch?v=abc123", "descripcion": "", "fecha": None,
         "semana": "2026-12-11"},
        {"fuente": "Blog", "tipo": "blog", "idioma": "en", "titulo": "Otra cosa",
         "enlace": "https://a.es/1", "descripcion": "", "fecha": None, "semana": "2026-12-11"},
    ]
    html = rastreo.generar_web(elementos, tmp_path, CATEGORIAS).read_text(encoding="utf-8")
    assert 'id="f-anthropic"' in html and 'id="f-ciberseguridad"' in html
    assert 'id="f-tutoriales"' not in html  # categorías vacías no salen como botón
    assert 'id="f-otros"' in html
    assert 'class="tarjeta c-anthropic c-ciberseguridad"' in html
    assert "https://i.ytimg.com/vi/abc123/hqdefault.jpg" in html


def test_los_shorts_no_entran():
    short = {"titulo": "Algo de IA", "descripcion": "", "enlace": "https://www.youtube.com/shorts/abc123",
             "fecha": "2026-12-10T00:00:00+00:00"}
    marcado = dict(short, enlace="https://www.youtube.com/watch?v=abc124", titulo="IA rápida #Shorts")
    normal = dict(short, enlace="https://www.youtube.com/watch?v=abc125")
    nuevos = rastreo.seleccionar_nuevos([short, marcado, normal], FUENTE_YT, {}, HOY)
    assert [e["enlace"] for e in nuevos] == ["https://www.youtube.com/watch?v=abc125"]


def test_la_web_oculta_shorts_guardados(tmp_path):
    elementos = [{"fuente": "Canal", "tipo": "video", "idioma": "es", "titulo": "Short viejo",
                  "enlace": "https://www.youtube.com/shorts/abc123", "descripcion": "", "fecha": None,
                  "semana": "2026-12-11"}]
    html = rastreo.generar_web(elementos, tmp_path, CATEGORIAS).read_text(encoding="utf-8")
    assert "Short viejo" not in html


ATOM_CON_VISTAS = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/">
  <entry>
    <title>Video con vistas</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v=vistas1"/>
    <published>2026-12-09T10:00:00+00:00</published>
    <media:group><media:community><media:statistics views="12345"/></media:community></media:group>
  </entry>
</feed>"""


def test_leer_rss_guarda_vistas_y_las_actualiza():
    leidos = rastreo.leer_rss(ATOM_CON_VISTAS, FUENTE_YT)
    assert leidos[0]["vistas"] == 12345
    assert rastreo.leer_rss(ATOM_YOUTUBE, FUENTE_YT)[0]["vistas"] is None
    guardados = [{"enlace": "https://www.youtube.com/watch?v=vistas1", "vistas": 10}]
    rastreo.actualizar_vistas(guardados, leidos)
    assert guardados[0]["vistas"] == 12345


def _video(n, vistas, semana="2026-12-11", tipo="video"):
    return {"fuente": "Canal", "tipo": tipo, "idioma": "es", "titulo": f"Video {n}",
            "enlace": f"https://www.youtube.com/watch?v=video{n}", "descripcion": "", "fecha": None,
            "semana": semana, "vistas": vistas}


def test_top_videos_solo_ultima_semana_ordenado_y_maximo_10():
    elementos = [_video(i, i * 100) for i in range(1, 13)]
    elementos += [_video(99, 10**9, semana="2026-12-04"), _video(98, None),
                  dict(_video(97, 10**9), tipo="blog")]
    top = rastreo.top_videos(elementos)
    assert [e["vistas"] for e in top] == [1200, 1100, 1000, 900, 800, 700, 600, 500, 400, 300]
    assert rastreo.top_videos([]) == []


def test_vistas_texto():
    assert rastreo.vistas_texto(12345) == "12.345 vistas"
    assert rastreo.vistas_texto(1) == "1 vista"


def test_web_muestra_top_solo_si_hay_vistas(tmp_path):
    html = rastreo.generar_web([_video(1, 5000)], tmp_path, CATEGORIAS).read_text(encoding="utf-8")
    assert "Top 1 vídeos más vistos" in html and "5.000 vistas" in html
    html = rastreo.generar_web([_video(1, None)], tmp_path, CATEGORIAS).read_text(encoding="utf-8")
    assert "más vistos" not in html


def test_fuente_con_muchas_entradas_no_repite():
    fuente = dict(FUENTE_YT, nombre="Grande", tipo="blog")
    elementos = [{"titulo": f"Post {i}", "descripcion": "", "enlace": f"https://a.es/{i}",
                  "fecha": "2026-12-10T00:00:00+00:00"} for i in range(rastreo.MAX_VISTOS_POR_FUENTE + 300)]
    vistos = {}
    assert len(rastreo.seleccionar_nuevos(elementos, fuente, vistos, HOY)) == len(elementos)
    assert rastreo.seleccionar_nuevos(elementos, fuente, vistos, HOY) == []


def test_web_completa_archivo_favoritos_buscador_y_traducir(tmp_path):
    elementos = [
        _video(1, 100, semana="2026-12-04"),
        {"fuente": "OpenAI", "tipo": "blog", "idioma": "en", "titulo": "New model",
         "enlace": "https://openai.com/index/new?a=1&b=2", "descripcion": "Big news", "fecha": None,
         "semana": "2026-12-11"},
        {"fuente": "Xataka", "tipo": "noticia", "idioma": "es", "titulo": "Noticia en español",
         "enlace": "https://www.xataka.com/x", "descripcion": "", "fecha": None, "semana": "2026-12-11"},
    ]
    rastreo.generar_web(elementos, tmp_path, CATEGORIAS)
    portada = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "Semana del 11 de diciembre de 2026" in portada
    assert "Semana del 4 de diciembre de 2026" not in portada  # la portada solo enseña la última
    traducir = "https://translate.google.com/translate?sl=en&amp;tl=es&amp;u=https%3A%2F%2Fopenai.com%2Findex%2Fnew%3Fa%3D1%26b%3D2"
    assert traducir in portada
    assert portada.count(">Traducir<") == 1  # el artículo en español no lo lleva
    archivo = (tmp_path / "archivo.html").read_text(encoding="utf-8")
    assert 'href="semanas/2026-12-11.html"' in archivo and 'href="semanas/2026-12-04.html"' in archivo
    semana = (tmp_path / "semanas" / "2026-12-04.html").read_text(encoding="utf-8")
    assert "Video 1" in semana and 'href="../estilos.css"' in semana
    assert 'id="lista-favoritos"' in (tmp_path / "favoritos.html").read_text(encoding="utf-8")
    datos = __import__("json").loads((tmp_path / "datos.json").read_text(encoding="utf-8"))
    assert [d["titulo"] for d in datos][:1] in (["New model"], ["Noticia en español"])
    assert len(datos) == 3 and set(datos[0]) == {"titulo", "enlace", "descripcion", "fuente", "idioma",
                                                  "tipo", "semana_texto"}
    assert (tmp_path / "app.js").exists() and (tmp_path / "estilos.css").exists()
