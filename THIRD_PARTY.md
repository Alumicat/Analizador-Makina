# Componentes de terceros y licencias

## Modelo de detección de voz

**Elegido: YAMNet** (Google, `tensorflow/models`, `research/audioset/yamnet`). Licencia **Apache 2.0**.

- Pesos: `https://storage.googleapis.com/audioset/yamnet.h5` (publicados por Google con el código, Apache 2.0).
- Conversión a ONNX: `scripts/build_yamnet_onnx.py` reproduce la arquitectura (MobileNet v1) e integra la
  normalización por lotes en las convoluciones. **Verificado** contra el modelo original en TensorFlow 2.22:
  diferencia máxima 6·10⁻⁶ en puntuaciones y 2·10⁻⁵ en embeddings.
- Modificación respecto al original (Apache 2.0, §4b): formato ONNX con BN integrada; entrada log-mel
  calculada en numpy (`vocal.py`) con la misma definición que `features.py`.
- Lista de clases `yamnet_class_map.csv` (AudioSet ontology, CC BY 4.0, Google).

Candidatos evaluados o descartados:

| Candidato | Licencia | Decisión |
|---|---|---|
| YAMNet, clases "Speech/Singing/Rapping" + reglas | Apache 2.0 | Descartado como detector principal: con voz mezclada sobre música casi no se activan (prueba en el repositorio, 0 % de vocales detectadas). Se conserva como candidato A de la fase 1 para comparar. |
| YAMNet, embeddings + regresión logística entrenable | Apache 2.0 (+ código propio) | **Elegido** provisionalmente (candidato C/D). Se confirmará con las carpetas de prueba del usuario (fase 1). |
| PANNs CNN14 | MIT | No evaluado todavía: Zenodo/HuggingFace no son accesibles desde el entorno de desarrollo. Es el siguiente candidato si YAMNet no llega al 85 % con música real. |
| Essentia voice_instrumental | CC BY-NC-ND 4.0 | Excluido por decisión del usuario (solo licencias libres). |
| Demucs u otros separadores de fuentes | MIT | Descartado por velocidad (5.000 temas en un PC normal). |

El clasificador logístico (`vocal.py`) y sus pesos entrenados son código y datos propios del proyecto.

## Programas incluidos en el paquete

Revisado el 12-12-2026 sobre los binarios que descarga `scripts/build_exe.ps1`:

| Componente | Uso | Licencia del binario | Cómo se ha comprobado |
|---|---|---|---|
| `ffmpeg.exe`, `ffprobe.exe` (BtbN/FFmpeg-Builds, variante `win64-lgpl`) | decodificar fragmentos; plan B del reproductor | **LGPL 3.0 o posterior** | La variante `lgpl` de BtbN se configura con `--enable-version3` y sin `--enable-gpl` (`variants/defaults-lgpl.sh`, licencia `COPYING.LGPLv3`). Ojo: no es LGPL 2.1, es LGPL v3 por `version3`. |
| `fpcalc.exe` (Chromaprint 1.5.1, release oficial) | huella acústica para AcoustID | Chromaprint **MIT** + FFmpeg 4.4.1 enlazado estáticamente **LGPL 2.1 o posterior** | Las cadenas del .exe incluyen la configuración de FFmpeg (sin `--enable-gpl` ni `--enable-nonfree`) y `libavcodec license: LGPL version 2.1 or later`. |

Garantías en el build:

- `build_exe.ps1` ejecuta `ffmpeg -buildconf` y `ffprobe -buildconf` y **aborta** si aparece `--enable-gpl` o
  `--enable-nonfree`; comprueba también que `-L` declara la LGPL y que `fpcalc.exe` declara FFmpeg LGPL.
- El paquete lleva `bin/FFMPEG_LICENSE.txt` (texto de la licencia del build) y `bin/FUENTES_FFMPEG_FPCALC.txt`
  con la versión exacta de ffmpeg, el enlace al commit de su código fuente, la configuración usada y los
  enlaces al código de Chromaprint 1.5.1 y FFmpeg 4.4.1.
- Se usan como programas separados (se invocan por línea de comandos, no se enlazan con la aplicación), así
  y quien reciba el .zip puede sustituirlos por otra compilación.
- Limitación: BtbN publica `latest` cada día, así que la versión exacta de ffmpeg cambia entre builds; por eso
  se registra en `FUENTES_FFMPEG_FPCALC.txt` en cada paquete.

## Bibliotecas de Python

| Biblioteca | Licencia | Nota |
|---|---|---|
| Python 3.13 (intérprete incluido por PyInstaller) | PSF License | |
| PySide6 / Qt 6 (Essentials + Addons) | LGPL v3 | Enlazado dinámicamente (DLL separadas en el paquete); se pueden sustituir. Qt Multimedia usa su propio FFmpeg LGPL. |
| tinytag 2.3.2 | MIT | Lectura de etiquetas en el análisis; abre los archivos en modo `rb` (solo lectura) y no puede escribir. |
| mutagen 1.48.1 | GPL 2.0 o posterior | **Solo** en `export.py` (Exportar selección), para escribir etiquetas en las **copias**. Ningún otro módulo lo importa (hay una prueba que lo comprueba). Su licencia GPL es el motivo de que el proyecto sea GPL-3.0. |
| onnxruntime | MIT | |
| numpy | BSD-3-Clause | |
| scipy | BSD-3-Clause | |
| requests | Apache 2.0 | dependencias: urllib3 (MIT), idna (BSD-3), charset-normalizer (MIT), certifi (MPL 2.0) |
| PyInstaller (solo para compilar) | GPL 2.0 con excepción de bootloader | La excepción permite distribuir el ejecutable con cualquier licencia. |

Analizador Makina se distribuye bajo **GPL-3.0** (archivo `LICENSE`, texto oficial de la FSF), porque el
paquete incluye mutagen (GPL 2.0 o posterior). Todas las licencias anteriores son compatibles con
distribuir el conjunto bajo GPL-3.0: Apache 2.0, MIT, BSD, PSF, MPL 2.0 y LGPL v3 lo son con la GPL v3.
El código fuente completo está en https://github.com/Alumicat/Analizador-Makina.

## Servicios online consultados

| Servicio | Datos enviados | Condiciones |
|---|---|---|
| GitHub (api.github.com, github.com) | nada propio: solo se consulta la última versión publicada y se descarga el paquete | Una consulta como mucho cada 24 h (desactivable en Ajustes) o al pulsar «Buscar actualizaciones». |
| AcoustID (api.acoustid.org) | huella acústica y duración | Servicio gratuito para uso no comercial; clave de aplicación propia. |
| MusicBrainz (musicbrainz.org) | artista y título | Datos principales CC0. Máx. 1 petición/s con User-Agent identificativo. |
| Discogs (api.discogs.com) | artista y título, con el token personal del usuario (sin clave de aplicación embebida ni OAuth) | Condiciones de la API de Discogs; ~60 peticiones/min autenticado. |
