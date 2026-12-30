"""Página de la plataforma para el georradar terrestre Leica DS2000 (DS-2000 / Opera Duo).
Usa los scripts de ds2000/ (informe en el formato base del Km 42 y los mismos entregables del flujo de dron)."""
import os, io, re, sys, json, glob, shutil, zipfile, datetime, subprocess
import numpy as np, pandas as pd
import streamlit as st

import bloque_cliente

AQUI = os.path.dirname(os.path.abspath(__file__))
DS = os.path.join(AQUI, 'ds2000')
EJEMPLO = os.path.join(DS, 'ejemplo_km42')
COLS = ['PUNTO', 'NORTE', 'ESTE', 'COTA', 'DESCRIPTOR', 'PROF', 'CONFIANZA', 'TIPO_PROBABLE', 'MOTIVO_CONFIANZA', 'DETALLE']
DATUMS = ['SIRGAS-CHILE 2021', 'WGS84', 'PSAD56', 'Otro']
COTAS = ['(sin indicar)', 'elipsoidal', 'ortométrica']
ss = st.session_state


# ------------------------------------------------------------------ utilidades
def sin_tildes(s):
    import unicodedata
    return unicodedata.normalize('NFD', str(s)).encode('ascii', 'ignore').decode()


def tipo_desc(d):
    d = sin_tildes(d).upper().strip()
    if d.startswith('PERIM'): return 'Perímetro'
    if d.startswith('ANOM'): return 'Anomalía'
    if d in ('TN', 'TERRENO', 'TERRENO NATURAL'): return 'Terreno (TN)'
    return 'Trazado'


def leer_csv_puntos(data: bytes):
    txt = data.decode('utf-8-sig', errors='replace')
    sep = max(',;\t', key=txt.split('\n')[0].count)
    df = pd.read_csv(io.StringIO(txt), sep=sep, dtype=str, keep_default_na=False)
    df.columns = [sin_tildes(c).strip().upper() for c in df.columns]
    falt = [c for c in COLS[:6] if c not in df.columns]
    if falt: raise ValueError('faltan columnas: ' + ', '.join(falt) + '. Encabezado esperado: PUNTO,NORTE,ESTE,COTA,DESCRIPTOR,PROF')
    for c in COLS:
        if c not in df.columns: df[c] = ''
    df = df[COLS].copy()
    for c in ('NORTE', 'ESTE', 'COTA', 'PROF'):
        df[c] = pd.to_numeric(df[c].astype(str).str.replace(',', '.').str.strip().replace('', np.nan), errors='coerce')
    return df


def validar(df):
    err, info = [], {}
    if df is None or not len(df): return ['Sin puntos.'], info
    d = df.copy(); d['TIPO'] = d.DESCRIPTOR.astype(str).map(tipo_desc)
    for c in ('NORTE', 'ESTE', 'COTA'):
        m = d[c].isna()
        if m.any(): err.append(f"Puntos sin {c}: " + ', '.join(d.loc[m, 'PUNTO'].astype(str).head(10)))
    m = d.TIPO.isin(['Anomalía', 'Trazado']) & d.PROF.isna()
    if m.any(): err.append('Falta la profundidad (PROF) en: ' + ', '.join(f"{p} ({q})" for p, q in zip(d.loc[m, 'PUNTO'], d.loc[m, 'DESCRIPTOR'])))
    if (d.TIPO == 'Perímetro').sum() < 3: err.append('Se necesitan al menos 3 vértices con descriptor PERÍMETRO (en orden de recorrido).')
    info = dict(per=int((d.TIPO == 'Perímetro').sum()), ano=int((d.TIPO == 'Anomalía').sum()), tn=int((d.TIPO == 'Terreno (TN)').sum()),
                trazados={k: int(v) for k, v in d[d.TIPO == 'Trazado'].DESCRIPTOR.value_counts().items()})
    return err, info


def fig_previa(df, trazados_cfg):
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    d = df.dropna(subset=['NORTE', 'ESTE']).copy(); d['TIPO'] = d.DESCRIPTOR.astype(str).map(tipo_desc)
    fig, ax = plt.subplots(figsize=(8, 6))
    P = d[d.TIPO == 'Perímetro']
    if len(P): ax.fill(P.ESTE, P.NORTE, fc='#fff3c4', ec='#b8860b', lw=1.5, label='Perímetro')
    T = d[d.TIPO == 'Terreno (TN)']
    if len(T): ax.plot(T.ESTE, T.NORTE, '.', color='#999', ms=3, label='Terreno (TN)')
    pal = ['#1f77b4', '#d62728', '#2ca02c', '#9467bd', '#ff7f0e', '#17becf']
    for i, (k, g) in enumerate(d[d.TIPO == 'Trazado'].groupby('DESCRIPTOR')):
        c = (trazados_cfg.get(k) or {}).get('color') or pal[i % len(pal)]
        q = g[['ESTE', 'NORTE']].values
        if len(q) > 1:
            m = q.mean(0); v = np.linalg.svd(q - m)[2][0]; o = np.argsort((q - m) @ v); q = q[o]
        ax.plot(q[:, 0], q[:, 1], '-o', color=c, ms=4, lw=1.6, label=(trazados_cfg.get(k) or {}).get('etiqueta') or k)
    A = d[d.TIPO == 'Anomalía']
    if len(A):
        ax.plot(A.ESTE, A.NORTE, 'X', color='#c53030', ms=8, label='Anomalías')
        for _, r in A.iterrows(): ax.annotate(f"{r.PUNTO}\n{r.PROF:.2f} m", (r.ESTE, r.NORTE), fontsize=7, xytext=(4, 4), textcoords='offset points')
    ax.set_aspect('equal'); ax.grid(alpha=.3); ax.legend(fontsize=8, loc='best'); ax.set_xlabel('Este (m)'); ax.set_ylabel('Norte (m)')
    ax.ticklabel_format(useOffset=False, style='plain'); fig.tight_layout()
    return fig


