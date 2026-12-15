# TRQI-GEO · Plataforma web GPR + Magnetómetro

Plataforma web para procesar vuelos **UgCS SkyHub** con **GPR Zond Aero LF** y/o **magnetómetro Sensys MagDrone R1** y descargar los entregables de la skill `trqi-geo-gpr-magnetometro`:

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
- `trqigeo/`: motor de procesamiento de la skill (sin cambios)
- `geohammer/`: scripts para GeoHammer (marcador de anomalías y Sensor AGL)
- `tools/generar_datos_prueba.py`: datos sintéticos de prueba

La detección es automática: la interpretación de elementos lineales y la depuración de falsos positivos deben ser revisadas por un especialista.
