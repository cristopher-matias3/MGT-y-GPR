"""Entregables del flujo DS2000, con los mismos nombres y convenciones que el flujo de dron (trqigeo/outputs.py)."""
import csv, math, os, re, unicodedata, zipfile
from html import escape
import numpy as np
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages


def asc(s): return unicodedata.normalize('NFKD', str(s)).encode('ascii', 'ignore').decode()
def limpio(s): return ' '.join(''.join(c if c.isalnum() or c in ' -_.+/' else ' ' for c in asc(s)).upper().split())
def trazos(A): return list(A.get('tz', {}).values())
def err(cfg): return max(float(x) for x in re.findall(r'\d+', cfg['precision_cm']))/100


def epsg(cfg):
    if cfg.get('epsg'): return int(cfg['epsg'])
    m = re.match(r'\s*(\d+)\s*(\w)', cfg['zona']); d = cfg['datum'].upper()
    if not m or not ('SIRGAS' in d or 'WGS' in d): raise SystemExit(f"Indica 'epsg' en el config: no se puede deducir de {cfg['datum']} zona {cfg['zona']}")
    return (32700 if m[2].upper() == 'S' else 32600) + int(m[1])     # SIRGAS-Chile y WGS84 difieren en centimetros: suficiente para KML


def csv_anomalias(A, cfg, path):
    cab = 'ID TIPO NORTE ESTE COTA_TERRENO PROF_m COTA_ANOMALIA ERROR_PROF DETALLE ELEMENTO_LINEAL TIPO_PROBABLE CONFIANZA MOTIVO_CONFIANZA DENTRO_PERIMETRO'.split()
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f, delimiter=';'); w.writerow(cab)
        for tp, el, L in [('GPR DS2000', '', A['ano'])] + [('ELEMENTO LINEAL', t['etiqueta'], t['L']) for t in trazos(A)]:
            for r in L:
                w.writerow([r['id'], tp, f"{r['N']:.3f}", f"{r['E']:.3f}", f"{r['Z']:.3f}", f"{r['prof']:.2f}", f"{r['Zc']:.3f}", f'{err(cfg):.2f}', r.get('detalle') or ('profundidad y cota a la clave' if el else ''), el, r.get('tipo_probable') or '', r.get('confianza') or '', r.get('motivo') or '', 'SI' if r['dentro'] else 'NO'])


def replanteo(A, cfg, path):
    """Trimble Access: Punto,Norte,Este,Cota,Descripcion; sin encabezado, ASCII, CRLF. Anomalias 201..., canerias 301..."""
    c = {'gpr_base': 200, 'lin_base': 300, 'lineales': True, **(cfg.get('replanteo') or {})}; lin = [(t, r) for t in trazos(A) for r in t['L']] if c['lineales'] else []
    k = 10 if max(len(A['ano']), len(lin)) > 99 else 1
    F = [(c['gpr_base']*k+i, r, f"{r['id']} PROF {r['prof']:.2f} {r.get('confianza') or ''}") for i, r in enumerate(A['ano'], 1)] + [(c['lin_base']*k+i, r, f"{r['id']} PROF {r['prof']:.2f} {t['etiqueta']}") for i, (t, r) in enumerate(lin, 1)]
    with open(path, 'w', newline='', encoding='ascii') as f:
        for n, r, d in F: f.write(f"{n},{r['N']:.3f},{r['E']:.3f},{r['Z']:.3f},{limpio(d)}\r\n")


