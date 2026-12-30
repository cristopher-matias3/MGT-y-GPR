"""Formulario del «Informe Entrega Cliente», compartido por los tres modos (dron, DS2000 y Stream DP).
form() dibuja los campos; config() los convierte en las claves `informe_cliente` y `cliente` del config."""
import os
import pandas as pd
import streamlit as st

ss = st.session_state
COLS = ['ID', 'Verificada', 'Prof. real (m)', 'Elemento encontrado', 'Foto N°']
IMG = ['png', 'jpg', 'jpeg']
TEXTOS = [('introduccion', '\n\n'), ('objetivos', '\n'), ('conclusiones', '\n'), ('advertencias', '\n'), ('limitaciones', '\n'), ('hallazgos', '\n')]


def _k(pre, n): return f'{pre}_cli_{n}'


def _lineas(t, sep='\n'):
    return [x.strip() for x in (t or '').split(sep) if x.strip()]


def _defaults(pre):
    D = dict(activo=True, dxf=True, sector='', tol=1.0, lev_nombre='', lev_equipo='', **{n: '' for n, _ in TEXTOS})
    for n, v in D.items(): ss.setdefault(_k(pre, n), v)
    ss.setdefault(_k(pre, 'verif'), pd.DataFrame(columns=COLS).astype({'Prof. real (m)': float}))


def aplicar(pre, cfg):
    """Carga en los campos los valores de un config.json (los archivos se vuelven a subir)."""
    c = cfg.get('cliente') or {}
    ss[_k(pre, 'activo')] = bool(cfg.get('informe_cliente', True)); ss[_k(pre, 'dxf')] = bool(c.get('dibujo_dxf', True))
    ss[_k(pre, 'sector')] = c.get('sector_interes') or ''; ss[_k(pre, 'tol')] = float(c.get('tol_m') or 1.0)
    for n, sep in TEXTOS:
        v = (c.get('hallazgos') or {}).get('texto') if n == 'hallazgos' else c.get(n)
        ss[_k(pre, n)] = sep.join(v or [])
    L = (c.get('levantamientos') or [{}])[0]; ss[_k(pre, 'lev_nombre')] = L.get('nombre') or ''; ss[_k(pre, 'lev_equipo')] = L.get('equipo') or ''
    f = [{'ID': i, 'Verificada': {True: 'Sí', False: 'No'}.get(v.get('verificada')), 'Prof. real (m)': v.get('prof_real'), 'Elemento encontrado': v.get('elemento') or '', 'Foto N°': str(v.get('foto') or '')}
         for i, v in (c.get('verificacion') or {}).items()]
    d = pd.DataFrame(f, columns=COLS); d['Prof. real (m)'] = pd.to_numeric(d['Prof. real (m)'], errors='coerce').astype(float)
    ss[_k(pre, 'verif')] = d; ss.pop(_k(pre, 'verif_ed'), None); ss.pop(_k(pre, 'verif_val'), None)


