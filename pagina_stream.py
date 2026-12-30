"""Página de la plataforma para el georradar terrestre multicanal IDS Stream DP (uMap / IQMaps).
Usa los scripts de stream_dp/ (lector DWG + .iqproj y el informe en el formato base del Km 42, con los mismos entregables)."""
import os, io, re, sys, json, glob, shutil, zipfile, datetime, subprocess
import numpy as np, pandas as pd
import streamlit as st

import bloque_cliente
from pagina_ds2000 import guardar_upload, DATUMS

AQUI = os.path.dirname(os.path.abspath(__file__))
SDP = os.path.join(AQUI, 'stream_dp')
EJEMPLO = os.path.join(SDP, 'ejemplo_orlando_varas')
ss = st.session_state


def k(n): return f'sdp_{n}'


def defaults():
    D = {'sector': '', 'sector_articulo': '', 'activo': '', 'solicitante': '', 'fecha': datetime.date.today(), 'personal': '',
         'datum': DATUMS[0], 'zona': '19 Sur', 'epsg': 0, 'gnss': '', 'vel': 0.0, 'vel_cal': False, 'margen': 20, 'pend': 10,
         'intro': '', 'sector_interes': '', 'objetivos': '', 'met_extra': '', 'camaras_texto': '', 'posicion': '',
         'consid_extra': '', 'concl_extra': '', 'elev': 35, 'azim': -62, 'lin_base': 300, 'cam_base': 800}
    for n, v in D.items(): ss.setdefault(k(n), v)
    ss.setdefault('sdp_datos', None); ss.setdefault('sdp_dir', None); ss.setdefault('sdp_lector', None); ss.setdefault('sdp_res', None); ss.setdefault('sdp_crudo', None)
    ss.setdefault('sdp_areas', pd.DataFrame(columns=['nombre', 'articulo', 'vertices']))


def aplicar_config(c):
    bloque_cliente.aplicar('sdp', c)
    p = c.get('proyecto', {})
    for n in ('sector', 'sector_articulo', 'activo', 'solicitante', 'personal'): ss[k(n)] = p.get(n) or ''
    try: ss[k('fecha')] = datetime.datetime.strptime(p.get('fecha') or '', '%d-%m-%Y').date()
    except Exception: pass
    dt = c.get('datum') or DATUMS[0]; ss[k('datum')] = dt if dt in DATUMS else 'Otro'
    ss[k('zona')] = c.get('zona') or '19 Sur'; ss[k('epsg')] = int(c.get('epsg') or 0); ss[k('gnss')] = c.get('gnss') or ''
    ss[k('vel')] = float(c.get('velocidad_m_ns') or 0.0); ss[k('vel_cal')] = bool(c.get('velocidad_calibrada', False))
    ss[k('margen')] = int(round(float(c.get('margen_v', 0.2)) * 100)); ss[k('pend')] = int(c.get('pendiente_aviso', 10))
    ss[k('intro')] = '\n\n'.join(c.get('introduccion') or []); ss[k('sector_interes')] = c.get('sector_interes') or ''
    ss[k('objetivos')] = '\n'.join(c.get('objetivos') or []); ss[k('met_extra')] = '\n'.join(c.get('metodologia_extra') or [])
    ss[k('camaras_texto')] = c.get('camaras_texto') or ''; ss[k('posicion')] = c.get('posicion') or ''
    ss[k('consid_extra')] = '\n'.join(c.get('consideraciones_extra') or []); ss[k('concl_extra')] = '\n'.join(c.get('conclusiones_extra') or [])
    v3 = c.get('vista_3d') or [35, -62]; ss[k('elev')], ss[k('azim')] = int(v3[0]), int(v3[1])
    r = c.get('replanteo') or {}; ss[k('lin_base')] = int(r.get('lin_base', 300)); ss[k('cam_base')] = int(r.get('cam_base', 800))
    ss['sdp_areas'] = pd.DataFrame([dict(nombre=a.get('nombre', ''), articulo=a.get('articulo', 'el'), vertices=', '.join(a.get('vertices', []))) for a in c.get('areas') or []],
                                   columns=['nombre', 'articulo', 'vertices'])
    ss.pop('sdp_areas_ed', None)
    for t, x in (c.get('trazados') or {}).items():
        if x.get('servicio'): ss[f'sdp_srv_{t}'] = x['servicio']
        if x.get('color'): ss[f'sdp_col_{t}'] = x['color']


def es_aire(t):
    """Misma regla de informe_stream.py: la mitad o más de los puntos son reflejos de onda aérea."""
    return 2 * sum(q.get('origen') == 'aire' for q in t['puntos']) >= len(t['puntos'])


def extraer_survey(zf, destino):
    """Descomprime el .zip y devuelve la carpeta Survey_* (la que contiene los .swath), o None."""
    base = os.path.realpath(destino)
    with zipfile.ZipFile(zf) as z:
        for m in z.infolist():
            o = os.path.realpath(os.path.join(base, m.filename))
            if m.is_dir() or not o.startswith(base + os.sep): continue
            os.makedirs(os.path.dirname(o), exist_ok=True)
            with z.open(m) as s_, open(o, 'wb') as d_: shutil.copyfileobj(s_, d_)
    c = sorted({os.path.dirname(p) for p in glob.glob(os.path.join(base, '**', '*.swath'), recursive=True)})
    return next((x for x in c if os.path.exists(os.path.join(x, 'Survey'))), None)