def kml(A, cfg, path):
    from pyproj import Transformer
    T = Transformer.from_crs(epsg(cfg), 4326, always_xy=True); ll = lambda e, n: '%.8f,%.8f' % T.transform(e, n)
    tb = lambda R: '<table border="1" cellpadding="3" style="border-collapse:collapse;font-size:12px">' + ''.join(f'<tr><td><b>{escape(k)}</b></td><td>{escape(str(v))}</td></tr>' for k, v in R if v) + '</table>'
    dat = lambda r: tb([('Norte', f"{r['N']:.3f}"), ('Este', f"{r['E']:.3f}"), ('Cota terreno', f"{r['Z']:.2f} m"), ('Profundidad', f"{r['prof']:.2f} m (± {cfg['precision_cm']} cm)"), ('Cota parte superior', f"{r['Zc']:.2f} m"), ('Tipo probable', r.get('tipo_probable')), ('Confianza', r.get('confianza')), ('Detalle', r.get('detalle')), ('Dentro del perímetro', 'Sí' if r['dentro'] else 'No')])
    pm = lambda n, st, r: f'<Placemark><name>{escape(n)}</name><styleUrl>#{st}</styleUrl><description><![CDATA[{dat(r)}]]></description><Point><coordinates>{ll(r["E"], r["N"])}</coordinates></Point></Placemark>'
    ln = lambda n, col, P, d='': f'<Placemark><name>{escape(n)}</name><description><![CDATA[{d}]]></description><Style><LineStyle><color>{col}</color><width>4</width></LineStyle></Style><LineString><tessellate>1</tessellate><coordinates>{" ".join(ll(e, n_) for e, n_ in P)}</coordinates></LineString></Placemark>'
    ic = lambda i, c, z: f'<Style id="{i}"><IconStyle><color>{c}</color><scale>{z}</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png</href></Icon></IconStyle><LabelStyle><scale>0.75</scale></LabelStyle></Style>'
    s = ['<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document>', f"<name>{escape('Anomalías GPR DS2000 – ' + cfg['proyecto']['sector'])}</name>", ic('ano', 'ff0000ff', 1.1), ic('can', 'ffd64f1f', .8),
         '<Style id="perim"><LineStyle><color>ff2d9a6a</color><width>3</width></LineStyle><PolyStyle><color>222d9a6a</color></PolyStyle></Style>',
         '<Folder><name>Perímetro prospectado</name><Placemark><name>Perímetro</name><styleUrl>#perim</styleUrl><Polygon><tessellate>1</tessellate><outerBoundaryIs><LinearRing><coordinates>' + ' '.join(ll(r['E'], r['N']) for r in A['per'] + A['per'][:1]) + '</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Folder>']
    if A['ano']: s += [f"<Folder><name>Anomalías GPR ({len(A['ano'])})</name>"] + [pm(f"{r['id']} ({r['prof']:.2f} m)", 'ano', r) for r in A['ano']] + ['</Folder>']
    for t in trazos(A):
        L = t['L']; z = [r['prof'] for r in L]; s.append(f"<Folder><name>{escape(t['etiqueta'])}</name>")
        if len(L) > 1: s.append(ln(t['etiqueta'], 'ffd02b1f', [(r['E'], r['N']) for r in L], tb([('Largo', f"{L[-1]['s']:.1f} m"), ('Profundidad a la clave', f'{min(z):.2f}–{max(z):.2f} m')])))
        s += [pm(f"{r['id']} ({r['prof']:.2f} m)", 'can', r) for r in L] + ['</Folder>']
    if cfg['superficiales']: s += ['<Folder><name>Elementos superficiales</name>'] + [ln(q.get('nombre', 'Superficial'), 'ff303030', [p[:2] for p in q['puntos']]) for q in cfg['superficiales']] + ['</Folder>']
    open(path, 'w', encoding='utf-8').write('\n'.join(s + ['</Document></kml>']))