def form(pre):
    _defaults(pre); k = lambda n: _k(pre, n)
    st.markdown('<div class="trqi-step">Informe Entrega Cliente</div>', unsafe_allow_html=True)
    if not st.toggle('Generar también el Informe Entrega Cliente (Word)', key=k('activo'),
                     help='Mismo formato que el informe técnico, con contenido para el mandante: resumen, anomalías prioritarias, verificación en terreno, alcance y limitaciones.'):
        return
    with st.expander('Contenido del informe de cliente (opcional: lo vacío usa el texto estándar)'):
        a, b = st.columns(2)
        a.text_area('Introducción (párrafos separados por una línea en blanco)', key=k('introduccion'), height=100)
        b.text_area('Objetivos (uno por línea)', key=k('objetivos'), height=100)
        a.text_area('Sector de interés', key=k('sector'), height=80)
        b.text_area('Conclusiones adicionales (una por línea)', key=k('conclusiones'), height=80)
        a.text_area('Advertencias de revisión (una por línea)', key=k('advertencias'), height=80, help='Aparecen en un recuadro destacado al inicio del informe.')
        b.text_area('Limitaciones adicionales (una por línea)', key=k('limitaciones'), height=80)
        st.markdown('**Ortofoto de fondo**')
        st.file_uploader('Imagen georreferenciada en el mismo sistema UTM: GeoTIFF, o imagen + archivo world (.jgw / .pgw / .tfw / .wld)', type=IMG + ['tif', 'tiff', 'jgw', 'pgw', 'tfw', 'wld'],
                         accept_multiple_files=True, key=k('up_orto'), help='Súbela recortada al área, no el mosaico completo.')
        st.markdown('**Hallazgos**')
        st.text_area('Texto de hallazgos (un párrafo por línea)', key=k('hallazgos'), height=70)
        a, b = st.columns(2)
        for col, n, t in ((a, 'fotos', 'Fotos de calicatas o hallazgos'), (b, 'dibujos', 'Dibujos y láminas de apoyo')):
            for f in col.file_uploader(t, type=IMG, accept_multiple_files=True, key=k(f'up_{n}')) or []:
                col.text_input(f'Pie · {f.name}', os.path.splitext(f.name)[0].replace('_', ' '), key=k(f'pie_{n}_{f.name}'))
        st.markdown('**Comparación con un levantamiento anterior**')
        a, b, c = st.columns([2, 2, 1])
        a.text_input('Nombre, con artículo', key=k('lev_nombre'), placeholder='el levantamiento del 20-10-2026')
        b.text_input('Equipo', key=k('lev_equipo'), placeholder='Georradar Leica DS-2000')
        c.number_input('Tolerancia (m)', 0.1, 10.0, key=k('tol'), step=0.1)
        st.file_uploader('CSV de anomalías anterior (Anomalias_*.csv o puntos.csv)', type=['csv'], key=k('up_lev'))
        st.markdown('**Resultados de la verificación en terreno**')
        st.caption('Déjala vacía si aún no se excava: el informe lleva la tabla para completar.')
        ss[k('verif_val')] = st.data_editor(ss[k('verif')], key=k('verif_ed'), num_rows='dynamic', hide_index=True, width='stretch',
                                            column_config={'ID': st.column_config.TextColumn(help='Identificador de la anomalía en el informe, p. ej. GPR-03'),
                                                           'Verificada': st.column_config.SelectboxColumn(options=['Sí', 'No']),
                                                           'Prof. real (m)': st.column_config.NumberColumn(min_value=0.0, format='%.2f')})
        st.toggle('Incluir la planta del DXF y la lámina A3', key=k('dxf'))


def config(pre, carpeta=None):
    """Claves del config. Con `carpeta` guarda además los archivos subidos y agrega sus rutas (al momento de generar)."""
    _defaults(pre); g = lambda n: ss.get(_k(pre, n))
    if not g('activo'): return dict(informe_cliente=False)
    c = {}
    for n, sep in TEXTOS:
        v = _lineas(g(n), sep)
        if v and n == 'hallazgos': c['hallazgos'] = dict(texto=v)
        elif v: c[n] = v
    if (g('sector') or '').strip(): c['sector_interes'] = g('sector').strip()
    if g('tol') != 1.0: c['tol_m'] = float(g('tol'))
    if not g('dxf'): c['dibujo_dxf'] = False
    V = g('verif_val'); V = g('verif') if V is None else V; ver = {}
    for r in V.to_dict('records'):
        if not isinstance(r['ID'], str) or not r['ID'].strip(): continue
        v = {}
        if r['Verificada'] in ('Sí', 'No'): v['verificada'] = r['Verificada'] == 'Sí'
        if pd.notna(r['Prof. real (m)']): v['prof_real'] = float(r['Prof. real (m)'])
        if isinstance(r['Elemento encontrado'], str) and r['Elemento encontrado'].strip(): v['elemento'] = r['Elemento encontrado'].strip()
        if isinstance(r['Foto N°'], str) and r['Foto N°'].strip(): v['foto'] = r['Foto N°'].strip()
        ver[r['ID'].strip()] = v
    if ver: c['verificacion'] = ver
    if carpeta:
        d = os.path.join(os.path.abspath(carpeta), 'cliente_archivos'); os.makedirs(d, exist_ok=True)
        def guardar(f, sub):
            q = os.path.join(d, sub); os.makedirs(q, exist_ok=True); p = os.path.join(q, os.path.basename(f.name))
            with open(p, 'wb') as h: h.write(f.getbuffer())
            return p
        orto = [guardar(f, 'orto') for f in g('up_orto') or []]
        img = [p for p in orto if p.lower().endswith(('.png', '.jpg', '.jpeg', '.tif', '.tiff'))]
        if img: c['ortofoto'] = img[0]
        for n in ('fotos', 'dibujos'):
            L = [dict(archivo=guardar(f, n), pie=g(f'pie_{n}_{f.name}') or f.name) for f in g(f'up_{n}') or []]
            if L: c.setdefault('hallazgos', {})[n] = L
        if g('up_lev') is not None:
            c['levantamientos'] = [dict(nombre=(g('lev_nombre') or '').strip() or 'el levantamiento anterior', equipo=(g('lev_equipo') or '').strip(), csv=guardar(g('up_lev'), 'lev'), tol_m=float(g('tol')))]
    return dict(informe_cliente=True, cliente=c)
