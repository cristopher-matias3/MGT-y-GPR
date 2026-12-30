#!/usr/bin/env python3
"""Informe Entrega Cliente (TRQI): informe resumido para el mandante, con el mismo formato que el informe técnico
de cada flujo (plantilla Km 42 para DS2000 y Stream DP; plantilla G-01 para dron GPR / magnetómetro).

Orden fijo de secciones:
 1 Glosario · 2 Introducción · 3 Objetivos · 4 Sector de interés y equipos utilizados ·
 5 Levantamiento del área de interés – vista general · 6 Análisis e interpretación de anomalías
 (6.1 Comparación de anomalías, solo si hay más de un levantamiento) · 7 Análisis de la prospección –
 ubicación y profundidad de anomalías · 8 Hallazgos (fotos, DXF, dibujos) · 9 Tabla de anomalías y vértices
 del perímetro · 10 Conclusiones · 11 Anexo.

Lo llaman los tres flujos (informe_ds2000.py, informe_stream.py y trqigeo.run). Cada flujo arma un diccionario
normalizado C (ver `escribir`) con `desde_ds2000`, `desde_stream` o `desde_dron`. Textos propios en el bloque
"cliente" del config (ver references/informe_cliente.md).
"""
import contextvars, csv, math, os, re, sys

AQUI = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(AQUI)
VERDE = '4A5312'


LOG = contextvars.ContextVar('log_cliente', default=print)   # la plataforma web lo dirige a su registro (uno por sesión)
def avisar(*t): LOG.get()(' '.join(str(x) for x in t))


def co(v, d=2): return f'{v:.{d}f}'.replace('.', ',')
def ent(v): return f'{v:,.0f}'.replace(',', '.')
def lista(v):
    v = [str(x) for x in v if x]
    return '' if not v else v[0] if len(v) == 1 else ', '.join(v[:-1]) + ' y ' + v[-1]
def rango(v):
    v = [x for x in v if x is not None and math.isfinite(x)]
    if not v: return 'no determinada'
    return f'de {co(v[0])} m' if min(v) == max(v) else f'entre {co(min(v))} y {co(max(v))} m'
def pl(n, a, b): return f'{n} {a if n == 1 else b}'
def a_quien(p):
    x = (p.get("solicitante") or "").strip()
    return f" a {x}" if x and x.lower() != "por completar" else ""
def area_txt(a): return f"{ent(round(a, -2 if a >= 1000 else -1 if a >= 100 else 0))} m²"
def existe(f): return bool(f) and os.path.exists(f)


# ------------------------------------------------------------------ comparación entre levantamientos
def leer_levantamiento(path):
    """CSV de anomalías de un levantamiento anterior (Anomalias_*.csv de esta skill o puntos.csv):
    columnas ID/PUNTO, NORTE, ESTE y PROF (cualquier separador). Omite perímetro y terreno."""
    txt = open(path, encoding='utf-8-sig').read(); sep = max(',;\t|', key=txt.split('\n')[0].count); L = []
    norm = lambda s: re.sub(r'[^A-Z_]', '', s.upper().replace('Í', 'I').replace('Ó', 'O').replace('É', 'E').replace('Á', 'A'))
    for r in csv.DictReader(txt.splitlines(), delimiter=sep):
        r = {norm(k): (v or '').strip() for k, v in r.items() if k}
        g = lambda *ks: next((r[k] for k in ks if r.get(k)), '')
        d = (g('DESCRIPTOR', 'TIPO') or '').upper()
        if d.startswith('PERIM') or d in ('TN', 'TERRENO'): continue
        pz = g('PROF_M', 'PROF', 'PROFM', 'PROFUNDIDAD')
        try: L.append(dict(id=g('ID', 'PUNTO'), E=float(g('ESTE', 'E').replace(',', '.')), N=float(g('NORTE', 'N').replace(',', '.')),
                           prof=float(pz.replace(',', '.')) if pz else None, tipo=d))
        except ValueError: continue
    return L


