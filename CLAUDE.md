# Ordena tu música (nombre interno: Analizador Makina)

App de escritorio portable para Windows (PySide6, Python 3.13), interfaz en español.

## Comandos
- `QT_QPA_PLATFORM=offscreen python -m pytest -q` - suite completa desde la raíz (Linux sin pantalla)
- `PYTHONPATH=src python -m analizador_makina.cli ...` - CLI sin instalar el paquete
- CI «Pruebas y paquete Windows» corre en cada push; `release.yml` publica al crear la etiqueta vX.Y.Z

## Reglas que no se rompen
- Los archivos de audio originales son de solo lectura: nunca mover, renombrar, borrar ni etiquetar. Solo las COPIAS exportadas llevan etiquetas.
- Nunca usar la fecha del archivo como año. Lo manual manda siempre. Cada dato muestra su origen.
- Sin telemetría: solo AcoustID, MusicBrainz, Discogs y la comprobación de actualizaciones en GitHub.
- La clave de AcoustID solo entra como secreto de GitHub `ACOUSTID_API_KEY`; el token de Discogs solo en el Administrador de credenciales de Windows. Nunca en código, repo ni registros.
- Nunca subir audio al repo. Nunca perder datos del usuario.
- Identificadores internos fijos (`APP_DIR_NAME`, `USER_AGENT`, nombre del .exe y del zip `AnalizadorMakina-X.Y.Z-windows.zip`): el actualizador depende de ellos.

## Base de datos y versiones
- Cambio de esquema = migración nueva en `migrations.py` (copia de seguridad antes) + prueba desde la versión anterior con datos de ejemplo.
- Todo `UPDATE tracks` automático lleva `locked=0` (filas «Completo»).
- Al subir `__version__`, añadir `## [X.Y.Z]` en `CHANGELOG.md` (lo exige una prueba) y no escribir versiones a mano en las pruebas.
- Las etiquetas y Releases las crea el usuario en la web de GitHub; no intentar crearlas desde la CI ni con la API.
- Sin PR ni fusión salvo que se pida. Los commits no llevan líneas `Claude-Session`.

## Empaquetado
- `docs/Guia para amigos - LEEME.txt` va en el zip; si cambian textos de la interfaz, actualizarla (`tests/test_guia.py` lo vigila).
- Icono: `src/analizador_makina/assets/icon.png` → `build/icon.ico` al compilar.

## Pruebas
- Las pruebas de GUI usan `qapp`, parchean `QMessageBox` y cuentan filas visibles con `w.proxy`, no con `w.model`.
- Clientes HTTP en pruebas: `sleep=lambda s: None`, `backoff=0` o `use_limits=False` para no esperar de verdad.
