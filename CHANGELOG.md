# Novedades

Formato: una sección por versión (`## [X.Y.Z] - fecha`). Las notas de cada Release
de GitHub salen de aquí.

## [0.2.6] - 2026-12-15

### Identificación
- **Discogs con texto libre**: si la búsqueda por artista y pista no da nada, se busca «artista título»
  como en la web de Discogs. Encuentra grafías distintas («DJ X (2)», «Tema (Original Mix)»). La pista se
  sigue comprobando en el disco (título, artista y duración).
### Panel de detalle
- **Buscar en la web**: botones **Bandcamp**, **Discogs**, **YouTube** y **Web** que abren tu navegador
  predeterminado con el texto de búsqueda. La app no lee esas páginas: si encuentras el dato, escríbelo a
  mano. Funcionan también en temas «Completo».
- **Ajustes → General → Buscador del botón «Web»**: Google (por defecto), Bing, DuckDuckGo o Brave Search.
### Ajustes a salvo
- Cada vez que se guardan los ajustes queda una copia `config.json.bak`. Si `config.json` no se puede leer,
  se recuperan de esa copia (antes se volvía a los valores de fábrica sin avisar, con lo que se perdía,
  por ejemplo, tu lista de géneros). El archivo dañado se conserva como `config.json.dañado-<fecha>`.
- Si Windows bloquea el archivo un momento (antivirus, indexador), se reintenta en vez de fallar.

La base de datos no cambia. La configuración gana un ajuste (buscador del botón «Web»).

## [0.2.5] - 2026-12-13

### Correcciones
- **«database is locked»**: mientras la identificación esperaba a MusicBrainz (reintentos cuando el servicio
  está ocupado), la base de datos quedaba bloqueada para todo lo demás. El análisis se paraba con
  «Error en el análisis» y marcar un tema como escuchado fallaba. Ahora la identificación guarda antes de
  esperar a la red y no bloquea nada.

### Identificación
- **Discogs antes que MusicBrainz** en la búsqueda por título (si Discogs está conectado). MusicBrainz
  solo se consulta si Discogs no encuentra el tema con seguridad. Antes, con MusicBrainz caído (HTTP 503)
  Discogs no llegaba a consultarse y el tema quedaba pendiente. La huella acústica (AcoustID) sigue
  siendo lo primero. Si Discogs no está seguro y MusicBrainz falla, el tema queda «Pendiente de
  reintento» como antes.

Ni la base de datos ni la configuración cambian.

## [0.2.4] - 2026-12-13

### Guía para amigos
- El zip incluye **Guia para amigos - LEEME.txt**, junto a `AnalizadorMakina.exe`: cómo descargar, abrir,
  actualizar y usar la app sin conocimientos técnicos. Se abre con el Bloc de notas.
### Icono
- Icono propio (barras de ecualizador en degradado rosa-cian sobre fondo morado) en el `.exe`, la ventana y
  la barra de tareas.

Ni la base de datos ni la configuración cambian.

## [0.2.3] - 2026-12-13

### Correcciones
- **Escaneo con varias carpetas**: desde la 0.2.0, «Analizar todo» se paraba tras la primera carpeta
  (error `KeyError: 'retry'` en el registro) y las demás no se escaneaban. Ahora se escanean todas. Al
  terminar, el aviso dice también cuántos temas pendientes de reintento vuelven a buscarse.
- **Volver a ver todas las carpetas**: la lista de carpetas empieza por **Todas las carpetas** (doble clic
  para ver todo) y, mientras ves una sola, el botón 📁 *carpeta* ✕ de la barra de filtros quita ese filtro
  sin borrar los demás. «Quitar carpeta» y «Analizar esta carpeta» no actúan sobre «Todas las carpetas».
