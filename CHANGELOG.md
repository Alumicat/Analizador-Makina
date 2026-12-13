# Novedades

Formato: una sección por versión (`## [X.Y.Z] - fecha`). Las notas de cada Release
de GitHub salen de aquí.

## [0.2.1] - 2026-12-13

- Versión de prueba del actualizador: la barra de reproducción, sin ningún tema sonando, dice ahora
  «Ningún tema sonando · pulsa ▷ en una fila para escucharla» en vez de «Ningún tema».
- Sin cambios en la base de datos ni en tus datos.

## [0.2.0] - 2026-12-13

### Actualizaciones
- La aplicación comprueba al arrancar (como mucho una vez al día y sin bloquear) si hay
  una versión nueva, y también con **Ayuda → Buscar actualizaciones**. Sin internet no
  dice nada.
- «Actualizar ahora» descarga el paquete, comprueba su SHA-256, guarda una copia de la
  versión actual (carpeta `AnalizadorMakina.anterior`), instala la nueva y la vuelve a
  abrir. Si la nueva no pasa su autocomprobación, se restaura la anterior sola.
- Tus datos (biblioteca, escuchadas, comentarios, ajustes, referencias, modelo calibrado)
  están en `%APPDATA%\AnalizadorMakina` y el token de Discogs en el Administrador de
  credenciales de Windows: actualizar no los toca.
- La base de datos se migra con copia de seguridad previa (se guardan las 5 últimas en
  `copias_seguridad`) y, si algo falla, se deshace.

### Melodía / vocal
- Se analizan 6 ventanas de 15 s por tema. La calibración compara «media de las ventanas»
  con «mediana de la probabilidad por ventana» mediante validación por temas enteros y
  elige la mejor.
- Nuevo estado **Dudoso** cuando la probabilidad cae en la zona intermedia (0,35-0,65 por
  defecto, configurable en Ajustes), columna **Prob. vocal** y filtro.
- Corregido: con pocas referencias, una carpeta nueva podía irse entera a un lado
  (características casi constantes que se disparaban al escalar).
- Calibración: aviso de pocas referencias, «Reanalizar referencias», reparto previsto de
  la biblioteca y **Exportar datos de diagnóstico (sin audio)**.
- Las referencias analizadas con la 0.1.0 deben reanalizarse para usar las 6 ventanas.

### Tabla y detalle
- El tipo ya no cambia con un clic en la tabla: se corrige en el panel de detalle, con
  selector y confirmación.
- Casilla **Escuchada** de 24 px; marcada, la celda se pone verde.
- Columna **Género** editable y filtrable (Makina, Hardtrance, Hardcore, Otros; la lista
  se edita en Ajustes). Se sugiere a partir de Discogs/MusicBrainz y queda como
  «sugerido» hasta que lo confirmas. Los estilos que no encajan aparecen en
  Ajustes → Géneros → Estilos sin asignar.
- Campo **Enlace de Discogs** con «Usar»: acepta enlaces de release y de master; si hay
  varias pistas propone la que más se parece; aplica año, artista, título y sello con
  origen «manual (Discogs)».
- **Texto de búsqueda** editable con «Buscar de nuevo», y «Reintentar identificación» para
  la selección o para todos los sin identificar.

### Reproductor
- Barra más alta y contrastada, botones grandes, progreso grueso y tiempos legibles.
- La fila que suena se resalta (fondo, negrita y ▶) y el botón **Ir al tema** la encuentra
  aunque esté oculta por filtros o fuera de la vista.

### Identificación online
- Los números de pista del principio del nombre («01 - », «A1 », «CD1-12 »...) ya no
  entran en la búsqueda; si así no se encuentra nada, se reintenta con el nombre original.
- Avisos con el servicio y el código (p. ej. «MusicBrainz (musicbrainz.org): HTTP 503»).
- Límites estrictos (MusicBrainz 1 por segundo, AcoustID 3 por segundo) que cuentan los
  reintentos, respetan Retry-After y esperan cada vez más.
- Un tema que falla por el servicio o por la red queda «Pendiente de reintento» (no «sin
  identificar») y se reintenta al volver a analizar su carpeta.

### Exportar selección
- **Archivo → Exportar selección** (también en el menú del botón derecho): copia los
  temas a la carpeta que elijas; opcionalmente escribe en las **copias** año, género, BPM,
  tonalidad, tipo y comentario como etiquetas. Los originales no se modifican nunca. Los
  WAV se copian sin etiquetas.

### Licencia
- El proyecto pasa a GPL-3.0 (la exportación usa mutagen, GPL).
