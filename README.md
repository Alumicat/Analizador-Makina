# Ordena tu música

(Antes «Analizador Makina»: el ejecutable, la carpeta de datos y el repositorio conservan ese nombre.)

Aplicación de escritorio para Windows que analiza una biblioteca de música (makina, hardtrance, hardcore…)
y muestra por tema el **año**, si es **melodía o vocal**, el **BPM**, la **tonalidad**, la **duración** y la
**calidad**.

**Tus archivos nunca se tocan**: no se mueven, no se renombran, no se borran y no se les escriben etiquetas.
Todo lo que la app descubre o corriges vive en su propia base de datos. La única excepción es voluntaria:
**Exportar selección** hace **copias** en otra carpeta y, si lo marcas, escribe las etiquetas en esas copias.

---

## Guía para amigos (sin conocimientos técnicos)

### 1. Descargar y abrir

1. Descarga el archivo `AnalizadorMakina-…-windows.zip`.
2. Haz clic derecho sobre él → **Extraer todo…** → **Extraer**. (No lo abras desde dentro del .zip.)
3. Entra en la carpeta `AnalizadorMakina` y haz doble clic en **AnalizadorMakina.exe**.

No hace falta instalar nada ni ser administrador. Para quitarla, borra la carpeta (tus datos están aparte,
en `%APPDATA%\AnalizadorMakina`).

### Actualizar a una versión nueva

- Desde la 0.2.0 la app avisa sola al arrancar si hay una versión nueva (lo mira como mucho una vez al día y
  sin retrasar el arranque; sin internet no dice nada). También con **Ayuda → Buscar actualizaciones** o
  **Ajustes → Acerca de**.
- Verás la versión nueva y sus novedades. **Actualizar ahora** la descarga, comprueba que el archivo es
  exactamente el publicado (SHA-256), cierra la app, instala la nueva y la vuelve a abrir sola. **Más tarde**
  no hace nada (se vuelve a ofrecer otro día).
- La versión anterior se guarda en la carpeta `AnalizadorMakina.anterior`, junto a la de la app. Si la nueva
  no pasa su autocomprobación al instalarse, se vuelve sola a la anterior y te lo dice.
- **No se pierde nada**: la biblioteca, las escuchadas, los comentarios, las correcciones, los ajustes, el
  modelo calibrado y las referencias están en `%APPDATA%\AnalizadorMakina`, y el token de Discogs en el
  Administrador de credenciales de Windows; nada de eso está en la carpeta de la app. Antes de cambiar la
  base de datos de versión se hace una copia en `%APPDATA%\AnalizadorMakina\copias_seguridad` (se guardan
  las 5 últimas) y, si algo falla, se deshace.