def dxf(A, cfg, path):
    import ezdxf
    from ezdxf import bbox
    d = ezdxf.new('R2000', setup=True); m = d.modelspace(); d.header['$INSUNITS'] = 6
    for n, c in {'PERIMETRO': 3, 'VERTICES': 7, 'ANOM_GPR': 1, 'ANOM_3D_COTA': 2, 'SUPERFICIAL': 8, 'PERFIL_MARCO': 8, 'PERFIL_TERRENO': 32, 'PERFIL_CLAVE': 5, 'PERFIL_TEXTO': 7}.items(): d.layers.add(n, color=c)
    tx = lambda t, x, y, h, l, rot=0: m.add_text(asc(t), dxfattribs={'layer': l, 'height': h, 'rotation': rot}).set_placement((x, y))
    m.add_lwpolyline([(r['E'], r['N']) for r in A['per']], close=True, dxfattribs={'layer': 'PERIMETRO'})
    for r in A['per']: m.add_circle((r['E'], r['N']), .25, dxfattribs={'layer': 'VERTICES'}); tx(f"V{r['id']}", r['E']+.3, r['N']+.3, .4, 'VERTICES')
    for r in A['ano']: m.add_circle((r['E'], r['N']), .3, dxfattribs={'layer': 'ANOM_GPR'}); tx(f"{r['id']} z={r['prof']:.2f}", r['E']+.45, r['N']+.1, .4, 'ANOM_GPR'); m.add_point((r['E'], r['N'], r['Zc']), dxfattribs={'layer': 'ANOM_3D_COTA'})
    for q in cfg['superficiales']:
        (m.add_polyline3d if len(q['puntos'][0]) > 2 else m.add_lwpolyline)([tuple(p) for p in q['puntos']], dxfattribs={'layer': 'SUPERFICIAL'})
        if q.get('nombre'): tx(q['nombre'], q['puntos'][-1][0]+.4, q['puntos'][-1][1], .5, 'SUPERFICIAL')
    xs = [r['E'] for r in A['per']] + [r['E'] for t in trazos(A) for r in t['L']]; X = max(xs)+15; Y = max(r['N'] for r in A['per']); VE = 10
    for k, t in enumerate(trazos(A)):
        L = t['L']; la = ('LINEAL_' + re.sub(r'[^A-Z0-9]+', '_', asc(t['etiqueta']).upper()).strip('_'))[:31]; c = (5, 6, 30, 4)[k % 4]
        for n in (la, la+'_3D'):
            if n not in d.layers: d.layers.add(n, color=c)
        if len(L) > 1: m.add_lwpolyline([(r['E'], r['N']) for r in L], dxfattribs={'layer': la, 'const_width': .08}); m.add_polyline3d([(r['E'], r['N'], r['Zc']) for r in L], dxfattribs={'layer': la+'_3D'}); tx(t['etiqueta'], L[0]['E']+.5, L[0]['N']+1, .6, la)
        for r in L: m.add_circle((r['E'], r['N']), .15, dxfattribs={'layer': la}); tx(f"{r['id']} z={r['prof']:.2f}", r['E']+.3, r['N']+.2, .3, la)
        if len(L) < 2: continue
        lo = math.floor(2*(min(r['Zc'] for r in L)-.45))/2; hi = math.ceil(2*(max(r['Z'] for r in L)+.35))/2; H = (hi-lo)*VE; W = L[-1]['s']; Yb = Y-H; f = lambda z: Yb+(z-lo)*VE   # perfil a cota
        m.add_lwpolyline([(X, Yb), (X+W, Yb), (X+W, Y), (X, Y)], close=True, dxfattribs={'layer': 'PERFIL_MARCO'}); tx(f"PERFIL LONGITUDINAL - {t['etiqueta']} - EXAGERACION VERTICAL {VE}X", X, Y+1, .8, 'PERFIL_TEXTO')
        for z in np.arange(lo, hi+.01, .5): m.add_line((X, f(z)), (X+W, f(z)), dxfattribs={'layer': 'PERFIL_MARCO'}); tx(f'{z:.2f}', X-3, f(z)-.2, .5, 'PERFIL_TEXTO')
        for s in range(0, int(W)+1, 10): tx(str(s), X+s, Yb-1.2, .5, 'PERFIL_TEXTO')
        m.add_lwpolyline([(X+r['s'], f(r['Z'])) for r in L], dxfattribs={'layer': 'PERFIL_TERRENO'}); m.add_lwpolyline([(X+r['s'], f(r['Zc'])) for r in L], dxfattribs={'layer': 'PERFIL_CLAVE'})
        u = -9
        for r in L:
            x = X+r['s']; u = max(r['s'], u+.8); m.add_line((x, f(r['Zc'])), (x, f(r['Z'])), dxfattribs={'layer': 'PERFIL_MARCO'}); tx(f"{r['id']} {r['Z']:.2f}", X+u+.2, f(r['Z'])+.4, .5, 'PERFIL_TEXTO', 90); tx(f"{r['prof']:.2f} m", X+u+.2, f(r['Zc'])-3.2, .5, 'PERFIL_CLAVE', 90)
        Y = Yb-6
    b = bbox.extents(m); m.dxf.extmin, m.dxf.extmax = tuple(b.extmin), tuple(b.extmax); d.set_modelspace_vport(height=b.size.y*1.1, center=(b.center.x, b.center.y)); d.saveas(path)