def k(name): return f'ds_{name}'


def defaults():
    D = {'sector': '', 'sector_articulo': '', 'solicitante': '', 'fecha': datetime.date.today(), 'personal': '', 'activo': '', 'encabezado': '',
         'datum': DATUMS[0], 'zona': '19 Sur', 'epsg': 0, 'cota_tipo': COTAS[0], 'vel': 0.0, 'precision': '10 – 20', 'dirs': 2,
         'equid': 0.25, 'intro': '', 'sector_interes': '', 'objetivos': '', 'demarcacion': '', 'met_extra': '', 'concl_extra': '',
         'rec_topo': True, 'plano_completo': False, 'elev': 35, 'azim': -60, 'rep_lin': True, 'gpr_base': 200, 'lin_base': 300,
         'superficiales': ''}
    for n, v in D.items(): ss.setdefault(k(n), v)
    ss.setdefault('ds_trazados', {}); ss.setdefault('ds_df', None); ss.setdefault('ds_res', None); ss.setdefault('ds_crudos', None)


def aplicar_config(c):
    """Carga un config.json del DS2000 (como el de ejemplo_km42) en los campos de la página."""
    bloque_cliente.aplicar('ds', c)
    p = c.get('proyecto', {})
    for n in ('sector', 'sector_articulo', 'solicitante', 'personal', 'activo', 'encabezado'):
        ss[k(n)] = p.get(n) or ''
    try: ss[k('fecha')] = datetime.datetime.strptime(p.get('fecha', ''), '%d-%m-%Y').date()
    except Exception: pass
    dt = c.get('datum') or DATUMS[0]
    ss[k('datum')] = dt if dt in DATUMS else 'Otro'
    ss[k('zona')] = c.get('zona') or '19 Sur'; ss[k('epsg')] = int(c.get('epsg') or 0)
    ss[k('cota_tipo')] = c.get('cota_tipo') if c.get('cota_tipo') in COTAS else COTAS[0]
    ss[k('vel')] = float(c.get('velocidad_m_ns') or 0.0); ss[k('precision')] = c.get('precision_cm') or '10 – 20'
    ss[k('dirs')] = int(c.get('direcciones_grilla') or 2); ss[k('equid')] = float(c.get('equidistancia') or 0.25)
    ss[k('intro')] = '\n\n'.join(c.get('introduccion') or []); ss[k('sector_interes')] = c.get('sector_interes') or ''
    ss[k('objetivos')] = '\n'.join(c.get('objetivos') or []); ss[k('demarcacion')] = c.get('demarcacion') or ''
    ss[k('met_extra')] = '\n'.join(c.get('metodologia_extra') or []); ss[k('concl_extra')] = '\n'.join(c.get('conclusiones_extra') or [])
    ss[k('rec_topo')] = bool(c.get('recomendar_topografia', True)); ss[k('plano_completo')] = bool(c.get('plano_completo', False))
    v3 = c.get('vista_3d') or [35, -60]; ss[k('elev')], ss[k('azim')] = int(v3[0]), int(v3[1])
    r = c.get('replanteo') or {}
    ss[k('rep_lin')] = bool(r.get('lineales', True)); ss[k('gpr_base')] = int(r.get('gpr_base', 200)); ss[k('lin_base')] = int(r.get('lin_base', 300))
    ss[k('superficiales')] = json.dumps(c.get('superficiales'), ensure_ascii=False, indent=1) if c.get('superficiales') else ''
    ss['ds_trazados'] = c.get('trazados') or {}
    for d, t in ss['ds_trazados'].items():
        for n in ('nombre', 'articulo', 'etiqueta', 'color'):
            if t.get(n): ss[f'ds_tz_{n}_{d}'] = t[n]


