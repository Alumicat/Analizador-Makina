# Analizador Makina

Aplicación de escritorio para Windows que analiza una biblioteca de música (makina, hardtrance, hardcore…)
y muestra por tema el **año**, si es **melodía o vocal**, el **BPM**, la **tonalidad**, la **duración** y la
**calidad**.

**Tus archivos nunca se tocan**: no se mueven, no se renombran, no se borran y no se les escriben etiquetas.
Todo lo que la app descubre o corriges vive en su propia base de datos.

---

## Guía para amigos (sin conocimientos técnicos)

### 1. Descargar y abrir

1. Descarga el archivo `AnalizadorMakina-…-windows.zip`.
2. Haz clic derecho sobre él → **Extraer todo…** → **Extraer**. (No lo abras desde dentro del .zip.)
3. Entra en la carpeta `AnalizadorMakina` y haz doble clic en **AnalizadorMakina.exe**.

No hace falta instalar nada ni ser administrador. Para quitarla, borra la carpeta.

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
3. Opcional pero recomendado: configura el **token de Discogs** (ver más abajo) para encontrar más años.
4. Recomendado: **Herramientas → Calibración** con 10-20 temas tuyos para que el detector de melodía/vocal
   aprenda tu criterio.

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
| Escuchada | Casilla de un clic. Con varias filas seleccionadas, marca o desmarca todas. Se marca sola tras 15 s sonando (configurable). |
| Artista, Título | De la etiqueta o del nombre del archivo. Doble clic para corregir. |
| Año | Doble clic para corregir. En el panel de detalle ves las candidatas online y eliges una con un clic. |
| Tipo | Melodía o Vocal. Un clic lo cambia. |
| BPM, Tono | Del análisis. Doble clic para corregir (el tono acepta `8A`, `Am`, `La menor`…). |
| Comentario | Texto libre. Doble clic en la tabla o en el panel de detalle. |
| Origen del año | Etiqueta, Online, Manual, **Revisar** (hay candidatas, elige tú) o **Sin identificar**. |

- Lo que corriges a mano aparece en **negrita** y **ningún análisis posterior lo cambia**.
- Pasa el ratón por encima de un dato para ver **de dónde viene**.
- Clic derecho en la cabecera para **mostrar u ocultar columnas**; arrastra los bordes para cambiar el ancho.
- Los **filtros** se combinan; **Limpiar filtros** los quita todos.
- **Archivo → Exportar a CSV** guarda lo que estás viendo (con los filtros aplicados). Se abre con Excel.
- Si un archivo ya no está en su sitio, el tema queda como **No encontrado** sin perder nada; si añades la
  carpeta nueva y la analizas, se recupera solo (escuchada, comentarios y correcciones incluidos).
- Quitar una carpeta de la lista **no borra** sus datos ni toca sus archivos.

### 6. Token de Discogs (opcional)

Con el token, la app encuentra el año de muchos más temas de makina y hardcore. Sin él funciona igual.
En **Ajustes** (o en la pantalla de bienvenida) pulsa **"¿Cómo consigo el token de Discogs?"**:

1. Entra en discogs.com e inicia sesión. Si no tienes cuenta, crea una gratuita con "Registrarse" y confirma el correo.
2. Con la sesión iniciada, pulsa **"Abrir página de Discogs"**. Si no se abre, ve a
   https://www.discogs.com/settings/developers, o entra en tu perfil → *Settings* → pestaña *Developers*.
3. Pulsa **"Generate new token"**.
4. Aparece una cadena larga de letras y números: es tu token. Selecciónala entera y cópiala con **Ctrl+C**.
5. Vuelve a la app, pégalo en **"Token de Discogs"** con **Ctrl+V** y pulsa **"Probar token"**.
6. Si aparece el aviso verde, pulsa **"Guardar"**. No tendrás que repetirlo.

