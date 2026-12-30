"""Plataforma web de procesamiento GPR + magnetómetro (SkyHub).

Ejecutar:  streamlit run app.py   (o doble clic en INICIAR.bat)"""
import os, io, json, glob, shutil, tempfile, zipfile, datetime, traceback
import numpy as np, pandas as pd
import streamlit as st

import bloque_cliente
from trqigeo import __version__, core, electrico, pipeline, run as trun

st.set_page_config(page_title='GPR + Magnetómetro · Procesamiento', page_icon='🛰️', layout='wide')

# ------------------------------------------------------------------ estilo
st.markdown("""
<style>
  .block-container {padding-top: 1.6rem; max-width: 1400px;}
  .trqi-hero {background: linear-gradient(120deg,#0b2545 0%,#13315c 55%,#1d4e89 100%); color:#fff;
              border-radius:14px; padding:22px 28px; margin-bottom:18px;}
  .trqi-hero h1 {color:#fff; font-size:1.7rem; margin:0 0 4px 0;}
  .trqi-hero p {color:#cfe0f5; margin:0; font-size:0.95rem;}
  .trqi-badge {display:inline-block; background:#f4a259; color:#0b2545; border-radius:999px; padding:2px 10px;
               font-size:0.75rem; font-weight:700; margin-right:6px;}
  .trqi-card {border:1px solid #e3e8ef; border-radius:12px; padding:14px 16px; background:#fff;}
  .trqi-step {font-weight:700; color:#1d4e89; letter-spacing:.02em; text-transform:uppercase; font-size:.8rem;}
  div[data-testid="stMetricValue"] {color:#0b2545;}
  .conf-alta {color:#1a7f37; font-weight:700;} .conf-media {color:#b7791f; font-weight:700;} .conf-baja {color:#c53030; font-weight:700;}
</style>""", unsafe_allow_html=True)


# ------------------------------------------------------------------ estado de sesión
ss = st.session_state
if 'work' not in ss:
    ss.work = tempfile.mkdtemp(prefix='trqigeo_')
    ss.entrada = os.path.join(ss.work, 'entrada'); os.makedirs(ss.entrada, exist_ok=True)
    ss.subidos = set(); ss.resultado = None; ss.log = []; ss.cfg_cargada = {}

ENTRADA = ss.entrada
C = ss.cfg_cargada  # valores por defecto desde un config.json cargado


def cv(path, default):
    """Valor del config cargado (ruta 'a.b'), o el por defecto."""
    d = C
    for k in path.split('.'):
        if not isinstance(d, dict) or k not in d: return default
        d = d[k]
    return d


def guardar_subidos(files):
    n = 0
    for uf in files or []:
        key = (uf.name, uf.size)
        if key in ss.subidos: continue
        dest = os.path.join(ENTRADA, os.path.basename(uf.name))
        with open(dest, 'wb') as f: f.write(uf.getbuffer())
        if uf.name.lower().endswith('.zip'):
            with zipfile.ZipFile(dest) as z:
                for m in z.namelist():
                    if m.endswith('/') or '..' in m or m.startswith('/'): continue
                    out = os.path.join(ENTRADA, 'zip_' + os.path.splitext(uf.name)[0], m)
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    with z.open(m) as src, open(out, 'wb') as dst: shutil.copyfileobj(src, dst)
            os.remove(dest)
        ss.subidos.add(key); n += 1
    return n


def leer(path):
    """Contenido diferido para st.download_button: el archivo se lee recién al hacer clic."""
    return lambda: open(path, 'rb').read()


MIMES = {'.zip': 'application/zip', '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
         '.pdf': 'application/pdf', '.dxf': 'application/dxf', '.csv': 'text/csv', '.kml': 'application/vnd.google-earth.kml+xml',
         '.png': 'image/png', '.json': 'application/json', '.txt': 'text/plain'}


def clave_descarga():
    """Contraseña de descarga desde los Secrets de Streamlit (DESCARGA_PASSWORD) o la variable de entorno del mismo nombre.
    Sin contraseña configurada, las descargas quedan libres (uso local)."""
    try:
        v = st.secrets.get('DESCARGA_PASSWORD')
    except Exception:
        v = None
    return str(v or os.environ.get('DESCARGA_PASSWORD') or '')


def descargas_bloqueadas():
    return bool(clave_descarga()) and not ss.get('descarga_ok')


def candado(key='candado'):
    """Formulario para desbloquear las descargas. Devuelve True si están disponibles."""
    import hmac, time
    if not descargas_bloqueadas(): return True
    with st.form(key, border=True):
        st.markdown('🔒 **Las descargas están protegidas.** Ingresa la contraseña para descargar los documentos.')
        a, b = st.columns([3, 1])
        pw = a.text_input('Contraseña', type='password', label_visibility='collapsed', placeholder='Contraseña de descarga')
        ok = b.form_submit_button('Desbloquear', type='primary', width='stretch')
    if ok:
        espera = ss.get('descarga_bloqueo_hasta', 0) - time.time()
        if espera > 0:
            st.error(f'Demasiados intentos. Espera {int(espera) + 1} s.')
        elif hmac.compare_digest(pw.encode(), clave_descarga().encode()):
            ss.descarga_ok = True; ss.descarga_fallos = 0; st.rerun()
        else:
            ss.descarga_fallos = ss.get('descarga_fallos', 0) + 1
            if ss.descarga_fallos >= 5: ss.descarga_bloqueo_hasta = time.time() + 60; ss.descarga_fallos = 0
            st.error('Contraseña incorrecta.')
    return False


def boton_descarga(st_obj, label, path, **kw):
    if descargas_bloqueadas():
        kw.pop('on_click', None)
        st_obj.button('🔒 ' + label, disabled=True, help='Ingresa la contraseña de descarga para habilitar este botón.',
                      **{k_: v for k_, v in kw.items() if k_ in ('key', 'width', 'type')})
        return
    st_obj.download_button(label, leer(path), os.path.basename(path), MIMES.get(os.path.splitext(path)[1].lower(), 'application/octet-stream'),
                           on_click='ignore', **kw)


def fmt_bytes(n):
    for u in ('B', 'KB', 'MB', 'GB'):
        if n < 1024: return f'{n:.0f} {u}'
        n /= 1024
    return f'{n:.1f} TB'