def construir_config(df):
    err = []
    pj = dict(sector=ss[k('sector')].strip(), solicitante=ss[k('solicitante')].strip(), fecha=ss[k('fecha')].strftime('%d-%m-%Y'),
              personal=ss[k('personal')].strip())
    for n in ('sector_articulo', 'activo', 'encabezado'):
        if ss[k(n)].strip(): pj[n] = ss[k(n)].strip()
    for n, lab in (('sector', 'Sector'), ('solicitante', 'Empresa solicitante'), ('personal', 'Personal en terreno')):
        if not pj[n]: err.append(f'Falta «{lab}» en la pestaña Proyecto.')
    datum = ss[k('datum')]
    cfg = dict(proyecto=pj, puntos='puntos.csv', datum=datum if datum != 'Otro' else (ss.get(k('datum_otro')) or 'Otro'), zona=ss[k('zona')],
               cota_tipo=None if ss[k('cota_tipo')] == COTAS[0] else ss[k('cota_tipo')], velocidad_m_ns=ss[k('vel')] or None,
               precision_cm=ss[k('precision')], direcciones_grilla=int(ss[k('dirs')]), equidistancia=float(ss[k('equid')]),
               introduccion=[p.strip() for p in re.split(r'\n\s*\n', ss[k('intro')]) if p.strip()], sector_interes=ss[k('sector_interes')].strip(),
               demarcacion=ss[k('demarcacion')].strip(), metodologia_extra=[l.strip() for l in ss[k('met_extra')].splitlines() if l.strip()],
               conclusiones_extra=[l.strip() for l in ss[k('concl_extra')].splitlines() if l.strip()],
               recomendar_topografia=bool(ss[k('rec_topo')]), plano_completo=bool(ss[k('plano_completo')]), vista_3d=[int(ss[k('elev')]), int(ss[k('azim')])],
               replanteo=dict(lineales=bool(ss[k('rep_lin')]), gpr_base=int(ss[k('gpr_base')]), lin_base=int(ss[k('lin_base')])),
               trazados={}, superficiales=[], grilla=None, radargramas=[], fotos=[])
    obj = [l.strip() for l in ss[k('objetivos')].splitlines() if l.strip()]
    if obj: cfg['objetivos'] = obj
    if ss[k('epsg')]: cfg['epsg'] = int(ss[k('epsg')])
    elif not any(x in cfg['datum'].upper() for x in ('SIRGAS', 'WGS')):
        err.append(f"Con datum {cfg['datum']} hay que indicar el código EPSG (p. ej. PSAD56 19S = 24879).")
    if ss[k('superficiales')].strip():
        try: cfg['superficiales'] = json.loads(ss[k('superficiales')])
        except Exception as e: err.append(f'Elementos superficiales: JSON no válido ({e})')
    if df is not None:
        for d in sorted(df[df.DESCRIPTOR.astype(str).map(tipo_desc) == 'Trazado'].DESCRIPTOR.unique()):
            t = {n: ss.get(f'ds_tz_{n}_{d}') for n in ('articulo', 'nombre', 'etiqueta', 'color')}
            cfg['trazados'][d] = {n: v for n, v in t.items() if v}
    return cfg, err


def guardar_upload(uf, carpeta, nombre=None):
    os.makedirs(carpeta, exist_ok=True)
    p = os.path.join(carpeta, nombre or re.sub(r'[^\w.\-]+', '_', os.path.basename(uf.name)))
    with open(p, 'wb') as f: f.write(uf.getbuffer())
    return p


