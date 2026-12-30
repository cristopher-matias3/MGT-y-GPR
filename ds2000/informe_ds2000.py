#!/usr/bin/env python3
"""Informe tecnico de prospeccion con georradar terrestre Leica DS2000 (formato base: Ruta Minera Km 42, 11-11-2026).

Uso: python3 informe_ds2000.py config.json carpeta_salida
Genera: informe Word, DXF (planta + perfiles), PDF resumen de imagenes, CSV de anomalias, CSV de replanteo, KML, ZIP y figuras.
Formato del config y de los puntos: ver references/ds2000.md y ejemplo_km42/.
"""
import csv, json, math, os, re, shutil, subprocess, sys, tempfile, unicodedata, zipfile
import numpy as np
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.tri as mtri
from matplotlib.path import Path
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH as AL, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import salidas_ds2000

AQUI = os.path.dirname(os.path.abspath(__file__))
VERDE, AMARILLO, GRIS = '4A5312', 'FFC519', 'E8E8E8'
DEF = {'datum': 'SIRGAS-CHILE 2021', 'zona': '19 Sur', 'precision_cm': '10 – 20', 'fotos': [], 'radargramas': [],
       'grilla': None, 'superficiales': [], 'trazados': {}, 'introduccion': [], 'sector_interes': '', 'equidistancia': 0.25,
       'conclusiones_extra': [], 'metodologia_extra': [], 'demarcacion': '', 'recomendar_topografia': True,
       'direcciones_grilla': 2, 'velocidad_m_ns': None, 'cota_tipo': None, 'vista_3d': [35, -60], 'epsg': None, 'replanteo': None}


def sin_tildes(s): return unicodedata.normalize('NFD', str(s)).encode('ascii', 'ignore').decode()
def co(v, d=2): return f'{v:.{d}f}'.replace('.', ',')
def ent(v): return f'{v:,.0f}'.replace(',', '.')
NUM = ['cero', 'una', 'dos', 'tres', 'cuatro', 'cinco', 'seis', 'siete', 'ocho', 'nueve', 'diez']
def num(n, masc=False): return ('un' if masc and n == 1 else NUM[n]) if n < len(NUM) else str(n)
def lista(v): return v[0] if len(v) == 1 else ', '.join(v[:-1]) + ' y ' + v[-1]
def rango(v): return f'de {co(v[0])} m' if min(v) == max(v) else f'entre {co(min(v))} y {co(max(v))} m'


# ------------------------------------------------------------------ datos
def leer_puntos(p):
    """CSV con encabezado: PUNTO,NORTE,ESTE,COTA,DESCRIPTOR,PROF (PROF vacia en perimetro y terreno)."""
    txt = open(p, encoding='utf-8-sig').read(); sep = max(',;\t', key=txt.split('\n')[0].count); R = []
    for r in csv.DictReader(txt.splitlines(), delimiter=sep):
        r = {sin_tildes(k).strip().upper(): (v or '').strip() for k, v in r.items() if k}
        f = lambda k: float(r[k].replace(',', '.')) if r.get(k) else None
        d = sin_tildes(r['DESCRIPTOR']).upper()
        t = 'per' if d.startswith('PERIM') else 'ano' if d.startswith('ANOM') else 'tn' if d in ('TN', 'TERRENO', 'TERRENO NATURAL') else 'lin'
        if t in ('lin', 'ano') and f('PROF') is None: raise SystemExit(f"Falta la profundidad del punto {r['PUNTO']} ({r['DESCRIPTOR']})")
        R.append(dict(id=r['PUNTO'], N=f('NORTE'), E=f('ESTE'), Z=f('COTA'), desc=r['DESCRIPTOR'], prof=f('PROF'), tipo=t, confianza=r.get('CONFIANZA'), tipo_probable=r.get('TIPO_PROBABLE'), motivo=r.get('MOTIVO_CONFIANZA'), detalle=r.get('DETALLE')))
    return R


def analizar(cfg, R):
    A = {'avisos': []}; av = A['avisos'].append
    salidas_ds2000.epsg(cfg)
    A['per'] = [r for r in R if r['tipo'] == 'per']; A['ano'] = [r for r in R if r['tipo'] == 'ano']
    if len(A['per']) < 3: raise SystemExit('Se necesitan al menos 3 vertices de perimetro')
    P = np.array([(r['E'], r['N']) for r in A['per']]); Q = np.roll(P, -1, 0); O = P.mean(0)
    A['area'] = abs(np.sum((P[:, 0]-O[0])*(Q[:, 1]-O[1]) - (Q[:, 0]-O[0])*(P[:, 1]-O[1]))) / 2
    poly = Path(P); A['lin'] = {}
    for r in R:
        r['dentro'] = bool(poly.contains_point((r['E'], r['N']), radius=1e-6) or poly.contains_point((r['E'], r['N']), radius=-1e-6))
        if r['prof'] is not None:
            r['Zc'] = r['Z'] - r['prof']
            if not 0 < r['prof'] <= 4: av(f"{r['id']}: profundidad {r['prof']} m fuera de lo habitual para el DS2000; revisar")
        if r['tipo'] == 'lin': A['lin'].setdefault(r['desc'], []).append(r)
    for d, L in A['lin'].items():
        q = np.array([(r['E'], r['N']) for r in L]); m = q.mean(0); v = np.linalg.svd(q - m)[2][0] if len(L) > 1 else np.array([1., 0])
        L.sort(key=lambda r: (r['E']-m[0])*v[0] + (r['N']-m[1])*v[1])
        if (L[0]['E'], L[0]['N']) > (L[-1]['E'], L[-1]['N']): L.reverse()     # de oeste a este
        s = 0
        for i, r in enumerate(L):
            if i: s += math.hypot(r['E']-L[i-1]['E'], r['N']-L[i-1]['N'])
            r['s'] = s
        az = math.degrees(math.atan2(v[0], v[1])) % 180
        dv = np.abs((q-m) @ np.array([v[1], -v[0]])); c = cfg['trazados'].get(d, {})
        c = {'nombre': d.capitalize(), 'color': '#0000ff', 'etiqueta': d, 'articulo': '', **c}
        L_in = [r for r in L if r['dentro']]
        A.setdefault('tz', {})[d] = dict(c, m=m, v=v, az=az, L=L, dentro=L_in, desv=dv.max())
        if len(L) < 3: av(f'{d}: solo {len(L)} punto(s); es poco para afirmar un trazado continuo')
        if dv.max() > 1: av(f'{d}: un punto se aparta {dv.max():.2f} m de la recta; revisar si hay quiebre o punto mal asignado')
        if len(L_in) < len(L): av(f"{d}: fuera del perimetro quedan {', '.join(r['id'] for r in L if not r['dentro'])} (se informan aparte en las conclusiones)")
    f = [r['id'] for r in A['ano'] if not r['dentro']]
    if f: av('Anomalias fuera del perimetro: ' + ', '.join(f))
    if not cfg['cota_tipo']: av('No se indico si las cotas son elipsoidales u ortometricas (cota_tipo): confirmar con el usuario')
    if not cfg['velocidad_m_ns']: av('No se indico la velocidad de onda usada en el equipo (velocidad_m_ns): confirmar')
    for k in ('grilla', 'radargramas', 'fotos'):
        if not cfg[k]: av(f'Faltan imagenes: {k}')
    return A