# ------------------------------------------------------------------ barra lateral
MODOS = ['🚁 Dron · GPR + Magnetómetro (SkyHub)', '🚶 Georradar terrestre · Leica DS2000', '🛣️ Georradar multicanal · IDS Stream DP']
with st.sidebar:
    st.markdown('### 🛰️ GPR + Magnetómetro')
    st.caption(f'Procesamiento de prospecciones geofísicas · motor v{__version__}')
    modo_equipo = st.radio('Equipo', MODOS, key='modo_equipo')
    if clave_descarga():
        if ss.get('descarga_ok'):
            st.caption('🔓 Descargas habilitadas en esta sesión.')
            if st.button('Bloquear descargas', key='bloquear_desc'): ss.descarga_ok = False; st.rerun()
        else:
            st.caption('🔒 Descargas protegidas con contraseña.')
    st.divider()
    if modo_equipo == MODOS[2]:
        st.markdown('**Flujo de trabajo**')
        st.markdown('1. Subir el DWG exportado y el .iqproj\n2. Verificar con los datos crudos (suelo o aire)\n3. Datos del proyecto\n4. Áreas, servicios e imágenes\n5. **Generar** y descargar')
        st.divider()
        if st.button('🗑️ Nuevo proyecto (limpiar todo)', width='stretch', key='limpiar_sdp'):
            shutil.rmtree(ss.work, ignore_errors=True)
            for k_ in list(ss.keys()): del ss[k_]
            st.rerun()
        st.divider()
        st.caption('El color o la capa del DWG no respaldan el servicio de una tubería: debe venir de un plano de redes, letrero o del mandante.')
    if modo_equipo == MODOS[1]:
        st.markdown('**Flujo de trabajo**')
        st.markdown('1. Cargar los puntos topográficos\n2. (Opcional) datos crudos → radargramas\n3. Datos del proyecto\n4. Nombres de trazados e imágenes\n5. **Generar** y descargar')
        st.divider()
        if st.button('🗑️ Nuevo proyecto (limpiar todo)', width='stretch', key='limpiar_ds'):
            shutil.rmtree(ss.work, ignore_errors=True)
            for k_ in list(ss.keys()): del ss[k_]
            st.rerun()
        st.divider()
        st.caption('El GPR no identifica material, diámetro ni contenido de las cañerías: los nombres deben venir de un letrero, plano o del mandante.')

if modo_equipo == MODOS[2]:
    st.markdown("""
<div class="trqi-hero">
  <span class="trqi-badge">GEORRADAR MULTICANAL</span>
  <h1>Prospección con georradar IDS Stream DP</h1>
  <p>Exportación DWG + proyecto IQMaps (.iqproj) → informe técnico Word, DXF con planta, 3D y perfiles, PDF resumen, CSV, replanteo GNSS y KML</p>
</div>""", unsafe_allow_html=True)
    import pagina_stream
    pagina_stream.render(boton_descarga, candado)
    st.markdown("<div style='text-align:center;color:#8a99ad;font-size:.8rem;margin-top:30px'>Plataforma de procesamiento GPR + magnetómetro</div>", unsafe_allow_html=True)
    st.stop()

if modo_equipo == MODOS[1]:
    st.markdown("""
<div class="trqi-hero">
  <span class="trqi-badge">GEORRADAR TERRESTRE</span>
  <h1>Prospección con georradar Leica DS2000</h1>
  <p>Puntos topográficos con profundidades o datos crudos (.scan / .pos) → informe técnico Word, DXF con perfiles, PDF resumen, CSV, replanteo GNSS y KML</p>
</div>""", unsafe_allow_html=True)
    import pagina_ds2000
    pagina_ds2000.render(boton_descarga, candado)
    st.markdown("<div style='text-align:center;color:#8a99ad;font-size:.8rem;margin-top:30px'>Plataforma de procesamiento GPR + magnetómetro</div>", unsafe_allow_html=True)
    st.stop()

st.markdown("""
<div class="trqi-hero">
  <span class="trqi-badge">GEOFÍSICA CON DRON</span>
  <h1>Plataforma de procesamiento GPR + Magnetómetro</h1>
  <p>Vuelos SkyHub · GPR Zond Aero LF · Magnetómetro Sensys MagDrone R1 → informe técnico Word, DXF, PDF, CSV, replanteo GNSS y KML</p>
</div>""", unsafe_allow_html=True)

with st.sidebar:
    st.markdown('**Flujo de trabajo**')
    st.markdown('1. Cargar archivos del SkyHub\n2. Revisar vuelos y antenas\n3. Datos del proyecto\n4. Parámetros (opcional)\n5. **Procesar** y descargar')
    st.divider()
    cfg_up = st.file_uploader('Cargar configuración (config.json)', type=['json'], help='Reutiliza la configuración de un proyecto anterior.')
    if cfg_up is not None and st.button('Aplicar configuración', width='stretch'):
        try:
            ss.cfg_cargada = json.load(cfg_up); bloque_cliente.aplicar('dron', ss.cfg_cargada)
            for k in [k for k in ss if str(k).startswith(('ant_', 'rtk_', 'omit_', 'dE_', 'dN_', 'dH_', 'az_', 'campo_', 'control_'))]: del ss[k]  # toman el valor del config
            st.success('Configuración aplicada.'); st.rerun()
        except Exception as e:
            st.error(f'JSON no válido: {e}')
    if st.button('🗑️ Nuevo proyecto (limpiar todo)', width='stretch'):
        shutil.rmtree(ss.work, ignore_errors=True)
        for k in list(ss.keys()): del ss[k]
        st.rerun()
    st.divider()
    st.caption('La detección es automática: la interpretación de elementos lineales y la depuración de falsos positivos deben ser revisadas por un especialista.')

tab_datos, tab_proy, tab_par, tab_res = st.tabs(['📂 1 · Datos de vuelo', '📝 2 · Proyecto', '⚙️ 3 · Parámetros', '📊 4 · Procesar y resultados'])