# ------------------------------------------------------------------ página
def render(boton_descarga, candado=lambda key=None: True):
    defaults()
    if ss.get('ds_cfg_pend') is not None:  # se aplica antes de dibujar los campos: Streamlit no permite cambiarlos después
        try: aplicar_config(ss.ds_cfg_pend); st.toast('Configuración aplicada.')
        except Exception as e: st.error(f'No se pudo aplicar la configuración: {e}')
        ss.ds_cfg_pend = None
    W = os.path.join(ss.work, 'ds2000'); os.makedirs(W, exist_ok=True)
    t1, t2, t3, t4, t5 = st.tabs(['📍 1 · Puntos', '📡 2 · Datos crudos (opcional)', '📝 3 · Proyecto', '🖼️ 4 · Trazados e imágenes', '📊 5 · Generar y resultados'])

    # ============================================================== 1. PUNTOS
    with t1:
        c1, c2 = st.columns([3, 2])
        with c1:
            st.markdown('<div class="trqi-step">Puntos topográficos del levantamiento</div>', unsafe_allow_html=True)
            up = st.file_uploader('CSV de puntos (PUNTO, NORTE, ESTE, COTA, DESCRIPTOR, PROF)', type=['csv', 'txt'], key='ds_up_puntos')
            a, b, c = st.columns(3)
            if up is not None and a.button('Cargar CSV', type='primary', width='stretch'):
                try: ss.ds_df = leer_csv_puntos(up.getvalue()); ss.ds_res = None; ss.pop('ds_editor', None); st.rerun()
                except Exception as e: st.error(f'No se pudo leer el CSV: {e}')
            if b.button('Ver ejemplo Km 42', width='stretch', help='Carga los puntos y la configuración del informe base para probar la plataforma.'):
                ss.ds_df = leer_csv_puntos(open(os.path.join(EJEMPLO, 'puntos.csv'), 'rb').read())
                aplicar_config(json.load(open(os.path.join(EJEMPLO, 'config.json'), encoding='utf8'))); ss.ds_res = None; ss.pop('ds_editor', None); st.rerun()
            if c.button('Tabla vacía', width='stretch', help='Para ingresar los puntos a mano.'):
                ss.ds_df = pd.DataFrame([dict(PUNTO=str(i), NORTE=np.nan, ESTE=np.nan, COTA=np.nan, DESCRIPTOR='PERÍMETRO', PROF=np.nan) for i in (1, 2, 3)], columns=COLS)
                for cc in COLS[6:]: ss.ds_df[cc] = ''
                ss.pop('ds_editor', None); st.rerun()
        with c2:
            st.markdown('<div class="trqi-step">Descriptores</div>', unsafe_allow_html=True)
            st.markdown("""
| DESCRIPTOR | Uso |
|---|---|
| `PERÍMETRO` | Vértices en orden de recorrido (PROF vacía) |
| `ANOMALÍA` | Anomalía puntual, con PROF a la clave |
| `TN` | Punto de terreno (mejora las curvas) |
| *otro nombre* | **Trazado**: todos los puntos con el mismo descriptor forman una cañería (con PROF) |

Columnas opcionales: `CONFIANZA`, `TIPO_PROBABLE`, `MOTIVO_CONFIANZA`, `DETALLE`.""")
        if ss.ds_df is not None:
            st.caption('Puedes corregir, agregar o borrar filas directamente en la tabla. Profundidad siempre **a la clave** (parte superior), en metros.')
            ed = st.data_editor(ss.ds_df, num_rows='dynamic', width='stretch', height=380, key='ds_editor', hide_index=True,
                                column_config={'NORTE': st.column_config.NumberColumn(format='%.3f'), 'ESTE': st.column_config.NumberColumn(format='%.3f'),
                                               'COTA': st.column_config.NumberColumn(format='%.3f'), 'PROF': st.column_config.NumberColumn('PROF (m)', format='%.2f'),
                                               'CONFIANZA': st.column_config.SelectboxColumn(options=['', 'Alta', 'Media', 'Baja'])})
            ss.ds_df_edit = ed
            err, info = validar(ed)
            m = st.columns(4)
            m[0].metric('Vértices perímetro', info.get('per', 0)); m[1].metric('Anomalías', info.get('ano', 0))
            m[2].metric('Trazados (cañerías)', len(info.get('trazados', {}))); m[3].metric('Puntos de terreno', info.get('tn', 0))
            for e in err: st.error(e)
            for d, n in info.get('trazados', {}).items():
                if n < 3: st.warning(f'«{d}»: solo {n} punto(s). Para afirmar un trazado se recomiendan ≥ 3 cruces alineados con profundidad coherente; una hipérbola en una sola pasada es una anomalía puntual.')
            if not err:
                st.pyplot(fig_previa(ed, ss.ds_trazados), width='content')
            st.download_button('⬇️ Descargar puntos.csv', ed.to_csv(index=False).encode('utf-8-sig'), 'puntos.csv', 'text/csv', on_click='ignore')
        else:
            st.info('Sube el CSV de puntos, ingresa los puntos a mano o carga el ejemplo del Km 42. Si solo tienes el DXF del levantamiento, exporta sus puntos a CSV con este encabezado.')

    # ============================================================== 2. DATOS CRUDOS
    with t2:
        st.markdown('<div class="trqi-step">Carpeta cruda del equipo → radargramas</div>', unsafe_allow_html=True)
        st.caption('Sube la carpeta **Data** del proyecto comprimida en .zip (`RAW_*.scan`, `Swath_*.pos`, `.svy`, `OperaDuoV2.xml`). El `.svy` solo no trae trazas. '
                   'Se genera un radargrama por pasada (canal 1 = 600 MHz, canal 2 = 200 MHz) para interpretar y elegir los que van al informe.')
        st.warning('El lector del formato crudo se validó con un solo proyecto (512 muestras, 70 ns, ≈ 3,4 cm por traza). Confirma la ventana y el paso en `OperaDuoV2.xml` y en los `.pos`. '
                   'La profundidad de los radargramas es aproximada y las coordenadas son locales de la grilla.')
        zf = st.file_uploader('Carpeta Data (.zip)', type=['zip'], key='ds_up_crudos')
        a, b, c = st.columns(3)
        ventana = a.number_input('Ventana (ns)', 10.0, 400.0, 70.0, 5.0)
        dx = b.number_input('Paso entre trazas (m)', 0.001, 1.0, 11 * .00311894, 0.001, format='%.5f')
        v = c.number_input('Velocidad (m/ns)', 0.03, 0.3, 0.12, 0.005, format='%.3f', help='0,12 m/ns fue la del sitio de referencia; reajústala en cada trabajo.')
        if zf is not None and st.button('Generar radargramas', type='primary'):
            dC = os.path.join(W, 'crudos'); shutil.rmtree(dC, ignore_errors=True); os.makedirs(dC)
            with zipfile.ZipFile(io.BytesIO(zf.getvalue())) as z:
                for mbr in z.namelist():
                    if mbr.endswith('/') or '..' in mbr or mbr.startswith('/'): continue
                    o = os.path.join(dC, 'zip', mbr); os.makedirs(os.path.dirname(o), exist_ok=True)
                    with z.open(mbr) as s_, open(o, 'wb') as d_: shutil.copyfileobj(s_, d_)
            raws = glob.glob(os.path.join(dC, 'zip', '**', 'RAW_*.scan'), recursive=True)
            if not raws:
                st.error('El .zip no contiene archivos RAW_*.scan (el .svy solo no trae trazas): sube la carpeta Data completa.')
            else:
                carpeta = os.path.dirname(sorted(raws)[0]); sal = os.path.join(dC, 'radargramas')
                with st.spinner(f'Leyendo {len(raws)} pasada(s)…'):
                    r = subprocess.run([sys.executable, os.path.join(DS, 'leer_ds2000.py'), carpeta, sal, '--ventana', str(ventana), '--dx', str(dx), '--v', str(v)],
                                       capture_output=True, text=True, timeout=900)
                ss.ds_crudos = dict(salida=sal, log=(r.stdout + r.stderr).strip(), ok=r.returncode == 0)
        R = ss.ds_crudos
        if R:
            (st.success if R['ok'] else st.error)(R['log'] or ('Listo' if R['ok'] else 'Error'))
            rs = os.path.join(R['salida'], 'resumen.csv')
            if os.path.exists(rs): st.dataframe(pd.read_csv(rs), hide_index=True, width='stretch')
            imgs = sorted(glob.glob(os.path.join(R['salida'], 'pasada_*.png')))
            if imgs:
                st.caption('Marca los radargramas que irán al informe y escribe su pie («Ilustración N. …»).')
                for p in imgs:
                    n = os.path.basename(p)
                    with st.container(border=True):
                        a, b = st.columns([3, 1])
                        a.image(p, width='stretch')
                        b.checkbox('Incluir en el informe', key=f'ds_rg_inc_{n}')
                        b.text_input('Pie de figura', f"Radargrama de la {n.replace('pasada_', 'pasada ').replace('.png', '')}", key=f'ds_rg_pie_{n}')
                        boton_descarga(b, '⬇️ PNG', p, key=f'ds_rg_dl_{n}')

    # ============================================================== 3. PROYECTO
    with t3:
        st.markdown('<div class="trqi-step">Portada</div>', unsafe_allow_html=True)
        a, b = st.columns(2)
        a.text_input('Sector *', key=k('sector'), placeholder='Ruta Minera Km 42')
        b.text_input('Sector con artículo (para la prosa)', key=k('sector_articulo'), placeholder='la Ruta Minera Km 42')
        a, b, c = st.columns([2, 1, 2])
        a.text_input('Empresa solicitante *', key=k('solicitante'))
        b.date_input('Fecha de levantamiento *', key=k('fecha'), format='DD/MM/YYYY')
        c.text_input('Personal en terreno *', key=k('personal'), placeholder='Nombre 1 – Nombre 2')
        a, b = st.columns(2)
        a.text_input('Activo (opcional)', key=k('activo'), placeholder='Por defecto: «Prospección <sector>»')
        b.text_input('Encabezado (opcional)', key=k('encabezado'), placeholder='INFORME TÉCNICO PROSPECCIÓN DS-2000')

        st.markdown('<div class="trqi-step">Georreferencia y equipo</div>', unsafe_allow_html=True)
        a, b, c, d = st.columns(4)
        a.selectbox('Datum', DATUMS, key=k('datum'))
        if ss[k('datum')] == 'Otro': a.text_input('Nombre del datum', key=k('datum_otro'))
        b.text_input('Zona', key=k('zona'), help='Ej.: 19 Sur')
        c.number_input('EPSG (0 = automático)', 0, 99999, key=k('epsg'), help='Obligatorio si el datum no es SIRGAS ni WGS84 (PSAD56 19S = 24879).')
        d.selectbox('Tipo de cota', COTAS, key=k('cota_tipo'))
        a, b, c, d = st.columns(4)
        a.number_input('Velocidad de onda (m/ns, 0 = no indicada)', 0.0, 0.3, key=k('vel'), step=0.005, format='%.3f')
        b.text_input('Precisión (cm)', key=k('precision'))
        c.selectbox('Direcciones de la grilla', [1, 2], key=k('dirs'), format_func=lambda x: 'Una (paralelas)' if x == 1 else 'Dos (paralelas y perpendiculares)')
        d.number_input('Equidistancia curvas (m)', 0.05, 5.0, key=k('equid'), step=0.05)

        st.markdown('<div class="trqi-step">Textos del informe</div>', unsafe_allow_html=True)
        st.text_area('Introducción (párrafos separados por una línea en blanco; `{area}` se reemplaza por el área)', key=k('intro'), height=120)
        st.text_area('Sector de interés', key=k('sector_interes'), height=80)
        a, b = st.columns(2)
        a.text_area('Objetivos (uno por línea; vacío = los del informe base)', key=k('objetivos'), height=100)
        b.text_area('Demarcación en terreno (vacío si no se marcó)', key=k('demarcacion'), height=100, placeholder='Las cañerías detectadas se demarcaron con banderas verdes y las anomalías con pintura, indicando su profundidad.')
        a.text_area('Metodología adicional (una viñeta por línea)', key=k('met_extra'), height=90)
        b.text_area('Conclusiones adicionales (una por línea)', key=k('concl_extra'), height=90)
        a, b, c, d = st.columns(4)
        a.toggle('Recomendar topografía más densa', key=k('rec_topo'))
        b.toggle('Plano completo (incluye puntos lejanos)', key=k('plano_completo'))
        c.number_input('Vista 3D: elevación (°)', -90, 90, key=k('elev'))
        d.number_input('Vista 3D: azimut (°)', -360, 360, key=k('azim'))
        st.markdown('<div class="trqi-step">Replanteo GNSS (Trimble R12i)</div>', unsafe_allow_html=True)
        a, b, c = st.columns(3)
        a.toggle('Incluir puntos de cañería', key=k('rep_lin'))
        b.number_input('Base anomalías', 0, 9000, key=k('gpr_base'), step=100)
        c.number_input('Base cañerías', 0, 9000, key=k('lin_base'), step=100)
        bloque_cliente.form('ds')

    # ============================================================== 4. TRAZADOS E IMÁGENES
    df = ss.get('ds_df_edit') if ss.ds_df is not None else None
    with t4:
        st.markdown('<div class="trqi-step">Nombre de cada trazado</div>', unsafe_allow_html=True)
        st.caption('El GPR no identifica material, diámetro ni contenido: el nombre debe venir de un letrero, plano o del mandante. Sin respaldo usa «Cañería 1 (no identificada)».')
        desc = sorted(df[df.DESCRIPTOR.astype(str).map(tipo_desc) == 'Trazado'].DESCRIPTOR.unique()) if df is not None else []
        if not desc: st.info('No hay trazados en los puntos (descriptores distintos de PERÍMETRO, ANOMALÍA y TN).')
        pal = ['#0000ff', '#ff0000', '#00a000', '#9467bd', '#ff7f0e', '#17becf']
        for i, d in enumerate(desc):
            ss.setdefault(f'ds_tz_nombre_{d}', d.capitalize()); ss.setdefault(f'ds_tz_etiqueta_{d}', d)
            ss.setdefault(f'ds_tz_articulo_{d}', 'la'); ss.setdefault(f'ds_tz_color_{d}', pal[i % len(pal)])
            with st.container(border=True):
                a, b, c, e = st.columns([2, 3, 3, 1])
                a.markdown(f'**{d}**'); a.selectbox('Artículo', ['la', 'el', 'las', 'los', ''], key=f'ds_tz_articulo_{d}')
                b.text_input('Nombre en la prosa', key=f'ds_tz_nombre_{d}', help='Ej.: cañería de agua desalinizada de 24" junto a fibra óptica')
                c.text_input('Etiqueta en el plano', key=f'ds_tz_etiqueta_{d}')
                e.color_picker('Color', key=f'ds_tz_color_{d}')
        st.markdown('<div class="trqi-step">Elementos superficiales (opcional)</div>', unsafe_allow_html=True)
        st.text_area('JSON: [{"nombre", "descripcion" (con artículo), "puntos": [[E, N, Z], …]}] · sin Z no aparecen en el 3D', key=k('superficiales'), height=90,
                     placeholder='[{"nombre": "Cañería superficial", "descripcion": "la cañería existente superficial", "puntos": [[406190.1, 7365530.2, 723.4], [406230.5, 7365502.8, 723.9]]}]')

        st.markdown('<div class="trqi-step">Imágenes del informe</div>', unsafe_allow_html=True)
        st.caption('Usa siempre las imágenes originales, en resolución completa.')
        a, b = st.columns(2)
        a.file_uploader('Captura de la grilla de prospección', type=['png', 'jpg', 'jpeg'], key='ds_up_grilla')
        rg = b.file_uploader('Radargramas representativos', type=['png', 'jpg', 'jpeg'], accept_multiple_files=True, key='ds_up_radar')
        for f in rg or []: b.text_input(f'Pie · {f.name}', 'Radargrama representativo', key=f'ds_pie_rg_{f.name}')
        fo = st.file_uploader('Fotos (letreros, marcación, vista general)', type=['png', 'jpg', 'jpeg'], accept_multiple_files=True, key='ds_up_fotos')
        if fo:
            cols = st.columns(3)
            for i, f in enumerate(fo):
                cols[i % 3].image(f, width='stretch'); cols[i % 3].text_input('Pie', 'Vista general del sector', key=f'ds_pie_fo_{f.name}')
        with st.expander('Láminas propias de CAD (reemplazan las figuras automáticas)'):
            st.caption('Si tienes el plano, el 3D o los perfiles dibujados en CAD, súbelos aquí. Comprueba que calcen con las tablas.')
            a, b = st.columns(2)
            a.file_uploader('Plano', type=['png', 'jpg', 'jpeg'], key='ds_up_fp_plano')
            b.file_uploader('Modelo 3D', type=['png', 'jpg', 'jpeg'], key='ds_up_fp_3d')
            for d in desc: st.file_uploader(f'Perfil · {d}', type=['png', 'jpg', 'jpeg'], key=f'ds_up_fp_perf_{d}')

    # ============================================================== 5. GENERAR
    with t5:
        cfg, err = construir_config(df); cfg.update(bloque_cliente.config('ds'))
        err_p, _ = validar(df) if df is not None else (['Carga los puntos en la pestaña 1.'], {})
        a, b = st.columns([3, 1])
        with a:
            for e in err_p + err: st.error(e)
            if not cfg['velocidad_m_ns']: st.warning('No se indicó la velocidad de onda usada en el equipo.')
            if not cfg['cota_tipo']: st.warning('No se indicó si las cotas son elipsoidales u ortométricas.')
        with b:
            st.download_button('⬇️ Guardar config.json', json.dumps(cfg, ensure_ascii=False, indent=1), 'config_ds2000.json', 'application/json', on_click='ignore', width='stretch')
            cj = st.file_uploader('Cargar config.json', type=['json'], key='ds_up_cfg', label_visibility='collapsed')
            if cj is not None and st.button('Aplicar config', width='stretch'):
                try: ss.ds_cfg_pend = json.load(cj); st.rerun()
                except Exception as e: st.error(f'JSON no válido: {e}')

        if st.button('🚀 Generar informe y entregables', type='primary', width='stretch', disabled=bool(err_p or err)):
            run = os.path.join(W, 'run_' + datetime.datetime.now().strftime('%H%M%S')); img = os.path.join(run, 'img'); sal = os.path.join(run, 'salida')
            os.makedirs(img, exist_ok=True)
            d2 = df.copy(); d2.to_csv(os.path.join(run, 'puntos.csv'), index=False, encoding='utf-8')
            if ss.get('ds_up_grilla') is not None: cfg['grilla'] = guardar_upload(ss.ds_up_grilla, img, 'grilla_' + ss.ds_up_grilla.name)
            for f in ss.get('ds_up_radar') or []:
                cfg['radargramas'].append(dict(archivo=guardar_upload(f, img, 'rg_' + f.name), pie=ss.get(f'ds_pie_rg_{f.name}') or 'Radargrama'))
            if ss.ds_crudos:
                for p in sorted(glob.glob(os.path.join(ss.ds_crudos['salida'], 'pasada_*.png'))):
                    n = os.path.basename(p)
                    if ss.get(f'ds_rg_inc_{n}'): cfg['radargramas'].append(dict(archivo=p, pie=ss.get(f'ds_rg_pie_{n}') or n))
            for f in ss.get('ds_up_fotos') or []:
                cfg['fotos'].append(dict(archivo=guardar_upload(f, img, 'foto_' + f.name), pie=ss.get(f'ds_pie_fo_{f.name}') or 'Fotografía'))
            fp = {}
            if ss.get('ds_up_fp_plano') is not None: fp['plano'] = guardar_upload(ss.ds_up_fp_plano, img, 'fp_plano_' + ss.ds_up_fp_plano.name)
            if ss.get('ds_up_fp_3d') is not None: fp['3d'] = guardar_upload(ss.ds_up_fp_3d, img, 'fp_3d_' + ss.ds_up_fp_3d.name)
            for d in cfg['trazados']:
                u = ss.get(f'ds_up_fp_perf_{d}')
                if u is not None: fp.setdefault('perfiles', {})[d] = guardar_upload(u, img, f'fp_perf_{len(fp.get("perfiles", {}))}_' + u.name)
            if fp: cfg['figuras_propias'] = fp
            cfg.update(bloque_cliente.config('ds', run))
            json.dump(cfg, open(os.path.join(run, 'config.json'), 'w', encoding='utf8'), ensure_ascii=False, indent=1)
            with st.status('Generando informe DS2000…', expanded=True) as stt:
                r = subprocess.run([sys.executable, os.path.join(DS, 'informe_ds2000.py'), os.path.join(run, 'config.json'), sal],
                                   capture_output=True, text=True, timeout=900, cwd=run)
                out = (r.stdout + ('\n' + r.stderr if r.returncode else '')).strip()
                st.code(out[-4000:], language=None)
                if r.returncode == 0:
                    ss.ds_res = dict(salida=sal, log=out, cfg=cfg, puntos=d2)
                    stt.update(label='Informe generado ✔', state='complete', expanded=False)
                else:
                    ss.ds_res = None; stt.update(label='Error al generar el informe', state='error', expanded=True)

        R = ss.ds_res
        if R:
            sal, out = R['salida'], R['log']
            st.divider()
            st.markdown(f"### Resultados · {R['cfg']['proyecto']['sector']}")
            am = re.search(r'Area ([\d.]+) m2 \| vertices (\d+) \| anomalias (\d+)', out)
            lin = re.findall(r'^\s+(.+?): (\d+) puntos \((\d+) dentro\), azimut ([\d.]+), largo ([\d.]+) m, desvio max ([\d.]+) m', out, re.M)
            sep = re.search(r'separacion entre trazados ([\d.]+) m', out)
            m = st.columns(4)
            if am:
                m[0].metric('Área', f"{float(am[1]):,.1f} m²".replace(',', 'X').replace('.', ',').replace('X', '.'))
                m[1].metric('Vértices', am[2]); m[2].metric('Anomalías', am[3])
            m[3].metric('Trazados', len(lin))
            if lin:
                st.dataframe(pd.DataFrame([dict(Trazado=a, Puntos=int(b), **{'Dentro del perímetro': int(c)}, **{'Azimut (°)': float(d), 'Largo (m)': float(e), 'Desvío máx. (m)': float(f)})
                                           for a, b, c, d, e, f in lin]), hide_index=True, width='stretch')
            if sep: st.caption(f'Separación entre trazados: {float(sep[1]):.2f} m'.replace('.', ','))
            av = re.findall(r'^AVISO: (.+)$', out, re.M)
            if av:
                with st.expander(f'⚠️ Avisos a revisar antes de entregar ({len(av)})', expanded=True):
                    for x in av: st.warning(x)

            st.markdown('#### ⬇️ Entregables')
            candado('candado_ds')
            F = {os.path.basename(p): p for p in glob.glob(os.path.join(sal, '*')) if os.path.isfile(p)}
            z = next((p for n, p in F.items() if n.startswith('Entregables_')), None)
            if z: boton_descarga(st, '📦 Descargar TODO (ZIP)', z, type='primary', width='stretch', key='ds_dl_zip')
            NOM = [('Informe_Tecnico_DS2000_', '📄 Informe técnico (Word)'), ('Informe_Entrega_Cliente_', '🤝 Informe Entrega Cliente (Word)'), ('Lamina_DXF_', '🖨️ Lámina DXF A3 (PDF)'),
                   ('Anomalias_Perfiles_', '📐 DXF (planta + perfiles)'), ('.dxf', '📐 DXF'),
                   ('.pdf', '🗺️ PDF resumen (A3)'), ('Replanteo_', '📍 CSV replanteo GNSS (R12i)'), ('.csv', '📊 CSV de anomalías'), ('.kml', '🌍 KML (Google Earth)')]
            lst = []
            for n, p in sorted(F.items()):
                if n.startswith('Entregables_'): continue
                lab = next((l for pre, l in NOM if n.startswith(pre) or n.endswith(pre)), n); lst.append((lab, p))
            cols = st.columns(4)
            for i, (lab, p) in enumerate(lst): boton_descarga(cols[i % 4], lab, p, width='stretch', key=f'ds_dl_{i}')
            st.caption('Profundidades a la clave; cota de clave = cota de terreno − profundidad. En Civil 3D el DXF puede abrir fuera de vista: usa *Zoom Extensión*.')

            r1, r2, r3, r4 = st.tabs(['🖼️ Figuras', '📋 Tabla de anomalías', '🗺️ Mapa', '🧾 Registro'])
            with r1:
                figs = sorted(glob.glob(os.path.join(sal, 'figuras', '*.png')))
                TIT = {'plano': 'Plano de prospección', 'modelo_3d': 'Modelación 3D', 'cliente_dibujo_dxf': 'Planta del DXF', 'cliente_orto_vista': 'Ortofoto: vista general', 'cliente_orto_plano': 'Ortofoto: anomalías'}
                tit = lambda p: TIT.get(os.path.splitext(os.path.basename(p))[0], os.path.splitext(os.path.basename(p))[0].replace('perfil_', 'Perfil longitudinal '))
                if figs:
                    sel = st.selectbox('Figura', figs, format_func=tit, key='ds_sel_fig')
                    st.image(sel, width='stretch'); boton_descarga(st, '⬇️ Descargar figura', sel, key='ds_dl_fig')
            with r2:
                c_ = next((p for n, p in F.items() if n.startswith('Anomalias_') and n.endswith('.csv')), None)
                if c_: st.dataframe(pd.read_csv(c_, sep=';', encoding='utf-8-sig'), hide_index=True, width='stretch', height=460)
            with r3:
                try:
                    from pyproj import Transformer
                    sys.path.insert(0, DS); import salidas_ds2000
                    ep = salidas_ds2000.epsg(R['cfg'])
                    p = R['puntos'].dropna(subset=['NORTE', 'ESTE']).copy(); p['TIPO'] = p.DESCRIPTOR.astype(str).map(tipo_desc)
                    p['lon'], p['lat'] = Transformer.from_crs(ep, 4326, always_xy=True).transform(p.ESTE.values, p.NORTE.values)
                    col = {'Perímetro': '#b8860b', 'Anomalía': '#c53030', 'Trazado': '#1d4e89', 'Terreno (TN)': '#999999'}
                    p['color'] = p.TIPO.map(col); p = p[p.TIPO != 'Terreno (TN)']
                    st.map(p, latitude='lat', longitude='lon', color='color', size=0.6, zoom=18)
                    st.caption('🟤 perímetro · 🔴 anomalías · 🔵 puntos de cañería')
                except SystemExit as e:
                    st.info(str(e))
                except Exception as e:
                    st.info(f'No se pudo dibujar el mapa: {e}')
            with r4:
                st.code(out, language=None)