def comparar(act, ant, tol=1.0):
    """Empareja por distancia en planta (más cercanos primero, ≤ tol). Devuelve filas y conteos."""
    P = sorted((math.hypot(a['E']-b['E'], a['N']-b['N']), i, j) for i, a in enumerate(act) for j, b in enumerate(ant))
    ua, ub, par = set(), set(), {}
    for d, i, j in P:
        if d > tol: break
        if i in ua or j in ub: continue
        ua.add(i); ub.add(j); par[i] = (j, d)
    f2 = lambda z: f'{z:.2f}' if z is not None and math.isfinite(z) else '–'
    F = []
    for i, a in enumerate(act):
        if i in par:
            j, d = par[i]; b = ant[j]; dz = (a['prof'] - b['prof']) if a.get('prof') is not None and b.get('prof') is not None else None
            F.append([a['id'], b['id'], f'{d:.2f}', f2(a.get('prof')), f2(b.get('prof')), (f'{dz:+.2f}' if dz is not None else '–'), 'REPETIDA'])
        else: F.append([a['id'], '–', '–', f2(a.get('prof')), '–', '–', 'NUEVA'])
    for j, b in enumerate(ant):
        if j not in ub: F.append(['–', b['id'], '–', '–', f2(b.get('prof')), '–', 'NO DETECTADA'])
    n = dict(rep=len(par), nueva=len(act) - len(par), nodet=len(ant) - len(ub))
    dz = [abs(a['prof'] - ant[par[i][0]]['prof']) for i, a in enumerate(act) if i in par and a.get('prof') is not None and ant[par[i][0]].get('prof') is not None]
    n['dz_med'] = sorted(dz)[len(dz)//2] if dz else None
    n['d_med'] = sorted(d for _, d in par.values())[len(par)//2] if par else None
    return F, n


def bloque_comparacion(act, levs, raiz, tol, nombre_act):
    """levs: [{"nombre": "...", "csv": "..."}] del config. Devuelve el dict de comparación o None."""
    if not levs: return None
    textos, tablas = [], []
    for L in levs:
        p = L['csv'] if os.path.isabs(L['csv']) else os.path.join(raiz, L['csv'])
        if not os.path.exists(p): avisar('AVISO: no se encontró el levantamiento a comparar', p); continue
        ant = leer_levantamiento(p); F, n = comparar(act, ant, L.get('tol_m', tol))
        textos.append(f"Respecto de {L['nombre']} ({pl(len(ant), 'detección', 'detecciones')}), {pl(n['rep'], 'anomalía se repite', 'anomalías se repiten')} a menos de {co(L.get('tol_m', tol), 1)} m en planta"
                      + (f" (diferencia mediana de posición {co(n['d_med'])} m" + (f" y de profundidad {co(n['dz_med'])} m" if n['dz_med'] is not None else '') + ')' if n['rep'] else '')
                      + f", {pl(n['nueva'], 'aparece solo en ' + nombre_act, 'aparecen solo en ' + nombre_act)} y {pl(n['nodet'], 'no se detectó', 'no se detectaron')} ahora.")
        tablas.append(dict(tit=f"Comparación con {L['nombre']}", cab=['ACTUAL', 'ANTERIOR', 'DIST. (m)', 'PROF. ACT.', 'PROF. ANT.', 'Δ PROF.', 'ESTADO'],
                           filas=F, W=[1250, 1350, 1100, 1250, 1250, 1100, 1700]))
    if not tablas: return None
    textos = [re.sub(r'\bde el\b', 'del', t) for t in textos]
    textos.append('Las anomalías repetidas en ambos levantamientos son las de mayor confiabilidad. Las nuevas o no detectadas pueden deberse a cambios en el sitio, a la cobertura de cada grilla o a la humedad del suelo, y no deben descartarse sin verificación.')
    return dict(texto=textos, tablas=tablas)


# ------------------------------------------------------------------ dibujo del DXF
def dibujo_dxf(dxf, png):
    """Renderiza la planta del DXF entregado (todas sus capas, encuadre en el perímetro) a PNG con fondo blanco."""
    if not existe(dxf): return None
    try:
        import ezdxf, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
        from ezdxf import bbox
        from ezdxf.addons.drawing import RenderContext, Frontend
        from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
        from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy
        doc = ezdxf.readfile(dxf); msp = doc.modelspace(); fig = plt.figure(figsize=(10, 10)); ax = fig.add_axes([0, 0, 1, 1])
        Frontend(RenderContext(doc), MatplotlibBackend(ax), config=Configuration(background_policy=BackgroundPolicy.WHITE, min_lineweight=0.6)).draw_layout(msp, finalize=True)
        per = [e for e in msp if 'PERIM' in e.dxf.layer.upper()] or [e for e in msp if e.dxf.layer.upper().startswith(('ANOM', 'TUB', 'CAM', 'LINEAL'))]
        b = bbox.extents(per) if per else None
        if b and b.has_data:
            x0, y0, x1, y1 = b.extmin.x, b.extmin.y, b.extmax.x, b.extmax.y; m = 0.15 * max(x1 - x0, y1 - y0) + 1
            W_, H_ = x1 - x0 + 2*m, y1 - y0 + 2*m; fig.set_size_inches(10, max(10 * H_ / W_, 3)); ax.set_adjustable('box'); ax.set_aspect('equal'); ax.set_xlim(x0 - m, x1 + m); ax.set_ylim(y0 - m, y1 + m)
        fig.savefig(png, dpi=230, facecolor='white'); plt.close(fig)
        from PIL import Image, ImageOps
        im = Image.open(png).convert('RGB'); bb = ImageOps.invert(im).getbbox()
        if bb: im.crop((max(bb[0]-30, 0), max(bb[1]-30, 0), min(bb[2]+30, im.width), min(bb[3]+30, im.height))).save(png)
        return png
    except Exception as e:
        avisar('AVISO: no se pudo dibujar el DXF para el informe de cliente:', e); return None


# ------------------------------------------------------------------ adaptadores de formato
class Km42:
    """Formato del informe base Km 42 (plantilla_ds2000.docx), para DS2000 y Stream DP."""
    def __init__(s, p, equipo, encabezado):
        sys.path.insert(0, os.path.join(SCRIPTS, 'ds2000'))
        from informe_ds2000 import Inf
        from docx.shared import Pt, RGBColor
        s.I = Inf({**p, 'encabezado': encabezado}); s.d = s.I.d
        for q in s.d.paragraphs:
            t = q.text.strip()
            if t == 'Informe Técnico': q.runs[0].text = 'Informe Entrega Cliente'; [setattr(x, 'text', '') for x in q.runs[1:]]
            elif t.startswith('Prospección Geofísica con'): q.runs[0].text = f'Prospección Geofísica con {equipo}'; [setattr(x, 'text', '') for x in q.runs[1:]]
        q = s.d.add_paragraph(); q.paragraph_format.page_break_before = True; q.paragraph_format.space_after = Pt(10)
        r = q.add_run('ÍNDICE'); r.font.size = Pt(16); r.font.name = 'Cairo ExtraBold'; r.font.color.rgb = RGBColor.from_string(VERDE); s.marca = q
    def H(s, t, l=1, salto=False): s.I.H(t, l, salto)
    def P(s, t):
        from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
        p = s.I.fmt(s.d.add_paragraph(), AL.JUSTIFY, de=6)
        for k, x in enumerate(re.split(r'\*\*(.+?)\*\*', t)):
            if x: r = p.add_run(x); r.bold = bool(k % 2) or None
        return p
    def B(s, t, ter=None): s.I.B(re.sub(r'\*\*', '', t), ter)
    def fig(s, f, pie, w=16, hm=16):
        if existe(f): s.I.img(f, w, hm); s.I.cap(pie)
    def fotos(s, L, pie=None):
        L = [x for x in L if existe(x.get('archivo'))]
        if L: s.I.rejilla(L, 7.2); pie and s.I.cap(pie)
    def tabla(s, tit, cab, filas, W, nota=None):
        if not filas: return
        k = 9300 / sum(W); s.I.tabla(tit.upper(), cab, filas, [int(w*k) for w in W])
        if nota: s.I.cap(nota, False)
    def nota(s, t): s.I.cap(t, False)
    def alerta(s, tit, lineas):
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Pt, RGBColor
        t = s.I.base(1, [9300], 'C00000'); c = t.rows[0].cells[0]; e = OxmlElement('w:shd')
        for k, v in (('val', 'clear'), ('color', 'auto'), ('fill', 'FFF2CC')): e.set(qn('w:' + k), v)
        c._tc.get_or_add_tcPr().append(e); p = c.paragraphs[0]; p.paragraph_format.space_after = Pt(3)
        r = p.add_run(tit); r.bold = True; r.font.size = Pt(10); r.font.color.rgb = RGBColor(0xC0, 0, 0)
        for x in lineas:
            q = c.add_paragraph(); q.paragraph_format.space_after = Pt(2); r = q.add_run('▪  ' + x); r.font.size = Pt(9)
        s.d.add_paragraph()
    def guardar(s, out, pag, titulo):
        from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Cm, Pt, RGBColor
        ant = s.marca
        for k, (l, t) in enumerate(s.I.toc):
            q = s.d.add_paragraph(); q.paragraph_format.left_indent = Cm(.64*(l-1)); q.paragraph_format.tab_stops.add_tab_stop(Cm(17.6), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS); q.paragraph_format.space_after = Pt(3)
            if k == 0:
                for ty, v in (('begin', None), (None, 'TOC \\o "1-2" \\h \\z \\u'), ('separate', None)):
                    r = q.add_run(); e = OxmlElement('w:fldChar' if ty else 'w:instrText'); (e.set(qn('w:fldCharType'), ty) if ty else (e.set(qn('xml:space'), 'preserve'), setattr(e, 'text', f' {v} '))); r._r.append(e)
            r = q.add_run(t); q.add_run(f'\t{pag.get(t, "")}')
            if l == 1: r.bold = True; r.font.color.rgb = RGBColor.from_string(VERDE)
            if k == len(s.I.toc)-1: e = OxmlElement('w:fldChar'); e.set(qn('w:fldCharType'), 'end'); q.add_run()._r.append(e)
            ant._p.addnext(q._p); ant = q
        s.d.core_properties.title = titulo; s.d.core_properties.author = 'Torque Ingeniería SpA'; s.d.save(out)
        return [t for _, t in s.I.toc]


class Dron:
    """Formato del informe técnico del flujo de dron (plantilla G-01, trqigeo.report.Doc)."""
    def __init__(s, D): s.D = D; s.n = 0
    def H(s, t, l=1, salto=False):
        s.n += 1; s.D.H(t, l-1)
        if salto and s.n > 1:               # salto en el título (no un párrafo aparte, que deja páginas en blanco); la plantilla ya cierra el glosario
            s.D.B[-1] = s.D.B[-1].replace('<w:keepNext/>', '<w:keepNext/><w:pageBreakBefore/>', 1)
    def P(s, t): s.D.P(t)
    def B(s, t, ter=None): s.D.BUL((f'**{ter}:** ' if ter else '') + t)
    def fig(s, f, pie, w=16, hm=16):
        if existe(f): s.D.FIG(f, pie, w)
    def fotos(s, L, pie=None):
        L = [x for x in L if existe(x.get('archivo'))]
        for i in range(0, len(L), 2):
            if i+1 < len(L): s.D.FIG2(L[i]['archivo'], L[i+1]['archivo'], f"{L[i]['pie']} / {L[i+1]['pie']}")
            else: s.D.FIG(L[i]['archivo'], L[i]['pie'], 11)
    def tabla(s, tit, cab, filas, W, nota=None):
        if not filas: return
        k = 9800 / sum(W); s.D.TABLE(cab, filas, [int(w*k) for w in W], tit, sz=15 if len(cab) > 7 else 16)
        if nota: s.nota(nota)
    def nota(s, t): s.D.P(t, sz=18)
    def alerta(s, tit, lineas):
        from xml.sax.saxutils import escape
        D = s.D; b = ''.join(f'<w:{x} w:val="single" w:sz="12" w:space="0" w:color="C00000"/>' for x in ('top', 'left', 'bottom', 'right'))
        ps = f'<w:p><w:pPr><w:spacing w:before="40" w:after="60"/></w:pPr>{D.run(tit, b=True, sz=20, color="C00000")}</w:p>' + ''.join(f'<w:p><w:pPr><w:spacing w:after="40"/><w:jc w:val="both"/></w:pPr>{D.run("▪  " + x, sz=19)}</w:p>' for x in lineas)
        D.B.append(f'<w:tbl><w:tblPr><w:tblW w:w="9800" w:type="dxa"/><w:jc w:val="center"/><w:tblBorders>{b}</w:tblBorders><w:tblCellMar><w:left w:w="120" w:type="dxa"/><w:right w:w="120" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid><w:gridCol w:w="9800"/></w:tblGrid>'
                   f'<w:tr><w:trPr><w:cantSplit/></w:trPr><w:tc><w:tcPr><w:tcW w:w="9800" w:type="dxa"/><w:shd w:val="clear" w:color="auto" w:fill="FFF2CC"/></w:tcPr>{ps}</w:tc></w:tr></w:tbl><w:p><w:pPr><w:spacing w:after="120"/></w:pPr></w:p>')


# ------------------------------------------------------------------ contenido común
def escribir(I, C):
    """C (todas las claves opcionales salvo las marcadas):
    glosario [(término, definición)] (Km42; el dron lo reemplaza en la plantilla) · introduccion [str]* · advertencias [str] ·
    resumen [[ítem, resultado]] · objetivos [str]* · sector_interes str · ubicacion (png, pie) · equipos [[equipo, modelo, función]] ·
    vista {texto, levantamientos {cab, filas, W}, figuras [(png, pie, w, hm)], fotos} · interpretacion {texto, vinetas, rejilla, figuras, tablas, texto_final} ·
    comparacion {texto, tablas, figuras} o None · ubicacion_prof {texto, tablas_inicio, figuras, tablas} ·
    hallazgos {texto, fotos, dibujos, verificacion {cab, filas, W, nota}} · prioritarias {tit, cab, filas, W, nota} · tablas [...] · vertices {...} ·
    conclusiones [str o (ter, txt)]* · limitaciones [str] · anexo {texto, entregables, vinetas, dxf (png, pie, nombre), texto_tablas, tablas, figuras}"""
    T = lambda L: [I.tabla(t['tit'], t['cab'], t['filas'], t['W'], t.get('nota')) for t in (L or []) if t]
    Fg = lambda L: [I.fig(*f) for f in (L or []) if f and f[0]]
    if C.get('glosario'):
        I.H('GLOSARIO', salto=True)
        for a, b in C['glosario']: I.B(b, a)
    I.H('INTRODUCCIÓN', salto=True)
    for x in C['introduccion']: I.P(x)
    if C.get('resumen'):
        I.H('RESUMEN DE RESULTADOS', 2)
        if C.get('advertencias'): I.alerta('ADVERTENCIA – REVISIÓN REQUERIDA ANTES DE REPLANTEAR O EXCAVAR', C['advertencias'])
        I.tabla('Resumen de resultados', ['ÍTEM', 'RESULTADO'], C['resumen'], [2700, 6600])
    I.H('OBJETIVOS')
    for x in C['objetivos']: I.B(x)
    I.H('SECTOR DE INTERÉS Y EQUIPOS UTILIZADOS')
    if C.get('sector_interes'): I.P(C['sector_interes'])
    if C.get('ubicacion'): I.fig(*C['ubicacion'], 13, 9.5)
    if C.get('equipos'): I.tabla('Equipos utilizados', ['EQUIPO', 'MODELO', 'FUNCIÓN'], C['equipos'], [2300, 3200, 4000])
    v = C.get('vista') or {}
    I.H('LEVANTAMIENTO DEL ÁREA DE INTERÉS – VISTA GENERAL', salto=True)
    for x in v.get('texto', []): I.P(x)
    if v.get('levantamientos'): L = v['levantamientos']; I.tabla(L.get('tit', 'Levantamientos ejecutados'), L['cab'], L['filas'], L['W'])
    Fg(v.get('figuras')); I.fotos(v.get('fotos') or [], v.get('pie_fotos'))
    a = C.get('interpretacion') or {}
    I.H('ANÁLISIS E INTERPRETACIÓN DE ANOMALÍAS', salto=True)
    for x in a.get('texto', []): I.P(x)
    for t, x in a.get('vinetas', []): I.B(x, t)
    if a.get('rejilla'): I.fotos(a['rejilla'], a.get('pie_rejilla'))
    Fg(a.get('figuras')); T(a.get('tablas'))
    for x in a.get('texto_final', []): I.P(x)
    c = C.get('comparacion')
    if c:
        I.H('COMPARACIÓN DE ANOMALÍAS ENTRE LEVANTAMIENTOS', 2)
        for x in c.get('texto', []): I.P(x)
        T(c.get('tablas')); Fg(c.get('figuras'))
    u = C.get('ubicacion_prof') or {}
    I.H('ANÁLISIS DE LA PROSPECCIÓN – UBICACIÓN Y PROFUNDIDAD DE ANOMALÍAS', salto=True)
    for x in u.get('texto', []): I.P(x)
    T(u.get('tablas_inicio')); Fg(u.get('figuras')); T(u.get('tablas'))
    h = C.get('hallazgos') or {}
    I.H('HALLAZGOS', salto=True)
    for x in h.get('texto', []): I.P(x)
    if h.get('fotos'): I.H('REGISTRO FOTOGRÁFICO', 2); I.fotos(h['fotos'], h.get('pie_fotos'))
    if h.get('dibujos'): I.H('DIBUJOS Y LÁMINAS', 2); I.fotos(h['dibujos'])
    if h.get('verificacion'):
        V = h['verificacion']; I.H('VERIFICACIÓN EN TERRENO', 2)
        I.P(V.get('texto') or 'La tabla siguiente registra el resultado de la verificación física (calicata o excavación controlada) de cada anomalía. Se entrega para completarla en terreno: indicar si se verificó, la profundidad real medida, el elemento encontrado y el número de fotografía.')
        T([V])
    I.H('TABLA DE ANOMALÍAS Y VÉRTICES DEL PERÍMETRO', salto=True)
    if C.get('advertencias'): I.alerta('REVISIÓN REQUERIDA', C['advertencias'][:1])
    if C.get('texto_tablas'): I.P(C['texto_tablas'])
    if C.get('prioritarias'):
        I.P('La primera tabla ordena las detecciones según la prioridad recomendada de verificación (confianza y profundidad) e indica el número de punto del archivo de replanteo GNSS, para ubicarlas directamente en terreno.')
        T([C['prioritarias']])
    T(C.get('tablas'))
    if C.get('vertices'): T([C['vertices']])
    I.H('CONCLUSIONES', salto=True)
    for x in C['conclusiones']:
        if isinstance(x, (tuple, list)): I.B(x[1], x[0])
        else: I.P(x)
    if C.get('limitaciones'):
        I.H('ALCANCE Y LIMITACIONES', 2)
        for x in C['limitaciones']: I.B(x)
    an = C.get('anexo') or {}
    I.H('ANEXO', salto=True)
    for x in an.get('texto', []): I.P(x)
    if an.get('entregables'): I.tabla('Archivos entregados', ['ARCHIVO', 'CONTENIDO'], [list(e) for e in an['entregables']], [4700, 4600])
    for t, x in an.get('vinetas', []): I.B(x, t)
    if an.get('dxf'):
        png, pie, nom = an['dxf']
        I.P(f'**Dibujo DXF.** El archivo **{nom}** contiene, en capas separadas, el perímetro prospectado, las anomalías y los trazados con su profundidad, para uso directo en CAD (Civil 3D o AutoCAD; si abre fuera de vista, usar Zoom Extensión). La ilustración muestra su planta; la lámina en tamaño A3 se entrega en PDF.')
        I.fig(png, pie, 17, 22)
    for x in an.get('texto_tablas', []): I.P(x)
    T(an.get('tablas')); Fg(an.get('figuras'))


# ------------------------------------------------------------------ ortofoto, lámina A3, prioridad y verificación
def leer_ortofoto(spec, raiz):
    """spec: ruta o {"archivo", "extent": [Emin, Emax, Nmin, Nmax]}. Georreferencia: extent, archivo world (.jgw/.pgw/.tfw/.wld) o etiquetas GeoTIFF.
    Debe estar en el mismo sistema UTM que el levantamiento."""
    if not spec: return None
    spec = {'archivo': spec} if isinstance(spec, str) else dict(spec)
    f = spec['archivo'] if os.path.isabs(spec['archivo']) else os.path.join(raiz, spec['archivo'])
    if not os.path.exists(f): avisar('AVISO: no se encontró la ortofoto', f); return None
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None; im = Image.open(f); W, H = im.size; ext = spec.get('extent')
    if not ext:
        b, e = os.path.splitext(f); cand = {'.jpg': ['.jgw', '.jpgw'], '.jpeg': ['.jgw', '.jpgw'], '.png': ['.pgw', '.pngw'], '.tif': ['.tfw', '.tifw'], '.tiff': ['.tfw', '.tifw']}.get(e.lower(), []) + ['.wld']
        wf = next((b + x for x in cand + [x.upper() for x in cand] if os.path.exists(b + x)), None)
        if wf:
            A_, D_, B_, E_, C_, F_ = [float(x) for x in open(wf).read().split()[:6]]
            if abs(D_) > 1e-9 or abs(B_) > 1e-9: avisar('AVISO: ortofoto rotada en el archivo world; no se usa'); return None
            x0 = C_ - A_/2; y1 = F_ - E_/2; ext = [x0, x0 + A_*W, y1 + E_*H, y1]
        else:
            t = getattr(im, 'tag_v2', {}) or {}; sc, tp = t.get(33550), t.get(33922)
            if sc and tp: ext = [tp[3], tp[3] + sc[0]*W, tp[4] - sc[1]*H, tp[4]]
    if not ext: avisar('AVISO: la ortofoto no trae georreferencia (world file, GeoTIFF o "extent"); no se usa'); return None
    return dict(im=im, ext=[float(x) for x in ext], archivo=f)


def plano_geo(geo, orto, out, etiquetas=True, titulo=None):
    """Planta sobre ortofoto. geo: {per: [[(E,N),...], ...], pts: [(id, E, N, prof, color)], lineas: [(nombre, [(E,N),...], color)], sistema}."""
    import numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    P = [q for pol in geo['per'] for q in pol] + [(p[1], p[2]) for p in geo['pts']]
    if not P: return None
    P = np.array(P, float); x0, y0 = P.min(0); x1, y1 = P.max(0); m = .15*max(x1-x0, y1-y0) + 2; x0, x1, y0, y1 = x0-m, x1+m, y0-m, y1+m
    e = orto['ext']; im = orto['im']; W, H = im.size
    px = lambda E: (E - e[0]) / (e[1] - e[0]) * W; py = lambda N: (e[3] - N) / (e[3] - e[2]) * H
    c = [max(0, int(px(x0))), max(0, int(py(y1))), min(W, int(px(x1)) + 1), min(H, int(py(y0)) + 1)]
    if c[2] - c[0] < 5 or c[3] - c[1] < 5: avisar('AVISO: la ortofoto no cubre el área prospectada (¿otro sistema de coordenadas?)'); return None
    cr = im.crop(c).convert('RGB'); k = max(cr.size) / 2600
    if k > 1: cr = cr.resize((int(cr.width/k), int(cr.height/k)))
    ex = [e[0] + c[0]*(e[1]-e[0])/W, e[0] + c[2]*(e[1]-e[0])/W, e[3] - c[3]*(e[3]-e[2])/H, e[3] - c[1]*(e[3]-e[2])/H]
    fig, ax = plt.subplots(figsize=(8, 8*(y1-y0)/(x1-x0) if x1 > x0 else 8)); ax.imshow(cr, extent=ex, zorder=0)
    for pol in geo['per']:
        q = np.array(list(pol) + [pol[0]]); ax.plot(q[:, 0], q[:, 1], '--', color='#FFC519', lw=2, zorder=2)
    for nom, L, col in geo.get('lineas', []):
        q = np.array(L, float); ax.plot(q[:, 0], q[:, 1], color='white', lw=4.5, zorder=3); ax.plot(q[:, 0], q[:, 1], color=col, lw=2.5, zorder=4)
        if etiquetas: ax.annotate(nom, q[len(q)//2], xytext=(6, 6), textcoords='offset points', fontsize=7, weight='bold', color=col, bbox=dict(fc='white', ec='none', alpha=.85, pad=1), zorder=6)
    for i_, E, N, z, col in geo['pts']:
        ax.plot(E, N, 'o', ms=7, mfc=col, mec='white', mew=1.2, zorder=5)
        if etiquetas: ax.annotate(f"{i_}" + (f"  {z:.2f} m" if z is not None and math.isfinite(z) else ''), (E, N), xytext=(6, -3), textcoords='offset points', fontsize=6.5, weight='bold', color='#222', bbox=dict(fc='white', ec='none', alpha=.8, pad=.8), zorder=6)
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect('equal'); ax.tick_params(labelsize=6.5); ax.ticklabel_format(useOffset=False, style='plain')
    ax.set_xlabel(f"Este (m) – {geo.get('sistema', '')}", fontsize=7); ax.set_ylabel('Norte (m)', fontsize=7)
    sb = next(v for v in (1, 2, 5, 10, 20, 50, 100, 200) if v >= (x1-x0)/6)
    ax.plot([x0 + .05*(x1-x0), x0 + .05*(x1-x0) + sb], [y0 + .05*(y1-y0)]*2, color='white', lw=4, solid_capstyle='butt', zorder=7)
    ax.text(x0 + .05*(x1-x0) + sb/2, y0 + .07*(y1-y0), f'{sb} m', color='white', ha='center', fontsize=7, weight='bold', zorder=7)
    ax.annotate('N', (.95, .93), (.95, .83), xycoords='axes fraction', ha='center', fontsize=10, weight='bold', color='white', arrowprops=dict(arrowstyle='-|>', color='white', lw=1.5), zorder=7)
    if titulo: ax.set_title(titulo, fontsize=9)
    fig.tight_layout(); fig.savefig(out, dpi=220); plt.close(fig); return out


def lamina_a3(png, pdf, titulo, sector, sistema, fecha):
    """Lámina A3 horizontal del dibujo DXF con cuadro de rótulo."""
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    from PIL import Image
    if not existe(png): return None
    fig = plt.figure(figsize=(16.54, 11.69)); im = Image.open(png)
    ax = fig.add_axes([.03, .13, .94, .84]); ax.imshow(im); ax.set_axis_off()
    r = fig.add_axes([.03, .025, .94, .085]); r.set_xlim(0, 1); r.set_ylim(0, 1); r.set_xticks([]); r.set_yticks([])
    for x in (.32, .62, .82): r.axvline(x, color='k', lw=.8)
    r.text(.01, .62, 'TORQUE INGENIERÍA SpA', fontsize=13, weight='bold', color='#4A5312'); r.text(.01, .22, 'Innovación y Desarrollo', fontsize=9)
    r.text(.33, .62, titulo, fontsize=10, weight='bold'); r.text(.33, .22, sector, fontsize=9)
    r.text(.63, .62, 'Sistema de coordenadas', fontsize=7, color='#555'); r.text(.63, .22, sistema, fontsize=8.5)
    r.text(.83, .62, 'Fecha', fontsize=7, color='#555'); r.text(.83, .22, fecha, fontsize=8.5)
    fig.savefig(pdf); plt.close(fig); return pdf


RANGO_CONF = {'Alta': 0, 'Media': 1, None: 1.5, '': 1.5, 'Baja': 2}

def prioritarias(items, maxn=12):
    """items: [{id, punto, N, E, prof, conf, detalle}] → tabla ordenada por confianza y profundidad."""
    if not items: return None
    L = sorted(items, key=lambda q: (RANGO_CONF.get(q.get('conf'), 1.5), q['prof'] if q.get('prof') is not None and math.isfinite(q['prof']) else 99))[:maxn]
    hc = any(q.get('conf') for q in L); hd = any(q.get('detalle') for q in L)
    f2 = lambda z: f'{z:.2f}' if z is not None and math.isfinite(z) else 'n.d.'
    F = [[str(k), q['id'], str(q.get('punto') or '–'), f"{q['N']:.3f}", f"{q['E']:.3f}", f2(q.get('prof'))] + ([q.get('conf') or '–'] if hc else []) + ([q.get('detalle') or ''] if hd else []) for k, q in enumerate(L, 1)]
    cab = ['PRIOR.', 'ID', 'PUNTO REPL.', 'NORTE', 'ESTE', 'PROF. (m)'] + (['CONF.'] if hc else []) + (['DETALLE'] if hd else [])
    W = [700, 1100, 1000, 1500, 1400, 900] + ([800] if hc else []) + ([2000] if hd else [])
    return dict(tit='Anomalías prioritarias para verificación', cab=cab, filas=F, W=W,
                nota='PUNTO REPL.: número de punto en el archivo de replanteo GNSS (Trimble Access).' + (f' Se muestran las {len(L)} de mayor prioridad de {len(items)}.' if len(items) > len(L) else ''))


def verificacion(items, datos=None):
    """items: [{id, punto}]; datos: cliente.verificacion {ID: {verificada, prof_real, elemento, foto}}."""
    if not items: return None
    datos = datos or {}; F = []
    for q in items[:40]:
        v = datos.get(q['id']) or {}; ok = v.get('verificada')
        F.append([q['id'], str(q.get('punto') or '–'), ('Sí' if ok is True or str(ok).lower() in ('si', 'sí', 'true') else 'No' if ok is False or str(ok).lower() in ('no', 'false') else 'Sí / No'),
                  str(v.get('prof_real') or ''), v.get('elemento') or '', str(v.get('foto') or '')])
    return dict(tit='Registro de verificación en terreno', cab=['ID', 'PUNTO REPL.', 'VERIFICADA', 'PROF. REAL (m)', 'ELEMENTO ENCONTRADO', 'FOTO N°'], filas=F, W=[1100, 1100, 1200, 1300, 3400, 1000],
                nota=None if datos else 'Completar en terreno o enviar los resultados para incorporarlos en una revisión de este informe.')


LIM_GPR = ['El georradar detecta contrastes de las propiedades eléctricas del subsuelo: no identifica el material, el diámetro ni el contenido de los elementos detectados.',
           'La profundidad útil depende del suelo: en suelos húmedos, salinos o arcillosos la señal se atenúa y elementos más profundos pueden no registrarse.',
           'Las profundidades se calculan con una velocidad de propagación estimada; una calicata sobre un elemento detectado permite calibrarla.',
           'Elementos muy pequeños, muy próximos entre sí o paralelos a las pasadas pueden no detectarse.']
LIM_MAG = ['El magnetómetro detecta solo materiales ferromagnéticos (hierro, acero): tuberías de PVC, HDPE, hormigón sin armadura u objetos no metálicos no generan anomalía.',
           'La profundidad magnética se estima con un modelo de dipolo puntual y es aproximada; en objetos alargados o en grupos de objetos es poco confiable.',
           'Estructuras metálicas cercanas al área (cercos, postes, vehículos, tuberías aéreas) pueden producir anomalías en el borde del perímetro.']
LIM_FIN = ['La ausencia de anomalías en un sector no garantiza la ausencia de elementos enterrados.', 'Los resultados corresponden a la fecha del levantamiento y deben verificarse en terreno antes de excavar.']


def cfg_cliente(cfg): return {'introduccion': [], 'objetivos': [], 'sector_interes': '', 'conclusiones': [], 'levantamientos': [], 'tol_m': 1.0, 'advertencias': [],
                              'hallazgos': {}, 'anexo': [], 'encabezado': None, 'dibujo_dxf': True, 'ortofoto': None, 'verificacion': {}, 'limitaciones': [], **(cfg.get('cliente') or {})}


def fotos_cfg(L, raiz):
    return [{**x, 'archivo': x['archivo'] if os.path.isabs(x['archivo']) else os.path.join(raiz, x['archivo'])} for x in (L or [])]


def hallazgos(cc, raiz, fotos_sector=None, pie_sector='Registro fotográfico del sector prospectado.'):
    h = cc.get('hallazgos') or {}; H = {'texto': list(h.get('texto') or [])}
    H['fotos'] = fotos_cfg(h.get('fotos'), raiz) or [x for x in (fotos_sector or [])]
    if not h.get('fotos') and fotos_sector: H['pie_fotos'] = pie_sector
    H['dibujos'] = fotos_cfg(h.get('dibujos'), raiz)
    if not H['texto']:
        H['texto'] = ['En esta sección se documentan los hallazgos del levantamiento: ' + lista((['el registro fotográfico de los hallazgos' if h.get('fotos') else 'el registro fotográfico del sector'] if H['fotos'] else []) + (['los dibujos y láminas de apoyo'] if H['dibujos'] else []) + ['el registro de verificación en terreno de cada anomalía']) + '. El dibujo DXF con todas las detecciones georreferenciadas se presenta en el Anexo.']
    return H


def dxf_anexo(cc, dxf, figdir, salidas, titulo, sector, sistema, fecha, base_pdf):
    """Render de la planta del DXF (anexo) y lámina A3 en PDF. Devuelve (tupla para el anexo, ruta del PDF)."""
    if not (cc.get('dibujo_dxf', True) and dxf): return None, None
    png = dibujo_dxf(dxf, os.path.join(figdir, 'cliente_dibujo_dxf.png'))
    if not png: return None, None
    pdf = lamina_a3(png, os.path.join(os.path.dirname(dxf), f'Lamina_DXF_{base_pdf}.pdf'), titulo, sector, sistema, fecha)
    if pdf: salidas['lamina'] = pdf
    return (png, 'Planta del dibujo DXF entregado (anomalías y trazados georreferenciados).', os.path.basename(dxf)), pdf


def figura_orto(cc, raiz, geo, figdir, C, vista_pie='Vista general del área de interés sobre ortofoto.', plano_pie='Ubicación de las anomalías sobre ortofoto, con su profundidad en metros.'):
    """Con cliente.ortofoto: agrega la vista general y el plano de anomalías sobre la imagen."""
    o = leer_ortofoto(cc.get('ortofoto'), raiz)
    if not o: return
    v = plano_geo({**geo, 'pts': []}, o, os.path.join(figdir, 'cliente_orto_vista.png'), etiquetas=False)
    pl_ = plano_geo(geo, o, os.path.join(figdir, 'cliente_orto_plano.png'))
    if v: C['vista']['figuras'] = [(v, vista_pie, 15.5, 15)] + C['vista'].get('figuras', [])[:0]
    if pl_: C['ubicacion_prof']['figuras'] = [(pl_, plano_pie, 16.5, 18)] + C['ubicacion_prof']['figuras']


def glosario_gpr_terrestre(equipo, desc_equipo, tuberia='cañería', precision=None, gnss=False):
    G = [('GPR (Georradar)', 'Instrumento geofísico que utiliza ondas electromagnéticas para detectar elementos bajo el terreno sin necesidad de excavar.'),
         (equipo, desc_equipo),
         ('Radargrama', 'Imagen del subsuelo registrada por el georradar en cada pasada; los elementos enterrados aparecen como reflejos en forma de hipérbola.'),
         (f'Clave de la {tuberia}', f'Parte superior de la {tuberia}. La profundidad informada se mide hasta este punto.'),
         ('Anomalía', 'Señal registrada que indica la posible presencia de un elemento enterrado y que requiere verificación.'),
         ('Hallazgo', 'Elemento detectado y documentado en el levantamiento (anomalía, trazado o estructura).'),
         ('Replanteo', 'Marcado en terreno, con GNSS, de las anomalías detectadas para su verificación.')]
    if gnss: G.append(('RTK', 'Posicionamiento satelital con corrección en tiempo real, de precisión centimétrica.'))
    G.append(('DXF y KML', 'Archivos de dibujo para CAD (AutoCAD, Civil 3D) y para Google Earth con las detecciones georreferenciadas.'))
    if precision: G.append((f'Precisión {precision}', 'Margen de variación estimado de la profundidad informada.'))
    return G


def glosario_dron(modo):
    G = [('Prospección geofísica no invasiva', 'Exploración del subsuelo sin excavar, mediante sensores que registran propiedades físicas del terreno.'),
         ('Dron Matrice 350 RTK', 'Plataforma aérea que transporta los sensores a baja altura, con posicionamiento satelital de precisión centimétrica (RTK).')]
    if modo != 'mag': G += [('GPR (Georradar)', 'Instrumento que emite ondas electromagnéticas y registra sus reflexiones en elementos enterrados.'), ('Radargrama', 'Imagen del subsuelo bajo cada línea de vuelo; los elementos enterrados aparecen como reflejos en forma de hipérbola.')]
    if modo != 'gpr': G += [('Magnetómetro', 'Sensor que mide el campo magnético terrestre y detecta las alteraciones que producen los objetos de hierro o acero.'), ('Dipolo magnético', 'Par de máximo y mínimo contiguos que genera un objeto ferroso; su forma permite estimar posición y profundidad.')]
    G += [('Anomalía', 'Señal registrada que indica la posible presencia de un elemento enterrado y que requiere verificación.'),
          ('Nivel de confianza', 'Clasificación (alta, media o baja) de cada anomalía según su corroboración entre sensores o campañas.'),
          ('Replanteo', 'Marcado en terreno, con GNSS, de las anomalías detectadas para su verificación.'),
          ('Cota elipsoidal', 'Altura referida al elipsoide WGS84 entregada por el GNSS; difiere de la cota sobre el nivel del mar (≈ 30 m en el norte de Chile).'),
          ('DXF y KML', 'Archivos de dibujo para CAD y para Google Earth con las detecciones georreferenciadas.')]
    return G


def resumen_txt(prios, n=3): return lista([q['id'] for q in prios[:n]]) if prios else '–'


# ------------------------------------------------------------------ DS2000
def desde_ds2000(R, A, cfg, F, raiz, salidas):
    import informe_ds2000 as X, salidas_ds2000 as SD
    cc = cfg_cliente(cfg); p = cfg['proyecto']; art = p.get('sector_articulo') or p['sector']; area = area_txt(A['area']); figdir = os.path.dirname(F['plano'])
    T = list(A.get('tz', {}).values()); ano = A['ano']; pr = f"±{cfg['precision_cm']} cm"; sis = f"{cfg['datum']} UTM Zona {cfg['zona']}"
    nom = lambda t: (t['articulo'] + ' ' + t['nombre']).strip()
    C = {'glosario': glosario_gpr_terrestre('Georradar Leica DS-2000', 'Georradar terrestre montado sobre carro, empleado en este levantamiento.', 'cañería', pr, bool(cfg.get('gnss')))}
    C['introduccion'] = [x.replace('{area}', area) for x in (cc['introduccion'] or cfg['introduccion'])] or [f"El presente informe entrega{a_quien(p)} los resultados de la prospección geofísica no invasiva con georradar ejecutada el {p['fecha']} en {art}, sobre un área aproximada de {area}."]
    C['introduccion'].append('Se presentan la vista general del levantamiento, la interpretación de las anomalías, su ubicación y profundidad, los hallazgos documentados y las tablas de coordenadas para su replanteo. Estas señales no deben descartarse, ya que su análisis permite mantener un enfoque preventivo y reducir el riesgo de daños durante futuras intervenciones.')
    C['objetivos'] = cc['objetivos'] or cfg.get('objetivos') or ['Entregar la ubicación en planta y la profundidad de las ' + ('cañerías y anomalías' if T and ano else 'cañerías' if T else 'anomalías') + ' detectadas en el área de interés.',
                                                                  'Documentar los hallazgos del levantamiento y su verificación en terreno.', 'Entregar las coordenadas para el replanteo y la verificación en terreno.', 'Contribuir a la prevención de riesgos en futuras intervenciones del sector.']
    C['sector_interes'] = (cc['sector_interes'] or cfg['sector_interes'] or f"El sector de interés corresponde al perímetro señalado en {art}.") + f' Las coordenadas se encuentran referidas al sistema {sis}.'
    C['equipos'] = [['Georradar', 'Leica DS-2000', 'Detección de cañerías y anomalías bajo el terreno']] + ([['GNSS', cfg['gnss'], 'Georreferenciación de vértices y detecciones']] if cfg.get('gnss') else [['Topografía', 'Levantamiento GNSS / estación total', 'Coordenadas y cota de los puntos detectados']]) + [['Software', 'Procesamiento TRQI, CAD', 'Interpretación, planos y modelación 3D']]
    C['vista'] = {'texto': [f"El levantamiento se ejecutó el {p['fecha']}, con el personal {p['personal']}. Se recorrió un área de aproximadamente {area} mediante una grilla de pasadas " + ('paralelas en dos direcciones' if cfg['direcciones_grilla'] > 1 else 'paralelas') + f" con el georradar, y se levantaron con topografía los {len(A['per'])} vértices del perímetro y los puntos detectados."],
                  'figuras': [(cfg['grilla'], 'Grilla de prospección realizada con georradar Leica DS-2000.', 14, 11)] if cfg['grilla'] else [(F['plano'], 'Vista general del área de interés y de las detecciones.', 15, 15)],
                  'levantamientos': {'cab': ['FECHA', 'EQUIPO', 'ÁREA', 'DETECCIONES'], 'filas': [[p['fecha'], 'Georradar Leica DS-2000', area, f"{pl(len(T), 'trazado', 'trazados')} · {pl(len(ano), 'anomalía', 'anomalías')}"]] + [[L.get('fecha', '–'), L.get('equipo', '–'), '–', L['nombre']] for L in cc['levantamientos']], 'W': [1500, 2800, 1500, 3500]}}
    vin = [('Patrón', 'las estructuras lineales enterradas se manifiestan en los radargramas como reflejos hiperbólicos; su repetición en pasadas sucesivas confirma la continuidad de un trazado.'),
           ('Profundidad', f"se mide hasta el vértice de la hipérbola, que corresponde a la clave del elemento. Precisión estimada {pr}" + (f", con velocidad de onda de {co(cfg['velocidad_m_ns'])} m/ns." if cfg['velocidad_m_ns'] else '.')),
           ('Anomalía puntual', 'una hipérbola aislada, sin continuidad entre pasadas, se informa como anomalía y no como cañería.')]
    conf = [r.get('confianza') for r in ano if r.get('confianza')]
    C['interpretacion'] = {'texto': ['La interpretación se realizó sobre los radargramas de cada pasada, con los siguientes criterios:'], 'vinetas': vin,
                           'rejilla': cfg['radargramas'], 'pie_rejilla': 'Radargramas representativos del levantamiento.',
                           'texto_final': [f"Como resultado se interpretan {pl(len(T), 'trazado de cañería', 'trazados de cañería')}" + (f" ({lista([nom(t) for t in T])})" if T else '') + f" y {pl(len(ano), 'anomalía puntual', 'anomalías puntuales')}."
                                           + (f" Según su nivel de confianza: {', '.join(f'{conf.count(n)} {n.lower()}' for n in ('Alta', 'Media', 'Baja') if conf.count(n))}." if conf else '')]}
    act = [dict(id=r['id'], E=r['E'], N=r['N'], prof=r['prof']) for r in ano]
    C['comparacion'] = bloque_comparacion(act, cc['levantamientos'], raiz, cc['tol_m'], 'este levantamiento')
    figs = [(F['plano'], 'Plano de prospección: ' + ('cañerías detectadas con sus profundidades, ' if T else '') + ('anomalías y ' if ano else '') + 'curvas de nivel.', 16.5, 17)]
    figs += [(f, f"Perfil longitudinal {dict(la='de la', el='del').get(t['articulo'], '–')} {t['nombre']} (escala vertical exagerada ×{e}).", 17, 9) for t, f, e in F['perf']]
    figs.append((F['3d'], 'Modelación 3D de los elementos detectados bajo el terreno natural.', 16.5, 13))
    C['ubicacion_prof'] = {'texto': ["El plano muestra la ubicación en planta de las detecciones, con la profundidad a la clave de cada punto en metros." + (' Los perfiles longitudinales muestran la cota del terreno y de la clave a lo largo de cada cañería.' if F['perf'] else '') + ' La modelación 3D integra todos los elementos a escala real.'],
                           'tablas_inicio': [dict(tit='Resumen de cañerías detectadas', cab=['CAÑERÍA', 'RUMBO', 'PUNTOS', 'LARGO (m)', 'PROF. CLAVE (m)'],
                                                  filas=[[t['etiqueta'], X.rumbo(t['az']).capitalize(), len(t['L']), f"{t['L'][-1]['s']:.1f}", f"{min(r['prof'] for r in t['L']):.2f} – {max(r['prof'] for r in t['L']):.2f}"] for t in T], W=[3300, 1700, 1000, 1400, 1900])] if T else [],
                           'figuras': figs}
    # numeración del replanteo (salidas_ds2000.replanteo)
    rc = {'gpr_base': 200, 'lin_base': 300, 'lineales': True, **(cfg.get('replanteo') or {})}; lin = [(t, r) for t in SD.trazos(A) for r in t['L']] if rc['lineales'] else []
    k = 10 if max(len(ano), len(lin)) > 99 else 1; pto = {r['id']: rc['gpr_base']*k + i for i, r in enumerate(ano, 1)}; pto.update({r['id']: rc['lin_base']*k + i for i, (t, r) in enumerate(lin, 1)})
    items = [dict(id=r['id'], punto=pto.get(r['id']), N=r['N'], E=r['E'], prof=r['prof'], conf=r.get('confianza'), detalle=r.get('tipo_probable') or ('' if r['dentro'] else 'Fuera del perímetro')) for r in ano] or \
            [dict(id=r['id'], punto=pto.get(r['id']), N=r['N'], E=r['E'], prof=r['prof'], conf=None, detalle=t['etiqueta']) for t, r in lin]
    C['prioritarias'] = prioritarias(items)
    pri = sorted(items, key=lambda q: (RANGO_CONF.get(q.get('conf'), 1.5), q['prof']))
    C['hallazgos'] = hallazgos(cc, raiz, cfg['fotos'])
    C['hallazgos']['verificacion'] = verificacion([dict(id=r['id'], punto=pto.get(r['id'])) for r in ano] + [dict(id=t['etiqueta'], punto=f"{pto[t['L'][0]['id']]}–{pto[t['L'][-1]['id']]}" if t['L'][0]['id'] in pto else '–') for t in T], cc['verificacion'])
    cab = ['PUNTO', 'NORTE', 'ESTE', 'COTA', 'DESCRIPTOR', 'PROF. (m)', 'CONF.']; W = [950, 1600, 1600, 1150, 2200, 1050, 900]
    fila = lambda r: [r['id'], f"{r['N']:.3f}", f"{r['E']:.3f}", f"{r['Z']:.3f}", r['desc'] + ('' if r['dentro'] else ' (*)'), f"{r['prof']:.2f}", r.get('confianza') or '–']
    if not any(r.get('confianza') for r in R): cab, W, fila0 = cab[:-1], W[:-1], fila; fila = lambda r: fila0(r)[:-1]
    fuera = any(not r['dentro'] for r in R if r['tipo'] in ('ano', 'lin'))
    nt = f"Precisión estimada en profundidad {pr}." + (' (*) Punto fuera del perímetro prospectado.' if fuera else '')
    C['texto_tablas'] = f"Las tablas siguientes presentan las coordenadas de las detecciones en sistema {sis}, con la cota del terreno y la profundidad a la clave, y los vértices del perímetro prospectado."
    C['tablas'] = ([dict(tit='Anomalías detectadas', cab=cab, filas=[fila(r) for r in ano], W=W, nota=nt)] if ano else []) + ([dict(tit='Puntos de cañería detectados', cab=cab, filas=[fila(r) for r in R if r['tipo'] == 'lin'], W=W, nota=nt)] if T else [])
    C['vertices'] = dict(tit=f'Vértices del perímetro de interés ({sis})', cab=['N°', 'NORTE', 'ESTE', 'COTA', 'DESCRIPTOR'], filas=[[r['id'], f"{r['N']:.3f}", f"{r['E']:.3f}", f"{r['Z']:.3f}", 'PERÍMETRO'] for r in A['per']], W=[800, 2100, 2100, 1600, 2200])
    C['resumen'] = [['Área prospectada', f"{area} – {art}"], ['Fecha y equipo', f"{p['fecha']} – georradar terrestre Leica DS-2000"]] + \
                   ([['Cañerías detectadas', '; '.join(f"{t['etiqueta']}: clave {rango([r['prof'] for r in (t['dentro'] or t['L'])])}" for t in T)]] if T else []) + \
                   [['Anomalías puntuales', f"{len(ano)}" + (f", profundidad {rango([r['prof'] for r in ano])}" if ano else '')], ['Verificar primero', resumen_txt(pri)]] + \
                   ([['Comparación', C['comparacion']['texto'][0]]] if C['comparacion'] else []) + [['Recomendación', 'Replantear con el archivo GNSS entregado y verificar con calicatas o excavaciones controladas, comenzando por las anomalías prioritarias.']]
    C['advertencias'] = list(cc['advertencias'])
    K = []
    if T: K.append(f"En {art} se identific{'ó' if len(T) == 1 else 'aron'} {pl(len(T), 'trazado de cañería', 'trazados de cañería')}: " + '; '.join(f"{nom(t)}, con profundidad a la clave {rango([r['prof'] for r in (t['dentro'] or t['L'])])}" for t in T) + '.')
    if ano: K.append(f"Se registr{'ó' if len(ano) == 1 else 'aron'} {pl(len(ano), 'anomalía puntual', 'anomalías puntuales')}, con profundidad {rango([r['prof'] for r in ano])}. Se recomienda verificar primero {resumen_txt(pri)} (ver tabla de anomalías prioritarias).")
    if not T and not ano: K.append('No se registraron anomalías ni trazados de cañerías hasta la profundidad útil del equipo.')
    if C['comparacion']: K.append(C['comparacion']['texto'][0])
    K.append(f"Se recomienda replantear las detecciones con el archivo de replanteo entregado y ejecutar excavaciones controladas en los sectores de mayor interés, considerando la precisión de {pr} en profundidad. Las anomalías de naturaleza indeterminada no deben descartarse, ya que podrían corresponder a infraestructura no señalizada.")
    C['conclusiones'] = K + cfg['conclusiones_extra'] + cc['conclusiones']
    C['limitaciones'] = LIM_GPR[:2] + ([] if cfg['velocidad_m_ns'] else ['No se informó la velocidad de propagación configurada en el equipo; las profundidades dependen de ella.']) + LIM_GPR[3:] + LIM_FIN + cc['limitaciones']
    base = re.sub(r'[^A-Za-z0-9]+', '_', X.sin_tildes(p['sector'])).strip('_')
    dx, C['_lamina'] = dxf_anexo(cc, salidas.get('dxf'), figdir, salidas, 'Planta de anomalías – Georradar Leica DS-2000', p['sector'], sis, p['fecha'], base)
    C['anexo'] = anexo(cc, salidas, sis, cfg.get('cota_tipo'), [('Equipo', 'georradar terrestre Leica DS-2000.')] + ([('Velocidad de onda', f"{co(cfg['velocidad_m_ns'])} m/ns.")] if cfg['velocidad_m_ns'] else []) + [('Precisión en profundidad', f'{pr}.')])
    C['anexo']['dxf'] = dx
    geo = dict(per=[[(r['E'], r['N']) for r in A['per']]], pts=[(r['id'], r['E'], r['N'], r['prof'], '#E00000') for r in ano], lineas=[(t['etiqueta'], [(r['E'], r['N']) for r in t['L']], t['color']) for t in T], sistema=sis)
    figura_orto(cc, raiz, geo, figdir, C)
    return C


def anexo(cc, salidas, sis, cota_tipo, param):
    D = {'dxf': 'Planta, anomalías y trazados en 2D y 3D, y perfiles (CAD)', 'lamina': 'Lámina A3 de la planta del dibujo DXF', 'pdf': 'Resumen de planos, perfiles, imágenes y tablas (A3)', 'csv': 'Anomalías y puntos de trazados con coordenadas, cota y profundidad (separador ;)',
         'rep': 'Puntos para replanteo GNSS en Trimble Access (sin encabezado)', 'replanteo': 'Puntos para replanteo GNSS en Trimble Access (sin encabezado)', 'kml': 'Perímetro, anomalías y trazados para Google Earth',
         'informe': 'Informe técnico con la metodología y el procesamiento completos', 'docx': 'Informe técnico con la metodología y el procesamiento completos', 'pdf_anom': 'Planta y tablas de anomalías (PDF)', 'pdf_perf': 'Perfiles GPR a cota (PDF)'}
    E = [(os.path.basename(v), D[k]) for k, v in salidas.items() if v and k in D]
    V = [('Sistema de coordenadas', sis + '.')] + ([('Cotas', cota_tipo + '.')] if cota_tipo else []) + param
    return {'texto': ['Se adjuntan los siguientes archivos digitales, que forman parte de esta entrega:'] + list(cc.get('anexo') or []), 'entregables': E, 'vinetas': V}


# ------------------------------------------------------------------ Stream DP
def desde_stream(D, AR, cfg, F, raiz, salidas, X):
    """X: módulo informe_stream (rumbo, r2, etc.)."""
    cc = cfg_cliente(cfg); p = cfg['proyecto']; T = D['tuberias']; Cm_ = D['camaras']; art = p.get('sector_articulo', p['sector']); sis = f"{cfg['datum']} UTM Zona {cfg['zona']}"; figdir = os.path.dirname(F['plano'])
    P = [q for t in T for q in t['puntos']]; z = cfg['cota']; M = f"{cfg['margen_v']*100:.0f} %"; a2 = lista([f"{a.get('articulo', 'la')} {a['nombre']} ({area_txt(a['m2'])})" for a in AR])
    crudo = any(q.get('origen') for q in P)
    C = {'glosario': glosario_gpr_terrestre('Georradar IDS Stream DP', 'Georradar terrestre multicanal de 600 MHz (30 canales) que registra una franja de terreno en cada pasada.', 'tubería', None, bool(cfg['gnss']))}
    C['introduccion'] = [x.replace('{areas}', a2) for x in (cc['introduccion'] or cfg['introduccion'])] or [f"El presente informe entrega{a_quien(p)} los resultados de la prospección geofísica no invasiva con georradar ejecutada el {p['fecha']} en {art}" + (f", que abarcó {a2}." if AR else '.')]
    C['introduccion'].append('Se presentan la vista general del levantamiento, la interpretación de las detecciones, su ubicación y profundidad, los hallazgos documentados y las tablas de coordenadas para su replanteo. Estas señales no deben descartarse, ya que su análisis permite mantener un enfoque preventivo y reducir el riesgo de daños durante futuras intervenciones.')
    C['objetivos'] = cc['objetivos'] or cfg.get('objetivos') or ['Entregar la ubicación en planta y la profundidad de las tuberías' + (' y cámaras' if Cm_ else '') + ' detectadas en el área de interés.', 'Documentar los hallazgos del levantamiento y su verificación en terreno.', 'Entregar las coordenadas para el replanteo y la verificación en terreno.', 'Contribuir a la prevención de riesgos en futuras intervenciones del sector.']
    C['sector_interes'] = (cc['sector_interes'] or cfg['sector_interes'] or f'El sector de interés corresponde a {art}.') + f' Las coordenadas se encuentran referidas al sistema {sis}.'
    C['ubicacion'] = (cfg['ubicacion'], 'Ubicación del sector prospectado.') if cfg['ubicacion'] else None
    C['equipos'] = [['Georradar', 'IDS Stream DP (Leica Geosystems)', 'Prospección multicanal de 600 MHz, 30 canales']] + ([['GNSS', cfg['gnss'], 'Georreferenciación RTK de las pasadas']] if cfg['gnss'] else []) + [['Software', 'uMap, IQMaps, procesamiento TRQI y CAD', 'Adquisición, interpretación y planos']]
    nps = len(X.pasadas(D))
    C['vista'] = {'texto': [f"El levantamiento se ejecutó el {p['fecha']}, con el personal {p['personal']}" + (f", sobre {a2}" if AR else '') + f". El área se recorrió con el georradar IDS Stream DP mediante pasadas" + (' con georreferenciación RTK' if cfg['gnss'] else '') + (f"; las detecciones se registraron en {pl(nps, 'pasada', 'pasadas')}." if nps else '.')],
                  'figuras': [(cfg['grilla'], 'Pasadas realizadas con georradar IDS Stream DP.', 14, 12.5)] if cfg['grilla'] else [(F.get('esq'), 'Esquema de las pasadas con detecciones.', 10.5, 12)] if F.get('esq') else [(F['plano'], 'Vista general del área de interés y de las detecciones.', 15, 15)],
                  'levantamientos': {'cab': ['FECHA', 'EQUIPO', 'ÁREA', 'DETECCIONES'], 'filas': [[p['fecha'], 'Georradar IDS Stream DP', lista([area_txt(a['m2']) for a in AR]) or '–', f"{pl(len(T), 'tubería', 'tuberías')}" + (f" · {pl(len(Cm_), 'cámara', 'cámaras')}" if Cm_ else '')]] + [[L.get('fecha', '–'), L.get('equipo', '–'), '–', L['nombre']] for L in cc['levantamientos']], 'W': [1500, 2800, 1700, 3300]}}
    vin = [('Patrón', 'las estructuras lineales enterradas se manifiestan en los radargramas como reflejos hiperbólicos; su repetición en pasadas sucesivas permite estimar la ubicación y continuidad de cada trazado.'),
           ('Profundidad', 'se mide hasta el vértice de la hipérbola, que corresponde a la clave de la tubería' + (f"; se usó una velocidad de propagación de {co(cfg['v'])} m/ns" + ('' if cfg['velocidad_calibrada'] else f", sin calibración en terreno (variación posible ±{M})") if cfg['v'] else '') + '.'),
           ('Suelo o aire', 'cada hipérbola se verificó con los datos crudos para distinguir los reflejos de elementos enterrados de los de objetos en superficie (postes, vehículos, muros).' if crudo else 'las detecciones no se verificaron con los datos crudos del equipo; un objeto en superficie cercano a la pasada puede producir reflejos similares.')]
    C['interpretacion'] = {'texto': ['La interpretación se realizó sobre los radargramas de cada pasada, con los siguientes criterios:'], 'vinetas': vin, 'rejilla': cfg['radargramas'], 'pie_rejilla': 'Radargramas representativos del levantamiento.',
                           'texto_final': [f"Como resultado se interpretan {pl(len(T), 'trazado compatible con una tubería enterrada', 'trazados compatibles con tuberías enterradas')}" + (f" y {pl(len(Cm_), 'cámara', 'cámaras')}" if Cm_ else '') + '.']}
    act = [dict(id=q['id'], E=q['E'], N=q['N'], prof=q['prof']) for q in P] + [dict(id=f"CAM {c['id']}", E=c['E'], N=c['N'], prof=c.get('prof')) for c in Cm_]
    C['comparacion'] = bloque_comparacion(act, cc['levantamientos'], raiz, cc['tol_m'], 'este levantamiento')
    figs = [(F['plano'], 'Plano de prospección: tuberías con su profundidad a la clave en metros' + (' y cámaras.' if Cm_ else '.'), 16, 19)]
    figs += [(f, f"Perfil{'es' if len(G) > 1 else ''} longitudinal{'es' if len(G) > 1 else ''} de {'las tuberías' if len(G) > 1 else 'la tubería'} {lista([str(t['id']) for t in G])}.", 16.5, 17.5) for G, f in F['perf']]
    figs += [(F['3d'], 'Modelación 3D de los elementos detectados bajo la superficie.', 16, 13)] + ([(cfg['vista_iqmaps'], 'Visualización 3D en IQMaps.', 14, 8.5)] if cfg['vista_iqmaps'] else [])
    C['ubicacion_prof'] = {'texto': ['El plano muestra la ubicación en planta de las tuberías detectadas, con la profundidad a la clave en cada punto; los perfiles longitudinales muestran la profundidad a lo largo de cada trazado y la modelación 3D integra todos los elementos.'],
                           'tablas_inicio': [dict(tit='Resumen de tuberías detectadas', cab=['TUBERÍA', 'ORIENTACIÓN', 'PUNTOS', 'LARGO (m)', 'PROFUNDIDAD (m)', 'SERVICIO'],
                                                  filas=[[str(t['id']), X.rumbo(t['az']).capitalize(), len(t['puntos']), co(t['L']), f"{X.rc(min(q['prof'] for q in t['puntos']))} – {X.rc(max(q['prof'] for q in t['puntos']))}", t['servicio']] for t in T], W=[1100, 1700, 1000, 1200, 1800, 2600])],
                           'figuras': figs}
    rc = {'lin_base': 300, 'cam_base': 800, **(cfg.get('replanteo') or {})}; k = 10 if len(P) > 99 else 1
    pto = {q['id']: rc['lin_base']*k + i for i, q in enumerate(P, 1)}; ptc = {c['id']: rc['cam_base']*k + i for i, c in enumerate(Cm_, 1)}
    items = [dict(id=q['id'], punto=pto[q['id']], N=q['N'], E=q['E'], prof=q['prof'], conf=None, detalle=t['nombre'] + ('' if q.get('dentro') is not False else ' (fuera)')) for t in T for q in t['puntos']]
    C['prioritarias'] = prioritarias(items); pri = sorted(items, key=lambda q: q['prof'])
    if C['prioritarias']: C['prioritarias']['tit'] = 'Puntos prioritarios para verificación (más superficiales)'
    C['hallazgos'] = hallazgos(cc, raiz, cfg['fotos'])
    C['hallazgos']['verificacion'] = verificacion([dict(id=t['nombre'], punto=f"{pto[t['puntos'][0]['id']]}–{pto[t['puntos'][-1]['id']]}") for t in T] + [dict(id=f"Cámara {c['id']}", punto=ptc[c['id']]) for c in Cm_], cc['verificacion'])
    C['texto_tablas'] = f"Las tablas siguientes presentan las coordenadas de las detecciones en sistema {sis}, con la profundidad medida hasta la clave, y los vértices del perímetro prospectado."
    C['tablas'] = [dict(tit='Puntos de tubería detectados', cab=['PUNTO', 'NORTE', 'ESTE'] + (['COTA'] if z else []) + ['DESCRIPTOR', 'PROF. (m)'], filas=[[q['id'], f"{q['N']:.3f}", f"{q['E']:.3f}"] + ([f"{q['Z']:.3f}"] if z else []) + [t['nombre'].upper(), X.r2(q['prof'])] for t in T for q in t['puntos']],
                        W=[1500, 1900, 1900] + ([1300] if z else []) + [1800, 1300], nota=(f"Profundidades calculadas con velocidad de {co(cfg['v'])} m/ns" + (', calibrada en terreno.' if cfg['velocidad_calibrada'] else ', sin calibración en terreno.')) if cfg['v'] else None)]
    if Cm_: C['tablas'].append(dict(tit='Cámaras', cab=['CÁMARA', 'NORTE', 'ESTE', 'PROF. (m)'], filas=[[f"CÁMARA {c['id']}", f"{c['N']:.3f}", f"{c['E']:.3f}", X.r2(c['prof']) if c['prof'] else '–'] for c in Cm_], W=[1900, 2200, 2200, 1500]))
    C['vertices'] = dict(tit=f'Vértices del perímetro ({sis})', cab=['VÉRTICE', 'NORTE', 'ESTE', 'ÁREA'], filas=[[v['id'], f"{v['N']:.3f}", f"{v['E']:.3f}", a['nombre'].upper()] for a in AR for v in a['P']], W=[1400, 2500, 2500, 2200],
                         nota='Coordenadas sujetas a verificación: ver la advertencia de revisión.' if cfg['desfase'] or cfg['posicion'] else None) if AR else None
    ADV = []
    if cfg['posicion'] or cfg['desfase']: ADV.append('Posición por verificar: ' + (cfg['posicion'] or 'parte de las detecciones queda fuera del perímetro definido por los vértices, lo que indica un posible desfase de georreferenciación.') + ' No replantear ni excavar con estas coordenadas hasta confirmar la posición en terreno.')
    if not crudo: ADV.append('Las detecciones no se verificaron con los datos crudos del equipo (prueba suelo/aire): algunos reflejos podrían corresponder a objetos en superficie y no a tuberías enterradas.')
    C['advertencias'] = ADV + list(cc['advertencias'])
    for a in C['advertencias']: avisar('AVISO (informe de cliente, advertencia de revisión):', a)
    C['resumen'] = [['Área prospectada', a2 or art], ['Fecha y equipo', f"{p['fecha']} – georradar IDS Stream DP"], ['Tuberías detectadas', f"{len(T)}, profundidad a la clave {rango([q['prof'] for q in P])}"]] + ([['Cámaras', str(len(Cm_))]] if Cm_ else []) + \
                   [['Verificar primero', lista([q['id'] + ' (' + X.rc(q['prof']) + ' m)' for q in pri[:3]])]] + ([['Comparación', C['comparacion']['texto'][0]]] if C['comparacion'] else []) + \
                   [['Recomendación', ('Verificar la posición antes de replantear; luego ' if cfg['posicion'] or cfg['desfase'] else '') + 'replantear con el archivo GNSS entregado y ejecutar calicatas, comenzando por los puntos más superficiales.']]
    K = [f"En {art} se identific{'ó' if len(T) == 1 else 'aron'} {pl(len(T), 'trazado compatible', 'trazados compatibles')} con tuberías enterradas, con profundidades a la clave {rango([q['prof'] for q in P])}" + (f", y {pl(len(Cm_), 'cámara', 'cámaras')}" if Cm_ else '') + '.',
         f"Los puntos más superficiales son {lista([q['id'] + ' (' + X.rc(q['prof']) + ' m)' for q in pri[:3]])}; deben verificarse primero."]
    if C['comparacion']: K.append(C['comparacion']['texto'][0])
    if cfg['posicion'] or cfg['desfase']: K.append(('Posición', cfg['posicion'] or 'parte de las detecciones queda fuera del perímetro definido por los vértices; debe verificarse la posición en terreno antes de replantear o excavar.'))
    if cfg['v'] and not cfg['velocidad_calibrada']: K.append(('Profundidad', f"la velocidad de {co(cfg['v'])} m/ns no fue calibrada en terreno; si la real fuera hasta {M} distinta, las profundidades variarían en la misma proporción."))
    K.append('Se recomienda replantear las detecciones con el archivo de replanteo entregado y ejecutar calicatas o excavaciones controladas, comenzando por los puntos más superficiales.')
    C['conclusiones'] = K + cfg['conclusiones_extra'] + cc['conclusiones']
    C['limitaciones'] = LIM_GPR + ['El servicio asignado a cada tubería es una interpretación y debe confirmarse con planos de redes o inspección de cámaras.'] + LIM_FIN + cc['limitaciones']
    base = re.sub(r'[^A-Za-z0-9]+', '_', X.sin_tildes(p['sector'])).strip('_')
    dx, C['_lamina'] = dxf_anexo(cc, salidas.get('dxf'), figdir, salidas, 'Planta de detecciones – Georradar IDS Stream DP', p['sector'], sis, p['fecha'], base)
    C['anexo'] = anexo(cc, salidas, sis, None, [('Equipo', 'georradar multicanal IDS Stream DP, 600 MHz.')] + ([('Velocidad de propagación', f"{co(cfg['v'])} m/ns" + (' (calibrada).' if cfg['velocidad_calibrada'] else f' (sin calibrar, ±{M}).'))] if cfg['v'] else []))
    C['anexo']['dxf'] = dx
    geo = dict(per=[[(v['E'], v['N']) for v in a['P']] for a in AR], pts=[(f"CAM {c['id']}", c['E'], c['N'], c.get('prof'), '#7B2FBE') for c in Cm_], lineas=[(t['nombre'], [(q['E'], q['N']) for q in t['puntos']], t['color']) for t in T], sistema=sis)
    if not geo['per']: geo['per'] = [[(q['E'], q['N']) for q in P]]
    figura_orto(cc, raiz, geo, figdir, C, plano_pie='Tuberías y cámaras detectadas sobre ortofoto.')
    return C


def paginas_km42(docx, tit):
    """Página de cada título (compara el comienzo, porque los títulos largos se parten en dos líneas)."""
    import shutil, subprocess, tempfile
    so = shutil.which('soffice') or shutil.which('libreoffice')
    if not so or not shutil.which('pdftotext'): return {}
    with tempfile.TemporaryDirectory() as t:
        subprocess.run([so, '--headless', '--convert-to', 'pdf', '--outdir', t, docx], capture_output=True, timeout=300)
        pdf = os.path.join(t, os.path.splitext(os.path.basename(docx))[0] + '.pdf')
        if not os.path.exists(pdf): return {}
        P = subprocess.run(['pdftotext', '-layout', pdf, '-'], capture_output=True, text=True).stdout.split('\f')
    nz = lambda s: re.sub(r'\s+', '', s)
    ok = lambda x, l: nz(l) and nz(x).startswith(nz(l)) and len(nz(l)) >= min(len(nz(x)), 12)
    return {x: next((i for i, q in enumerate(P, 1) if i > 2 and any(ok(x, l) for l in q.split('\n'))), '') for x in tit}


def generar_km42(C, out, p, equipo, encabezado, titulo, paginas=None):
    """Escribe el informe; devuelve [docx, lámina A3 si existe]."""
    def una(pag):
        I = Km42(p, equipo, encabezado); escribir(I, C); return I.guardar(out, pag, titulo)
    tit = una({}); pg = paginas_km42(out, tit)
    if pg: una(pg)
    lam = next((e for e in [C.get('_lamina')] if e), None)
    return [out] + ([lam] if lam else [])


# ------------------------------------------------------------------ dron (SkyHub: GPR Zond Aero LF / Sensys R1)
def desde_dron(res, F, salidas):
    import numpy as np
    from trqigeo.report import spacing, f2
    from trqigeo.outputs import fmt
    from trqigeo.core import fmt_masa
    cfg = res['cfg']; cc = cfg_cliente(cfg); pj = cfg['proyecto']; FD = res['FD']; GJ, MJ, A = res['GJ'], res['MJ'], res['A']; LIN = res.get('LIN', []); ELE = [L for L in LIN if L.get('electrico')]
    from trqigeo import electrico
    gpr = [f for f in FD if f['tipo'] == 'gpr']; mag = [f for f in FD if f['tipo'] == 'mag']; modo = res.get('modo', 'mixto'); MX = modo == 'mixto'
    fechas = sorted({f['fecha'] for f in FD}, key=lambda s: s[6:] + s[3:5] + s[:2]); utm = f"WGS84 UTM {res['zone']} {'Sur' if res['hemi'] == 'S' else 'Norte'}"
    area = 0.5 * abs(np.dot(res['POLY'][:, 0], np.roll(res['POLY'][:, 1], 1)) - np.dot(res['POLY'][:, 1], np.roll(res['POLY'][:, 0], 1)))
    metodo = {'mag': 'magnetometría aerotransportada', 'gpr': 'georradar (GPR) aerotransportado'}.get(modo, 'georradar (GPR) y magnetometría aerotransportados')
    sens = lambda f: f"GPR {f['mhz']} MHz" if f['tipo'] == 'gpr' else 'Magnetómetro'
    lab = {f['tag']: f"{sens(f)} {f['fecha'][:5]}" for f in FD}
    if len({lab[k] for k in lab}) < len(lab): lab = {f['tag']: f"{sens(f)} {f['fecha'][:5]} {f['hora']}" for f in FD}
    raiz = cfg.get('_raiz') or os.getcwd()
    C = {}
    C['introduccion'] = cc['introduccion'] or [f"El presente informe entrega los resultados de la prospección geofísica no invasiva mediante {metodo} ejecutada en {pj['sector']}, {pj['ciudad']}, sobre un área aproximada de {area_txt(area)}" + (f", en {pl(len(fechas), 'jornada', 'jornadas')} ({lista(fechas)})." if fechas else '.')]
    C['introduccion'].append('Se presentan la vista general del levantamiento, la interpretación de las anomalías, su ubicación y profundidad, los hallazgos documentados y las tablas de coordenadas para su replanteo. Estas señales no deben descartarse, ya que su análisis permite mantener un enfoque preventivo y reducir el riesgo de daños durante futuras intervenciones.')
    blanco = {'mag': 'objetos ferrosos enterrados (tuberías metálicas, estructuras de acero, chatarra)', 'gpr': 'elementos enterrados (ductos, estructuras u objetos)'}.get(modo, 'elementos enterrados (ductos, estructuras u objetos ferrosos)')
    C['objetivos'] = cc['objetivos'] or [f'Detectar, ubicar y estimar la profundidad de {blanco} en el área de interés.', 'Documentar los hallazgos del levantamiento y su verificación en terreno.', 'Entregar las coordenadas de las anomalías para su replanteo y verificación en terreno.', 'Contribuir a la prevención de riesgos en futuras intervenciones del sector.']
    C['sector_interes'] = (cc['sector_interes'] or pj.get('descripcion_sector') or f"El sector de interés corresponde al perímetro prospectado en {pj['sector']}, {pj['ciudad']}.") + f' Las coordenadas se encuentran referidas al sistema {utm}.'
    eq = [['Plataforma', 'DJI Matrice 350 RTK', 'Transporte de sensores y posicionamiento RTK'], ['Computador de misión', 'UgCS SkyHub', 'Seguimiento de terreno y registro']]
    if gpr: eq.append(['Georradar', 'Zond Aero LF', 'Antenas ' + ' y '.join(sorted({f'{f["mhz"]} MHz' for f in gpr}))])
    if mag: eq.append(['Magnetómetro', 'Sensys MagDrone R1', 'Campo magnético total'])
    C['equipos'] = eq + [['Software', 'UgCS, procesamiento TRQI, CAD', 'Planificación, procesamiento y planos']]
    C['vista'] = {'texto': [f"El levantamiento se realizó con {pl(len(FD), 'vuelo', 'vuelos')} de prospección" + (f", con el personal {pj['personal']}" if pj.get('personal') else '') + f". Cada vuelo recorrió el área en líneas paralelas, a altura constante sobre el terreno, cubriendo aproximadamente {area_txt(area)}. La tabla resume los vuelos y la ilustración muestra las líneas de vuelo sobre el perímetro."],
                  'levantamientos': {'tit': 'Vuelos ejecutados', 'cab': ['FECHA', 'HORA', 'SENSOR', 'ALTURA', 'LÍNEAS'], 'filas': [[f['fecha'], f['hora'], ('GPR Zond Aero LF ' + str(f['mhz']) + ' MHz') if f['tipo'] == 'gpr' else 'Magnetómetro Sensys R1', f"{f2(f['agl'], 1)} m", f"{f['nlin']} · {f2(spacing(f['g'] if f['tipo'] == 'gpr' else f['d']), 1)} m"] for f in FD], 'W': [1400, 1000, 3200, 1300, 2200]},
                  'figuras': [(F.get('lineas'), 'Líneas de vuelo por campaña sobre el perímetro prospectado.', 16, 15)]}
    tg = 'En georradar, las anomalías se manifiestan como reflexiones hiperbólicas o de alta amplitud que destacan respecto de su entorno; los objetos metálicos producen además una reverberación vertical.'
    tm = 'En magnetometría, los objetos ferrosos generan anomalías dipolares (un máximo y un mínimo contiguos) cuya intensidad y forma permiten estimar su posición y profundidad.'
    figs = [(F['mag'][f['tag']], f"Magnetometría {f['fecha']}: campo residual y señal analítica con anomalías detectadas.", 16, 16) for f in mag if F.get('mag', {}).get(f['tag'])]
    figs += [(F['rad'][f['tag']][0][0], f"Radargramas representativos, antena {f['mhz']} MHz ({f['fecha']}).", 16, 16) for f in gpr if F.get('rad', {}).get(f['tag'])]
    cnt = lambda Q: ', '.join(f"{sum(1 for q in Q if q.get('confianza') == n)} {n.lower()}" for n in ('Alta', 'Media', 'Baja'))
    C['interpretacion'] = {'texto': [{'mag': tm, 'gpr': tg}.get(modo, tg + ' ' + tm), 'Cada anomalía se clasifica con un nivel de confianza:'],
                           'vinetas': [('Alta', 'corroborada por el otro sensor o repetida en más de un vuelo; se recomienda verificarla primero.'), ('Media', 'patrón claro o corroborada con alguna limitación.'), ('Baja', 'detección única o en el borde del área; no debe descartarse, pero requiere evidencia adicional.')],
                           'figuras': figs,
                           'texto_final': ['Resultado: ' + '; '.join(([f"{pl(len(GJ), 'anomalía GPR', 'anomalías GPR')} ({cnt(GJ)})"] if gpr else []) + ([f"{pl(len(MJ), 'anomalía magnética', 'anomalías magnéticas')} ({cnt(MJ)})"] if mag else [])) + (f", con {pl(sum(1 for g in GJ if g['mag']), 'coincidencia', 'coincidencias')} entre ambos sensores" if MX else '') + '.'] +
                                          ([f"Se interpreta{'n' if len(LIN) > 1 else ''} {pl(len(LIN), 'elemento lineal', 'elementos lineales')} ({lista([L.get('nombre', L['id']) for L in LIN])}); las anomalías asociadas a {'ellos' if len(LIN) > 1 else 'él'} no constituyen objetivos independientes."] if LIN else [])}
    # comparación entre campañas del mismo sensor
    Aid = {a['id']: a for a in A}; comp = []
    for tipo, Q, nom in (('gpr', GJ, 'GPR'), ('mag', MJ, 'magnéticas')):
        cps = [f for f in FD if f['tipo'] == tipo]
        if len(cps) < 2: continue
        cps = cps[:4]; filas = []
        for q in Q:
            cel = []
            for f in cps:
                m = [Aid[i] for i in q.get('ids', []) if i in Aid and Aid[i]['sensor'] == f['tag']]
                cel.append((m[0]['id'] + (f" ({fmt(m[0]['z'])})" if np.isfinite(m[0]['z']) else '')) if m else '–')
            n = sum(c != '–' for c in cel); filas.append([q['id']] + cel + [q.get('rep') or ('REPETIDA' if n > 1 else 'UNA CAMPAÑA')])
        rep = sum(1 for r in filas if sum(c != '–' for c in r[1:-1]) > 1)
        comp.append((f"De las {len(Q)} anomalías {nom} conjuntas, {pl(rep, 'se detecta', 'se detectan')} en más de una campaña y {len(Q) - rep} en una sola.",
                     dict(tit=f'Comparación de anomalías {nom} por campaña', cab=['ANOMALÍA'] + [lab[f['tag']].upper() for f in cps] + ['RESULTADO'], filas=filas,
                          W=[1300] + [int(5800/len(cps))]*len(cps) + [2200], nota='Cada celda indica el ID de la detección en esa campaña y su profundidad (m); «–»: no detectada en esa campaña.')))
    ext = bloque_comparacion([dict(id=q['id'], E=q['E'], N=q['N'], prof=q['z'] if np.isfinite(q['z']) else None) for q in GJ + MJ], cc['levantamientos'], raiz, cc['tol_m'], 'este levantamiento') if cc['levantamientos'] else None
    if comp or ext:
        C['comparacion'] = {'texto': (['Las anomalías detectadas en distintas campañas se integraron cuando se encuentran a menos de ' + f2(cfg['dist_union'], 1) + ' m entre sí. Las repetidas en más de una campaña son las de mayor confiabilidad.'] + [t for t, _ in comp] if comp else []) + (ext['texto'] if ext else []),
                            'tablas': [t for _, t in comp] + (ext['tablas'] if ext else []), 'figuras': [(F.get('plano_campana'), 'Ubicación de las anomalías por campaña.', 16, 16)] if comp else []}
    else: C['comparacion'] = None
    figs = [(F.get('plano'), 'Planta de anomalías conjuntas' + (' GPR y magnetómetro y coincidencias.' if MX else '.'), 16, 17), (F.get('prof'), 'Profundidad estimada de las anomalías conjuntas.', 16, 16), (F.get('zonas'), 'Imágenes de profundidad en las anomalías GPR principales.', 16, 16)]
    tl = [dict(tit=f"Trazado de {L.get('nombre', L['id']).lower()}", cab=['PUNTO', 'NORTE', 'ESTE', 'COTA TERRENO', 'PROF. TECHO (m)'], filas=[[f"{L['id']}-P{k:02d}", f"{n:.3f}", f"{e:.3f}", fmt(L['cota_t'][k-1]), fmt(z) if np.isfinite(z) else '–'] for k, (e, n, z) in enumerate(L['P'], 1)], W=[1600, 2000, 2000, 1700, 1800]) for L in LIN]
    C['ubicacion_prof'] = {'texto': ['La planta muestra la ubicación de las anomalías conjuntas, integradas a partir de todas las campañas; la profundidad se estima ' + {'gpr': 'al techo del objeto.', 'mag': 'al centro del dipolo magnético.'}.get(modo, 'al techo del objeto (GPR) o al centro del dipolo (magnetometría).') + (' Los elementos lineales interpretados se dibujan con su trazado y profundidad.' if LIN else '')],
                           'figuras': figs, 'tablas': tl}
    fs = cfg.get('fotos'); import glob
    fl = sorted(glob.glob(os.path.join(fs, '*.jp*g')) + glob.glob(os.path.join(fs, '*.png'))) if fs and os.path.isdir(fs) else []
    figdir = os.path.dirname(F['plano']) if F.get('plano') else raiz
    C['hallazgos'] = hallazgos(cc, raiz, [{'archivo': f, 'pie': 'Registro fotográfico del sector.'} for f in fl])
    rc = dict(mag_base=100, gpr_base=200, lin_base=300); rc.update(cfg.get('replanteo') or {})
    paso = 100 if max(len(MJ), len(GJ)) < 100 else 1000; bs = lambda k: rc[k] if paso == 100 else rc[k]*10
    def pto(q):
        try: return (bs('mag_base') if q['id'].startswith('MAG') else bs('gpr_base')) + int(q['id'].split('-')[-1])
        except ValueError: return None
    det = lambda q: q.get('tipo_prob') if q in GJ else ((f"Coinc. {q['gpr']}" if q.get('gpr') else '') + (f" · {q['pp']:.0f} nT" if np.isfinite(q.get('pp', np.nan)) else '')).strip(' ·')
    items = [dict(id=q['id'], punto=pto(q), N=q['N'], E=q['E'], prof=q['z'] if np.isfinite(q['z']) else None, conf=q.get('confianza'), detalle=det(q)) for q in (GJ + [m for m in MJ if not (MX and m.get('gpr'))])]
    C['prioritarias'] = prioritarias(items); pri = sorted(items, key=lambda q: (RANGO_CONF.get(q.get('conf'), 1.5), q['prof'] if q['prof'] is not None else 99))
    C['hallazgos']['verificacion'] = verificacion([dict(id=q['id'], punto=pto(q)) for q in pri], cc['verificacion'])
    C['texto_tablas'] = f"Las tablas siguientes presentan las anomalías conjuntas en sistema {utm}, con la cota del terreno, la profundidad estimada y el nivel de confianza, y los vértices del perímetro prospectado. Cotas elipsoidales (WGS84)."
    C['tablas'] = []
    if gpr: C['tablas'].append(dict(tit='Anomalías GPR', cab=['ID', 'NORTE', 'ESTE', 'COTA TERR.', 'PROF. (m)', 'ERROR (m)'] + (['COINC. MAG'] if MX else []) + ['TIPO PROBABLE', 'CONF.'],
                                    filas=[[g['id'], f"{g['N']:.3f}", f"{g['E']:.3f}", fmt(g['cota_t']), fmt(g['z']), f"± {g['err']:.2f}"] + ([g['mag'] or '–'] if MX else []) + [g.get('tipo_prob', '–'), g.get('confianza', '–')] for g in GJ],
                                    W=[900, 1250, 1150, 950, 800, 850] + ([900] if MX else []) + [1700, 750], nota='TIPO PROBABLE: interpretación según la firma en el radargrama; debe validarse con calicatas.'))
    if mag: C['tablas'].append(dict(tit='Anomalías magnéticas', cab=['ID', 'NORTE', 'ESTE', 'COTA TERR.', 'PROF. (m)', 'nT p-p'] + (['COINC. GPR'] if MX else []) + ['CONF.'],
                                    filas=[[m['id'], f"{m['N']:.3f}", f"{m['E']:.3f}", fmt(m['cota_t']), (fmt(m['z']) + (' †' if m.get('z_lim_mag') else '')) if np.isfinite(m['z']) else 'n.d.', f"{m['pp']:.0f}"] + ([m['gpr'] or '–'] if MX else []) + [m.get('confianza', '–')] for m in MJ],
                                    W=[1000, 1450, 1350, 1100, 1000, 900] + ([1000] if MX else []) + [850], nota='n.d.: profundidad no determinada. nT p-p: amplitud de la anomalía magnética.' + (' †: profundidad poco confiable.' if any(m.get('z_lim_mag') for m in MJ) else '')))
    C['vertices'] = dict(tit=f'Vértices del perímetro prospectado ({utm})', cab=['N°', 'NORTE', 'ESTE', 'DESCRIPTOR'], filas=[[i + 1, f'{n:.3f}', f'{e:.3f}', 'PERÍMETRO'] for i, (e, n) in enumerate(res['POLY'])], W=[900, 2700, 2700, 2600])
    nc = sum(1 for g in GJ if g['mag']); ng, nm = f"**{pl(len(GJ), 'anomalía GPR', 'anomalías GPR')}**", f"**{pl(len(MJ), 'anomalía magnética', 'anomalías magnéticas')}**"
    K = [{'mag': f"El levantamiento magnetométrico permitió identificar {nm}.", 'gpr': f"El levantamiento con georradar permitió identificar {ng}."}.get(modo, f"El levantamiento permitió identificar {ng} y {nm}; {pl(nc, 'par coincide', 'pares coinciden')} entre ambos sensores.")]
    alta = [q['id'] for q in GJ + MJ if q.get('confianza') == 'Alta']
    if GJ + MJ: K.append((f"**{pl(len(alta), 'anomalía tiene', 'anomalías tienen')}** confianza alta ({lista(alta)}); son las que se recomienda verificar primero." if alta else 'Ninguna anomalía alcanza confianza alta; se recomienda verificar primero las de confianza media.') + ' Las de confianza baja no deben descartarse.')
    for L in LIN:
        zf = L['P'][:, 2][np.isfinite(L['P'][:, 2])]
        K.append(f"**{L.get('nombre', L['id'])}**: {f2(L['largo'], 1)} m dentro del área" + (f", techo a {rango(list(zf))[3:] if zf.min() == zf.max() else f2(zf.min()) + '–' + f2(zf.max()) + ' m'} de profundidad" if len(zf) else '') + '.')
        if L.get('electrico'): K.append(electrico.aviso(L, cfg))
    zz = [q['z'] for q in GJ + MJ if np.isfinite(q['z'])]
    if zz: K.append(f"Las profundidades estimadas van de {f2(min(zz))} a {f2(max(zz))} m.")
    if C['comparacion']: K += C['comparacion']['texto'][1:2]
    K.append('Se recomienda replantear las anomalías con el archivo de replanteo entregado, priorizando las de confianza ' + ('alta' if alta else 'media') + (' y las coincidencias GPR–magnetómetro' if MX else '') + ', y ejecutar calicatas o excavaciones controladas para su verificación. Las cotas son elipsoidales: si el replanteo usa geoide, las cotas difieren (≈ 30 m en el norte de Chile), sin afectar la posición en planta.' + (' Toda excavación debe quedar fuera de la franja de la línea eléctrica, o hacerse con el circuito desenergizado y verificado.' if ELE else ''))
    C['conclusiones'] = K + list(pj.get('conclusiones_extra') or []) + cc['conclusiones']
    C['limitaciones'] = ((LIM_GPR[:3] + [f"El georradar aerotransportado tiene una zona ciega bajo la superficie (≈ {' y '.join(f2(f.get('ciega', 0.3),2) for f in gpr)} m según el vuelo)" + ' y objetos sobre el terreno (muros, postes, cercos) pueden producir reflejos.']) if gpr else []) + (LIM_MAG if mag else []) + \
                        ['Las cotas son elipsoidales (WGS84); para trabajar con cotas sobre el nivel del mar deben convertirse con el modelo de geoide.'] + [electrico.limitacion(res)] + LIM_FIN + cc['limitaciones']
    ADV = [electrico.aviso(L, cfg).replace('**', '') for L in ELE]
    sinf = [f for f in FD if not f.get('rtk_fijo', True)]
    if sinf: ADV.append('Los vuelos del ' + lista([f"{f['fecha']} {f['hora']}" for f in sinf]) + ' se realizaron sin base RTK en un punto fijo: las anomalías detectadas solo en esos vuelos tienen una incertidumbre de posición de ≈ ±1 m.')
    C['advertencias'] = ADV + list(cc['advertencias'])
    for a in C['advertencias']: avisar('AVISO (informe de cliente, advertencia de revisión):', a)
    sm = (f"{pl(len(GJ), 'anomalía GPR', 'anomalías GPR')}" if gpr else '') + (' y ' if MX else '') + (f"{pl(len(MJ), 'anomalía magnética', 'anomalías magnéticas')}" if mag else '')
    C['resumen'] = [['Área prospectada', f"{area_txt(area)} – {pj['sector']}, {pj['ciudad']}"], ['Fechas y equipos', f"{lista(fechas)} – " + lista(sorted({sens(f) for f in FD})) + ' en dron Matrice 350 RTK'],
                    ['Anomalías detectadas', sm + (f" ({pl(sum(1 for g in GJ if g['mag']), 'coincidencia', 'coincidencias')} entre sensores)" if MX else '')],
                    ['Por nivel de confianza', f"{len(alta)} alta · {sum(1 for q in GJ + MJ if q.get('confianza') == 'Media')} media · {sum(1 for q in GJ + MJ if q.get('confianza') == 'Baja')} baja"]] + \
                   ([['Elementos lineales', '; '.join(f"{L.get('nombre', L['id'])} ({f2(L['largo'], 1)} m)" for L in LIN)]] if LIN else []) + \
                   ([['Profundidad estimada', f"{f2(min(zz))} a {f2(max(zz))} m"]] if zz else []) + [['Verificar primero', resumen_txt(pri)]] + \
                   [['Recomendación', 'Replantear con el archivo GNSS entregado y verificar con calicatas o excavaciones controladas, comenzando por las anomalías prioritarias.' + (' Toda excavación debe quedar fuera de la franja de la línea eléctrica, o hacerse con el circuito desenergizado y verificado.' if ELE else '')]]
    geo = dict(per=[[tuple(v) for v in res['POLY']]], pts=[(q['id'], q['E'], q['N'], q['z'], '#E00000' if q in GJ else '#0050FF') for q in GJ + MJ],
               lineas=[(L.get('nombre', L['id']), [(e, n) for e, n, _ in L['P']], '#D00000' if L.get('electrico') else '#00B0F0') for L in LIN], sistema=utm)
    figura_orto(cc, raiz, geo, figdir, C, vista_pie='Vista general del área prospectada sobre ortofoto.', plano_pie='Anomalías conjuntas sobre ortofoto (rojo: GPR; azul: magnetómetro), con su profundidad en metros.')
    base = re.sub(r'[^A-Za-z0-9]+', '_', pj.get('nombre_archivos') or pj['sector']).strip('_')
    dx, C['_lamina'] = dxf_anexo(cc, salidas.get('dxf'), figdir, salidas, 'Planta de anomalías – ' + {'gpr': 'GPR', 'mag': 'Magnetómetro'}.get(modo, 'GPR y magnetómetro') + ' aerotransportado', f"{pj['sector']}, {pj['ciudad']}", utm, lista(fechas), base)
    an = anexo(cc, salidas, utm, 'elipsoidales (WGS84)', ([('Permitividad GPR', f"ε = {f2(cfg['epsilon'], 1)} (velocidad {f2(res['v'], 3)} m/ns).")] if gpr else []))
    tabs = []
    for f in FD:
        q = [a for a in A if a['sensor'] == f['tag']]
        if f['tipo'] == 'gpr': tabs.append(dict(tit=f"Anomalías GPR {f['mhz']} MHz – {f['fecha']}", cab=['ID', 'NORTE', 'ESTE', 'COTA TERRENO', 'PROF. (m)', 'LÍNEA'], filas=[[a['id'], f"{a['N']:.3f}", f"{a['E']:.3f}", fmt(a['cota_t']), fmt(a['z']), f"L{a['line']}"] for a in q], W=[1300, 1800, 1700, 1400, 1200, 1000]))
        else: tabs.append(dict(tit=f"Anomalías magnetómetro – {f['fecha']}", cab=['ID', 'NORTE', 'ESTE', 'COTA TERRENO', 'PROF. (m)', 'nT p-p'], filas=[[a['id'], f"{a['N']:.3f}", f"{a['E']:.3f}", fmt(a['cota_t']), fmt(a['z']) if np.isfinite(a['z']) else 'n.d.', f"{a['pp']:.0f}"] for a in q], W=[1300, 1800, 1700, 1400, 1200, 1000]))
    an['texto_tablas'] = ['Se incluye además el detalle de las anomalías detectadas en cada campaña, antes de su integración.'] if tabs else []
    an['tablas'] = tabs; an['dxf'] = dx
    C['anexo'] = an
    return C


def generar_dron(res, F, out, salidas, log=print):
    """Usa la plantilla y el motor de Word del informe técnico de dron (portada, glosario, índice, encabezado)."""
    from trqigeo import report
    cfg = res['cfg']; pj = cfg['proyecto']; cc = cfg_cliente(cfg); modo = res.get('modo', 'mixto')
    sen = {'mag': 'MAGNETÓMETRO', 'gpr': 'GPR'}.get(modo, 'GPR Y MAGNETÓMETRO')
    pj2 = dict(pj, titulo=cc.get('titulo') or f"INFORME ENTREGA CLIENTE – PROSPECCIÓN GEOFÍSICA CON {sen} AEROTRANSPORTADO",
               encabezado=cc.get('encabezado') or f'INFORME ENTREGA CLIENTE {sen}', codigo=cc.get('codigo') or pj.get('codigo', ''))
    res2 = dict(res, cfg=dict(cfg, proyecto=pj2))
    C = desde_dron(res, F, salidas)
    cont = lambda D, r, F_: escribir(Dron(D), C)
    G = [] if cc.get('glosario_plantilla') else glosario_dron(modo)
    p, entries = report.build(res2, F, out, contenido=cont, glosario=G)
    pages = report.toc_pages(p, entries)
    if pages: report.build(res2, F, out, pages, contenido=cont, glosario=G)
    return [out] + ([C['_lamina']] if C.get('_lamina') else [])