# ================================================================== 1. DATOS
with tab_datos:
    c1, c2 = st.columns([3, 2])
    with c1:
        st.markdown('<div class="trqi-step">Paso 1 · Archivos del SkyHub</div>', unsafe_allow_html=True)
        files = st.file_uploader('Arrastra aquí todos los archivos de cada vuelo (o un .zip con ellos)',
                                 type=['csv', 'sgy', 'segy', 'log', 'zip'], accept_multiple_files=True,
                                 help='*-position.csv, *-system.log, *-gpr-0.sgy y/o *-sensys.csv. Se agrupan por la fecha-hora AAAA-MM-DD-hh-mm-ss del nombre; puedes mezclar varios días y sensores.')
        n = guardar_subidos(files)
        if n: ss.resultado = None
    with c2:
        st.markdown('<div class="trqi-step">Qué archivos se aceptan</div>', unsafe_allow_html=True)
        st.markdown("""
| Sensor | Archivos |
|---|---|
| **GPR** Zond Aero LF | `*-gpr-0.sgy` + `*-position.csv` |
| **Magnetómetro** Sensys R1 | `*-sensys.csv` (+ `*-position.csv` para cotas) |
| Ambos | `*-system.log` (revisión de adquisición) |

El informe se adapta: **solo MAG**, **solo GPR** o **integrado**.""")

    arch = sorted(glob.glob(os.path.join(ENTRADA, '**', '*'), recursive=True))
    arch = [a for a in arch if os.path.isfile(a)]
    if arch:
        with st.expander(f'Archivos cargados ({len(arch)})', expanded=False):
            st.dataframe(pd.DataFrame([dict(archivo=os.path.relpath(a, ENTRADA), tamaño=fmt_bytes(os.path.getsize(a))) for a in arch]),
                         hide_index=True, width='stretch')
            if st.button('Quitar todos los archivos'):
                shutil.rmtree(ENTRADA); os.makedirs(ENTRADA); ss.subidos = set(); ss.resultado = None; st.rerun()

    vuelos = core.discover(ENTRADA) if arch else []
    ss.vuelos_detectados = vuelos
    st.markdown('<div class="trqi-step">Paso 2 · Vuelos detectados</div>', unsafe_allow_html=True)
    if not vuelos:
        st.info('Aún no hay vuelos. Sube los archivos del SkyHub para comenzar.')
        if arch:
            st.warning('Hay archivos cargados pero no se reconoce ningún vuelo: revisa que los nombres conserven la marca AAAA-MM-DD-hh-mm-ss y que estén el .sgy + position.csv (GPR) o el sensys.csv con datos (MAG).')
    else:
        ng = sum(v['tipo'] == 'gpr' for v in vuelos); nm = len(vuelos) - ng
        m1, m2, m3, m4 = st.columns(4)
        m1.metric('Vuelos', len(vuelos)); m2.metric('GPR', ng); m3.metric('Magnetómetro', nm)
        m4.metric('Modo del informe', 'GPR + MAG' if ng and nm else ('Solo GPR' if ng else 'Solo MAG'))
        st.caption('Confirma la **antena de cada vuelo GPR**: la estimación automática (pico espectral; altura > 3 m → 75 MHz) es solo una ayuda.')
        for v in vuelos:
            vid = v['id']
            icon = '📡 GPR' if v['tipo'] == 'gpr' else '🧲 MAG'
            with st.container(border=True):
                a, b, c, d, e = st.columns([2.2, 1.6, 1.2, 1.2, 1.2])
                a.markdown(f"**{icon} · {v['fecha']} {v['hora']}**  \n`{vid}`")
                falta = []
                if v['tipo'] == 'mag' and not v.get('position'): falta.append('sin position.csv → cotas en 0')
                if not v.get('log'): falta.append('sin system.log')
                a.caption(' · '.join(falta) if falta else 'archivos completos')
                if v['tipo'] == 'gpr':
                    ant0 = cv(f'vuelos.{vid}.antena_mhz', None)
                    opts = ['Estimar automáticamente', 75, 100, 150, 300]
                    b.selectbox('Antena (MHz)', opts, index=opts.index(ant0) if ant0 in opts else 0, key=f'ant_{vid}')
                else:
                    b.markdown('&nbsp;'); b.caption('Magnetómetro Sensys MagDrone R1')
                c.checkbox('Base RTK fija', value=bool(cv(f'vuelos.{vid}.rtk_fijo', True)), key=f'rtk_{vid}',
                           help='¿La base RTK quedó en un punto fijo en esta jornada? Si no, ingresa la corrección dE/dN/dH.')
                d.checkbox('Omitir vuelo', value=bool(cv(f'vuelos.{vid}.omitir', False)), key=f'omit_{vid}')
                with e.popover('Corrección / rumbo'):
                    st.number_input('dE (m)', value=float(cv(f'vuelos.{vid}.dE', 0.0)), step=0.1, key=f'dE_{vid}')
                    st.number_input('dN (m)', value=float(cv(f'vuelos.{vid}.dN', 0.0)), step=0.1, key=f'dN_{vid}')
                    st.number_input('dH (m)', value=float(cv(f'vuelos.{vid}.dH', 0.0)), step=0.1, key=f'dH_{vid}')
                    st.number_input('Azimut de líneas (°, 0 = automático)', value=float(cv(f'vuelos.{vid}.azimut', 0.0) or 0.0), step=1.0, key=f'az_{vid}')

# ================================================================== 2. PROYECTO
with tab_proy:
    st.markdown('<div class="trqi-step">Datos del informe</div>', unsafe_allow_html=True)
    a, b, c = st.columns(3)
    sector = a.text_input('Sector', cv('proyecto.sector', ''), placeholder='Sector Auto Club')
    ciudad = b.text_input('Ciudad', cv('proyecto.ciudad', 'Antofagasta'))
    codigo = c.text_input('Código del documento', cv('proyecto.codigo', 'IT-01 V.1 Rev.0'))
    a, b, c = st.columns(3)
    personal = a.text_input('Personal en terreno', cv('proyecto.personal', ''))
    elaborado = b.text_input('Elaborado por', cv('proyecto.elaborado', ''))
    cargo = c.text_input('Cargo', cv('proyecto.cargo', 'Innovación y Desarrollo'))
    a, b, c, d = st.columns(4)
    revisado = a.text_input('Revisado por', cv('proyecto.revisado', ''))
    cargo_rev = b.text_input('Cargo revisor', cv('proyecto.cargo_revisado', ''))
    aprobado = c.text_input('Aprobado por', cv('proyecto.aprobado', ''))
    cargo_apr = d.text_input('Cargo aprobador', cv('proyecto.cargo_aprobado', ''))
    a, b = st.columns([1, 3])
    fecha_inf = a.date_input('Fecha del informe', datetime.date.today(), format='DD/MM/YYYY')
    objetivo = b.multiselect('Qué busca el cliente', ['Tuberías / redes', 'Fundaciones', 'Cavidades', 'Chatarra', 'UXO'],
                             default=cv('proyecto._objetivo', []), help='Se agrega al contexto del sector.')
    desc = st.text_area('Descripción del sector y contexto', cv('proyecto.descripcion_sector', ''), height=110,
                        placeholder='Muros, cercos, tuberías aéreas, casetas, postes, árboles o chatarra en superficie; distancia aproximada al borde y altura. Redes conocidas o sospechadas.')
    concl = st.text_area('Conclusiones adicionales (una por línea, opcional)', '\n'.join(cv('proyecto.conclusiones_extra', [])), height=80)
    with st.expander('Título y encabezado personalizados (opcional)'):
        titulo = st.text_input('Título', cv('proyecto.titulo', ''), placeholder='Se ajusta automáticamente al modo GPR / MAG / integrado')
        encab = st.text_input('Encabezado', cv('proyecto.encabezado', ''))
        nombre_arch = st.text_input('Nombre base de archivos', cv('proyecto.nombre_archivos', ''), placeholder='Por defecto, el sector')

    st.markdown('<div class="trqi-step">Perímetro y fotos</div>', unsafe_allow_html=True)
    a, b = st.columns(2)
    with a:
        per_modo = st.radio('Perímetro de la misión', ['Automático (rectángulo mínimo)', 'KML de UgCS', 'Vértices (E, N)'], horizontal=True)
        per_kml = per_txt = None
        if per_modo == 'KML de UgCS':
            per_kml = st.file_uploader('KML del perímetro', type=['kml'])
        elif per_modo == 'Vértices (E, N)':
            per0 = cv('perimetro', None)
            per_txt = st.text_area('Un vértice por línea: Este, Norte (WGS84 UTM)',
                                   '\n'.join(f'{p[0]}, {p[1]}' for p in per0) if isinstance(per0, list) else '', height=120,
                                   placeholder='354749.34, 7377844.69\n354773.75, 7377835.53\n354766.76, 7377816.91\n354742.35, 7377826.07')
    with b:
        fotos = st.file_uploader('Fotos de terreno (perímetro, bordes, estructuras)', type=['jpg', 'jpeg', 'png'], accept_multiple_files=True)
        if fotos: st.caption(f'{len(fotos)} foto(s) se incluirán en el anexo del informe.')
    bloque_cliente.form('dron')