def cargar_datos(path, carpeta, crudo=None):
    d = json.load(open(path, encoding='utf-8'))
    for n in ('tuberias', 'camaras', 'vertices'):
        if n not in d: raise ValueError(f'datos.json sin «{n}»')
    ss.sdp_datos = d; ss.sdp_dir = carpeta; ss.sdp_res = None; ss.sdp_crudo = crudo
    ss.pop('sdp_pts_ed', None); ss.pop('sdp_pts_val', None)
    iq = d.get('iqmaps') or {}
    if iq.get('fecha'):
        try: ss[k('fecha')] = datetime.datetime.strptime(iq['fecha'], '%d-%m-%Y').date()
        except Exception: pass
    if d.get('crs_dwg') and 'SIRGAS' in d['crs_dwg'].upper(): ss[k('datum')] = 'SIRGAS-CHILE 2021'
    m = re.search(r'zone\s*(\d+)\s*([NS])', d.get('crs_dwg') or '', re.I)
    if m: ss[k('zona')] = f"{m[1]} {'Sur' if m[2].upper() == 'S' else 'Norte'}"


def tabla_puntos(d):
    return pd.DataFrame([dict(TUBERIA=t['id'], PUNTO=q['id'], ESTE=q['E'], NORTE=q['N'], PROF=q['prof'], Z=q.get('Z'), PASADA=q.get('pasada', ''))
                         for t in d['tuberias'] for q in t['puntos']])


def fig_previa(d):
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(8, 6))
    V = d['vertices']
    if V:
        ax.plot([v['E'] for v in V], [v['N'] for v in V], 's', color='#b8860b', ms=4, label='Vértices')
        for v in V: ax.annotate(v['id'], (v['E'], v['N']), fontsize=7, color='#8a6d00', xytext=(3, 3), textcoords='offset points')
    for t in d['tuberias']:
        P = t['puntos']; ax.plot([q['E'] for q in P], [q['N'] for q in P], '-o', color=t.get('color', '#1a7f37'), ms=3, lw=1.6)
        ax.annotate(f"TUB{t['id']}", (P[0]['E'], P[0]['N']), fontsize=8, weight='bold', xytext=(4, -10), textcoords='offset points')
    for c in d['camaras']:
        if c.get('vertices'):
            q = np.array(c['vertices'] + c['vertices'][:1]); ax.fill(q[:, 0], q[:, 1], fc='#555', ec='k')
        ax.annotate(f"CAM{c['id']}", (c['E'], c['N']), fontsize=7, xytext=(4, 4), textcoords='offset points')
    ax.set_aspect('equal'); ax.grid(alpha=.3); ax.set_xlabel('Este (m)'); ax.set_ylabel('Norte (m)'); ax.ticklabel_format(useOffset=False, style='plain')
    if V: ax.legend(fontsize=8)
    fig.tight_layout(); return fig


def construir_config(d):
    err = []
    pj = dict(sector=ss[k('sector')].strip(), fecha=ss[k('fecha')].strftime('%d-%m-%Y'))
    for n in ('sector_articulo', 'activo', 'solicitante', 'personal'):
        pj[n] = ss[k(n)].strip() or None
    if not pj['sector']: err.append('Falta el «Sector» en la pestaña Proyecto.')
    datum = ss[k('datum')]
    cfg = dict(proyecto=pj, datos='datos.json', datum=datum if datum != 'Otro' else (ss.get(k('datum_otro')) or 'Otro'), zona=ss[k('zona')],
               gnss=ss[k('gnss')].strip() or None, velocidad_m_ns=ss[k('vel')] or None, velocidad_calibrada=bool(ss[k('vel_cal')]),
               margen_v=ss[k('margen')] / 100, pendiente_aviso=int(ss[k('pend')]),
               introduccion=[p.strip() for p in re.split(r'\n\s*\n', ss[k('intro')]) if p.strip()], sector_interes=ss[k('sector_interes')].strip(),
               metodologia_extra=[l.strip() for l in ss[k('met_extra')].splitlines() if l.strip()], camaras_texto=ss[k('camaras_texto')].strip(),
               posicion=ss[k('posicion')].strip() or None, consideraciones_extra=[l.strip() for l in ss[k('consid_extra')].splitlines() if l.strip()],
               conclusiones_extra=[l.strip() for l in ss[k('concl_extra')].splitlines() if l.strip()], vista_3d=[int(ss[k('elev')]), int(ss[k('azim')])],
               replanteo=dict(lin_base=int(ss[k('lin_base')]), cam_base=int(ss[k('cam_base')])), areas=[], trazados={},
               ubicacion=None, grilla=None, vista_iqmaps=None, radargramas=[], fotos=[])
    obj = [l.strip() for l in ss[k('objetivos')].splitlines() if l.strip()]
    if obj: cfg['objetivos'] = obj
    if ss[k('epsg')]: cfg['epsg'] = int(ss[k('epsg')])
    elif not any(x in cfg['datum'].upper() for x in ('SIRGAS', 'WGS')): err.append(f"Con datum {cfg['datum']} hay que indicar el código EPSG.")
    ids_v = {v['id'] for v in (d or {}).get('vertices', [])}
    A = ss.get('sdp_areas_val', ss.sdp_areas)
    for _, r in A.iterrows():
        if not str(r.get('nombre') or '').strip(): continue
        vv = [x.strip().upper() for x in re.split(r'[,\s;]+', str(r.get('vertices') or '')) if x.strip()]
        falt = [x for x in vv if x not in ids_v]
        if len(vv) < 3: err.append(f"Área «{r['nombre']}»: necesita al menos 3 vértices.")
        elif falt: err.append(f"Área «{r['nombre']}»: vértices que no están en los datos: {', '.join(falt)}")
        cfg['areas'].append(dict(nombre=str(r['nombre']).strip(), articulo=str(r.get('articulo') or 'el'), vertices=vv))
    for t in (d or {}).get('tuberias', []):
        x = {}
        if (ss.get(f"sdp_srv_{t['id']}") or '').strip(): x['servicio'] = ss[f"sdp_srv_{t['id']}"].strip()
        if ss.get(f"sdp_col_{t['id']}"): x['color'] = ss[f"sdp_col_{t['id']}"]
        if x: cfg['trazados'][str(t['id'])] = x
    return cfg, err


