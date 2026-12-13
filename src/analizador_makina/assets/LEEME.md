# Icono de la aplicación (B12)

Coloca aquí el icono como **`icono.png`** (cuadrado, fondo transparente, mínimo 256×256 px;
mejor 1024×1024). Con el archivo presente:

- La compilación (`scripts/build_exe.ps1`) genera `build/icono.ico` con `scripts/make_icon.py`
  (16, 20, 24, 32, 40, 48, 64, 128 y 256 px) y PyInstaller lo pone en `AnalizadorMakina.exe`
  (Explorador y barra de tareas).
- La aplicación lo carga como icono de la ventana.

Sin el archivo, todo funciona igual con el icono por defecto. No hay que tocar nada más.
