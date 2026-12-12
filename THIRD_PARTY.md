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

| Componente | Uso | Licencia | Origen |
|---|---|---|---|
| FFmpeg (build LGPL de BtbN) | decodificar fragmentos; plan B del reproductor | LGPL 2.1+ | github.com/BtbN/FFmpeg-Builds (variante `win64-lgpl`). Texto en `bin/FFMPEG_LICENSE.txt`. Código fuente: ffmpeg.org |
| fpcalc (Chromaprint 1.5.1) | huella acústica para AcoustID | LGPL 2.1+ (incluye FFmpeg LGPL) | github.com/acoustid/chromaprint/releases |

## Bibliotecas de Python

| Biblioteca | Licencia | Nota |
|---|---|---|
| PySide6 / Qt 6 (Essentials + Addons) | LGPL v3 | Enlazado dinámicamente (DLL separadas en el paquete); se puede sustituir. Qt Multimedia usa su propio FFmpeg LGPL. |
| onnxruntime | MIT | |
| numpy | BSD-3-Clause | |
| scipy | BSD-3-Clause | |
| **mutagen** | **GPL-2.0-or-later** | Ver aviso abajo. |
| requests | Apache 2.0 | dependencias: urllib3 (MIT), idna (BSD), charset-normalizer (MIT), certifi (MPL 2.0) |
| PyInstaller (solo para compilar) | GPL 2.0 con excepción de bootloader | La excepción permite distribuir el ejecutable con cualquier licencia. |

### ⚠ Aviso de licencia: mutagen (GPL)

mutagen es GPL-2.0-or-later. Distribuir el paquete con mutagen dentro obliga a que la aplicación completa
se distribuya bajo una licencia compatible con la GPL y con su código fuente disponible. Opciones:

1. **Licenciar Analizador Makina como GPL-3.0-or-later** (compatible con LGPL v3 de Qt y Apache 2.0 de
   YAMNet) y mantener el repositorio con el código accesible para quien reciba el .zip. **Recomendado.**
2. Sustituir mutagen por **tinytag** (MIT), que además es de solo lectura por diseño; habría que comprobar
   que lee bien todos los formatos y la fecha original.

Pendiente de decisión del propietario del repositorio. El repositorio todavía no tiene archivo LICENSE.

## Servicios online consultados

| Servicio | Datos enviados | Condiciones |
|---|---|---|
| AcoustID (api.acoustid.org) | huella acústica y duración | Servicio gratuito para uso no comercial; clave de aplicación propia. |
| MusicBrainz (musicbrainz.org) | artista y título | Datos principales CC0. Máx. 1 petición/s con User-Agent identificativo. |
| Discogs (api.discogs.com) | artista y título, con el token del usuario | Condiciones de la API de Discogs; ~60 peticiones/min autenticado. |