def pdf_resumen(R, A, cfg, F, path):
    """Laminas A3 horizontales: planta, perfiles, 3D, grilla y radargramas, fotos y tablas."""
    p = cfg['proyecto']; pie = f"Torque Ingeniería SpA · {p['sector']} · Georradar Leica DS2000 · Levantamiento {p['fecha']} · {cfg['datum']} UTM {cfg['zona']}" + (f" · cota {cfg['cota_tipo']}" if cfg['cota_tipo'] else ''); n = [0]
    with PdfPages(path) as pdf:
        def hoja(t): f = plt.figure(figsize=(16.54, 11.69)); n[0] += 1; f.text(.05, .95, t, fontsize=15, weight='bold', color='#4A5312'); f.text(.05, .025, pie, fontsize=8); f.text(.95, .025, str(n[0]), fontsize=8, ha='right'); return f
        def im(f, q, c, t=''): a = f.add_axes(c); a.imshow(plt.imread(q), interpolation='lanczos'); a.axis('off'); a.set_anchor('N'); t and a.set_title(t, y=-.06, fontsize=10, style='italic')
        fin = lambda f: (pdf.savefig(f, dpi=200), plt.close(f))
        f = hoja('PLANTA DE CAÑERÍAS Y ANOMALÍAS' if trazos(A) and A['ano'] else 'PLANTA DE CAÑERÍAS' if trazos(A) else 'PLANTA DE ANOMALÍAS'); im(f, F['plano'], [.03, .06, .64, .86])
        L = [f"Área prospectada: {A['area']:,.0f} m²".replace(',', '.'), f"Anomalías puntuales: {len(A['ano'])}"] + [''] + sum([[t['etiqueta'], f"  {len(t['L'])} puntos · clave entre {min(r['prof'] for r in t['L']):.2f} y {max(r['prof'] for r in t['L']):.2f} m".replace('.', ',')] + ([f"  ({len(t['L'])-len(t['dentro'])} punto(s) fuera del perímetro)"] if len(t['dentro']) < len(t['L']) else []) for t in trazos(A)], []) + ['', 'Punto rojo: anomalía · cruz roja: punto medido de cañería', 'Línea verde: perímetro · línea naranja: curva de nivel', f"Profundidad a la parte superior, ±{cfg['precision_cm']} cm"]
        f.text(.69, .88, '\n'.join(L), fontsize=10.5, va='top', linespacing=1.6); fin(f)
        P = F['perf']
        for i in range(0, len(P), 2):
            f = hoja('PERFILES LONGITUDINALES A COTA')
            for k, q in enumerate(P[i:i+2]): im(f, q[1], [.05, .50-.44*k, .9, .42])
            fin(f)
        f = hoja('MODELACIÓN 3D (ESCALA REAL)'); im(f, F['3d'], [.08, .07, .84, .85]); fin(f)
        if cfg['grilla']: f = hoja('GRILLA DE PROSPECCIÓN'); im(f, cfg['grilla'], [.08, .07, .84, .85]); fin(f)
        for t, K in (('RADARGRAMAS', cfg['radargramas']), ('APOYO FOTOGRÁFICO', cfg['fotos'])):
            for i in range(0, len(K), 4):
                f = hoja(t); G = K[i:i+4]
                for k, q in enumerate(G): alto = .38 if len(G) > 2 else .78; im(f, q['archivo'], [.05+.46*(k % 2), (.53 if len(G) > 2 else .12)-.44*(k//2), .44, alto], q['pie'])
                fin(f)
        W = [.08, .14, .13, .12, .12, .12, .22]; cab = ['PUNTO', 'NORTE', 'ESTE', 'COTA TERR.', 'PROF. (m)', 'COTA SUP.', 'DESCRIPTOR']
        for t, Q in (('TABLA DE ANOMALÍAS', A['ano']), ('TABLA DE PUNTOS DE CAÑERÍA', [r for z in trazos(A) for r in z['L']])):
            for i in range(0, len(Q), 32):
                f = hoja(t); a = f.add_axes([.05, .06, .9, .85]); a.axis('off'); tb = a.table([[r['id'], f"{r['N']:.3f}", f"{r['E']:.3f}", f"{r['Z']:.3f}", f"{r['prof']:.2f}", f"{r['Zc']:.3f}", r['desc']] for r in Q[i:i+32]], colLabels=cab, colWidths=W, loc='upper center', cellLoc='center'); tb.auto_set_font_size(False); tb.set_fontsize(9.5); tb.scale(1, 1.6)
                for (u, _), c in tb.get_celld().items():
                    c.set_linewidth(.4); c.set_facecolor('#4A5312' if u == 0 else '#E7E6E6' if u % 2 == 0 else 'w')
                    if u == 0: c.get_text().set_color('w'); c.get_text().set_weight('bold')
                fin(f)


def todas(R, A, cfg, F, sal, base, informe):
    j = lambda n: os.path.join(sal, n); O = {'dxf': j(f"Anomalias{'_Perfiles' if F['perf'] else ''}_{base}.dxf"), 'pdf': j(f'Anomalias_{base}.pdf'), 'csv': j(f'Anomalias_{base}.csv'), 'rep': j(f'Replanteo_{base}.csv'), 'kml': j(f'Anomalias_{base}.kml')}
    dxf(A, cfg, O['dxf']); pdf_resumen(R, A, cfg, F, O['pdf']); csv_anomalias(A, cfg, O['csv']); replanteo(A, cfg, O['rep']); kml(A, cfg, O['kml'])
    z = j(f'Entregables_{base}.zip')
    with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as q:
        for f in [informe, *O.values()]: q.write(f, os.path.basename(f))
    return [informe, *O.values(), z]