def rumbo(az):
    return ['norte–sur', 'noreste–suroeste', 'este–oeste', 'noroeste–sureste'][int(((az + 22.5) % 180) // 45)]


def paralelos(A):
    T = list(A.get('tz', {}).values())
    if len(T) != 2 or min(len(t['L']) for t in T) < 2: return None
    d = abs(T[0]['az'] - T[1]['az']); d = min(d, 180 - d)
    if d > 10: return None
    v = T[0]['v']; w = T[0]['m'] - T[1]['m']
    return abs(w @ np.array([v[1], -v[0]]))


# ------------------------------------------------------------------ figuras
def curvas(ax, R, A, cfg, z3=None, lab=True):
    pts = [r for r in R if r['Z'] is not None]
    if len(pts) < 4: return
    E0, N0 = A['org']; x = np.array([r['E']-E0 for r in pts]); y = np.array([r['N']-N0 for r in pts]); z = np.array([r['Z'] for r in pts])
    tri = mtri.Triangulation(x, y); eq = cfg['equidistancia']
    lv = np.arange(math.floor(z.min()/eq)*eq, z.max()+eq, eq)
    P = Path([(r['E']-E0, r['N']-N0) for r in A['per']] + [(A['per'][0]['E']-E0, A['per'][0]['N']-N0)], closed=True)
    f, a = plt.subplots(); cs = a.tricontour(tri, z, lv); segs = [(l, s) for l, S in zip(cs.levels, cs.allsegs) for s in S]; plt.close(f)
    for l, s in segs:
        q = []
        for a0, b0 in zip(s[:-1], s[1:]):      # densifica y recorta al perimetro
            n = max(2, int(np.hypot(*(b0-a0))/.1)); q.append(np.linspace(a0, b0, n))
        if not q: continue
        q = np.vstack(q); ok = P.contains_points(q); cor = np.split(np.arange(len(q)), np.where(np.diff(ok.astype(int)))[0]+1)
        for c in cor:
            if not ok[c[0]] or len(c) < 5: continue
            g = q[c]
            if z3: ax.plot(g[:, 0], g[:, 1], np.full(len(g), l), color='#ff7f00', lw=.9)
            else:
                ax.plot(g[:, 0], g[:, 1], color='#ff7f00', lw=.8, zorder=1)
                if lab and np.hypot(*np.diff(g, axis=0).T).sum() > 8:
                    k = len(g)//2; ax.text(*g[k], f'{l:.2f}', fontsize=5.5, color='#cc6600', ha='center', va='center', bbox=dict(fc='w', ec='none', pad=.4), zorder=1)


def etiqueta_lin(ax, t, E0, N0, lim):
    L = t['L']; den = []
    for a, b in zip(L[:-1], L[1:]):           # parte de cada tramo visible en el plano
        q = [(a['E']+k*(b['E']-a['E']), a['N']+k*(b['N']-a['N'])) for k in np.linspace(0, 1, 60)]; q = [x for x in q if lim[0] < x[0]-E0 < lim[1] and lim[2] < x[1]-N0 < lim[3]]
        if len(q) > 1: den.append(({'E': q[0][0], 'N': q[0][1]}, {'E': q[-1][0], 'N': q[-1][1]}))
    if not den: return
    a, b = max(den, key=lambda g: math.hypot(g[1]['E']-g[0]['E'], g[1]['N']-g[0]['N']))
    an = math.degrees(math.atan2(b['N']-a['N'], b['E']-a['E'])); an = (an+90) % 180 - 90
    n = np.array([math.sin(math.radians(an)), -math.cos(math.radians(an))])
    ax.annotate(t['etiqueta'], ((a['E']+b['E'])/2-E0, (a['N']+b['N'])/2-N0), xytext=n*8, textcoords='offset points', rotation=an, rotation_mode='anchor', ha='center', va='center', fontsize=7, weight='bold')


def fig_plano(R, A, cfg, out):
    E0, N0 = A['org']; fig, ax = plt.subplots(figsize=(7.4, 7)); curvas(ax, R, A, cfg)
    p = A['per'] + A['per'][:1]; ax.plot([r['E']-E0 for r in p], [r['N']-N0 for r in p], '--', color='#4c9900', lw=1.2)
    V = A['per'] + A['ano'] + ([r for r in R if r['tipo'] == 'lin'] if cfg.get('plano_completo') else [])   # encuadre: perimetro + margen
    ve, vn = [r['E']-E0 for r in V], [r['N']-N0 for r in V]; mg = .14*max(max(ve)-min(ve), max(vn)-min(vn)); lim = (min(ve)-mg, max(ve)+mg, min(vn)-mg*.6, max(vn)+mg)
    for s in cfg['superficiales']:
        q = np.array(s['puntos'], float); ax.plot(q[:, 0]-E0, q[:, 1]-N0, color=s.get('color', 'k'), lw=1.2)
        if s.get('nombre'):
            a, b = q[-2][:2], q[-1][:2]; an = (math.degrees(math.atan2(b[1]-a[1], b[0]-a[0]))+90) % 180-90
            ax.annotate(s['nombre'], (a+b)/2-[E0, N0], xytext=(-7, -5), textcoords='offset points', rotation=an, rotation_mode='anchor', ha='center', va='center', fontsize=6.5, weight='bold')
    for t in A.get('tz', {}).values():
        L = t['L']; ax.plot([r['E']-E0 for r in L], [r['N']-N0 for r in L], color=t['color'], lw=1.2, zorder=3); etiqueta_lin(ax, t, E0, N0, lim)
        prev = None
        for r in L:
            ax.plot(r['E']-E0, r['N']-N0, 'x', color='r', ms=5, mew=.9, zorder=4); sg = 1
            if prev and r['s']-prev[0] < 4: sg = -prev[1]
            ax.annotate(f"{r['prof']:.2f} m", (r['E']-E0, r['N']-N0), xytext=(6*sg, 6*sg), textcoords='offset points', ha='left' if sg > 0 else 'right', va='center', fontsize=6, color=t['color'], weight='bold', zorder=5, annotation_clip=True); prev = (r['s'], sg)
    for r in A['ano']:
        ax.plot(r['E']-E0, r['N']-N0, 'o', color='r', ms=4, zorder=4); ax.annotate(f"{r['id']}  {r['prof']:.2f} m", (r['E']-E0, r['N']-N0), xytext=(-5, 0), textcoords='offset points', ha='right', va='center', fontsize=6.5, color='r', weight='bold')
    ax.set_aspect('equal'); ax.set_xlim(*lim[:2]); ax.set_ylim(*lim[2:]); A['lim'] = lim; ax.grid(color='#d9d9d9', lw=.6); ax.set_axisbelow(True)
    loc = matplotlib.ticker.MultipleLocator
    x0, x1 = ax.get_xlim(); y0, y1 = ax.get_ylim(); st = next(s for s in (5, 10, 20, 50, 100, 200, 500) if max(x1-x0, y1-y0)/s <= 12)
    e = np.arange(math.ceil((x0+E0)/st)*st, x1+E0, st); n = np.arange(math.ceil((y0+N0)/st)*st, y1+N0, st)
    ax.set_xticks(e-E0, [f'E {ent(v)}' for v in e], rotation=90, fontsize=6.5, color='#555'); ax.set_yticks(n-N0, [f'N {ent(v)}' for v in n], fontsize=6.5, color='#555')
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.tick_params(length=0); [s.set_visible(False) for s in ax.spines.values()]
    ax.text(.97, .995, 'N', transform=ax.transAxes, ha='center', va='bottom', fontsize=9, weight='bold')
    ax.annotate('', (.97, .985), (.97, .915), xycoords='axes fraction', arrowprops=dict(arrowstyle='-|>', color='k'))
    fig.tight_layout(); fig.savefig(out, dpi=300); plt.close(fig)


def fig_perfil(t, out):
    L = t['L']; s = [r['s'] for r in L]; z = [r['Z'] for r in L]; c = [r['Zc'] for r in L]; lo = math.floor((min(c)-.45)*2)/2; hi = math.ceil((max(z)+.35)*2)/2
    W = max(s[-1], 10); an = 7.2; k = an*.80/W                                # pulgadas por metro horizontal
    al = min(max((hi-lo)*10*k, 1.4), 5); fig = plt.figure(figsize=(an, al+.95)); ax = fig.add_axes([.07, .42/(al+.95), .80, al/(al+.95)])
    ax.set_xlim(0, W); ax.set_ylim(lo, hi); ex = (al/(hi-lo))/k; A_ = round(ex)
    ax.plot(s, z, color='#ff7f00', lw=1.2); ax.plot(s, c, color='#0000ff', lw=1.2); ax.plot(s, c, 'x', color='r', ms=5, mew=.9)
    ux = -1e9
    for r in L:
        x = r['s']; tx = max(x, ux + W*.021); ux = tx
        ax.plot([x, x], [r['Zc'], r['Z']], color='#aaa', lw=.5); h = (hi-lo)
        ax.text(tx, r['Z']+.03*h, f"{r['id']}  {r['Z']:.2f}", rotation=90, ha='center', va='bottom', fontsize=5.8, color='#cc6600'); ax.text(tx, r['Zc']-.04*h, f"{r['prof']:.2f} m", rotation=90, ha='center', va='top', fontsize=5.8, weight='bold')
    ax.text(1.01, (z[-1]-lo)/(hi-lo), 'TERRENO NATURAL', transform=ax.transAxes, fontsize=6, color='#cc6600', va='center'); ax.text(1.01, (c[-1]-lo)/(hi-lo), 'CLAVE', transform=ax.transAxes, fontsize=6, color='#0000ff', va='center')
    fig.text(.07, 1-.17/(al+.95), f"PERFIL LONGITUDINAL – {t['etiqueta']}", fontsize=9, weight='bold', va='center'); fig.text(.07, 1-.36/(al+.95), f'EXAGERACIÓN VERTICAL ×{A_} – PROFUNDIDAD A LA CLAVE', fontsize=6, weight='bold', va='center')
    ax.grid(color='#ddd', lw=.5); ax.tick_params(labelsize=6, length=0, colors='#555'); ax.set_xlabel('DISTANCIA (m)', fontsize=6, color='#555'); ax.set_yticks(np.arange(lo, hi+.01, .5)); ax.yaxis.set_major_formatter('{x:.2f}'); [q.set_visible(False) for q in ax.spines.values()]
    fig.savefig(out, dpi=300); plt.close(fig); return A_


def fig_3d(R, A, cfg, out):
    E0, N0 = A['org']; fig = plt.figure(figsize=(9, 7)); ax = fig.add_subplot(projection='3d', proj_type='ortho', computed_zorder=False); curvas(ax, R, A, cfg, z3=True)
    p = A['per'] + A['per'][:1]; ax.plot([r['E']-E0 for r in p], [r['N']-N0 for r in p], [r['Z'] for r in p], '--', color='#4c9900', lw=1.5)
    for s in cfg['superficiales']:
        q = np.array(s['puntos'], float)
        if q.shape[1] > 2: ax.plot(q[:, 0]-E0, q[:, 1]-N0, q[:, 2], color=s.get('color', 'k'), lw=2); ax.text(*(q[-1]-[E0, N0, 0]), s.get('nombre', ''), fontsize=7, weight='bold')
    for t in A.get('tz', {}).values():
        L = t['L']; q = np.array([[(1-k)*a[c]+k*b[c] for c in ('E', 'N', 'Zc')] for a, b in zip(L[:-1], L[1:]) for k in np.linspace(0, 1, 80)] or [[L[0][c] for c in ('E', 'N', 'Zc')]]) - [E0, N0, 0]
        l = A['lim']; q[~((q[:, 0] > l[0]) & (q[:, 0] < l[1]) & (q[:, 1] > l[2]) & (q[:, 1] < l[3]))] = np.nan; v = q[~np.isnan(q[:, 0])]      # mismo encuadre que el plano
        if len(v): ax.plot(q[:, 0], q[:, 1], q[:, 2], color=t['color'], lw=5, solid_capstyle='round'); ax.text(v[0][0], v[0][1], v[0][2]+2, t['etiqueta'], fontsize=7, weight='bold', ha='center')
    for r in A['ano']: ax.plot([r['E']-E0]*2, [r['N']-N0]*2, [r['Z'], r['Zc']], color='r', lw=.7); ax.scatter(r['E']-E0, r['N']-N0, r['Zc'], color='r', s=16); ax.text(r['E']-E0, r['N']-N0, r['Z']+.4, r['id'], fontsize=6, color='r')
    ax.set_box_aspect([b-a for a, b in (ax.get_xlim(), ax.get_ylim(), ax.get_zlim())], zoom=1.4); ax.view_init(*cfg['vista_3d']); ax.set_axis_off()
    fig.savefig(out, dpi=300); plt.close(fig)
    from PIL import Image, ImageOps
    im = Image.open(out).convert('RGB'); bb = ImageOps.invert(im).getbbox(); im.crop((bb[0]-20, bb[1]-20, bb[2]+20, bb[3]+20)).save(out)


# ------------------------------------------------------------------ Word
class Inf:
    """Parte de assets/plantilla_ds2000.docx: portada, encabezado, pie y estilos del informe original del Km 42."""
    def __init__(s, p):
        s.d = Document(f'{AQUI}/assets/plantilla_ds2000.docx'); s.nf = s.nt = 0; s.n = [0, 0]; s.toc = []
        def pon(q, t): q.runs[0].text = t; [setattr(x, 'text', '') for x in q.runs[1:]]
        for q in s.d.paragraphs:
            if q.text.strip() == 'SECTOR': pon(q, p['sector'])
        for f, v in zip(s.d.tables[0].rows, (p.get('activo', 'Prospección ' + p['sector']), p['solicitante'], p['fecha'], p['personal'])): pon(f.cells[1].paragraphs[0], v)
        if p.get('encabezado'):
            for q in s.d.sections[0].header._element.iter(qn('w:p')):
                T = list(q.iter(qn('w:t')))
                if ''.join(x.text or '' for x in T).startswith('INFORME TÉCNICO') and not any(True for _ in q.iter(qn('w:txbxContent'))): T[0].text = p['encabezado']; [setattr(x, 'text', '') for x in T[1:]]
    @staticmethod
    def fmt(p, al=None, li=1.15, an=None, de=None, iz=None):
        f = p.paragraph_format; p.alignment = al
        if li: f.line_spacing = li
        if an is not None: f.space_before = Pt(an)
        if de is not None: f.space_after = Pt(de)
        if iz: f.left_indent = Cm(iz)
        return p
    def H(s, t, l=1, salto=False):
        if l == 1: s.n = [s.n[0]+1, 0]; t = f'{s.n[0]}. {t}'
        else: s.n[1] += 1; t = f'{s.n[0]}.{s.n[1]} {t}'
        p = s.d.add_paragraph(style='Heading %d' % l); p.paragraph_format.page_break_before = salto; s.toc.append((l, t)); q = p.add_run(t)
        if l == 1: s.fmt(p, None, None, 16, 6); q.font.color.rgb = RGBColor.from_string(VERDE)
        else: s.fmt(p, None, None, None, 5); q.bold = True; q.font.size = Pt(11)
    def P(s, t, al=AL.JUSTIFY): return s.fmt(s.d.add_paragraph(t), al, de=6)
    def B(s, t, ter=None):
        p = s.fmt(s.d.add_paragraph(), AL.JUSTIFY, de=4, iz=.64); q = p.add_run('▪  ' + (ter + ':' if ter else '')); q.bold = True; q.font.color.rgb = RGBColor.from_string(VERDE); p.add_run((' ' if ter else '') + t)
    def cap(s, t, ilus=True):
        if ilus: s.nf += 1; t = f'Ilustración {s.nf}. {t}'
        p = s.fmt(s.d.add_paragraph(), AL.CENTER, 1.15 if ilus else None, None if ilus else 3, 10 if ilus else 6); s.pie(p, t)
    @staticmethod
    def pie(p, t): r = p.add_run(t); r.italic = True; r.font.size = Pt(8); r.font.color.rgb = RGBColor(0x59, 0x59, 0x59)
    def img(s, f, w, hm=15.5, par=None):
        from PIL import Image
        a, b = Image.open(f).size; w = min(w, hm*a/b); p = par or s.d.add_paragraph(); s.fmt(p, AL.CENTER, None, 6, 3); p.paragraph_format.keep_with_next = True; p.add_run().add_picture(f, width=Cm(w))
    def base(s, n, W, borde):
        """Tabla centrada de ancho fijo con los bordes del original."""
        t = s.d.add_table(rows=n, cols=len(W)); t.alignment = WD_TABLE_ALIGNMENT.CENTER; t.autofit = False; b = OxmlElement('w:tblBorders')
        for l in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
            e = OxmlElement('w:'+l); [e.set(qn('w:'+k), v) for k, v in ((('val', 'single'), ('sz', '4'), ('space', '0'), ('color', borde)) if borde else (('val', 'nil'),))]; b.append(e)
        t._tbl.tblPr.find(qn('w:tblLayout')).addprevious(b)
        for g, w in zip(t._tbl.tblGrid.findall(qn('w:gridCol')), W): g.set(qn('w:w'), str(w))
        return t
    def rejilla(s, L, hm):
        """Pares de imagenes con pie propio."""
        t = s.base(0, [4400, 4400], None)
        for i in range(0, len(L), 2):
            f = t.add_row(); f._tr.get_or_add_trPr().append(OxmlElement('w:cantSplit')); c = f.cells
            if i+1 == len(L): c = [c[0].merge(c[1])]
            for q, x in zip(c, L[i:i+2]):
                s.img(x['archivo'], 7.37, hm, q.paragraphs[0]); q.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.BOTTOM; p = s.fmt(q.add_paragraph(), AL.CENTER, None, None, 4); p.paragraph_format.keep_with_next = True; s.pie(p, x['pie'])
    def celda(s, c, t, fill=None, blanco=False, sz=8.5, b=False):
        p = s.fmt(c.paragraphs[0], AL.CENTER, None, None, 0); r = p.add_run(str(t)); r.font.size = Pt(sz); r.bold = b or None; c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER; va = c._tc.get_or_add_tcPr().find(qn('w:vAlign'))
        if blanco: r.font.color.rgb = RGBColor(255, 255, 255); r.bold = True
        if fill: e = OxmlElement('w:shd'); [e.set(qn('w:'+k), v) for k, v in (('val', 'clear'), ('color', 'auto'), ('fill', fill))]; va.addprevious(e)
        m = OxmlElement('w:tcMar')
        for l, w in (('top', 50), ('left', 80), ('bottom', 50), ('right', 80)): e = OxmlElement('w:'+l); e.set(qn('w:w'), str(w)); e.set(qn('w:type'), 'dxa'); m.append(e)
        va.addprevious(m)
    def tabla(s, tit, cab, filas, W):
        s.nt += 1; t = s.base(2, W, 'A6A6A6')
        for f in filas: t.add_row()
        for k, r in enumerate(t.rows):
            pr = r._tr.get_or_add_trPr(); pr.append(OxmlElement('w:cantSplit'))
            if k < 2: pr.append(OxmlElement('w:tblHeader'))
            C = list(r.cells); [setattr(c, 'width', Cm(w/567)) for c, w in zip(C, W)]
            if k == 0: s.celda(C[0].merge(C[-1]), f'TABLA {s.nt} · {tit}', VERDE, True, 9)
            else: [s.celda(c, v, VERDE if k == 1 else GRIS if k % 2 else None, k == 1, b=(n == 0)) for n, (c, v) in enumerate(zip(C, cab if k == 1 else filas[k-2]))]
            if len(t.rows) <= 26: [setattr(q.paragraph_format, 'keep_with_next', True) for c in r.cells for q in c.paragraphs]


def componer(R, A, cfg, F, out, pag):
    p = cfg['proyecto']; I = Inf(p); d = I.d; dz = f"{cfg['datum']}, Zona {cfg['zona']}"; pr = f"±{cfg['precision_cm']} cm"
    T = list(A.get('tz', {}).values()); ano = A['ano']; prec = f'Precisión estimada en profundidad {pr}.'; area = f"{ent(round(A['area'], -2 if A['area'] >= 1000 else -1 if A['area'] >= 100 else 0))} m²"
    q = d.add_paragraph(); q.paragraph_format.page_break_before = True; q.paragraph_format.space_after = Pt(10); r = q.add_run('ÍNDICE'); r.font.size = Pt(16); r.font.name = 'Cairo ExtraBold'; r.font.color.rgb = RGBColor.from_string(VERDE); marca = q
    # 1
    I.H('GLOSARIO', salto=True)
    G = [('GPR (Ground Penetrating Radar / Georradar)', 'Instrumento geofísico que utiliza ondas electromagnéticas para detectar estructuras subterráneas sin necesidad de excavación.'),
         ('Georradar Leica DS-2000', 'Equipo de prospección GPR terrestre, montado sobre carro de desplazamiento manual, empleado en el levantamiento descrito en este informe.'),
         ('Grilla de prospección', 'Conjunto de pasadas ' + ('paralelas y perpendiculares' if cfg['direcciones_grilla'] > 1 else 'paralelas') + ' realizadas con el georradar sobre el área de interés, que permite cubrir la superficie de forma sistemática.'),
         ('UTM (Universal Transverse Mercator)', 'Sistema de coordenadas cartográficas que divide la superficie terrestre en zonas para representar posiciones con precisión.'),
         ('Radargrama', 'Imagen generada por el GPR que muestra las reflexiones de las ondas electromagnéticas en el subsuelo.'),
         ('Hipérbola (en radargrama)', 'Forma característica de las reflexiones en los registros GPR que evidencian tuberías, otras estructuras lineales u objetos puntuales enterrados.')]
    if T: G.append(('Clave (top) de la cañería', 'Parte superior de la tubería. Corresponde a la reflexión registrada por el georradar y es el punto hasta donde se mide la profundidad informada.'))
    G += [('Anomalía', 'Señal detectada en los registros GPR que indica la posible presencia de infraestructura subterránea o elementos enterrados.'),
          ('Prospección Geofísica No Invasiva', 'Método de exploración del subsuelo que no requiere excavaciones ni perforaciones. Permite identificar anomalías, estructuras o elementos enterrados sin alterar físicamente el terreno, siendo ideal para estudios preventivos o de infraestructura.'),
          ('Replanteo', 'Marcado en terreno de las anomalías detectadas para su verificación física.'),
          ('Cota', 'Valor altimétrico asociado a cada punto medido, que indica la elevación sobre el nivel de referencia.' + (f" En este informe corresponde a cota {cfg['cota_tipo']}." if cfg['cota_tipo'] else '')),
          (f'Precisión {pr}', 'Margen de variación estimado en la profundidad de las anomalías detectadas, según el procesamiento de los registros GPR.')]
    for a, b in G: I.B(b, a)
    # 2-3
    I.H('INTRODUCCIÓN', salto=True)
    for x in cfg['introduccion'] or [f"En el presente informe se expone la metodología de trabajo aplicada en la prospección geofísica de un perímetro ubicado en {p['sector']}, con un área aproximada de {area}."]: I.P(x.replace('{area}', area))
    I.P('Los resultados obtenidos permiten evidenciar la importancia de no descartar las señales registradas, dado que su análisis resulta fundamental para mantener un enfoque preventivo y reducir el riesgo de daños durante futuras intervenciones.')
    I.H('OBJETIVO')
    for x in cfg.get('objetivos') or ['Documentar el procedimiento de prospección realizado en el área definida.', 'Determinar la ubicación en planta y la profundidad de las ' + ('cañerías enterradas' if T else 'estructuras enterradas') + ' presentes en el área.', 'Analizar las señales registradas con el fin de identificar posibles anomalías relevantes.', 'Contribuir a la prevención de riesgos asociados a futuras actividades de intervención en el sector.']: I.B(x)
    I.H('SECTOR DE INTERÉS Y EQUIPO UTILIZADO', 2)
    I.P(f"{cfg['sector_interes'] or 'El sector de interés corresponde al perímetro señalado en ' + p['sector'] + '.'} Para la prospección se empleó un georradar terrestre Leica DS-2000." + (f" La conversión de tiempo a profundidad se realizó con una velocidad de onda de {co(cfg['velocidad_m_ns'])} m/ns." if cfg['velocidad_m_ns'] else '') + f' Las coordenadas se encuentran referidas al sistema UTM, Datum {dz}.')
    # 4
    I.H('METODOLOGÍA DE TRABAJOS REALIZADOS', salto=True); I.P('El levantamiento geofísico de carácter no destructivo del sector se ejecutó de la siguiente manera:')
    M = [f'Se establecieron los vértices del área de estudio (ver Tabla 1), en coordenadas {dz}, con el objetivo de definir el cuadro a prospectar.',
         'Se recorrió el área con el georradar Leica DS-2000 mediante una grilla de pasadas paralelas' + (' en dos direcciones' if cfg['direcciones_grilla'] > 1 else '') + ', registrando en cada pasada los radargramas del subsuelo.']
    if cfg['demarcacion']: M.append(cfg['demarcacion'])
    M.append('Se realizó el levantamiento topográfico de los puntos ' + ('demarcados' if cfg['demarcacion'] else 'detectados') + ', registrando sus coordenadas y la cota del terreno natural. Con esta información se elaboraron ' + ('el plano de prospección, los perfiles longitudinales y la modelación 3D.' if F['perf'] else 'el plano de prospección y la modelación 3D.'))
    for x in M + cfg['metodologia_extra']: I.B(x)
    I.P(f'La tabla siguiente presenta las coordenadas de los vértices que definen el perímetro de interés, en sistema {cfg["datum"]} UTM Zona {cfg["zona"]}, junto con la cota del terreno natural en cada vértice. Estos puntos delimitan el área prospectada, de aproximadamente {area}, sobre la cual se desarrolló la grilla de pasadas con el georradar.').paragraph_format.keep_with_next = True
    sis = f"({cfg['datum']}, UTM {cfg['zona']})".upper()
    I.tabla('COORDENADAS DE LOS VÉRTICES DEL PERÍMETRO DE INTERÉS ' + sis, ['N°', 'NORTE', 'ESTE', 'COTA', 'DESCRIPTOR'], [[r['id'], f"{r['N']:.3f}", f"{r['E']:.3f}", f"{r['Z']:.3f}", 'PERÍMETRO'] for r in A['per']], [788, 2140, 2140, 1577, 2253])
    # 5
    I.H('GRILLA DE PROSPECCIÓN Y RADARGRAMAS', salto=True)
    I.P('La prospección se ejecutó mediante una grilla de pasadas con el Georradar Leica DS-2000, cubriendo el área de interés' + (' en dos direcciones. Este esquema permite registrar las estructuras enterradas desde distintos ángulos y confirmar la continuidad de los trazados detectados.' if cfg['direcciones_grilla'] > 1 else ' en una dirección.'))
    if cfg['grilla']: I.img(cfg['grilla'], 14, 11); I.cap('Grilla de prospección realizada con georradar Leica DS-2000.')
    I.P('La interpretación de los datos se realizó a partir de los radargramas obtenidos en cada pasada. Las estructuras lineales enterradas, como cañerías, se representan como reflejos hiperbólicos; la presencia repetitiva de hipérbolas a lo largo de las pasadas ' + ('confirma la existencia de infraestructura subterránea' if T else 'es indicio de infraestructura subterránea') + ', mientras que su distribución espacial permite estimar su ubicación y profundidad. La profundidad se mide hasta el vértice de la hipérbola, que corresponde a ' + ('la clave (parte superior) de la cañería.' if T else 'la parte superior del elemento.'))
    if cfg['radargramas']: I.rejilla(cfg['radargramas'], 7); I.cap('Radargramas obtenidos con georradar Leica DS-2000, donde se aprecian reflejos hiperbólicos asociados a estructuras enterradas.')
    # 6
    I.H('ANÁLISIS DE LA PROSPECCIÓN'); sub = ['el plano con la ubicación en planta de las ' + ('cañerías y anomalías detectadas' if T and ano else 'cañerías detectadas' if T else 'anomalías detectadas') + ' (6.1)'] + (['los perfiles longitudinales de cada cañería (6.2)'] if F['perf'] else []) + [f"la modelación 3D (6.{3 if F['perf'] else 2})"]
    I.P('En esta sección se presentan los resultados de la prospección: ' + lista(sub) + '.')
    I.H('PLANO DE PROSPECCIÓN', 2); sep = paralelos(A); nom = lambda t: (t['articulo'] + ' ' + t['nombre']).strip(); txt = 'El plano muestra la representación en planta de los resultados.'
    if T:
        rb = {rumbo(t['az']) for t in T if len(t['L']) > 1}; u = len(T) == 1
        tr = f" {'un trazado' if u else num(len(T), True)+' trazados'} de cañería{'' if u else 's'} enterrada{'' if u else 's'}, que cruza{'' if u else 'n'} el área" + (f' en dirección {rb.pop()}' if len(rb) == 1 else '') + (f', en forma paralela y separados aproximadamente {co(sep, 0)} m' if sep else '')
        txt += f" Dentro del perímetro prospectado se identific{'ó' if u else 'aron'}{tr}: {lista([nom(t) for t in T])}."
    else: tr = ''; txt += ' No se identificaron trazados continuos de cañerías.'
    ex = [s['descripcion'] for s in cfg['superficiales'] if s.get('descripcion')] + (['las anomalías puntuales detectadas, cada una con su profundidad'] if ano else [])
    if ex: txt += f" También se representa{'n' if len(ex) > 1 or ex[0].startswith('las') else ''} {lista(ex)}."
    I.P(txt); I.P('Las curvas de nivel se generaron por triangulación de los puntos de terreno natural levantados, sin suavizado, y tienen carácter referencial.' + (' Dado que el georradar registra la reflexión en la clave de la cañería, la posición en planta puede presentar un leve desplazamiento respecto del eje de la tubería.' if T else ''))
    I.img(F['plano'], 16.5, 17); I.cap('Plano de prospección: ' + ('cañerías detectadas con sus profundidades, ' if T else '') + ('anomalías y ' if ano else '') + 'curvas de nivel.')
    if F['perf']:
        I.H('PERFILES LONGITUDINALES', 2); exs = sorted({e for _, _, e in F['perf']})
        I.P(f"Los perfiles muestran, a lo largo de cada trazado, la cota del terreno natural y la cota de la clave de la cañería, obtenida al descontar la profundidad medida en cada punto. Entre puntos medidos la cañería se representa en línea recta. Para facilitar la lectura, la escala vertical se encuentra exagerada {lista([str(e) for e in exs])} veces{'' if len(exs) == 1 else ', según se indica en cada perfil'}, lo que no altera las cotas ni las profundidades rotuladas.").paragraph_format.keep_with_next = True
        for t, f, _ in F['perf']: I.img(f, 17, 9); I.cap(f"Perfil longitudinal {dict(la='de la', el='del').get(t['articulo'], '–')} {t['nombre']}.")
    I.H('MODELACIÓN 3D', 2)
    els = ['las curvas de nivel del terreno natural'] + ([('la cañería enterrada, ubicada' if len(T) == 1 else 'las cañerías enterradas, ubicadas') + ' según las profundidades medidas'] if T else []) + [s['descripcion'] for s in cfg['superficiales'] if s.get('descripcion') and len(s['puntos'][0]) > 2] + (['las anomalías proyectadas a su profundidad'] if ano else [])
    I.P(f'La modelación 3D integra {lista(els)}. Se presenta a escala real, sin exageración vertical.').paragraph_format.keep_with_next = True; I.img(F['3d'], 16.5, 13); I.cap('Modelación 3D de los elementos detectados bajo el terreno natural.')
    if cfg['fotos']: I.H('APOYO FOTOGRÁFICO', salto=True); I.rejilla(cfg['fotos'], 7.2); I.cap('Imágenes de apoyo del sector prospectado.')
    I.H('TABLA DE PROFUNDIDADES Y ANOMALÍAS', salto=True); cab = ['PUNTO', 'NORTE', 'ESTE', 'COTA', 'DESCRIPTOR', 'PROF. (m)']; W = [953, 1695, 1695, 1218, 2172, 1165]
    fila = lambda r: [r['id'], f"{r['N']:.3f}", f"{r['E']:.3f}", f"{r['Z']:.3f}", r['desc'], f"{r['prof']:.2f}"]
    I.P(f"La tabla siguiente presenta las coordenadas de los puntos {'de cañería detectados y de las anomalías' if T and ano else 'de cañería detectados' if T else 'de anomalía'}, en sistema {cfg['datum']} UTM Zona {cfg['zona']}, con la cota del terreno natural y la profundidad medida hasta la {'clave' if T else 'parte superior'}. Esta información permite observar la ubicación espacial de las detecciones y la relación entre la profundidad y el terreno.")
    if T: I.tabla('COORDENADAS, COTA DE TERRENO Y PROFUNDIDAD DE LOS PUNTOS DE CAÑERÍA', cab, [fila(r) for r in R if r['tipo'] == 'lin'], W); I.cap(prec, False)
    if ano: I.tabla('COORDENADAS, COTA DE TERRENO Y PROFUNDIDAD DE LAS ANOMALÍAS', cab, [fila(r) for r in ano], W); I.cap(prec, False)
    # 9
    I.H('CONCLUSIONES', salto=True); x = f"Durante el levantamiento geofísico realizado en el perímetro definido de {p['sector_articulo'] if p.get('sector_articulo') else p['sector']} "
    na = f"{len(ano)} anomalía{'s' if len(ano) > 1 else ''} puntual{'es' if len(ano) > 1 else ''}, con profundidad{'es' if len(ano) > 1 else ''} {rango([r['prof'] for r in ano])}" if ano else ''
    if T:
        x += f"se identific{'ó' if len(T) == 1 else 'aron'}{tr}: " + '; y '.join(f"{nom(t)}, con profundidades a la clave {rango([r['prof'] for r in (t['dentro'] or t['L'])])}" for t in T) + '.'
        fu = [f"{r['id']} ({r['desc']}, {co(r['prof'])} m)" for t in T for r in t['L'] if not r['dentro']]
        if fu: x += f" Los trazados se siguieron además fuera del perímetro en {lista(fu)}."
        if na: x += f' Adicionalmente se registraron {na}.' if len(ano) > 1 else f' Adicionalmente se registró {na}.'
    else: x += f'se registraron {na}.' if na else 'no se registraron anomalías ni trazados de cañerías hasta la profundidad útil del equipo.'
    I.P(x)
    if T or ano:
        I.P(f"Estas señales no deben ser descartadas, ya que su análisis resulta fundamental para prevenir riesgos y evitar daños a la infraestructura existente. Se recomienda ejecutar excavaciones controladas en los sectores de mayor interés, considerando la precisión estimada de {pr} en profundidad" + (' y un posible desplazamiento en planta respecto del eje de las cañerías' if T else '') + ', de modo de verificar físicamente las detecciones.')
    if ano: I.P('Asimismo, se destaca la importancia de considerar todos los puntos identificados durante la prospección, incluyendo aquellas anomalías de naturaleza aún indeterminada, ya que podrían corresponder a infraestructura subterránea no señalizada.')
    for y in cfg['conclusiones_extra']: I.P(y)
    if cfg['recomendar_topografia']: I.P('Finalmente, se recomienda complementar el modelo de terreno con un levantamiento topográfico más denso o una fotogrametría del área, lo que permitirá mejorar la representación del relieve y servir como base confiable para la planificación de futuros trabajos en el sector.')
    # indice: campo TOC con el contenido ya calculado
    ant = marca
    for k, (l, t) in enumerate(I.toc):
        q = d.add_paragraph(); q.paragraph_format.left_indent = Cm(.64*(l-1)); q.paragraph_format.tab_stops.add_tab_stop(Cm(17.6), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS); q.paragraph_format.space_after = Pt(3)
        if k == 0:
            for ty, v in (('begin', None), (None, 'TOC \\o "1-2" \\h \\z \\u'), ('separate', None)):
                r = q.add_run(); e = OxmlElement('w:fldChar' if ty else 'w:instrText'); (e.set(qn('w:fldCharType'), ty) if ty else (e.set(qn('xml:space'), 'preserve'), setattr(e, 'text', f' {v} '))); r._r.append(e)
        r = q.add_run(t); q.add_run(f'\t{pag.get(t, "")}')
        if l == 1: r.bold = True; r.font.color.rgb = RGBColor.from_string(VERDE)
        if k == len(I.toc)-1: e = OxmlElement('w:fldChar'); e.set(qn('w:fldCharType'), 'end'); q.add_run()._r.append(e)
        ant._p.addnext(q._p); ant = q
    d.core_properties.title = f"Informe Técnico Prospección Geofísica con Georradar Leica DS-2000 - {p['sector']}"; d.core_properties.author = 'Torque Ingeniería SpA'
    d.save(out); return [t for _, t in I.toc]


def paginas(docx, tit):
    so = shutil.which('soffice') or shutil.which('libreoffice')
    if not so or not shutil.which('pdftotext'): return {}
    with tempfile.TemporaryDirectory() as t:
        subprocess.run([so, '--headless', '--convert-to', 'pdf', '--outdir', t, docx], capture_output=True, timeout=300)
        pdf = os.path.join(t, os.path.splitext(os.path.basename(docx))[0] + '.pdf')
        if not os.path.exists(pdf): return {}
        T = subprocess.run(['pdftotext', '-layout', pdf, '-'], capture_output=True, text=True).stdout.split('\f')
    nz = lambda s: re.sub(r'\s+', '', s)
    return {x: next((i for i, q in enumerate(T, 1) if i > 2 and any(nz(x) == nz(l) for l in q.split('\n'))), '') for x in tit}


def main():
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    cj, sal = sys.argv[1:]; cfg = {**DEF, **json.load(open(cj, encoding='utf-8'))}; raiz = os.path.dirname(os.path.abspath(cj)); ab = lambda f: f if os.path.isabs(f) else os.path.join(raiz, f)
    for k in ('sector', 'solicitante', 'fecha', 'personal'):
        if not cfg['proyecto'].get(k): raise SystemExit(f'Falta proyecto.{k}')
    cfg['grilla'] = cfg['grilla'] and ab(cfg['grilla'])
    for k in ('fotos', 'radargramas'): cfg[k] = [{**x, 'archivo': ab(x['archivo'])} for x in cfg[k]]
    R = leer_puntos(ab(cfg['puntos'])); A = analizar(cfg, R); A['org'] = (math.floor(min(r['E'] for r in R)), math.floor(min(r['N'] for r in R)))
    os.makedirs(f'{sal}/figuras', exist_ok=True); base = re.sub(r'[^A-Za-z0-9]+', '_', sin_tildes(cfg['proyecto']['sector'])).strip('_'); f = f'{sal}/figuras/'
    F = {'plano': f+'plano.png', '3d': f+'modelo_3d.png', 'perf': []}; fig_plano(R, A, cfg, F['plano']); fig_3d(R, A, cfg, F['3d'])
    for i, t in enumerate(A.get('tz', {}).values(), 1):
        if len(t['L']) > 1: F['perf'].append((t, f+f'perfil_{i}.png', fig_perfil(t, f+f'perfil_{i}.png')))
    fp = cfg.get('figuras_propias') or {}                    # laminas dibujadas en CAD por el usuario
    for k in ('plano', '3d'):
        if fp.get(k): F[k] = ab(fp[k])
    F['perf'] = [(t, ab(fp['perfiles'][t['L'][0]['desc']]), 10) if t['L'][0]['desc'] in fp.get('perfiles', {}) else (t, g, e) for t, g, e in F['perf']]
    out = f'{sal}/Informe_Tecnico_DS2000_{base}.docx'; tit = componer(R, A, cfg, F, out, {}); pg = paginas(out, tit)
    if pg: componer(R, A, cfg, F, out, pg)
    O = salidas_ds2000.todas(R, A, cfg, F, sal, base, out)
    if cfg.get('informe_cliente', True):                    # Informe Entrega Cliente (cliente/informe_cliente.py)
        sys.path.insert(0, os.path.join(os.path.dirname(AQUI), 'cliente')); import informe_cliente as IC
        S = dict(zip(['informe', 'dxf', 'pdf', 'csv', 'rep', 'kml'], O[:6])); oc = f'{sal}/Informe_Entrega_Cliente_DS2000_{base}.docx'
        L = IC.generar_km42(IC.desde_ds2000(R, A, cfg, F, raiz, S), oc, cfg['proyecto'], 'Georradar Leica DS-2000', (cfg.get('cliente') or {}).get('encabezado') or 'INFORME ENTREGA CLIENTE DS-2000',
                        f"Informe Entrega Cliente - Prospección con Georradar Leica DS-2000 - {cfg['proyecto']['sector']}", paginas)
        with zipfile.ZipFile(O[-1], 'a', zipfile.ZIP_DEFLATED) as q: [q.write(x, os.path.basename(x)) for x in L]
        O[1:1] = L
    print('Archivos:', *[os.path.basename(x) for x in O], sep='\n  ')
    print(f"Area {A['area']:.1f} m2 | vertices {len(A['per'])} | anomalias {len(A['ano'])}")
    for t in A.get('tz', {}).values(): print(f"  {t['etiqueta']}: {len(t['L'])} puntos ({len(t['dentro'])} dentro), azimut {t['az']:.1f}, largo {t['L'][-1]['s']:.1f} m, desvio max {t['desv']:.2f} m")
    if paralelos(A): print(f'  separacion entre trazados {paralelos(A):.2f} m')
    for a in A['avisos']: print('AVISO:', a)


if __name__ == '__main__': main()
