# TRQI-GEO · Plataforma web GPR + Magnetómetro

Motor: skill `trqi-geo-gpr-magnetometro` **v1.13.0** (ver *Novedades* al final).

Plataforma web con tres modos (selector **Equipo** en la barra lateral):

- **Dron (SkyHub):** vuelos con **GPR Zond Aero LF** y/o **magnetómetro Sensys MagDrone R1**.
- **Georradar terrestre Leica DS2000** (DS-2000 / Opera Duo): informe en el formato base del Km 42.
- **Georradar multicanal IDS Stream DP** (uMap / IQMaps): DWG exportado + `.iqproj`, informe en el formato base del Km 42.

En los tres modos se descargan los entregables de la skill `trqi-geo-gpr-magnetometro`:

- Informe técnico Word (formato Metal Torque G-01): solo MAG, solo GPR o integrado
- **Informe Entrega Cliente** (Word): contenido para el mandante, y lámina A3 en PDF con la planta del DXF
- DXF con perímetro, líneas, anomalías y perfiles GPR
- PDF de anomalías y PDF de perfiles GPR
- CSV de anomalías (coordenadas, cotas, profundidades, tipo probable, confianza, masa equivalente)
- CSV de replanteo GNSS (Trimble R12i) y KML para Google Earth
- Figuras del post-proceso, `resultado.json`, QC de vuelos de prueba y ZIP con todo

## Flujo en la plataforma
1. **Datos de vuelo**: arrastra los archivos (`*-position.csv`, `*-system.log`, `*-gpr-0.sgy`, `*-sensys.csv`, o un `.zip`). Se agrupan por la marca de fecha-hora del nombre. Confirma la antena de cada vuelo GPR (75 / 100 / 300 MHz), la base RTK fija y, si hace falta, la corrección dE/dN/dH.
2. **Proyecto**: sector, ciudad, personal, firmas, código del documento, contexto del sector, perímetro (automático, KML de UgCS o vértices) y fotos de terreno.
3. **Parámetros**: ε (por tipo de suelo), superficie GPR, cañerías automáticas o manuales, búsqueda de cables con corriente, objetos de control, informe de errores de campo, guía de suelos, parámetros del magnetómetro (desfase altímetro–sensor 1,24 m por defecto), confianza y numeración del replanteo.
4. **Procesar y resultados**: registro en vivo, indicadores, mapa por nivel de confianza, tabla filtrable, galería de figuras, avisos de adquisición y descargas.

`Guardar config.json` / `Cargar configuración` permite reutilizar los ajustes de un proyecto.

## Modo georradar terrestre Leica DS2000
1. **Puntos**: sube el CSV `PUNTO,NORTE,ESTE,COTA,DESCRIPTOR,PROF` (o ingrésalos en la tabla). Descriptores: `PERÍMETRO` (en orden de recorrido), `ANOMALÍA`, `TN` (terreno); cualquier otro nombre es un trazado (cañería). Columnas opcionales: `CONFIANZA`, `TIPO_PROBABLE`, `MOTIVO_CONFIANZA`, `DETALLE`. El botón **Ver ejemplo Km 42** carga el caso base.
2. **Datos crudos (opcional)**: sube la carpeta `Data` del equipo en .zip (`RAW_*.scan`, `Swath_*.pos`) para generar un radargrama por pasada (600 y 200 MHz) y elegir los que van al informe. El lector se validó con un solo proyecto: confirma ventana y paso en `OperaDuoV2.xml`.
3. **Proyecto**: portada (sector, solicitante, fecha, personal), datum/zona/EPSG, tipo de cota, velocidad de onda, textos del informe y replanteo.
4. **Trazados e imágenes**: nombre de cada cañería (el GPR no identifica material ni contenido: el nombre debe venir de letrero, plano o mandante), elementos superficiales, grilla, radargramas, fotos y láminas propias de CAD.
5. **Generar**: avisos a revisar, resumen de trazados, figuras, tabla, mapa y descargas: informe Word DS2000, DXF con perfiles ×10, PDF resumen A3, CSV de anomalías, CSV de replanteo (anomalías 201…, cañerías 301…), KML y ZIP.

Línea de comandos: `python ds2000/informe_ds2000.py config.json salida` (ejemplo en `ds2000/ejemplo_km42/`).

## Modo georradar multicanal IDS Stream DP
1. **Datos**: sube la carpeta `Survey_…` en .zip junto al `.iqproj` para verificar si cada punto es un reflejo del **suelo o del aire** (`leer_crudo.py`). Sin esa verificación el informe lo advierte; si una tubería es onda aérea, hay que excluirla para emitir. Sube también el `.dwg` exportado (polilíneas 3D de tuberías con z = −profundidad, cámaras y puntos COGO V1, V2…) y, si lo tienes, el `.iqproj`. La plataforma cruza ambos (profundidad punto a punto) y muestra los avisos: puntos que faltan, cotas COGO en pies, líneas auxiliares, filtro RTK Fix… Puedes completar la cota de terreno (Z) de cada punto. **Ver ejemplo Orlando Varas** carga el caso de referencia.
2. **Proyecto**: portada (lo vacío sale «Por completar»), datum, GNSS, velocidad (por defecto la de IQMaps; indica si está calibrada) y textos, incluida la consideración de posición si hay desfase.
3. **Áreas, servicios e imágenes**: grupos de vértices (p. ej. V1–V6 calzada, V7–V12 vereda), servicio de cada tubería (el color o la capa no son respaldo), ubicación, lámina de pasadas, vista 3D de IQMaps, radargramas y fotos.
4. **Generar**: avisos (desfase de perímetro, pendientes anómalas, velocidad sin calibrar), tabla de tuberías y descargas: informe Word Stream DP, DXF (planta, 3D y perfiles), PDF resumen, CSV de anomalías, CSV de replanteo (tuberías 301…, cámaras 801…), KML y ZIP.