- **El token es personal: no se lo des a nadie.** Para anularlo, vuelve a esa página y genera uno nuevo.
- Discogs limita las consultas a unas **60 por minuto**: con miles de temas la búsqueda puede tardar **más
  de una hora**. Es normal y puede quedarse en segundo plano.

> Pendiente de comprobar: no se ha podido verificar todavía que la página y el texto del botón de Discogs
> sigan exactamente así. Si ves algo distinto, avisa para actualizar el tutorial.

### 7. Calibración (Herramientas → Calibración)

1. **Añadir temas de referencia**: elige 10-20 temas sueltos que conozcas bien (mínimo 5 melódicos y 5
   vocales). No se mueven ni se copian.
2. Cuando estén analizados, escribe o confirma los datos reales (tipo, BPM, tono, año). Lo confirmado queda
   **verificado** (en verde).
3. **Calcular calibración**: muestra el acierto de melodía/vocal, el error medio de BPM, cuántos años
   coinciden con lo identificado y cuántos quedaron sin identificar.
4. Propone **reentrenar el detector de melodía/vocal** con tus temas (con su umbral) y un **rango de BPM**.
   Tú decides si aplicarlo; **Volver a valores por defecto** lo deshace.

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
**MusicBrainz** (artista y título) y **Discogs** (artista y título, solo si pones token). Sin telemetría.

---

## Limitaciones conocidas (honestas)

- **Melodía/vocal necesita entrenamiento con música real.** Prueba hecha: con voz mezclada sobre música, las
  clases "Speech"/"Singing" de YAMNet casi no se activan (domina "Music"); lo que sí separa vocal de melodía
  es el *embedding* interno de YAMNet, y eso necesita ejemplos etiquetados. Hasta que se entrene el modelo
  base con temas reales, o el usuario calibre, el **Tipo queda "Sin clasificar"** en lugar de inventarse.
  Incluso entrenado habrá errores en la frontera: voces muy cortas pero repetidas, vocoder o voces
  robóticas, temas con voz solo en el break, screeches del hardcore.
- **Año**: mucha makina de los 90 salió solo en vinilo y no está en AcoustID ni en MusicBrainz; sin token de
  Discogs se identificarán bastantes menos temas, y con token, muchos quedarán en **Revisar** porque Discogs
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
  tags.py                etiquetas (solo lectura: el archivo se abre en 'rb')
  identity.py            identidad por contenido (hash del audio sin etiquetas + tamaño)
  tempo.py, musical_key.py, vocal.py, analysis.py   análisis de audio por fragmentos
  online/                AcoustID, MusicBrainz, Discogs, límites, reintentos, identificación
  calibration.py, cli.py, app.py (--selftest)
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
calibración e interfaz sin pantalla.

### Compilación

GitHub Actions (`.github/workflows/build.yml`) ejecuta las pruebas en Linux y Windows, genera el paquete en
`windows-latest`, arranca el `.exe` con `--selftest` (modelo, ffmpeg, fpcalc, base de datos, Qt, análisis
real y reproducción de los 5 formatos) y deja el `.zip` como artefacto descargable de la ejecución.
La clave de AcoustID entra desde el secreto `ACOUSTID_API_KEY`; nunca está en el código.

En un Windows con Python 3.13: `powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1`.

### Fase 1 (prototipo por línea de comandos)

```
python -m analizador_makina.cli prototipo --melodia "D:\pruebas\melodicos" --vocal "D:\pruebas\vocales"
python -m analizador_makina.cli entrenar --salida src/analizador_makina/models/vocal_base.json
python -m analizador_makina.cli bpm --referencia bpm_conocidos.csv      # "archivo;bpm"
python -m analizador_makina.cli identificar [--discogs TOKEN]           # % identificados
```

`prototipo` compara cuatro candidatos de detección de voz con validación cruzada (reglas sobre clases
YAMNet; logística sobre clases; logística sobre embeddings; ambos), muestra el acierto de melodía y vocal,
la distribución de BPM y el tiempo por tema, y guarda un CSV con los fallos para revisarlos.