- **MusicBrainz (y AcoustID y Discogs) cuando responden «ocupado» (HTTP 503/429)**: los reintentos se
  espacian 2, 4, 8 y 16 s (el `Retry-After` del servidor es el mínimo) y, si un tema agota los intentos,
  el servicio descansa 60 s antes de la siguiente petición. Ese tema queda «Pendiente de reintento»
  y se vuelve a buscar en el siguiente escaneo, como antes. Mientras dura esa espera la barra de estado
  lo dice («MusicBrainz … está ocupado: se espera N s») y **Cancelar** o cerrar la ventana responden al
  momento (el tema se queda en la cola sin cambios). Las consultas que lanzas tú a mano (asistente de
  Discogs, enlace de Discogs) no esperan ese descanso.
- Si una carpeta da un error inesperado al escanear, se registra y se sigue con las demás.
- La Release de GitHub se titula «Ordena tu música X.Y.Z».

Sin cambios en la base de datos ni en la configuración: no hay migración.

## [0.2.2] - 2026-12-13

### Nombre
- La aplicación pasa a llamarse **Ordena tu música** (título de la ventana, Acerca de, avisos).
  El ejecutable sigue siendo `AnalizadorMakina.exe`, la carpeta de datos `%APPDATA%\AnalizadorMakina`
  y el paquete `AnalizadorMakina-X.Y.Z-windows.zip`: el actualizador y tus datos no cambian de sitio.

### Reproducir
- El botón de la primera columna es ahora un icono dibujado (triángulo de play de 18 px, color de
  acento, nítido en pantallas de alta densidad) que se resalta al pasar el ratón.
- En la fila que suena aparece el icono de pausa; un clic alterna pausa y reproducir.

### Calibración por género y tipo
- La calibración es una **pestaña** de la ventana principal: la barra de reproducción sigue visible y
  puedes escuchar los temas mientras los revisas.
- Una **sección por género y tipo** (Makina melódico, Makina vocal, Hardtrance melódico...), generadas
  desde la lista de géneros de Ajustes («Otros» no tiene secciones). Si añades un género, aparecen sus dos
  secciones.
- Cada sección: **Añadir temas de referencia ...** (varios archivos a la vez o arrastrando desde el
  Explorador), reproducir, mover a otra sección (uno o varios), quitar, contador y aviso si tiene menos de 10.
- Añadir un tema a una sección le confirma su tipo y su género; moverlo los cambia. Quitarlo de las
  referencias no lo borra de la biblioteca ni toca el archivo (sus datos se quedan como manuales).
- **Reentrenar**: entrena el detector de tipo con todas las secciones y muestra el acierto por sección, la
  matriz de confusión y la lista de referencias que el modelo no reconoce como de su sección, para
  revisarlas escuchándolas. Nada se aplica sin confirmar.
- **Género por audio**: solo se puede activar si cada género tiene al menos 10 referencias y el acierto en
  temas apartados supera el 80 %. Si no, la app dice por qué y no sugiere nada. Lo sugerido aparece como
  «Sugerido (audio)» y nunca cambia un género que ya tengas.
- «Exportar datos de diagnóstico (sin audio)» incluye ahora el género y la sección.
- Tus referencias anteriores con el tipo confirmado pasan a la sección temporal **Sin género asignado**
  de su tipo; desde ahí se mueven a su género seleccionando varias a la vez. No se pierde ninguna.

### Filas completas
- Nueva columna **Completo** (casilla y candado). Una fila completa queda bloqueada: no se puede editar ni
  desde la tabla ni desde el panel de detalle, y no la cambian el reanálisis, la identificación, un enlace
  de Discogs, la calibración ni las migraciones. Las acciones en bloque la saltan y dicen cuántas.
- Siguen funcionando: la propia casilla, Escuchada (también la automática), abrir carpeta, reproducir,
  exportar y el estado «no encontrado».
- Desmarcarla pide confirmación. Si al marcarla faltan año, tipo o género, la app avisa.
- Las filas completas tienen un tono suave. Hay un filtro «Completo: sí/no» y un contador en la barra de
  estado. No se usan como referencia: el entrenamiento usa solo las secciones de la calibración.

### Datos
- La base de datos pasa al esquema 3, con copia de seguridad previa. La autocomprobación (también la que
  se hace tras actualizar) migra una base de datos de ejemplo con referencias antes de dar el visto bueno.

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
