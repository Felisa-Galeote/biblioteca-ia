// Biblioteca IA: buscador y favoritos.
// Los favoritos se guardan solo en este navegador (localStorage).
(function () {
  'use strict';

  var RAIZ = (document.currentScript && document.currentScript.dataset.raiz) || '';
  var CLAVE = 'biblioteca-ia-favoritos';
  var MAX_RESULTADOS = 60;

  // ---------- utilidades ----------

  function enlaceValido(url) {
    return typeof url === 'string' && /^https?:\/\/[^\s]+$/i.test(url);
  }

  function normalizar(texto) {
    return String(texto || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  }

  function crear(etiqueta, clase, texto) {
    var el = document.createElement(etiqueta);
    if (clase) el.className = clase;
    if (texto) el.textContent = texto;
    return el;
  }

  function enlace(url, texto, clase) {
    var a = crear('a', clase, texto);
    a.href = url;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    return a;
  }

  function urlTraduccion(url) {
    return 'https://translate.google.com/translate?sl=en&tl=es&u=' + encodeURIComponent(url);
  }

  // ---------- favoritos ----------

  function leerFavoritos() {
    try {
      var lista = JSON.parse(localStorage.getItem(CLAVE) || '[]');
      if (!Array.isArray(lista)) return [];
      return lista.filter(function (f) {
        return f && enlaceValido(f.enlace) && typeof f.titulo === 'string';
      });
    } catch (e) {
      return [];
    }
  }

  function guardarFavoritos(lista) {
    try {
      localStorage.setItem(CLAVE, JSON.stringify(lista));
    } catch (e) {
      // sin espacio o navegador en modo privado: no se guarda
    }
  }

  function botonEstrella(datos) {
    var b = crear('button', 'estrella');
    b.type = 'button';
    b.dataset.enlace = datos.enlace;
    b.dataset.titulo = datos.titulo;
    b.dataset.fuente = datos.fuente || '';
    return b;
  }

  function pintarEstrellas() {
    var favoritos = leerFavoritos();
    var marcados = {};
    favoritos.forEach(function (f) { marcados[f.enlace] = true; });
    document.querySelectorAll('.estrella').forEach(function (b) {
      var activo = !!marcados[b.dataset.enlace];
      b.classList.remove('oculto');
      b.setAttribute('aria-pressed', String(activo));
      b.textContent = activo ? '★' : '☆';
      b.title = activo ? 'Quitar de favoritos' : 'Añadir a favoritos';
      b.setAttribute('aria-label', b.title);
    });
    var contador = document.getElementById('num-favoritos');
    if (contador) contador.textContent = favoritos.length ? '(' + favoritos.length + ')' : '';
  }

  function pintarListaFavoritos() {
    var ul = document.getElementById('lista-favoritos');
    if (!ul) return;
    ul.textContent = '';
    var favoritos = leerFavoritos();
    if (!favoritos.length) {
      ul.appendChild(crear('li', null, 'Todavía no tienes favoritos.'));
      return;
    }
    favoritos.forEach(function (f) {
      var li = crear('li');
      var div = crear('div');
      div.appendChild(enlace(f.enlace, f.titulo, 'titulo'));
      div.appendChild(crear('p', 'meta', f.fuente || ''));
      li.appendChild(div);
      li.appendChild(botonEstrella(f));
      ul.appendChild(li);
    });
  }

  document.addEventListener('click', function (evento) {
    var b = evento.target.closest('.estrella');
    if (!b || !enlaceValido(b.dataset.enlace)) return;
    var favoritos = leerFavoritos();
    var posicion = favoritos.findIndex(function (f) { return f.enlace === b.dataset.enlace; });
    if (posicion >= 0) {
      favoritos.splice(posicion, 1);
    } else {
      favoritos.unshift({ enlace: b.dataset.enlace, titulo: b.dataset.titulo || b.dataset.enlace,
                          fuente: b.dataset.fuente || '' });
    }
    guardarFavoritos(favoritos);
    pintarListaFavoritos();
    pintarEstrellas();
  });

  // ---------- buscador ----------

  var datos = null;
  var cargando = null;

  function cargarDatos() {
    if (datos) return Promise.resolve(datos);
    if (!cargando) {
      cargando = fetch(RAIZ + 'datos.json', { credentials: 'same-origin' })
        .then(function (r) { if (!r.ok) throw new Error('sin datos'); return r.json(); })
        .then(function (lista) {
          datos = (Array.isArray(lista) ? lista : []).filter(function (e) { return e && enlaceValido(e.enlace); });
          datos.forEach(function (e) {
            e._texto = normalizar([e.titulo, e.descripcion, e.fuente].join(' '));
          });
          return datos;
        })
        .catch(function () { cargando = null; return []; });
    }
    return cargando;
  }

  function pintarResultados(consulta, lista) {
    var seccion = document.getElementById('resultados');
    var ul = document.getElementById('resultados-lista');
    var titulo = document.getElementById('resultados-titulo');
    var palabras = normalizar(consulta).split(/\s+/).filter(Boolean);
    var encontrados = lista.filter(function (e) {
      return palabras.every(function (p) { return e._texto.indexOf(p) >= 0; });
    });
    ul.textContent = '';
    titulo.textContent = encontrados.length
      ? encontrados.length + (encontrados.length === 1 ? ' resultado' : ' resultados')
      : 'No hay resultados';
    encontrados.slice(0, MAX_RESULTADOS).forEach(function (e) {
      var li = crear('li');
      var div = crear('div');
      div.appendChild(enlace(e.enlace, e.titulo, 'titulo'));
      div.appendChild(crear('p', 'meta', [e.fuente, e.semana_texto].filter(Boolean).join(' · ')));
      if (e.descripcion) div.appendChild(crear('p', 'desc', e.descripcion));
      if (e.idioma === 'en' && e.tipo !== 'video') {
        var acciones = crear('div', 'acciones');
        acciones.appendChild(enlace(urlTraduccion(e.enlace), 'Traducir', 'traducir'));
        div.appendChild(acciones);
      }
      li.appendChild(div);
      li.appendChild(botonEstrella(e));
      ul.appendChild(li);
    });
    seccion.classList.remove('oculto');
    document.body.classList.add('buscando');
    pintarEstrellas();
  }

  function limpiarBusqueda() {
    document.getElementById('resultados').classList.add('oculto');
    document.body.classList.remove('buscando');
  }

  var buscador = document.getElementById('buscador');
  if (buscador) {
    buscador.classList.remove('oculto');
    var espera = null;
    buscador.addEventListener('input', function () {
      clearTimeout(espera);
      var consulta = buscador.value.trim().slice(0, 80);
      if (consulta.length < 2) { limpiarBusqueda(); return; }
      espera = setTimeout(function () {
        cargarDatos().then(function (lista) {
          if (buscador.value.trim().slice(0, 80) === consulta) pintarResultados(consulta, lista);
        });
      }, 200);
    });
  }

  pintarListaFavoritos();
  pintarEstrellas();
})();
