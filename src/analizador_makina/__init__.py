"""Ordena tu música (nombre interno: Analizador Makina): analiza una biblioteca musical
sin tocar nunca los archivos."""

__version__ = "0.2.6"
# B11: nombre visible. Los identificadores internos NO cambian (paquete Python, ejecutable
# AnalizadorMakina.exe, carpeta de datos %APPDATA%\AnalizadorMakina, credenciales, nombre del
# .zip de las versiones y repositorio): el actualizador y los datos del usuario dependen de ellos.
APP_NAME = "Ordena tu música"
APP_DIR_NAME = "AnalizadorMakina"
REPO_URL = "https://github.com/Alumicat/Analizador-Makina"
GITHUB_REPO = "Alumicat/Analizador-Makina"
# Identificable siempre (MusicBrainz lo exige): nombre, versión y contacto
USER_AGENT = f"AnalizadorMakina/{__version__} ({REPO_URL})"
AUDIO_EXTENSIONS = (".mp3", ".flac", ".wav", ".m4a", ".ogg")
