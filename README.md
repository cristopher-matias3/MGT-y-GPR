# TRQI-GEO · Plataforma web GPR + Magnetómetro

Plataforma web con dos modos (selector **Equipo** en la barra lateral):

- **Dron (SkyHub):** vuelos con **GPR Zond Aero LF** y/o **magnetómetro Sensys MagDrone R1**.
- **Georradar terrestre Leica DS2000** (DS-2000 / Opera Duo): informe en el formato base del Km 42.

En ambos modos se descargan los entregables de la skill `trqi-geo-gpr-magnetometro`:

- Informe técnico Word (formato Metal Torque G-01): solo MAG, solo GPR o integrado
- DXF con perímetro, líneas, anomalías y perfiles GPR
- PDF de anomalías y PDF de perfiles GPR
- CSV de anomalías (coordenadas, cotas, profundidades, tipo probable, confianza, masa equivalente)
- CSV de replanteo GNSS (Trimble R12i) y KML para Google Earth
- Figuras del post-proceso, `resultado.json`, QC de vuelos de prueba y ZIP con todo

## Flujo en la plataforma
1. **Datos de vuelo**: arrastra los archivos (`*-position.csv`, `*-system.log`, `*-gpr-0.sgy`, `*-sensys.csv`, o un `.zip`). Se agrupan por la marca de fecha-hora del nombre. Confirma la antena de cada vuelo GPR (75 / 100 / 300 MHz), la base RTK fija y, si hace falta, la corrección dE/dN/dH.
2. **Proyecto**: sector, ciudad, personal, firmas, código del documento, contexto del sector, perímetro (automático, KML de UgCS o vértices) y fotos de terreno.
3. **Parámetros**: ε (por tipo de suelo), superficie GPR, cañerías automáticas o manuales, parámetros del magnetómetro (desfase altímetro–sensor 1,24 m por defecto), confianza y numeración del replanteo.
4. **Procesar y resultados**: registro en vivo, indicadores, mapa por nivel de confianza, tabla filtrable, galería de figuras, avisos de adquisición y descargas.

`Guardar config.json` / `Cargar configuración` permite reutilizar los ajustes de un proyecto.

## Modo georradar terrestre Leica DS2000
1. **Puntos**: sube el CSV `PUNTO,NORTE,ESTE,COTA,DESCRIPTOR,PROF` (o ingrésalos en la tabla). Descriptores: `PERÍMETRO` (en orden de recorrido), `ANOMALÍA`, `TN` (terreno); cualquier otro nombre es un trazado (cañería). Columnas opcionales: `CONFIANZA`, `TIPO_PROBABLE`, `MOTIVO_CONFIANZA`, `DETALLE`. El botón **Ver ejemplo Km 42** carga el caso base.
2. **Datos crudos (opcional)**: sube la carpeta `Data` del equipo en .zip (`RAW_*.scan`, `Swath_*.pos`) para generar un radargrama por pasada (600 y 200 MHz) y elegir los que van al informe. El lector se validó con un solo proyecto: confirma ventana y paso en `OperaDuoV2.xml`.
3. **Proyecto**: portada (sector, solicitante, fecha, personal), datum/zona/EPSG, tipo de cota, velocidad de onda, textos del informe y replanteo.
4. **Trazados e imágenes**: nombre de cada cañería (el GPR no identifica material ni contenido: el nombre debe venir de letrero, plano o mandante), elementos superficiales, grilla, radargramas, fotos y láminas propias de CAD.
5. **Generar**: avisos a revisar, resumen de trazados, figuras, tabla, mapa y descargas: informe Word DS2000, DXF con perfiles ×10, PDF resumen A3, CSV de anomalías, CSV de replanteo (anomalías 201…, cañerías 301…), KML y ZIP.

Línea de comandos: `python ds2000/informe_ds2000.py config.json salida` (ejemplo en `ds2000/ejemplo_km42/`).

## Instalación en Windows
1. Instala **Python 3.10+** desde python.org (marca *Add Python to PATH*).
2. Doble clic en `INSTALAR.bat` (una sola vez).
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
- `trqigeo/`: motor de procesamiento de vuelos de la skill (sin cambios)
- `ds2000/`: scripts del georradar terrestre DS2000 de la skill (informe, salidas, lector de datos crudos y ejemplo Km 42)
- `geohammer/`: scripts para GeoHammer (marcador de anomalías y Sensor AGL)
- `tools/generar_datos_prueba.py`: datos sintéticos de prueba

La detección es automática: la interpretación de elementos lineales y la depuración de falsos positivos deben ser revisadas por un especialista.
