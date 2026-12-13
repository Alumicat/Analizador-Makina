# Estado del trabajo (para retomar desde otra sesión)

Última actualización: 13-12-2026. Rama de trabajo: `claude/dreamy-wright-6y06vk` (no hay PR ni
fusión con `main`: no se ha pedido). Versión en el código: **0.2.0** (`src/analizador_makina/__init__.py`).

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

## Pendiente

1. **CI verde en este repositorio.** La primera ejecución puede fallar si falta `ACOUSTID_API_KEY`
   (esperado). Relanzarla cuando el usuario confirme que ha creado el secreto.
2. **Publicar 0.2.0**: la sesión no puede crear etiquetas (el proxy lo impide y no debe sortearse con la
   CI). La etiqueta `v0.2.0` la crea el usuario (Releases → Draft a new release → etiqueta nueva sobre
   la rama de trabajo → Publish); `release.yml` pasa pruebas y completa la Release con .zip, .sha256 y
   notas. Comprobar la Release. CI en verde con el secreto correcto desde la ejecución 49105667592
   (el primer valor del secreto era la clave de usuario de AcoustID, no la de aplicación).
3. **Publicar 0.2.1** con un cambio trivial visible (previsto: el texto «Ningún tema» de la barra de
   reproducción) y su sección en `CHANGELOG.md`; etiqueta `v0.2.1`.
4. **Parte C — informe final al usuario**: qué probar en Windows en este orden: instalar la 0.2.0 a
   mano; comprobar que siguen sus datos (biblioteca, escuchadas, comentarios, años manuales,
   referencias, token de Discogs); hacer público el repositorio; actualizar a la 0.2.1 desde la app.
   Incluir los hallazgos de B2 (no se pudo medir el acierto real sin su música; causa probable demostrada
   por simulación: saturación del escalado con pocas referencias; otra posible: tipos de referencia
   cambiados sin querer por el clic de la 0.1.0) y pedir la exportación de diagnóstico.
5. **Añadidos de nombre e icono**: mencionados por el usuario, pero **su detalle no ha llegado a esta
   sesión**. Pedírselo antes de implementar (¿nombre visible de la app/ejecutable? ¿icono del .exe y de
   la ventana? ¿quién aporta el diseño y con qué licencia?).
6. Sin hacer y sin pedir: fusión con `main` o PR (solo si el usuario lo pide).