**Requisito del servidor:** leer el DWG necesita **Node.js y npm** (`packages.txt` los instala en Streamlit Cloud; el `Dockerfile` también). La primera lectura descarga la librería `@mlightcad/libredwg-web` (≈ 12 MB, ~1 min).

Línea de comandos: `python stream_dp/leer_stream.py trabajo --dwg archivo.dwg --iqproj proyecto.iqproj` y `python stream_dp/informe_stream.py trabajo/config.json salida`.

## Instalación en Windows
1. Instala **Python 3.10+** desde python.org (marca *Add Python to PATH*).
2. Doble clic en `INSTALAR.bat` (una sola vez).
   Para el modo Stream DP instala también **Node.js** (nodejs.org, versión LTS).
3. Doble clic en `INICIAR.bat` → se abre http://localhost:8501.

Opcional: con **LibreOffice** instalado, el índice del informe sale con números de página.

## Linux / macOS
```bash
pip install -r requirements.txt
./iniciar.sh
```

## Publicarla en la web (para usarla desde cualquier lugar)
- **Docker** (servidor propio, Google Cloud Run, Render, Railway, etc.):
  ```bash
  docker build -t trqi-geo .
  docker run -p 8501:8501 trqi-geo
  ```
- **Streamlit Community Cloud**: sube esta carpeta a un repositorio de GitHub y créala desde share.streamlit.io con `app.py` como archivo principal.

Nota: el procesamiento es Python (SEG-Y, DXF, Word), por eso necesita un servidor; no puede correr como sitio estático en Firebase Hosting. Si quieres mantener el frontend en Firebase, puedes desplegar este contenedor en Cloud Run y enlazarlo.

## Probar sin datos reales
```bash
python tools/generar_datos_prueba.py datos_prueba
```
Genera un vuelo de magnetómetro y uno de GPR sintéticos (con objetos enterrados y una cañería) para recorrer todo el flujo.

## Estructura
- `app.py`: la plataforma web (Streamlit)
- `pagina_ds2000.py`: página del modo DS2000
- `pagina_stream.py`: página del modo Stream DP
- `stream_dp/`: lector DWG + IQMaps e informe Stream DP de la skill (con el ejemplo Orlando Varas)
- `bloque_cliente.py`: formulario del Informe Entrega Cliente, común a los tres modos
- `cliente/`: generador del Informe Entrega Cliente de la skill
- `trqigeo/`: motor de procesamiento de vuelos de la skill
- `ds2000/`: scripts del georradar terrestre DS2000 de la skill (informe, salidas, lector de datos crudos y ejemplo Km 42)
- `geohammer/`: scripts para GeoHammer (marcador de anomalías y Sensor AGL)
- `tools/generar_datos_prueba.py`: datos sintéticos de prueba

La detección es automática: la interpretación de elementos lineales y la depuración de falsos positivos deben ser revisadas por un especialista.

## Novedades de la v1.13.0 (desde la v1.10.3)
- **Cables eléctricos con corriente:** el magnetómetro busca la señal de la red (50 Hz). Si hay un cable, sale en rojo en planos, DXF y KML, con aviso de peligro y las anomalías cercanas marcadas. Que no se detecte **no significa que no exista**.
- **Informe Entrega Cliente** en los tres modos: ortofoto de fondo, hallazgos, comparación con un levantamiento anterior y verificación en terreno.
- **Control de adquisición GPR:** zona muerta, terreno oculto por la saturación, frecuencia de la antena y saltos de cota RTK. La superficie automática cambia sola a altímetro + retardo.
- **Informe de errores de campo** (Word; en PDF si el servidor tiene LibreOffice) y **guía de reconocimiento de suelos**.
- **Objetos de control:** tabla y figuras que comparan lo real con lo detectado.
- **Stream DP:** lectura de los datos crudos `Survey_…` y prueba suelo/aire.
- **Correcciones de la plataforma:** «Aplicar config» funciona en DS2000 y Stream DP. La configuración de Streamlit está ahora en `.streamlit/` (con punto): se aplican el tema y el límite de subida de 4.000 MB.

Diferencias con el código de la skill: `trqigeo/report.py` y `outputs.py` evitan una sintaxis exclusiva de Python 3.12; `adquisicion.py` acepta `position.csv` sin la columna `Elapsed`; `outputs.py` ya no falla en el DXF cuando hay dos cables; los avisos del informe de cliente llegan al registro de la página.
