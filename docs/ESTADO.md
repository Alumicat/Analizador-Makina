# Estado del trabajo (para retomar desde otra sesión)

Última actualización: 13-12-2026. Rama de trabajo: `claude/dreamy-wright-6y06vk` (no hay PR ni
fusión con `main`: no se ha pedido). Versión en el código: **0.2.6** (nombre visible «Ordena tu música») (`src/analizador_makina/__init__.py`).

## Repositorio

- Este repositorio (`Alumicat/Analizador-Makina`) se creó de cero el 13-12-2026 con el historial
  **reescrito**: el primer commit pasa a `Alumicat <228765100+Alumicat@users.noreply.github.com>` con
  zona horaria +0000 y se quitaron de los mensajes los enlaces `Claude-Session`. El contenido de los
  archivos es idéntico al anterior (mismos árboles git).
- El repositorio anterior se renombró a `Alumicat/Analizador-Makina-antiguo`. Su CI está **desactivada**
  y debe seguir así. Conserva el historial antiguo (con el correo personal) y la PR #1: no reutilizarlo.
- Regla para los commits nuevos: sin líneas `Claude-Session` en los mensajes.
- Secreto necesario en este repositorio: `ACOUSTID_API_KEY` (lo crea el usuario; nunca en el código).
  Sin él, las pruebas online fallan y el paquete se genera sin clave de AcoustID.
- El repositorio se hará **público** cuando el usuario lo decida (el actualizador lo necesita para
  descargar sin credenciales). Auditoría hecha: sin claves, tokens, audio ni rutas personales. Aceptado
  por el usuario: la clave de AcoustID queda extraíble del .zip público; si hubiera que cambiarla, se
  publica una versión con la nueva y el actualizador la reparte.

## Reglas inviolables (del encargo original)

Solo lectura de originales (nunca mover, renombrar, borrar ni etiquetar); nunca usar la fecha del
archivo como año; lo manual manda; origen visible de cada dato; identidad por contenido; sin telemetría
(solo AcoustID, MusicBrainz, Discogs y la comprobación de versiones en GitHub); token de Discogs personal
en el Administrador de credenciales; nunca audio en el repositorio; no perder datos del usuario.
Excepción de la ronda 2: solo las **copias** de «Exportar selección» pueden llevar etiquetas.

## Decisiones tomadas

- Licencia **GPL-3.0** (mutagen, GPL, se usa solo en `export.py`; una prueba lo vigila). El análisis
  usa tinytag (solo lectura).
- Actualizador: Releases de GitHub; el ayudante es el `.exe` nuevo ejecutado desde `<app>.nueva` con
  `--aplicar-actualizacion`; copia previa en `<app>.anterior`; `--selftest` con reversión automática.
  Datos en `%APPDATA%\AnalizadorMakina` (fuera de la carpeta de la app).
- Melodía/vocal: 6 ventanas × 15 s; la calibración compara media y mediana con validación por temas
  enteros y elige la mejor; zona Dudoso 0,35-0,65 (configurable, se recentra al calibrar); desviación con
  suelo y recorte ±4 contra la saturación con pocas referencias.
- «Más tarde» en la actualización no descarta la versión: se vuelve a ofrecer en la siguiente
  comprobación (24 h).

## Hecho (ronda 2) — todo con pruebas; 180 pasan en Linux y la CI pasó en Linux y Windows

Parte A (actualizador): versión visible (título, Ajustes > Acerca de, informe de errores); `release.yml`
con etiquetas `v*` (comprueba versión, pruebas Linux+Windows, paquete con `--selftest`, Release con .zip,
.sha256 y notas de `CHANGELOG.md`); comprobación al arrancar (24 h, en segundo plano, silenciosa sin red)
y botón «Buscar actualizaciones»; descarga con SHA-256; ayudante con reintentos por bloqueo, copia
anterior y reversión; migraciones versionadas con copia previa (5 últimas) y reversión; pruebas de
migración desde una BD 0.1.0 y simulación completa de actualización.