# ================================================================== 3. PARÁMETROS
SUELOS = {'Arena seca (ε≈4,5)': 4.5, 'Relleno seco (ε≈6)': 6.0, 'Típico (ε=9)': 9.0, 'Húmedo (ε≈12)': 12.0, 'Muy húmedo (ε≈16)': 16.0, 'Personalizado': None}
with tab_par:
    st.caption('Los valores por defecto son los del motor de procesamiento. Cámbialos solo si el log o la revisión de las figuras lo indica.')
    g1, g2 = st.columns(2)
    with g1:
        st.markdown('#### 📡 GPR')
        eps0 = float(cv('epsilon', 9.0))
        suelo = st.selectbox('Tipo de suelo / humedad', list(SUELOS), index=next((i for i, v in enumerate(SUELOS.values()) if v == eps0), 5 if eps0 != 9 else 2))
        epsilon = st.number_input('Permitividad relativa ε', 1.0, 81.0, SUELOS[suelo] or eps0, 0.5, disabled=SUELOS[suelo] is not None)
        SUP = {'auto': 'Automática (recomendado)', 'reflexion': 'Reflexión del terreno', 'altimetro': 'Altímetro + tiempo cero'}
        superficie = st.radio('Superficie del terreno', list(SUP), index=list(SUP).index(cv('superficie', 'auto')) if cv('superficie', 'auto') in SUP else 0, horizontal=True, format_func=SUP.get,
                              help='Automática: usa la reflexión del terreno y, si la saturación del receptor la oculta, cambia a altímetro + retardo.')
        saltos = st.toggle('Corregir saltos de cota RTK', bool(cv('corregir_saltos', True)), help='Detecta escalones de la altura elipsoidal a mitad de vuelo, los corrige y los informa.')
        a, b = st.columns(2)
        dist_union = a.number_input('Distancia de unión (m)', 0.2, 10.0, float(cv('dist_union', 1.6)), 0.1, help='Anomalías del mismo sensor a menos de esta distancia se unen; también para coincidencias GPR–MAG.')
        min_lineas = b.number_input('Mín. líneas por vuelo', 1, 50, int(cv('min_lineas', 2)), help='Vuelos con menos líneas se tratan como prueba/hover (QC).')
        st.markdown('**Elementos lineales (cañerías)**')
        a, b = st.columns(2)
        auto_lin = a.toggle('Detección automática', bool(cv('auto_lineales', True)))
        solo_met = b.toggle('Solo metálicas', bool(cv('lineal.solo_metalicas', False)), help='Descarta alineaciones sin respuesta magnética cuando hay magnetómetro.')
        filtro_giro = a.toggle('Filtrar zona de giro', bool(cv('lineal.filtro_giro', True)))
        lin_txt = st.text_area('Elementos lineales manuales (JSON, opcional)', json.dumps(cv('lineales', []), ensure_ascii=False) if cv('lineales', []) else '',
                               height=90, placeholder='[{"nombre": "Cañería", "material": "acero", "tol_m": 1.0, "puntos": [[E, N, prof], [E, N, null]]}]',
                               help='Para un cable eléctrico conocido agrega "electrico": true.')
    with g2:
        st.markdown('#### 🧲 Magnetómetro')
        a, b = st.columns(2)
        offset = a.number_input('Desfase altímetro–sensor (m)', 0.0, 5.0, float(cv('mag.offset_sensor_m', 1.24)), 0.01,
                                help='Distancia vertical entre el altímetro y el sensor (MagDrone R1 colgado del dron: 1,24 m por defecto).')
        fondo = b.selectbox('Fondo', ['mediana', 'plano'], index=0 if cv('mag.fondo', 'mediana') == 'mediana' else 1,
                            format_func=lambda s: 'Mediana móvil por línea' if s == 'mediana' else 'Plano regional (original)')
        a, b = st.columns(2)
        ventana = a.number_input('Ventana de fondo (m)', 3.0, 60.0, float(cv('mag.ventana_m', 15.0)), 1.0)
        umbral = b.number_input('Umbral (σ robusto)', 1.0, 10.0, float(cv('mag.umbral_sigma', 3.0)), 0.5)
        a, b = st.columns(2)
        min_pp = a.number_input('Amplitud mínima (nT p-p)', 0.0, 100.0, float(cv('mag.min_pp_nT', 2.0)), 0.5)
        k_linea = b.number_input('k en línea', 1.0, 20.0, float(cv('mag.k_linea', 6.0)), 0.5)
        a, b = st.columns(2)
        sep = a.number_input('Separación mínima (m)', 0.2, 10.0, float(cv('mag.sep_m', 2.0)), 0.1, help='≈ 2× el espaciado entre líneas.')
        confirmar = b.toggle('Confirmar (línea o dipolo)', bool(cv('mag.confirmar', True)))
        st.markdown('#### ⚡ Cables eléctricos con corriente')
        a, b, c = st.columns(3)
        el_act = a.toggle('Buscar cables', bool(cv('electrico.activo', True)), help='Busca en el magnetómetro la señal de la red eléctrica alineada en varias líneas de vuelo.')
        el_f0 = b.selectbox('Red (Hz)', [50, 60], index=1 if float(cv('electrico.f0', 50)) == 60 else 0, help='50 Hz en Chile.')
        el_fr = c.number_input('Franja de seguridad (m)', 0.5, 20.0, float(cv('electrico.franja_m', 2.5)), 0.5, help='Criterio preventivo, no una norma: lo confirma prevención de riesgos.')
        a, b = st.columns(2)
        el_raz = a.number_input('Razón mínima sobre el control', 2.0, 20.0, float(cv('electrico.razon', 5.0)), 0.5)
        el_min = b.number_input('Desvío mínimo (nT)', 0.5, 50.0, float(cv('electrico.min_nT', 4.0)), 0.5)
        st.caption('Que no se detecte un cable **no significa que no exista**: no se ven circuitos apagados, sin carga o paralelos a las líneas de vuelo.')
        st.markdown('#### ✅ Confianza y replanteo')
        a, b = st.columns(2)
        giro_m = a.number_input('Zona de giro (m)', 0.0, 10.0, float(cv('confianza.giro_m', 2.0)), 0.5)
        borde_m = b.number_input('Borde del perímetro (m)', 0.0, 10.0, float(cv('confianza.borde_m', 1.0)), 0.5)
        a, b, c = st.columns(3)
        mag_base = a.number_input('Base MAG', 0, 9000, int(cv('replanteo.mag_base', 100)), 100)
        gpr_base = b.number_input('Base GPR', 0, 9000, int(cv('replanteo.gpr_base', 200)), 100)
        lin_base = c.number_input('Base lineales', 0, 9000, int(cv('replanteo.lin_base', 300)), 100)
    with st.expander('🎯 Objetos de control (opcional)'):
        st.caption('Objetos de posición conocida (WGS84 UTM). El informe agrega la comparación entre lo real y lo detectado. Deja la profundidad vacía si no se conoce.')
        ctl0 = pd.DataFrame([(list(c) + [None] * 4)[:4] for c in cv('control', [])], columns=['Nombre', 'Este', 'Norte', 'Prof. (m)']).astype({'Nombre': object, 'Este': float, 'Norte': float, 'Prof. (m)': float})
        control = st.data_editor(ctl0, key='control_ed', num_rows='dynamic', hide_index=True, width='stretch',
                                 column_config={'Este': st.column_config.NumberColumn(format='%.2f'), 'Norte': st.column_config.NumberColumn(format='%.2f'), 'Prof. (m)': st.column_config.NumberColumn(format='%.2f', min_value=0.0)})
    vg = [v for v in ss.get('vuelos_detectados', []) if v['tipo'] == 'gpr']
    with st.expander('🧰 Informe de errores de campo · configuración del GPR y antenas (opcional)'):
        campo_on = st.toggle('Generar el Informe de errores de campo', 'campo' in C, key='campo_on', help='Requiere al menos un vuelo GPR. Mide en los datos la zona muerta, la ventana, la frecuencia de la antena, los saltos de RTK y las detenciones.')
        campo_txt, campo_v, capturas = {}, {}, []
        if campo_on:
            if not vg: st.info('Carga un vuelo GPR para completar la configuración por vuelo.')
            a, b, c, d = st.columns(4)
            campo_txt['objetivo_prof'] = a.number_input('Profundidad del objetivo (m)', 0.0, 20.0, float(cv('campo.objetivo_prof', 0.3)), 0.1, key='campo_obj')
            campo_txt['prof_diseno'] = b.number_input('Profundidad de diseño (m)', 0.1, 20.0, float(cv('campo.prof_diseno', 2.0)), 0.1, key='campo_dis')
            campo_txt['serie'] = c.text_input('N° de serie del GPR', cv('campo.serie', ''), key='campo_serie')
            campo_txt['codigo'] = d.text_input('Código del documento', cv('campo.codigo', 'IER-01 V.1 Rev.0'), key='campo_cod')
            a, b = st.columns(2)
            campo_txt['rtk_confirmado'] = a.toggle('El personal confirmó una pérdida de RTK', bool(cv('campo.rtk_confirmado', False)), key='campo_rtk')
            campo_txt['mag_vacio'] = b.toggle('El magnetómetro estaba activo sin entregar datos', bool(cv('campo.mag_vacio', False)), key='campo_mag')
            for v in vg:
                vid = v['id']; pr0 = cv('campo.prism2', {}).get(vid, {}); cl0 = cv('campo.calculadora', {}).get(vid, {}); x = campo_v[vid] = dict(prism2={}, calculadora={})
                with st.container(border=True):
                    st.markdown(f"**📡 {v['fecha']} {v['hora']}** · datos de las capturas (deja vacío lo que no tengas)")
                    a = st.columns(6)
                    ai0 = cv('campo.antena_informada', {}).get(vid)
                    x['antena_informada'] = a[0].number_input('Antena informada (MHz)', 0, 2000, int(ai0) if ai0 else None, key=f'campo_ai_{vid}')
                    for col, n, t in zip(a[1:5], ('antena', 'medio', 'ganancia', 'pasa_altos'), ('Prism2: antena', 'Prism2: medio', 'Prism2: ganancia', 'Prism2: pasa altos')):
                        x['prism2'][n] = col.text_input(t, pr0.get(n, ''), key=f'campo_p_{n}_{vid}')
                    x['prism2']['profundidad'] = a[5].number_input('Prism2: prof. (m)', 0.0, 100.0, pr0.get('profundidad'), key=f'campo_p_prof_{vid}')
                    a = st.columns(5)
                    for col, n, t in zip(a, ('altura', 'prof', 'zona_muerta_ns', 'twt', 'tam_min'), ('Calculadora: altura (m)', 'Calculadora: prof. (m)', 'Calculadora: zona muerta (ns)', 'Calculadora: TWT (ns)', 'Calculadora: tamaño mín. (m)')):
                        x['calculadora'][n] = col.number_input(t, 0.0, 1000.0, float(cl0[n]) if cl0.get(n) is not None else None, key=f'campo_c_{n}_{vid}')
            a, b = st.columns(2)
            for col, n, t in ((a, 'resumen', 'Resumen (un párrafo por línea)'), (b, 'bien', 'Lo que funcionó bien (una por línea)'), (a, 'config_nota', 'Notas sobre la configuración (una por línea)'), (b, 'antenas_nota', 'Notas sobre las antenas (una por línea)')):
                campo_txt[n] = [l.strip() for l in col.text_area(t, '\n'.join(cv(f'campo.{n}', [])), height=80, key=f'campo_t_{n}').splitlines() if l.strip()]
            st.markdown('**Errores adicionales**')
            EC = ['Gravedad', 'Error', 'Evidencia', 'Efecto', 'Corrección']
            errx = st.data_editor(pd.DataFrame(cv('campo.errores_extra', []), columns=EC, dtype=object), key='campo_err_ed', num_rows='dynamic', hide_index=True, width='stretch',
                                  column_config={'Gravedad': st.column_config.SelectboxColumn(options=['Crítico', 'Alto', 'Medio', 'Bajo'])})
            ex = [[str(q) if pd.notna(q) else '' for q in f] for f in errx.values.tolist()]
            campo_txt['errores_extra'] = [f for f in ex if f[1].strip() and f[0] in ('Crítico', 'Alto', 'Medio', 'Bajo')]
            if any(any(f) and f not in campo_txt['errores_extra'] for f in ex): st.warning('Los errores adicionales sin gravedad o sin nombre no se incluyen.')
            capturas = st.file_uploader('Capturas de Prism2 y de la calculadora TWT', type=['png', 'jpg', 'jpeg'], accept_multiple_files=True, key='campo_cap') or []
            for f in capturas: st.text_input(f'Pie · {f.name}', os.path.splitext(f.name)[0].replace('_', ' '), key=f'campo_pie_{f.name}')
    with st.expander('🌱 Guía de reconocimiento de suelos para GPR'):
        st.caption('Documento de terreno con pruebas simples, diagrama de decisión, tabla de suelos, medición de ε y ficha para completar. No necesita datos de vuelo.')
        suelo_txt = st.text_area('Aplicación a un sitio (opcional, un párrafo por línea)', key='guia_txt', height=70)
        if st.button('Generar guía de suelos', key='guia_btn'):
            from trqigeo import guia_suelos
            gd = os.path.join(ss.work, 'guia'); os.makedirs(gd, exist_ok=True); ap = [l.strip() for l in suelo_txt.splitlines() if l.strip()]
            try:
                with st.spinner('Generando la guía…'): ss.guia = guia_suelos.make(os.path.join(gd, 'Guia_Suelos_GPR.docx'), dict(proyecto=dict(sector=sector, ciudad=ciudad, elaborado=elaborado), **({'aplicacion': ap} if ap else {})))
            except Exception as e:
                ss.guia = None; st.error(f'No se pudo generar la guía: {e}')
        if ss.get('guia') and os.path.exists(ss.guia):
            candado('candado_guia')
            boton_descarga(st, '⬇️ Guía de suelos (Word)', ss.guia, key='dl_guia')
            if os.path.exists(ss.guia[:-5] + '.pdf'): boton_descarga(st, '⬇️ Guía de suelos (PDF)', ss.guia[:-5] + '.pdf', key='dl_guia_pdf')
    with st.expander('Ayuda de ajuste (según el log)'):
        st.markdown("""
- **Muchas anomalías magnéticas débiles / geología:** sube el umbral (3 → 4) o la amplitud mínima (2 → 3–5 nT).
- **Faltan objetos visibles en el mapa:** baja el umbral (2,5) o *k en línea* (6 → 5); desactivar *Confirmar* acepta todos los máximos.
- **Objetos grandes o profundos recortados:** sube la ventana de fondo (15 → 25–30 m). Objetos chicos sobre geología fuerte: bájala (8–10 m).
- **Dos marcas para un mismo objeto:** sube la separación mínima a ~2× el espaciado entre líneas.
- **«Anomalías más angostas que lo esperable»:** revisa el desfase altímetro–sensor.
- **ε sugerido por la curvatura muy distinto del configurado:** revisa el tipo de suelo; la calicata es la calibración definitiva.""")