# ------------------------------------------------------------------ página
def render(boton_descarga, candado=lambda key=None: True):
    defaults()
    if ss.get('sdp_cfg_pend') is not None:  # se aplica antes de dibujar los campos: Streamlit no permite cambiarlos después
        try: aplicar_config(ss.sdp_cfg_pend); st.toast('Configuración aplicada.')
        except Exception as e: st.error(f'No se pudo aplicar la configuración: {e}')
        ss.sdp_cfg_pend = None
    W = os.path.join(ss.work, 'stream_dp'); os.makedirs(W, exist_ok=True)
    t1, t2, t3, t4 = st.tabs(['📂 1 · Datos (DWG + IQMaps)', '📝 2 · Proyecto', '🗺️ 3 · Áreas, servicios e imágenes', '📊 4 · Generar y resultados'])

    # ============================================================== 1. DATOS
    with t1:
        c1, c2 = st.columns([3, 2])
        with c1:
            st.markdown('<div class="trqi-step">Exportación de IQMaps / Civil 3D</div>', unsafe_allow_html=True)
            fdwg = st.file_uploader('DWG exportado (polilíneas 3D de tuberías, cámaras y puntos COGO V1, V2…) *', type=['dwg'], key='sdp_up_dwg')
            fiq = st.file_uploader('Proyecto IQMaps (.iqproj) · recomendado para el control cruzado', type=['iqproj', 'xml'], key='sdp_up_iq')
            a, b = st.columns(2)
            if a.button('Leer archivos', type='primary', width='stretch', disabled=fdwg is None):
                L = os.path.join(W, 'lector_' + datetime.datetime.now().strftime('%H%M%S')); os.makedirs(L)
                pd_ = guardar_upload(fdwg, L, 'exportado.dwg'); cmd = [sys.executable, os.path.join(SDP, 'leer_stream.py'), L, '--dwg', pd_]
                if fiq is not None: cmd += ['--iqproj', guardar_upload(fiq, L, 'proyecto.iqproj')]
                env = dict(os.environ); env.setdefault('TRQI_NODE', os.path.expanduser('~/.cache/trqi_dwg'))
                with st.spinner('Leyendo el DWG… (la primera vez instala el lector de DWG, ~1 min)'):
                    try:
                        r = subprocess.run(cmd, capture_output=True, text=True, timeout=900, env=env); ok = r.returncode == 0
                        log = (r.stdout + ('\n' + r.stderr if not ok else '')).strip()
                    except FileNotFoundError as e:
                        ok, log = False, f'Falta un programa del servidor: {e}'
                    if not ok and ('npm' in log or 'node' in log.lower()):
                        log += '\n\nEl servidor necesita Node.js y npm para leer el DWG (ver packages.txt / README).'
                ss.sdp_lector = dict(ok=ok, log=log, carpeta=L)
                if ok: cargar_datos(os.path.join(L, 'datos.json'), L)
                st.rerun()
            if b.button('Ver ejemplo Orlando Varas', width='stretch', help='Carga los datos y la configuración del caso de referencia para probar la plataforma.'):
                E = os.path.join(W, 'ejemplo'); shutil.rmtree(E, ignore_errors=True); shutil.copytree(EJEMPLO, E)
                cargar_datos(os.path.join(E, 'datos.json'), E); aplicar_config(json.load(open(os.path.join(E, 'config.json'), encoding='utf8')))
                ss.sdp_lector = None; st.rerun()
            with st.expander('¿Ya tienes un datos.json? (armado a mano o de un trabajo anterior)'):
                fj = st.file_uploader('datos.json', type=['json'], key='sdp_up_datos')
                if fj is not None and st.button('Cargar datos.json'):
                    J = os.path.join(W, 'manual'); os.makedirs(J, exist_ok=True); p = guardar_upload(fj, J, 'datos.json')
                    try: cargar_datos(p, J); ss.sdp_lector = None; st.rerun()
                    except Exception as e: st.error(f'datos.json no válido: {e}')
        with c2:
            st.markdown('<div class="trqi-step">Qué se necesita</div>', unsafe_allow_html=True)
            st.markdown("""
| Archivo | Qué aporta |
|---|---|
| **`.dwg`** (obligatorio) | Coordenadas: polilíneas 3D (z = −profundidad), cámaras y vértices COGO |
| **`.iqproj`** | Nombre y profundidad de cada punto, velocidad, filtros y fecha. **Sin coordenadas** |

| **Carpeta `Survey_…`** (.zip) | Coordenadas GNSS, cota de terreno, radargramas y la prueba **suelo o aire** de cada punto |

La antena también registra objetos en superficie al costado (postes, muros, autos). Sin la carpeta `Survey_…` no se puede afirmar que los puntos sean tuberías enterradas.""")
        R = ss.sdp_lector
        if R:
            (st.success if R['ok'] else st.error)('Lectura terminada.' if R['ok'] else 'No se pudo leer el DWG.')
            st.code(R['log'][-4000:] or '(sin salida)', language=None)
        with st.container(border=True):
            st.markdown('<div class="trqi-step">Verificación con datos crudos · ¿suelo o aire?</div>', unsafe_allow_html=True)
            zs = st.file_uploader('Carpeta Survey_AAAA-MM-DD_hh-mm-ss comprimida (.zip)', type=['zip'], key='sdp_up_survey',
                                  help='Con .swath, .data, .index y .nmea. Usa además el .iqproj de arriba. Sin DWG, las tuberías y cámaras se arman solo con el .iqproj y el GNSS.')
            if zs is not None and fiq is None: st.caption('Sube también el **.iqproj** para verificar.')
            if st.button('Verificar con datos crudos', key='sdp_btn_crudo', disabled=zs is None or fiq is None):
                L = os.path.join(W, 'crudo_' + datetime.datetime.now().strftime('%H%M%S')); os.makedirs(L); ok, log = False, ''
                with st.spinner('Leyendo las trazas y ajustando las hipérbolas…'):
                    try:
                        sv = extraer_survey(zs, os.path.join(L, 'survey'))
                        if sv is None: log = 'El .zip no contiene una carpeta Survey_* completa (archivo Survey y pasadas .swath).'
                        else:
                            m_ = re.match(r'\s*(\d+)\s*(\w)', ss[k('zona')]); ep = int(ss[k('epsg')]) or ((32700 if m_[2].upper() == 'S' else 32600) + int(m_[1]) if m_ else 32719)
                            cmd = [sys.executable, os.path.join(SDP, 'leer_crudo.py'), L, '--survey', sv, '--iqproj', guardar_upload(fiq, L, 'proyecto.iqproj'), '--epsg', str(ep)]
                            if ss.sdp_datos:
                                pj_ = os.path.join(L, 'datos.json'); json.dump(ss.sdp_datos, open(pj_, 'w', encoding='utf-8'), ensure_ascii=False); cmd += ['--datos', pj_]
                            r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800); ok = r.returncode == 0; log = (r.stdout + ('\n' + r.stderr if not ok else '')).strip()
                    except (zipfile.BadZipFile, subprocess.TimeoutExpired) as e: log = f'No se pudo leer la carpeta: {e}'
                    finally: shutil.rmtree(os.path.join(L, 'survey'), ignore_errors=True)  # las trazas ya no se necesitan
                if ok: cargar_datos(os.path.join(L, 'datos_rtk.json'), ss.sdp_dir or L, dict(ok=True, log=log, carpeta=L))
                else: ss.sdp_crudo = dict(ok=False, log=log, carpeta=L)
                st.rerun()
            Q = ss.sdp_crudo
            if Q:
                (st.success if Q['ok'] else st.error)('Verificación terminada: se usan las coordenadas y cotas GNSS.' if Q['ok'] else 'No se pudo verificar.')
                st.code(Q['log'][-4000:] or '(sin salida)', language=None)
                o_ = (ss.sdp_datos or {}).get('origen') if Q['ok'] else None
                if o_:
                    m = st.columns(3); m[0].metric('Puntos de suelo', o_['suelo']); m[1].metric('Onda aérea', o_['aire']); m[2].metric('No concluyentes', o_['no concluyente'])
                    if o_['aire']: st.error('Los puntos de **onda aérea** son reflejos de objetos en superficie, no tuberías enterradas. Mira el PDF de verificación antes de informar.')
                if Q['ok']:
                    a, b = st.columns(2)
                    for col, n, t in ((a, 'Verificacion_datos_crudos.pdf', '⬇️ PDF de verificación'), (b, 'verificacion.csv', '⬇️ CSV de verificación')):
                        p_ = os.path.join(Q['carpeta'], n)
                        if os.path.exists(p_): boton_descarga(col, t, p_, width='stretch', key=f'sdp_dl_ver_{n}')
                    for p_ in sorted(glob.glob(os.path.join(Q['carpeta'], 'figuras', 'radargrama_*.png')))[:12]:
                        with st.expander(os.path.splitext(os.path.basename(p_))[0].replace('radargrama_', 'Radargrama ')): st.image(p_, width='stretch')
        d = ss.sdp_datos
        if d:
            iq = d.get('iqmaps') or {}
            m = st.columns(5)
            m[0].metric('Tuberías', len(d['tuberias'])); m[1].metric('Puntos de tubería', sum(len(t['puntos']) for t in d['tuberias']))
            m[2].metric('Cámaras', len(d['camaras'])); m[3].metric('Vértices', len(d['vertices']))
            m[4].metric('Velocidad IQMaps', f"{iq['velocidad_m_ns']} m/ns".replace('.', ',') if iq.get('velocidad_m_ns') else '—')
            st.caption(f"CRS del DWG: **{d.get('crs_dwg') or 'no declarado'}** · Fecha IQMaps: **{iq.get('fecha') or '—'}** · Filtro RTK Fix: **{'activado' if iq.get('filtro_rtk_fix') else 'desactivado / sin dato'}**")
            if d.get('avisos'):
                with st.expander(f"⚠️ Avisos del control cruzado DWG ↔ IQMaps ({len(d['avisos'])})", expanded=True):
                    for x in d['avisos']: st.warning(x)
            if iq.get('filtros'):
                with st.expander('Filtros aplicados en IQMaps'):
                    st.dataframe(pd.DataFrame([dict(Filtro=a, Parámetros=b) for a, b in iq['filtros'].items()]), hide_index=True, width='stretch')
            a, b = st.columns([3, 2])
            with a: st.pyplot(fig_previa(d), width='content')
            with b:
                img = os.path.join(ss.sdp_dir or '', 'imagen_dwg.png')
                if os.path.exists(img):
                    st.image(img, caption='Imagen de fondo incrustada en el DWG', width='stretch')
                    st.warning('Revísala antes de usarla: puede venir editada y no servir como ortofoto.')
            st.markdown('**Puntos de tubería** · puedes completar la columna **Z** (cota de terreno). Con Z en todos los puntos, las tablas, el DXF y el replanteo salen con cota.')
            ss.sdp_pts_val = st.data_editor(tabla_puntos(d), key='sdp_pts_ed', hide_index=True, width='stretch', height=320,
                           disabled=['TUBERIA', 'PUNTO', 'ESTE', 'NORTE', 'PROF', 'PASADA'],
                           column_config={'ESTE': st.column_config.NumberColumn(format='%.3f'), 'NORTE': st.column_config.NumberColumn(format='%.3f'),
                                          'PROF': st.column_config.NumberColumn('PROF (m)', format='%.3f'), 'Z': st.column_config.NumberColumn('Z cota terreno (m)', format='%.3f')})
            if d['camaras']:
                st.dataframe(pd.DataFrame([dict(Cámara=f"CAM{c['id']}", Este=round(c['E'], 3), Norte=round(c['N'], 3), **{'Prof. (m)': c.get('prof')}) for c in d['camaras']]),
                             hide_index=True, width='stretch')
                st.caption('La profundidad de las cámaras es la declarada al dibujarlas en IQMaps, no una medición por picado.')
        else:
            st.info('Sube el DWG exportado (y el .iqproj) y presiona **Leer archivos**, o carga el ejemplo de Orlando Varas.')

    d = ss.sdp_datos
    # ============================================================== 2. PROYECTO
    with t2:
        st.markdown('<div class="trqi-step">Portada</div>', unsafe_allow_html=True)
        st.caption('Lo que quede vacío (solicitante, personal) sale «Por completar» en la portada.')
        a, b = st.columns(2)
        a.text_input('Sector *', key=k('sector'), placeholder='Calle Orlando Varas, Antofagasta')
        b.text_input('Sector con artículo (para la prosa)', key=k('sector_articulo'), placeholder='calle Orlando Varas, sector centro de la ciudad de Antofagasta')
        a, b, c = st.columns([2, 1, 2])
        a.text_input('Empresa solicitante', key=k('solicitante'))
        b.date_input('Fecha de levantamiento', key=k('fecha'), format='DD/MM/YYYY', help='Se toma del .iqproj (carpeta Survey_AAAA-MM-DD): confírmala.')
        c.text_input('Personal en terreno', key=k('personal'))
        st.text_input('Activo', key=k('activo'), placeholder='Levantamiento Calle Orlando Varas')
        st.markdown('<div class="trqi-step">Georreferencia, GNSS y velocidad</div>', unsafe_allow_html=True)
        a, b, c, e = st.columns(4)
        a.selectbox('Datum', DATUMS, key=k('datum'))
        if ss[k('datum')] == 'Otro': a.text_input('Nombre del datum', key=k('datum_otro'))
        b.text_input('Zona', key=k('zona')); c.number_input('EPSG (0 = automático)', 0, 99999, key=k('epsg'))
        e.text_input('Receptor GNSS', key=k('gnss'), placeholder='Trimble R12')
        a, b, c, e = st.columns(4)
        a.number_input('Velocidad (m/ns, 0 = la de IQMaps)', 0.0, 0.3, key=k('vel'), step=0.005, format='%.3f')
        b.toggle('Velocidad calibrada (calicata / cámara abierta)', key=k('vel_cal'))
        c.number_input('Margen si no está calibrada (±%)', 0, 100, key=k('margen'))
        e.number_input('Aviso de pendiente (%)', 1, 100, key=k('pend'), help='Pendientes mayores pueden indicar un picado que une objetos distintos.')
        st.markdown('<div class="trqi-step">Textos del informe</div>', unsafe_allow_html=True)
        st.text_area('Introducción (párrafos separados por una línea en blanco; vacío = texto estándar)', key=k('intro'), height=100)
        st.text_area('Sector de interés', key=k('sector_interes'), height=70)
        a, b = st.columns(2)
        a.text_area('Objetivos (uno por línea; vacío = los estándar)', key=k('objetivos'), height=90)
        b.text_area('Metodología adicional (una viñeta por línea)', key=k('met_extra'), height=90)
        a.text_area('Texto sobre las cámaras', key=k('camaras_texto'), height=80, placeholder='Las tres cámaras se ubican en la vereda poniente y coinciden con tapas visibles en superficie.')
        b.text_area('Consideración de posición (desfase, verificación en terreno)', key=k('posicion'), height=80,
                    help='Si hay un desfase entre los vértices y las detecciones, descríbelo aquí. No recomiendes usar el replanteo hasta resolverlo.')
        a.text_area('Consideraciones adicionales (una por línea)', key=k('consid_extra'), height=80)
        b.text_area('Conclusiones adicionales (una por línea)', key=k('concl_extra'), height=80)
        a, b, c, e = st.columns(4)
        a.number_input('Vista 3D: elevación (°)', -90, 90, key=k('elev')); b.number_input('Vista 3D: azimut (°)', -360, 360, key=k('azim'))
        c.number_input('Replanteo: base tuberías', 0, 9000, key=k('lin_base'), step=100); e.number_input('Replanteo: base cámaras', 0, 9000, key=k('cam_base'), step=100)
        bloque_cliente.form('sdp')

    # ============================================================== 3. ÁREAS, SERVICIOS E IMÁGENES
    with t3:
        st.markdown('<div class="trqi-step">Áreas prospectadas</div>', unsafe_allow_html=True)
        st.caption('Qué representa cada grupo de vértices, en orden de recorrido (p. ej. V1–V6 calzada, V7–V12 vereda). Sin áreas, todos los vértices forman una sola.')
        if d and d['vertices']: st.caption('Vértices disponibles: ' + ', '.join(v['id'] for v in d['vertices']))
        ss.sdp_areas_val = st.data_editor(ss.sdp_areas, key='sdp_areas_ed', num_rows='dynamic', hide_index=True, width='stretch',
                                          column_config={'nombre': st.column_config.TextColumn('Nombre del área', help='calzada, vereda poniente…'),
                                                         'articulo': st.column_config.SelectboxColumn('Artículo', options=['la', 'el', 'las', 'los']),
                                                         'vertices': st.column_config.TextColumn('Vértices (separados por coma)', help='V1, V2, V3, V4')})
        st.markdown('<div class="trqi-step">Servicio de cada tubería</div>', unsafe_allow_html=True)
        st.caption('El color o la capa del DWG no respaldan el servicio. Déjalo vacío si no hay plano, letrero o mandante que lo indique («No identificado»).')
        if d:
            cols = st.columns(3)
            for i, t in enumerate(d['tuberias']):
                ss.setdefault(f"sdp_col_{t['id']}", t.get('color', '#1a7f37'))
                with cols[i % 3].container(border=True):
                    x, y = st.columns([4, 1])
                    x.text_input(f"Tubería {t['id']} · {len(t['puntos'])} pts", key=f"sdp_srv_{t['id']}", placeholder='No identificado')
                    y.color_picker('Color', key=f"sdp_col_{t['id']}")
        else:
            st.info('Carga los datos en la pestaña 1.')
        st.markdown('<div class="trqi-step">Imágenes del informe</div>', unsafe_allow_html=True)
        a, b, c = st.columns(3)
        a.file_uploader('Ubicación del sector', type=['png', 'jpg', 'jpeg'], key='sdp_up_ubic')
        b.file_uploader('Lámina de pasadas (IQMaps)', type=['png', 'jpg', 'jpeg'], key='sdp_up_grilla', help='Sin ella se dibuja un esquema de pasadas.')
        c.file_uploader('Vista 3D de IQMaps', type=['png', 'jpg', 'jpeg'], key='sdp_up_vista')
        a, b = st.columns(2)
        rg = a.file_uploader('Radargramas representativos', type=['png', 'jpg', 'jpeg'], accept_multiple_files=True, key='sdp_up_radar')
        for f in rg or []: a.text_input(f'Pie · {f.name}', 'Radargrama representativo', key=f'sdp_pie_rg_{f.name}')
        fo = b.file_uploader('Fotos (sector, tapas de cámaras)', type=['png', 'jpg', 'jpeg'], accept_multiple_files=True, key='sdp_up_fotos')
        for f in fo or []: b.text_input(f'Pie · {f.name}', 'Vista general del sector', key=f'sdp_pie_fo_{f.name}')

    # ============================================================== 4. GENERAR
    with t4:
        cfg, err = construir_config(d); cfg.update(bloque_cliente.config('sdp'))
        if not d: err.insert(0, 'Carga los datos en la pestaña 1.')
        elif not d.get('origen'):
            st.warning('**Sin verificación con datos crudos:** no se sabe si los puntos son reflejos del suelo o del aire. Sube la carpeta `Survey_…` en la pestaña 1; el informe saldrá con esa advertencia.')
        mal = [t for t in (d or {}).get('tuberias', []) if es_aire(t)]
        if mal:
            st.error(f"Son reflejos de **onda aérea**, no tuberías enterradas: {', '.join(str(t['id']) for t in mal)}.")
            if len(mal) == len(d['tuberias']): err.append('Ninguna tubería es un reflejo del suelo: corresponde un informe de resultado negativo, que esta plataforma no genera.')
            elif st.toggle('Excluir esas tuberías y emitir el informe con el resto', key='sdp_excluir_aire'): cfg['onda_aerea'] = 'excluir'
            else: err.append('Hay tuberías que son onda aérea: exclúyelas para poder generar el informe.')
        a, b = st.columns([3, 1])
        with a:
            for e in err: st.error(e)
        with b:
            st.download_button('⬇️ Guardar config.json', json.dumps(cfg, ensure_ascii=False, indent=1), 'config_streamdp.json', 'application/json', on_click='ignore', width='stretch')
            cj = st.file_uploader('Cargar config.json', type=['json'], key='sdp_up_cfg', label_visibility='collapsed')
            if cj is not None and st.button('Aplicar config', width='stretch', key='sdp_apl_cfg'):
                try: ss.sdp_cfg_pend = json.load(cj); st.rerun()
                except Exception as e: st.error(f'JSON no válido: {e}')

        if st.button('🚀 Generar informe y entregables', type='primary', width='stretch', disabled=bool(err), key='sdp_generar'):
            run = os.path.join(W, 'run_' + datetime.datetime.now().strftime('%H%M%S')); img = os.path.join(run, 'img'); sal = os.path.join(run, 'salida'); os.makedirs(img)
            D2 = json.loads(json.dumps(d)); P = ss.get('sdp_pts_val')
            if P is None: P = tabla_puntos(d)
            Z = {r.PUNTO: (None if pd.isna(r.Z) else float(r.Z)) for r in P.itertuples()}
            for t in D2['tuberias']:
                for q in t['puntos']:
                    if Z.get(q['id']) is not None: q['Z'] = Z[q['id']]
                    else: q.pop('Z', None)
            json.dump(D2, open(os.path.join(run, 'datos.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            for key_, campo in (('sdp_up_ubic', 'ubicacion'), ('sdp_up_grilla', 'grilla'), ('sdp_up_vista', 'vista_iqmaps')):
                if ss.get(key_) is not None: cfg[campo] = guardar_upload(ss[key_], img, f'{campo}_' + ss[key_].name)
            for f in ss.get('sdp_up_radar') or []: cfg['radargramas'].append(dict(archivo=guardar_upload(f, img, 'rg_' + f.name), pie=ss.get(f'sdp_pie_rg_{f.name}') or 'Radargrama'))
            for f in ss.get('sdp_up_fotos') or []: cfg['fotos'].append(dict(archivo=guardar_upload(f, img, 'foto_' + f.name), pie=ss.get(f'sdp_pie_fo_{f.name}') or 'Fotografía'))
            if (ss.sdp_crudo or {}).get('ok'): cfg['crudo'] = os.path.join(ss.sdp_crudo['carpeta'], 'crudo.json')  # grilla y radargramas si no se subieron otros
            cfg.update(bloque_cliente.config('sdp', run))
            json.dump(cfg, open(os.path.join(run, 'config.json'), 'w', encoding='utf8'), ensure_ascii=False, indent=1)
            with st.status('Generando informe Stream DP…', expanded=True) as stt:
                r = subprocess.run([sys.executable, os.path.join(SDP, 'informe_stream.py'), os.path.join(run, 'config.json'), sal], capture_output=True, text=True, timeout=900, cwd=run)
                out = (r.stdout + ('\n' + r.stderr if r.returncode else '')).strip(); st.code(out[-4000:], language=None)
                if r.returncode == 0:
                    ss.sdp_res = dict(salida=sal, log=out, cfg=cfg, datos=dict(D2, tuberias=[t for t in D2['tuberias'] if not es_aire(t)])); stt.update(label='Informe generado ✔', state='complete', expanded=False)
                else:
                    ss.sdp_res = None; stt.update(label='Error al generar el informe', state='error', expanded=True)

        R = ss.sdp_res
        if R:
            sal, out = R['salida'], R['log']
            st.divider(); st.markdown(f"### Resultados · {R['cfg']['proyecto']['sector']}")
            tb = re.findall(r'^\s+Tubería (\d+): (\d+) puntos, ([\d.]+) m, azimut (\d+), pendiente media (\d+) %', out, re.M)
            ar = re.findall(r'^\s+(?!Tubería)(.+?): ([\d.]+) m2', out, re.M)
            m = st.columns(4)
            m[0].metric('Tuberías', len(tb)); m[1].metric('Metraje total', f"{sum(float(x[2]) for x in tb):.1f} m".replace('.', ','))
            m[2].metric('Cámaras', len(R['datos']['camaras'])); m[3].metric('Área prospectada', f"{sum(float(x[1]) for x in ar):.1f} m²".replace('.', ',') if ar else '—')
            if tb:
                pa = R['cfg']['pendiente_aviso']
                df = pd.DataFrame([dict(Tubería=int(a_), Servicio=(R['cfg']['trazados'].get(a_) or {}).get('servicio', 'No identificado'), Puntos=int(b_), **{'Largo (m)': float(c_), 'Azimut (°)': int(d_), 'Pendiente media (%)': int(e_)}) for a_, b_, c_, d_, e_ in tb])
                st.dataframe(df.style.apply(lambda r: ['background-color:#fff3c4' if r['Pendiente media (%)'] > pa else '' for _ in r], axis=1).format({'Largo (m)': '{:.2f}'}), hide_index=True, width='stretch')
                if (df['Pendiente media (%)'] > pa).any():
                    st.caption(f'🟨 Pendiente mayor a {pa} %: no es normal en una red; puede ser un picado que une objetos distintos. Revisa la continuidad en IQMaps.')
            if ar: st.caption(' · '.join(f"{n}: {float(x):.1f} m²".replace('.', ',') for n, x in ar))
            av = re.findall(r'^AVISO: (.+)$', out, re.M)
            if av:
                with st.expander(f'⚠️ Avisos a revisar antes de entregar ({len(av)})', expanded=True):
                    for x in av: (st.error if 'desfase' in x.lower() or 'no replantear' in x.lower() else st.warning)(x)

            st.markdown('#### ⬇️ Entregables')
            candado('candado_sdp')
            F = {os.path.basename(p): p for p in glob.glob(os.path.join(sal, '*')) if os.path.isfile(p)}
            z = next((p for n, p in F.items() if n.startswith('Entregables_')), None)
            if z: boton_descarga(st, '📦 Descargar TODO (ZIP)', z, type='primary', width='stretch', key='sdp_dl_zip')
            NOM = [('Informe_Tecnico_StreamDP_', '📄 Informe técnico (Word)'), ('Informe_Entrega_Cliente_', '🤝 Informe Entrega Cliente (Word)'), ('Lamina_DXF_', '🖨️ Lámina DXF A3 (PDF)'),
                   ('.dxf', '📐 DXF (planta, 3D y perfiles)'), ('.pdf', '🗺️ PDF resumen'),
                   ('Replanteo_', '📍 CSV replanteo GNSS (R12i)'), ('.csv', '📊 CSV de anomalías'), ('.kml', '🌍 KML (Google Earth)')]
            lst = [(next((l for pre, l in NOM if n.startswith(pre) or n.endswith(pre)), n), p) for n, p in sorted(F.items()) if not n.startswith('Entregables_')]
            cols = st.columns(3)
            for i, (lab, p) in enumerate(lst): boton_descarga(cols[i % 3], lab, p, width='stretch', key=f'sdp_dl_{i}')
            st.caption('Profundidades a la clave. Replanteo R12i: tuberías 301…, cámaras 801…; cota vacía si no se midió. En Civil 3D el DXF puede abrir fuera de vista: usa *Zoom Extensión*.')

            r1, r2, r3, r4 = st.tabs(['🖼️ Figuras', '📋 Tabla', '🗺️ Mapa', '🧾 Registro'])
            with r1:
                figs = sorted(glob.glob(os.path.join(sal, 'figuras', '*.png')))
                TIT = {'plano': 'Plano de prospección', 'modelo_3d': 'Modelación 3D', 'pasadas': 'Esquema de pasadas', 'cliente_dibujo_dxf': 'Planta del DXF', 'cliente_orto_vista': 'Ortofoto: vista general', 'cliente_orto_plano': 'Ortofoto: anomalías'}
                tit = lambda p: TIT.get(os.path.splitext(os.path.basename(p))[0], os.path.splitext(os.path.basename(p))[0].replace('perfil_', 'Perfiles longitudinales '))
                if figs:
                    sel = st.selectbox('Figura', figs, format_func=tit, key='sdp_sel_fig'); st.image(sel, width='stretch'); boton_descarga(st, '⬇️ Descargar figura', sel, key='sdp_dl_fig')
            with r2:
                c_ = next((p for n, p in F.items() if n.startswith('Anomalias_') and n.endswith('.csv')), None)
                if c_: st.dataframe(pd.read_csv(c_, sep=';', encoding='utf-8-sig'), hide_index=True, width='stretch', height=460)
            with r3:
                try:
                    from pyproj import Transformer
                    sys.path.insert(0, os.path.join(AQUI, 'ds2000')); import salidas_ds2000
                    T = Transformer.from_crs(salidas_ds2000.epsg(R['cfg']), 4326, always_xy=True); D2 = R['datos']
                    rows = [dict(E=q['E'], N=q['N'], color='#1d4e89') for t in D2['tuberias'] for q in t['puntos']] + \
                           [dict(E=c['E'], N=c['N'], color='#444444') for c in D2['camaras']] + [dict(E=v['E'], N=v['N'], color='#b8860b') for v in D2['vertices']]
                    p = pd.DataFrame(rows); p['lon'], p['lat'] = T.transform(p.E.values, p.N.values)
                    st.map(p, latitude='lat', longitude='lon', color='color', size=0.4, zoom=19)
                    st.caption('🔵 puntos de tubería · ⚫ cámaras · 🟤 vértices')
                except SystemExit as e: st.info(str(e))
                except Exception as e: st.info(f'No se pudo dibujar el mapa: {e}')
            with r4:
                st.code(out, language=None)
