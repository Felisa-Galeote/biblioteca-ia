# Biblioteca IA

Web que reúne cada semana vídeos, noticias y artículos sobre herramientas de inteligencia artificial.

## Cómo funciona

1. `rastreo.py` lee las fuentes de `fuentes.json` (RSS de YouTube, Xataka, OpenAI y Google AI, y la página de noticias de Anthropic).
2. Se queda con lo publicado en los últimos días que no haya salido antes, sin los Shorts de YouTube. En Xataka y MoureDev solo entra lo que menciona la IA.
3. Guarda los resultados en `datos/` y genera la web en `docs/`, que publica GitHub Pages.
4. El robot de `.github/workflows/semanal.yml` hace todo esto automáticamente cada viernes a las 06:00 UTC.

## Añadir o quitar una fuente

Edita `fuentes.json`. Cada fuente tiene un nombre, un tipo (`video`, `noticia` o `blog`), un idioma (`es` o `en`), la dirección de su RSS y si hay que filtrarla por palabras clave (`filtrar`).

## Cambiar las categorías

Edita `categorias.json`. Cada categoría tiene un nombre, las fuentes que entran siempre en ella y las palabras que se buscan en el título. Un asterisco al final (`hacker*`) acepta cualquier terminación. Lo que no encaja en ninguna sale en "Otros".

## Probarlo en tu ordenador

```bash
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
.venv/bin/python rastreo.py
```