# ------------------------------------------------------------------ construir config
def construir_config(carpeta=None):
    """Config del motor. Con `carpeta` guarda también los archivos subidos (al procesar)."""
    errores = []
    pj = dict(sector=sector or 'Sector de estudio', ciudad=ciudad, codigo=codigo, personal=personal, elaborado=elaborado, cargo=cargo,
              revisado=revisado, cargo_revisado=cargo_rev, aprobado=aprobado, cargo_aprobado=cargo_apr,
              fecha_informe=fecha_inf.strftime('%d-%m-%Y'), conclusiones_extra=[l.strip() for l in concl.splitlines() if l.strip()])
    d = desc.strip()
    if objetivo: d = (d + ' ' if d else '') + 'El mandante busca: ' + ', '.join(o.lower() for o in objetivo) + '.'
    if d: pj['descripcion_sector'] = d
    if titulo.strip(): pj['titulo'] = titulo.strip()
    if encab.strip(): pj['encabezado'] = encab.strip()
    if nombre_arch.strip(): pj['nombre_archivos'] = nombre_arch.strip()
    if objetivo: pj['_objetivo'] = objetivo
    cfg = dict(proyecto=pj, epsilon=float(epsilon), dist_union=float(dist_union), min_lineas=int(min_lineas), superficie=superficie,
               corregir_saltos=bool(saltos), electrico=dict(activo=bool(el_act), f0=float(el_f0), razon=float(el_raz), min_nT=float(el_min), franja_m=float(el_fr)),
               auto_lineales=bool(auto_lin), lineal=dict(solo_metalicas=bool(solo_met), filtro_giro=bool(filtro_giro)),
               confianza=dict(giro_m=float(giro_m), borde_m=float(borde_m)),
               replanteo=dict(mag_base=int(mag_base), gpr_base=int(gpr_base), lin_base=int(lin_base)),
               mag=dict(fondo=fondo, ventana_m=float(ventana), umbral_sigma=float(umbral), min_pp_nT=float(min_pp), k_linea=float(k_linea),
                        confirmar=bool(confirmar), sep_m=float(sep), offset_sensor_m=float(offset)), vuelos={})
    for v in ss.get('vuelos_detectados', []):
        vid = v['id']; o = {}
        ant = ss.get(f'ant_{vid}')
        if v['tipo'] == 'gpr' and isinstance(ant, int): o['antena_mhz'] = ant
        if not ss.get(f'rtk_{vid}', True): o['rtk_fijo'] = False
        if ss.get(f'omit_{vid}'): o['omitir'] = True
        for k in ('dE', 'dN', 'dH'):
            x = ss.get(f'{k}_{vid}', 0.0)
            if x: o[k] = float(x)
        if ss.get(f'az_{vid}'): o['azimut'] = float(ss[f'az_{vid}'])
        if o: cfg['vuelos'][vid] = o
    cfg.update(bloque_cliente.config('dron', carpeta))
    ct = []
    for n_, e_, q_, z_ in control.values.tolist():
        if pd.isna(e_) and pd.isna(q_): continue
        if pd.isna(e_) or pd.isna(q_): errores.append('Objetos de control: falta el Este o el Norte de una fila.'); continue
        ct.append([str(n_).strip() if isinstance(n_, str) and n_.strip() else f'T{len(ct) + 1}', float(e_), float(q_), None if pd.isna(z_) else float(z_)])
    if ct: cfg['control'] = ct
    if campo_on:
        ca = {k: v for k, v in campo_txt.items() if v not in ('', [], None, False)}
        for vid, x in campo_v.items():
            if x['antena_informada']: ca.setdefault('antena_informada', {})[vid] = int(x['antena_informada'])
            for n in ('prism2', 'calculadora'):
                q = {k: v for k, v in x[n].items() if v not in ('', None)}
                if q: ca.setdefault(n, {})[vid] = q
        if carpeta and capturas:
            d_ = os.path.join(carpeta, 'capturas'); os.makedirs(d_, exist_ok=True); ca['capturas'] = []
            for f in capturas:
                p_ = os.path.join(d_, os.path.basename(f.name))
                with open(p_, 'wb') as h: h.write(f.getbuffer())
                ca['capturas'].append([p_, ss.get(f'campo_pie_{f.name}') or f.name])
        cfg['campo'] = ca
    if per_txt:
        try:
            pts = [[float(x) for x in l.replace(';', ',').split(',')[:2]] for l in per_txt.splitlines() if l.strip()]
            if len(pts) < 3: raise ValueError('se necesitan al menos 3 vértices')
            cfg['perimetro'] = pts
        except Exception as e:
            errores.append(f'Perímetro: {e}')
    if lin_txt.strip():
        try:
            cfg['lineales'] = json.loads(lin_txt)
        except Exception as e:
            errores.append(f'Elementos lineales: JSON no válido ({e})')
    return cfg, errores