- A mano también vale: descarga el .zip nuevo de la página de versiones
  (https://github.com/Alumicat/Analizador-Makina/releases), descomprímelo **sustituyendo** la carpeta antigua
  (o en otra carpeta) y ábrelo. Tus datos aparecen igual.

### 2. Si Windows avisa ("Windows protegió su PC")

La app no está firmada digitalmente (eso cuesta dinero), así que Windows SmartScreen y algunos antivirus
pueden desconfiar la primera vez. Es normal:

1. En la ventana azul pulsa **Más información**.
2. Pulsa **Ejecutar de todas formas**.

Si tu antivirus la bloquea, añade la carpeta `AnalizadorMakina` a sus excepciones. Si tienes dudas,
pregunta a quien te la pasó.

### 3. Primer uso

1. Pulsa **Añadir carpeta** y elige una carpeta con música (se mira también dentro de sus subcarpetas).
2. Pulsa **Analizar esta carpeta**. Verás el progreso abajo a la izquierda.
3. Se abre el asistente **Conectar Discogs** (ver más abajo). Es opcional: con **Más tarde** lo saltas y
   la app funciona igual; lo tienes siempre en **Herramientas → Conectar Discogs** y en **Ajustes**.
4. Recomendado: la pestaña **Calibración**, con temas tuyos en cada sección (género y tipo), para que el
   detector de melodía/vocal aprenda tu criterio.

### 4. Analizar poco a poco

- Cada carpeta tiene su botón **Analizar esta carpeta**; **Analizar todo** hace todas.
- **Pausa**, **Reanudar** y **Cancelar** funcionan en cualquier momento.
- Si cierras la app a medias, al abrirla **retoma lo pendiente** sola.
- Un tema ya analizado no se vuelve a analizar (se reconoce por su contenido, aunque lo muevas o renombres).
- Mientras analiza, el PC se puede seguir usando: la app deja libre al menos un núcleo y trabaja con prioridad baja.
- Referencia orientativa: unos segundos por tema y proceso; 5.000 temas pueden llevar una o varias horas
  según el PC. La búsqueda del año online va aparte y es más lenta (ver Discogs).

### 5. La tabla

| Columna | Qué es |
|---|---|
| ▶ | Reproduce el tema dentro de la app (también con doble clic en la fila). |
| 📁 | Abre el Explorador con el archivo seleccionado. |
| Escuchada | Casilla grande de un clic; marcada, la celda se pone verde. Con varias filas seleccionadas, marca o desmarca todas. Se marca sola tras 15 s sonando (configurable). |
| Artista, Título | De la etiqueta o del nombre del archivo. Doble clic para corregir. |
| Año | Doble clic para corregir. En el panel de detalle ves las candidatas online (la mejor arriba, con ★) y aceptas con un clic. |
| Tipo | Melodía, Vocal o **Dudoso** (el detector no lo tiene claro). Se corrige en el panel de detalle (selector **Cambiar tipo…**, con confirmación); un clic en la tabla no lo cambia. |
| Prob. vocal | Probabilidad de vocal que da el detector. Entre 35 % y 65 % (configurable en Ajustes) el tema queda Dudoso. |
| Género | Makina, Hardtrance, Hardcore u Otros (la lista se edita en **Ajustes → Géneros**). En gris y cursiva = **sugerido** a partir de Discogs/MusicBrainz o de la etiqueta; confírmalo en el detalle o elige otro con doble clic. Lo que eliges tú manda. |
| BPM, Tono | Del análisis. Doble clic para corregir (el tono acepta `8A`, `Am`, `La menor`…). |
| Comentario | Texto libre. Doble clic en la tabla o en el panel de detalle. |
| Origen del año | Etiqueta, Online, Manual, **Revisar** (hay candidatas, elige tú), **Sin identificar** o **Pendiente de reintento** (el servicio no respondió o no había red; se reintenta al volver a analizar la carpeta o con **Reintentar identificación**). |

- Lo que corriges a mano aparece en **negrita** y **ningún análisis posterior lo cambia**.
- Pasa el ratón por encima de un dato para ver **de dónde viene**.
- Clic derecho en la cabecera para **mostrar u ocultar columnas**; arrastra los bordes para cambiar el ancho.
- Los **filtros** se combinan; **Limpiar filtros** los quita todos.
- **Archivo → Exportar a CSV** guarda lo que estás viendo (con los filtros aplicados). Se abre con Excel.
- El tema que suena se resalta en la tabla (fondo amarillo, negrita y ▶). El botón **Ir al tema** de la
  barra de reproducción lo encuentra aunque los filtros lo oculten (los quita y te avisa) o esté lejos.

**Panel de detalle** (a la derecha): además de los datos con su origen y las candidatas de año:
- **Tipo**: selector y **Cambiar tipo…** (pide confirmación; queda como dato manual).
- **Género**: elegir y **Guardar**, o **Confirmar** el sugerido.
- **Texto de búsqueda**: lo que se busca online (artista - título, ya sin número de pista). Si el nombre del
  archivo engaña, corrígelo y pulsa **Buscar de nuevo**.
- **Enlace de Discogs**: pega el enlace de la ficha correcta (`/release/…` o `/master/…`, con o sin texto
  detrás del número) y pulsa **Usar**. Si el disco tiene varias pistas, propone la que más se parece al título
  y te deja elegir; aplica año, artista, título y sello como **manual (Discogs)** (nada automático lo cambia)
  y sugiere el género. Si la ficha es una reedición, te ofrece el año de la primera edición. Funciona también
  sin conectar Discogs, aunque Discogs puede rechazar consultas sin token: entonces te lo dice.
- **Reintentar identificación**: vuelve a buscar el año de ese tema. Para varios, clic derecho en la tabla;
  para todos los sin identificar y pendientes, **Herramientas → Reintentar identificación…**.

### Exportar selección (copias con etiquetas)

Para llevarte temas a un USB o a tu programa de DJ con la información de la app:

1. Selecciona los temas en la tabla y usa **Archivo → Exportar selección…** o clic derecho → **Exportar
   selección**.
2. Elige la carpeta de destino. La casilla **«Añadir la información de Analizador Makina como etiquetas…»**
   viene marcada: escribe en las **copias** año, género, BPM, tonalidad (igual que en la tabla, p. ej. `8A`),
   tipo y tu comentario. Desmárcala para copias idénticas al original.
3. Verás el progreso (con **Cancelar**) y al final un resumen: copiados, con etiquetas y errores, con el botón
   **Abrir carpeta de destino**.

- Siempre **copia**, nunca mueve. Los originales no se modifican (hay una prueba automática que comprueba que
  su contenido y su fecha quedan idénticos).
- Nunca sobrescribe: si en el destino ya hay un archivo con ese nombre, la copia se llama `… (2).mp3`.
- Etiquetas estándar de cada formato: ID3 en mp3, Vorbis en flac/ogg, MP4 en m4a. El tipo va en un campo
  propio llamado `TIPO`. Los **WAV** se copian **sin etiquetas** (el formato no las admite de forma fiable) y
  se avisa.
- Si un archivo ya no está en su sitio, el tema queda como **No encontrado** sin perder nada; si añades la
  carpeta nueva y la analizas, se recupera solo (escuchada, comentarios y correcciones incluidos).
- Quitar una carpeta de la lista **no borra** sus datos ni toca sus archivos.

**Revisar años** (Herramientas → Revisar años): lista los temas cuyo año no se pudo confirmar solo, con su
**mejor candidata** (la de más confianza; si varias empatan, la edición más antigua) y su porcentaje de
confianza. Botón **Aceptar** en cada fila para aceptarla con un clic, o marca varios y pulsa **Aceptar la
mejor en los marcados** para hacerlo en bloque. También con clic derecho en la tabla sobre varios temas
→ **Aceptar la mejor candidata de año**. Lo aceptado queda como año **manual**: nada lo vuelve a cambiar.
Doble clic en una fila para ver el tema y todas sus candidatas.

### 6. Conectar Discogs (opcional)

Con Discogs la app encuentra el año de muchos más temas de makina y hardcore. **Sin Discogs funciona
igual**, solo identifica menos años. Se usa **tu token personal** de Discogs (no hay ninguna clave de la
aplicación ni inicio de sesión con contraseña dentro de la app).

El asistente **Conectar Discogs** se abre en el primer arranque y desde **Herramientas → Conectar Discogs**
o **Ajustes → Discogs**:

1. Pulsa **"Abrir Discogs"** e **inicia sesión** (si no tienes cuenta, crea una gratuita).
2. Ve a **Settings → Developers** (el botón abre directamente https://www.discogs.com/settings/developers).
3. Pulsa **"Generate new token"**.
4. **Copia el token** (selecciónalo entero y Ctrl+C). No hace falta pegarlo: mientras el asistente está
   abierto, la app lo detecta en el portapapeles y lo comprueba al momento. También puedes pegarlo en el
   campo y pulsar **Comprobar**.
5. Si es correcto verás **"Conectado como <tu usuario>"**. Ya está guardado; pulsa **Listo**.

- **"Más tarde"** cierra el asistente sin conectar; no vuelve a abrirse solo.
- El token se guarda cifrado en el **Administrador de credenciales de Windows** de tu usuario (nombre
  `AnalizadorMakina/discogs_token`), **no** en un archivo de texto. Solo se envía a Discogs.
- La app solo vigila el portapapeles **mientras el asistente está abierto**, y no guarda lo que lee salvo el
  token que Discogs acepta.
- En cada arranque, la app comprueba en segundo plano que el token sigue funcionando. Si Discogs lo rechaza
  (por ejemplo, porque generaste otro), aparece un aviso con el botón **Reconectar**. Sin conexión no se
  borra nada: se vuelve a comprobar en el siguiente arranque.
- Al conectar, los temas **Sin identificar** y **Revisar** se vuelven a buscar, ahora también en Discogs.
- **El token es personal: no se lo des a nadie.** Para anularlo, genera uno nuevo en esa página de Discogs;
  para quitarlo de este PC, **Desconectar** en el asistente.
- Discogs limita las consultas a unas **60 por minuto**: con miles de temas la búsqueda puede tardar **más
  de una hora**. Es normal y puede quedarse en segundo plano.

### 7. Calibración (pestaña «Calibración»)

Es una pestaña de la ventana principal: la barra de reproducción sigue abajo y puedes escuchar cada tema
(▶ en su fila) mientras revisas.

1. Hay una **sección por género y tipo** (Makina melódico, Makina vocal, Hardtrance melódico...), según la
   lista de géneros de Ajustes («Otros» no tiene). En cada una, **Añadir temas de referencia ...** (o
   arrastra archivos desde el Explorador). Lo ideal: 10 o más por sección. No se mueven ni se copian.
2. Poner un tema en una sección **confirma** su tipo y su género. «Mover a» lo cambia de sección (también
   varios seleccionados); «Quitar» lo saca de las referencias sin borrarlo de la biblioteca.
3. Las referencias de versiones anteriores están en **Sin género asignado**: selecciónalas y muévelas a su
   género.
4. **Reentrenar**: acierto por sección, matriz de confusión y lista de referencias que el modelo no
   reconoce como de su sección (escúchalas: puede que estén mal puestas). Propone el detector de tipo
   reentrenado (con su umbral), un **rango de BPM** y, solo si cada género tiene 10 referencias y el acierto
   supera el 80 %, la **sugerencia de género por audio** («Sugerido (audio)», nunca pisa un género que ya
   tengas). Tú decides qué aplicar; **Volver a valores por defecto** lo deshace.

### Filas completas (columna «Completo»)

Marca la casilla con candado cuando un tema esté terminado: la fila queda bloqueada (nadie la cambia, ni
tú por error ni el reanálisis, la identificación o la calibración). Se puede seguir escuchando, marcando
como escuchada y exportando. Para editarla, desmárcala (pide confirmación). Filtro «Completo» y contador
en la barra de estado.

El acierto que se propone tras reentrenar se mide **solo con temas que el modelo no vio**: cada tema se
predice con un modelo entrenado sin él (y sin sus copias: mismo contenido, misma huella acústica o mismo
artista y título), y el umbral se elige sin mirar ese tema. Por eso es una estimación honesta, aunque con
pocos temas varía mucho.

Novedades de la 0.2.0:
- Cada tema se analiza en **6 ventanas de 15 s**. La calibración compara dos formas de decidir (media de las
  ventanas o mediana de la probabilidad de cada ventana), con esa misma validación honesta, y elige la mejor.
  Las referencias analizadas con la 0.1.0 se pueden **Reanalizar** para usar las ventanas.
- Muestra cómo quedaría **el resto de tu biblioteca** con el modelo propuesto. Si casi todo cae a un lado,
  desconfía: revisa los tipos de tus referencias y añade temas de las carpetas que salen mal.
- Avisa si hay **pocas referencias**: con menos de 10 de cada tipo el detector puede irse a un lado en
  carpetas nuevas. Lo ideal son 20 o más de cada tipo, variadas.
- **Exportar datos de diagnóstico (sin audio)**: un .zip con lo que mide el detector en cada ventana, tu tipo
  verificado, la predicción y la probabilidad, con identificadores anónimos. **No** lleva audio, rutas ni
  nombres. Sirve para que quien mantiene la app mida el acierto con tus datos sin tener tu música.

Lo que la calibración **no** hace: no mejora la identificación del año. Con menos de 20 temas el resultado
es orientativo. Los ajustes son solo tuyos (se guardan en tu carpeta de datos).

### 8. Qué es "vocal"

**Vocal** = el tema tiene voz cantada, rapeada o hablada que forma frases y es parte reconocible del tema.
Un "yeah" suelto, un grito corto o un sample de una palabra cuentan como **melodía**.

### 9. Si algo falla

**Herramientas → Copiar informe de errores** copia la versión, el sistema y los últimos errores. Pégalo en un
mensaje a quien te pasó la app. Los datos de la app están en `%APPDATA%\AnalizadorMakina`
(**Archivo → Abrir carpeta de datos**): base de datos, configuración, registro.

### 10. Privacidad

Nada sale de tu PC salvo las consultas para buscar el año: **AcoustID** (huella acústica del tema),
**MusicBrainz** (artista y título) y **Discogs** (artista y título, o el enlace que pegues). Para las
actualizaciones se consulta **GitHub** (solo «¿cuál es la última versión?», sin enviar nada tuyo; se puede
desactivar en Ajustes). Sin telemetría. Las consultas se identifican como
`AnalizadorMakina/<versión> (https://github.com/Alumicat/Analizador-Makina)`, como piden esos servicios.

---

## Limitaciones conocidas (honestas)

- **Melodía/vocal necesita entrenamiento con música real.** Prueba hecha: con voz mezclada sobre música, las
  clases "Speech"/"Singing" de YAMNet casi no se activan (domina "Music"); lo que sí separa vocal de melodía
  es el *embedding* interno de YAMNet, y eso necesita ejemplos etiquetados. Hasta que se entrene el modelo
  base con temas reales, o el usuario calibre, el **Tipo queda "Sin clasificar"** en lugar de inventarse.
  Incluso entrenado habrá errores en la frontera: voces muy cortas pero repetidas, vocoder o voces
  robóticas, temas con voz solo en el break, screeches del hardcore.
- **Año**: mucha makina de los 90 salió solo en vinilo y no está en AcoustID ni en MusicBrainz; sin
  Discogs se identificarán bastantes menos temas, y con Discogs, muchos quedarán en **Revisar** porque Discogs
  casi nunca tiene la duración de las pistas de vinilo (sin duración no se acepta solo). El año de la
  etiqueta puede ser el del recopilatorio o el del ripeo: se respeta, pero si online aparece una edición más
  antigua se muestra un aviso ⚠.
- **BPM**: el plegado al rango 120-250 corrige los errores de mitad/doble que caen fuera del rango, pero
  ese rango abarca más de una octava, así que un error de octava que siga dentro (p. ej. 250 leído como 125)
  o un error de 3/2 no se corrige. Por eso es editable y la calibración puede estrechar el rango.
- **Tonalidad**: estimada con perfiles de Krumhansl sobre el croma. En música electrónica con melodía clara
  suele acertar más que fallar; con kicks distorsionados (hardcore) es **poco fiable**. Es editable.
- **Archivos dañados**: se marcan con error y el análisis sigue.
- **Primeras versiones en Windows**: lo más probable es que salgan fallos que solo aparecen allí (sonido,
  Explorador, antivirus). Usa "Copiar informe de errores".

---

## Desarrollo

### Estructura

```
src/analizador_makina/   código (core sin Qt + gui/ con PySide6)
  platform_utils.py      todo lo específico de Windows (Explorador, %APPDATA%, prioridad, consolas)
  db.py                  SQLite: origen de cada dato, "lo manual manda", cola reanudable, caché online
  tags.py                etiquetas con tinytag (solo lectura: el archivo se abre en 'rb')
  credentials.py         Administrador de credenciales de Windows (token de Discogs)
  discogs_account.py     token personal: guardar, migrar, validar, estado
  review.py              mejor candidata de año y aceptación en bloque
  validation.py          validación del detector por temas enteros (duplicados agrupados, umbral anidado)
  identity.py            identidad por contenido (hash del audio sin etiquetas + tamaño)
  tempo.py, musical_key.py, vocal.py, analysis.py   análisis de audio por fragmentos
  online/                AcoustID, MusicBrainz, Discogs, límites, reintentos, identificación
  calibration.py, cli.py, app.py (--selftest)
  migrations.py          esquema versionado de la base de datos: copia previa (5 últimas) y reversión
  genres.py              género sugerido, mapa de estilos y estilos sin asignar
  discogs_link.py        enlace manual de Discogs (release/master)
  diagnostics.py         exportar datos de diagnóstico del detector (sin audio ni rutas)
  export.py              Exportar selección: copias + etiquetas (ÚNICO módulo que importa mutagen)
  updater.py             actualizaciones desde las Releases de GitHub y ayudante de instalación
  models/yamnet.onnx     YAMNet convertido (scripts/build_yamnet_onnx.py), verificado contra TensorFlow
tests/                   pruebas (pytest)
scripts/build_exe.ps1    genera el .zip portable (PyInstaller modo carpeta + ffmpeg + fpcalc)
```

### Pruebas

```
pip install -r requirements-dev.txt
python -m pytest              # sin red
RUN_ONLINE=1 ACOUSTID_API_KEY=... python -m pytest -m online   # consultas reales
```

Incluyen: **solo lectura** (SHA-256 y fecha de modificación idénticos tras un análisis completo),
extracción de artista/título, plegado de BPM, identidad tras mover/reetiquetar, "lo manual manda",
identificación con respuestas simuladas, caída de un proceso de análisis, pausa/cancelación/reanudación,
calibración, validación por temas enteros sin fugas entre duplicados, panel Revisar (uno y en bloque),
asistente de Discogs (portapapeles, validación, revalidación, migración del token) e interfaz sin pantalla.
Desde la 0.2.0: migración de una base de datos de la 0.1.0 con datos de ejemplo sin perder ningún campo,
simulación completa de una actualización (con reversión si falla la autocomprobación y con archivos
bloqueados), exportación (originales con el mismo hash y fecha; etiquetas leídas de vuelta en cada formato),
números de pista en 20 nombres de ejemplo, límites de peticiones que cuentan reintentos y Retry-After, y una
regresión del detector que reproduce el fallo de «todo a un lado» con pocas referencias.
En Windows se prueba además el Administrador de credenciales real.

### Compilación

GitHub Actions (`.github/workflows/build.yml`) ejecuta las pruebas en Linux y Windows, genera el paquete en
`windows-latest`, arranca el `.exe` con `--selftest` (modelo, ffmpeg, fpcalc, base de datos, Qt, análisis
real y reproducción de los 5 formatos) y deja el `.zip` como artefacto descargable de la ejecución.
La clave de AcoustID entra desde el secreto `ACOUSTID_API_KEY`; nunca está en el código.

En un Windows con Python 3.13: `powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1`.

**Publicar una versión**: sube `__version__` en `src/analizador_makina/__init__.py`, añade su sección en
`CHANGELOG.md` y sube una etiqueta `vX.Y.Z` (o créala desde la web de GitHub publicando una Release vacía
con esa etiqueta nueva sobre la rama: el flujo la completa con el paquete y las notas). `.github/workflows/release.yml` comprueba que la etiqueta
coincide con la versión, pasa las pruebas en Linux y Windows, genera el paquete, ejecuta `--selftest` y crea
la Release con el `.zip`, su `.sha256` y las notas de `CHANGELOG.md`. El actualizador de la app solo puede
descargarla si el repositorio es **público**.

### Fase 1 (prototipo por línea de comandos)

```
python -m analizador_makina.cli prototipo --melodia "D:\pruebas\melodicos" --vocal "D:\pruebas\vocales"
python -m analizador_makina.cli entrenar --salida src/analizador_makina/models/vocal_base.json
python -m analizador_makina.cli bpm --referencia bpm_conocidos.csv      # "archivo;bpm"
python -m analizador_makina.cli identificar [--discogs TOKEN]           # % identificados
```

`prototipo` compara cuatro candidatos de detección de voz (reglas sobre clases YAMNet; logística sobre
clases; logística sobre embeddings; ambos), muestra el acierto de melodía y vocal, la distribución de BPM y
el tiempo por tema, y guarda un CSV por tema con los fallos para revisarlos.

Cómo se mide el acierto (validación por **temas enteros**):
- El modelo usa un único vector por tema (media de sus fragmentos), así que **nunca** hay fragmentos de un
  mismo tema en entrenamiento y en prueba.
- Además se agrupan los duplicados (misma identidad de contenido, huella acústica casi idéntica o mismo
  artista y título normalizados) y cada grupo va entero a un lado.
- Validación cruzada anidada: el umbral de cada partición se elige con una validación interna que solo usa
  sus temas de entrenamiento.
- El acierto informado sale **solo** de los temas apartados; el CSV indica la partición y el grupo de cada uno.

`identificar --discogs TOKEN` usa ese token solo en esa ejecución (no se guarda); sin `--discogs`, usa el
conectado en la app.

## Licencia

Analizador Makina es software libre con licencia **GNU GPL v3** (archivo `LICENSE`): puedes usarlo,
estudiarlo, modificarlo y redistribuirlo, y si distribuyes una versión modificada debe seguir siendo GPL-3.0
y con su código fuente. El motivo de la GPL es que la exportación escribe etiquetas con **mutagen**
(GPL); mutagen se usa solo en el módulo de exportación y solo sobre las copias. El análisis sigue usando
tinytag, que solo lee. Los componentes de terceros (YAMNet, FFmpeg, fpcalc, Qt/PySide6, tinytag, mutagen y
demás) mantienen sus licencias: ver `THIRD_PARTY.md`.