Parte B: B1 tipo solo desde el detalle con confirmación · B2 6 ventanas, mediana vs media, Dudoso,
columna Prob. vocal, filtro, exportación de diagnóstico sin audio, aviso de pocas referencias,
reanalizar referencias, prueba de regresión de saturación y de carpeta nueva extremo a extremo · B3
casilla 24 px y celda verde · B4 enlace de Discogs (release/master, elección de pista, año del master,
origen manual (Discogs)) · B5 barra de reproducción · B6 números de pista (20 nombres de prueba),
texto de búsqueda editable, reintentar identificación · B7 fila que suena e «Ir al tema» · B8 exportar
selección con etiquetas (ID3/Vorbis/MP4, wav sin etiquetas, sin sobrescribir, prueba de hash y mtime) ·
B9 género sugerido/confirmado, lista y estilos sin asignar en Ajustes · B10 host y código en avisos,
límites estrictos con reintentos, Retry-After, User-Agent, estado «pendiente de reintento».

## Publicado

- **0.2.0**: etiqueta `v0.2.0` sobre 5a50b55, Release con .zip y .sha256 (creada por el usuario desde
  la web; `release.yml` la completó).
- **0.2.1**: etiqueta `v0.2.1` sobre 4ba443d (cambio visible: texto de la barra de reproducción sin tema).
- Repositorio **público** desde el 13-12-2026. Comprobado: `releases/latest` sin credenciales devuelve
  v0.2.1 con su .zip y su .sha256.
- La sesión no puede crear etiquetas (el proxy lo impide): cada versión la etiqueta el usuario desde la
  web (Releases → Draft a new release → etiqueta nueva sobre la rama → Publish).

## 0.2.6 (en el código; pendiente de etiqueta)
- Ajustes → Géneros: el usuario informa (0.2.5, Windows) de que los géneros creados con Añadir + Guardar
  desaparecen tras actualizar con el botón. No reproducido: ni el diálogo ni el actualizador tocan la lista.
  Única vía encontrada: `config.load()` ante un config.json ilegible usaba los valores por defecto en
  silencio y la siguiente guarda los escribía encima. Blindado: `config.json.bak` en cada guarda,
  recuperación desde él, el dañado se aparta como `config.json.dañado-<fecha>` y reintento de
  `os.replace` si Windows bloquea el archivo (`tests/test_config_seguro.py`). Causa sin confirmar:
  el usuario confirma (0.2.5) que sin actualizar los géneros se conservan al cerrar y abrir: el fallo
  es propio de la actualización. Comprobar al pasar de 0.2.5 a 0.2.6; si vuelve a pasar, pedir los
  archivos `config*` de `%APPDATA%\AnalizadorMakina` (desde 0.2.6 queda `.bak` / `.dañado`).
- Panel de detalle: botones «Bandcamp», «Discogs» y «YouTube» bajo «Buscar en la web (se abre en tu
  navegador)». Abren la búsqueda con el texto de búsqueda (o artista - título) en el navegador; la app
  no consulta esas webs (no cambia la regla de servicios). Activos también en filas «Completo».
  Guía actualizada (`tests/test_buscar_web.py`).
- Botón «Web» (cuarto, en cuadrícula 2×2): buscador elegible en Ajustes → General
  (`Config.web_search_engine`: google por defecto, bing, duckduckgo, brave). Siempre el navegador
  predeterminado del usuario (`QDesktopServices`).
- Discogs: si la búsqueda estricta (artist + track) no da nada, segunda búsqueda con texto libre
  `q="artista título"` (`discogs.search(free=True)`). Se verifica igual en el tracklist (título,
  artista, duración). Una petición más solo en los temas sin resultado.
- Pendiente: ejemplos del usuario de temas que la app no encuentra y el navegador sí, para medir
  si el texto libre los cubre.