def a_latlon(df, epsg):
    from pyproj import Transformer
    T = Transformer.from_crs(epsg, 4326, always_xy=True)
    lon, lat = T.transform(df.ESTE.values.astype(float), df.NORTE.values.astype(float))
    return lat, lon


# ================================================================== 4. PROCESAR Y RESULTADOS
with tab_res:
    cfg, errores = construir_config()
    vuelos = ss.get('vuelos_detectados', [])
    activos = [v for v in vuelos if not ss.get(f"omit_{v['id']}")]
    a, b, c = st.columns([2, 1, 1])
    with a:
        st.markdown('<div class="trqi-step">Paso 5 · Procesar</div>', unsafe_allow_html=True)
        if not activos: st.info('Carga al menos un vuelo en la pestaña **1 · Datos de vuelo**.')
        for e in errores: st.error(e)
        if not sector: st.warning('Falta el **sector** en la pestaña Proyecto (se usará «Sector de estudio»).')
        gpr_est = [v for v in activos if v['tipo'] == 'gpr' and not isinstance(ss.get(f"ant_{v['id']}"), int)]
        if campo_on and not any(v['tipo'] == 'gpr' for v in activos): st.warning('El informe de errores de campo necesita un vuelo GPR: no se generará.')
        if gpr_est: st.warning(f'{len(gpr_est)} vuelo(s) GPR con antena estimada automáticamente: confírmala si la conoces.')
    with b:
        informe = st.toggle('Generar informes Word', True, help='Informe técnico, Informe Entrega Cliente y, si está activado, el de errores de campo.')
    with c:
        st.download_button('⬇️ Guardar config.json', json.dumps(cfg, ensure_ascii=False, indent=1), 'config.json', 'application/json', on_click='ignore', width='stretch')

    if st.button('🚀 Procesar', type='primary', width='stretch', disabled=not activos or bool(errores)):
        salida = os.path.join(ss.work, 'salida_' + datetime.datetime.now().strftime('%H%M%S')); cfg, _ = construir_config(salida + '_archivos')
        if fotos:
            fd = os.path.join(ss.work, 'fotos'); shutil.rmtree(fd, ignore_errors=True); os.makedirs(fd)
            for i, f in enumerate(fotos):
                open(os.path.join(fd, f'{i + 1:02d}_{os.path.basename(f.name)}'), 'wb').write(f.getbuffer())
            cfg['fotos'] = fd
        if per_kml is not None:
            pk = os.path.join(ss.work, 'perimetro.kml'); open(pk, 'wb').write(per_kml.getbuffer()); cfg['perimetro'] = pk
        logs = []
        with st.status('Procesando vuelos…', expanded=True) as stt:
            box = st.empty()
            def log(msg):
                logs.append(str(msg)); box.code('\n'.join(logs[-25:]), language=None)
            try:
                cfg_run = json.loads(json.dumps(cfg)); cfg_run['proyecto'].pop('_objetivo', None)
                out, res = trun.main(ENTRADA, salida, cfg_run, log=log, informe=informe)
                ss.resultado = dict(out=out, salida=salida, cfg=cfg, modo=res.get('modo'), epsg=res.get('epsg'),
                                    electrico=[electrico.aviso(L, res['cfg']) for L in res.get('LIN', []) if L.get('electrico')], elec_nota=electrico.limitacion(res) if 'ELEC' in res and res['modo'] != 'gpr' else '',
                                    zona=f"{res.get('zone', '')}{res.get('hemi', '')}", solo_qc='qc_txt' in out and 'csv' not in out)
                ss.log = logs
                stt.update(label='Procesamiento terminado ✔', state='complete', expanded=False)
            except Exception as e:
                logs.append(traceback.format_exc()); ss.log = logs; ss.resultado = None
                stt.update(label=f'Error: {e}', state='error', expanded=True)
                box.code('\n'.join(logs[-40:]), language=None)

    R = ss.get('resultado')
    if R:
        out, salida = R['out'], R['salida']
        st.divider()
        if R['solo_qc']:
            st.warning('Ningún vuelo tiene líneas de prospección (vuelos manuales, hover o calibración): no se genera informe. Se entrega el control de calidad de los vuelos de prueba.')
            st.text(open(out['qc_txt'], encoding='utf8').read())
            for fg in out.get('qc_figs', []):
                if str(fg).endswith('.png'): st.image(fg)
            candado('candado_qc')
            boton_descarga(st, '⬇️ Descargar QC (zip)', out['zip'], width='stretch')
        else:
            rj = json.load(open(os.path.join(salida, 'resultado.json'), encoding='utf8'))
            GJ, MJ = rj['gpr_conjuntas'], rj['mag_conjuntas']
            coinc = sum(1 for g in GJ if g.get('mag'))
            conf = lambda L, n: sum(1 for x in L if x.get('confianza') == n)
            modo_txt = {'mixto': 'GPR + magnetómetro', 'gpr': 'Solo GPR', 'mag': 'Solo magnetómetro'}.get(R['modo'], R['modo'])
            st.markdown(f"### Resultados · {R['cfg']['proyecto']['sector']}  \n<span style='color:#5a6b80'>Modo del informe: **{modo_txt}** · WGS84 UTM {R['zona']} (EPSG:{R['epsg']}) · cotas elipsoidales</span>", unsafe_allow_html=True)
            k = st.columns(6)
            k[0].metric('Vuelos procesados', len(rj['vuelos']))
            k[1].metric('Anomalías GPR', len(GJ)); k[2].metric('Anomalías MAG', len(MJ)); k[3].metric('Coincidencias GPR–MAG', coinc)
            k[4].metric('Confianza alta', conf(GJ, 'Alta') + conf(MJ, 'Alta')); k[5].metric('Confianza media / baja', f"{conf(GJ, 'Media') + conf(MJ, 'Media')} / {conf(GJ, 'Baja') + conf(MJ, 'Baja')}")

            for t in R.get('electrico', []): st.error('⚡ ' + t)
            if not R.get('electrico') and R.get('elec_nota'): st.info('⚡ ' + R['elec_nota'])

            # ---- descargas
            st.markdown('#### ⬇️ Entregables')
            candado('candado_dron')
            NOMBRES = [('docx', '📄 Informe técnico (Word)'), ('cliente', '🤝 Informe Entrega Cliente (Word)'), ('lamina', '🖨️ Lámina DXF A3 (PDF)'),
                       ('campo', '🧰 Errores de campo (Word)'), ('campo_pdf', '🧰 Errores de campo (PDF)'), ('pdf_anom', '🗺️ PDF de anomalías'), ('pdf_perf', '📈 PDF perfiles GPR'),
                       ('dxf', '📐 DXF (AutoCAD / Civil 3D)'), ('csv', '📊 CSV de anomalías'), ('replanteo', '📍 CSV replanteo GNSS (R12i)'),
                       ('kml', '🌍 KML (Google Earth)'), ('qc_txt', '🧪 QC vuelos de prueba')]
            disp = [(k_, n_) for k_, n_ in NOMBRES if k_ in out]
            boton_descarga(st, '📦 Descargar TODO (ZIP)', out['zip'], type='primary', width='stretch', key='dl_zip')
            cols = st.columns(4)
            for i, (k_, n_) in enumerate(disp):
                p = out[k_]
                boton_descarga(cols[i % 4], n_, p, width='stretch', key=f'dl_{k_}')
            st.caption('En Civil 3D el DXF puede abrir fuera de vista: usa *Zoom Extensión*. Las cotas del replanteo son **elipsoidales**: si el trabajo de la R12i usa geoide, difieren ~30 m (el replanteo en planta no cambia).')

            r1, r2, r3, r4, r5 = st.tabs(['🗺️ Mapa', '📋 Tabla de anomalías', '🖼️ Figuras', '✈️ Vuelos y QC', '🧾 Registro'])
            df = pd.read_csv(out['csv'], sep=';', encoding='utf-8-sig')
            with r1:
                dm = df[df.NORTE.notna() & df.ESTE.notna()].copy()
                if len(dm):
                    dm['lat'], dm['lon'] = a_latlon(dm, R['epsg'])
                    col = {'Alta': '#1a7f37', 'Media': '#d69e2e', 'Baja': '#c53030'}
                    dm['color'] = dm.CONFIANZA.map(col).fillna('#1d4e89')
                    dm.loc[dm.DETALLE.astype(str).str.startswith('Línea eléctrica'), 'color'] = '#ff00c8'
                    dm['size'] = np.where(dm.ID.astype(str).str.startswith('MAG'), 0.35, 0.25)
                    filtro = st.multiselect('Mostrar', sorted(dm.TIPO.dropna().unique()), default=sorted(t for t in dm.TIPO.dropna().unique() if 'CONJUNTA' in str(t) or 'LINEAL' in str(t)) or None)
                    dmf = dm[dm.TIPO.isin(filtro)] if filtro else dm
                    st.map(dmf, latitude='lat', longitude='lon', color='color', size='size', zoom=19)
                    st.caption('Colores: 🟢 confianza alta · 🟡 media · 🔴 baja · 🔵 sin nivel (elementos lineales / por campaña) · 🟣 línea eléctrica con corriente.')
                f = os.path.join(salida, 'figuras', 'fig_plano_conjunto.png')
                if os.path.exists(f): st.image(f, caption='Planta conjunta de anomalías', width='stretch')
            with r2:
                a, b, c = st.columns(3)
                tipos = a.multiselect('Tipo', sorted(df.TIPO.dropna().unique()))
                confs = b.multiselect('Confianza', ['Alta', 'Media', 'Baja'])
                q = c.text_input('Buscar (ID, tipo probable…)')
                dv = df.copy()
                if tipos: dv = dv[dv.TIPO.isin(tipos)]
                if confs: dv = dv[dv.CONFIANZA.isin(confs)]
                if q: dv = dv[dv.astype(str).apply(lambda r: r.str.contains(q, case=False)).any(axis=1)]
                st.dataframe(dv, hide_index=True, width='stretch', height=520,
                             column_config={'PROF_m': st.column_config.NumberColumn('PROF (m)', format='%.2f'),
                                            'MASA_EQ_kg': st.column_config.NumberColumn('MASA EQ. (kg)', format='%.1f', help='Orden de magnitud para priorizar; no es la masa real.')})
                st.caption(f'{len(dv)} de {len(df)} filas. La masa equivalente es un orden de magnitud para priorizar, no la masa real del objeto.')
            with r3:
                figs = sorted(glob.glob(os.path.join(salida, 'figuras', '*.png')))
                TIT = {'fig_plano_conjunto': 'Planta conjunta', 'fig_plano_campanas': 'Anomalías por campaña', 'fig_lineas': 'Líneas de vuelo (verificar que estén todas)',
                       'fig_profundidades': 'Profundidades', 'fig_cobertura_mag': 'Cobertura del magnetómetro', 'fig_flujograma': 'Flujograma',
                       'fig_patrones_gpr': 'Patrones de interpretación GPR', 'fig_zonas_radar': 'Zonas del radargrama',
                       'fig_50hz': 'Señal de la red eléctrica (cables con corriente)', 'fig_ventana_gpr': 'Traza mediana: saturación y terreno', 'fig_control': 'Objetos de control',
                       'cliente_dibujo_dxf': 'Planta del DXF', 'cliente_orto_vista': 'Ortofoto: vista general', 'cliente_orto_plano': 'Ortofoto: anomalías'}
                def tit(p):
                    b_ = os.path.splitext(os.path.basename(p))[0]
                    if b_ in TIT: return TIT[b_]
                    for pre, t in (('fig_rad_', 'Radargramas '), ('fig_etapas_', 'Etapas de post-proceso '), ('fig_slices_', 'Cortes de profundidad '),
                                   ('fig_mag_', 'Mapa magnético '), ('fig_qc_prueba_', 'QC vuelo de prueba ')):
                        if b_.startswith(pre): return t + b_[len(pre):]
                    return b_
                sel = st.selectbox('Figura', figs, format_func=tit)
                if sel:
                    st.image(sel, width='stretch')
                    boton_descarga(st, '⬇️ Descargar figura', sel, key='dl_fig')
                with st.expander('Ver todas en miniatura'):
                    g = st.columns(3)
                    for i, p in enumerate(figs): g[i % 3].image(p, caption=tit(p), width='stretch')
            with r4:
                dv = pd.DataFrame(rj['vuelos'])
                if len(dv):
                    dv['tipo'] = dv.tipo.str.upper(); dv['altura'] = dv.altura.round(2)
                    dv['antena'] = dv.apply(lambda r: f"{int(r.mhz)} MHz{' (estimada)' if r.antena_estimada else ''}" if pd.notna(r.mhz) else '—', axis=1)
                    st.dataframe(dv[['tag', 'tipo', 'fecha', 'hora', 'antena', 'altura', 'lineas', 'anomalias']].rename(columns=dict(
                        tag='Campaña', tipo='Sensor', fecha='Fecha', hora='Hora', antena='Antena', altura='Altura (m)', lineas='Líneas', anomalias='Anomalías')),
                        hide_index=True, width='stretch')
                if out.get('qc_txt'):
                    st.markdown('**Vuelos de prueba excluidos del informe**'); st.text(open(out['qc_txt'], encoding='utf8').read())
                av = [l for l in ss.log if '⚠' in l or l.startswith('AVISO') or 'descartad' in l.lower() or 'revisar' in l.lower() or 'corta' in l.lower() or 'sugerido' in l.lower()]
                if av:
                    st.markdown('**Avisos y recomendaciones del motor**')
                    for l in av: st.warning(l.strip())
                else:
                    st.success('Sin avisos de adquisición en el registro.')
            with r5:
                st.code('\n'.join(ss.log), language=None)
                st.download_button('⬇️ Descargar registro', '\n'.join(ss.log), 'registro_procesamiento.txt', 'text/plain', on_click='ignore')
                boton_descarga(st, '⬇️ resultado.json', os.path.join(salida, 'resultado.json'), key='dl_json')

st.markdown("<div style='text-align:center;color:#8a99ad;font-size:.8rem;margin-top:30px'>Plataforma de procesamiento GPR + magnetómetro</div>", unsafe_allow_html=True)