## 0.2.5 (publicada)
- La identificación confirmaba tarde un `UPDATE tracks SET last_search`: la transacción quedaba abierta
  durante los reintentos a MusicBrainz (más de 30 s) y el análisis y la interfaz fallaban con
  «database is locked». Ahora se confirma antes de ir a la red (`tests/test_v025.py`).
- Búsqueda por texto: Discogs primero; MusicBrainz solo sin coincidencia segura de Discogs
  (`Identifier._text_search`). Con un resultado seguro de Discogs no se mira MusicBrainz, así que una
  edición más antigua que solo estuviera en MusicBrainz no se vería (aceptado; «Buscar de nuevo»).

## 0.2.4

Icono propio (B12) en `src/analizador_makina/assets/icon.png` (1024 px, esquinas transparentes; `tests/test_icono.py`). Guía: `docs/Guia para amigos - LEEME.txt` (UTF-8 con BOM, CRLF; `.gitattributes`
lo protege) se copia al zip desde `scripts/build_exe.ps1`. `tests/test_guia.py` comprueba que
cita los textos reales de la interfaz.

## 0.2.3 (publicada como v0.2.3)

Correcciones tras probar la 0.2.2 en Windows: escaneo de varias carpetas (KeyError 'retry'),
«Todas las carpetas» y ✕ en el filtro de carpeta, reintentos espaciados y pausa de 60 s ante
HTTP 503/429. Los géneros no cambian: cada usuario crea los suyos en Ajustes (decisión del usuario).
Diseño y plan: `docs/superpowers/specs/2026-12-13-v023-design.md`, `docs/superpowers/plans/2026-12-13-v023.md`.

## 0.2.2 (publicada como v0.2.2)

- C1 icono de reproducir vectorial (`gui/icons.py`, `PlayDelegate`), pausa en la fila que suena.
- C2 calibración como pestaña (`gui/calibration_view.py`) con secciones género × tipo
  (`tracks.ref_genre`, `tracks.ref_type`); tipo entrenado con todas las secciones; género por audio
  (`genre_model.py`) solo si ≥10 referencias por género y >80 % equilibrado en temas apartados.
- C3 filas completas (`tracks.locked`): guardas en `db.py` y en análisis, identificación, revisión, enlace
  de Discogs, calibración y migraciones (una prueba exige `locked=0` en los UPDATE de migraciones ≥3).
- Migración al esquema 3: referencias con tipo confirmado → «Sin género asignado»; `--selftest` incluye
  `migraciones.sample_check`.
- B11 nombre visible «Ordena tu música» (identificadores internos sin cambiar). B12: canalización del icono
  lista (`src/analizador_makina/assets/icon.png` → `scripts/make_icon.py` → `.ico` en el .exe); el PNG
  llegó con la 0.2.4.
- Análisis de diagnóstico del usuario (44 temas, 13-12-2026): acierto equilibrado en temas apartados
  ~62 %; las clases de voz de YAMNet casi no se activan en su música. Preguntas abiertas al usuario: qué
  cuenta como «vocal», dos parejas casi idénticas con tipo opuesto, y etiquetar 100-150 temas.

## Pendiente

1. **Prueba del usuario en Windows** (en curso): 0.2.0 instalada a mano con sus datos; actualizar a la
   0.2.1 desde la app y comprobar título, texto nuevo de la barra, datos intactos, carpeta
   `AnalizadorMakina.anterior` y «Tienes la última versión (0.2.1)».
2. **B2a con datos reales**: pedir al usuario «Reanalizar referencias» y la exportación de datos de
   diagnóstico; medir con `python -m analizador_makina.cli diagnostico <zip>` y decidir.
3. **Icono**: falta el PNG del usuario (la canalización está lista).
4. Sin hacer y sin pedir: fusión con `main` o PR (solo si el usuario lo pide).
