import os, numpy as np, pandas as pd
import warnings; warnings.filterwarnings('ignore')
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from pyproj import Transformer
from .figs import frame
from .core import fmt_masa

def _ll(res):
    T = Transformer.from_crs(res['epsg'], 4326, always_xy=True); return lambda E, N: T.transform(E, N)

def fmt(v, d=2): return '–' if v is None or (isinstance(v, float) and not np.isfinite(v)) else f'{v:.{d}f}'

def tablas(res):
    G = [[g['id'], f"{g['N']:.3f}", f"{g['E']:.3f}", fmt(g['cota_t']), fmt(g['z']), fmt(g['cota_a']), f"± {g['err']:.2f}", '+'.join(str(m) for m in g['mhz']), g['mag'] or '–', g.get('confianza', '–'), ', '.join(g['ids'])] for g in res['GJ']]
    M = [[m['id'], f"{m['N']:.3f}", f"{m['E']:.3f}", fmt(m['cota_t']), (fmt(m['z']) + (' *' if m['zsrc'] == 'gpr' else '')) if np.isfinite(m['z']) else 'n.d.', fmt(m['cota_a']), f"{m['pp']:.0f}", fmt_masa(m, coma=False), m['gpr'] or '–', m.get('confianza', '–'), ', '.join(m['ids'])] for m in res['MJ']]
    return G, M

def csv(res, path):
    rows = []
    for g in res['GJ']: rows.append(dict(ID=g['id'], TIPO='GPR CONJUNTA', NORTE=round(g['N'], 3), ESTE=round(g['E'], 3), COTA_TERRENO=round(g['cota_t'], 2), PROF_m=round(g['z'], 2), COTA_ANOMALIA=round(g['cota_a'], 2), ERROR_PROF=g['err'], COINCIDENCIA=g['mag'], DETALLE=', '.join(g['ids'])))
    for m in res['MJ']: rows.append(dict(ID=m['id'], TIPO='MAG CONJUNTA', NORTE=round(m['N'], 3), ESTE=round(m['E'], 3), COTA_TERRENO=round(m['cota_t'], 2), PROF_m=round(m['z'], 2) if np.isfinite(m['z']) else '', COTA_ANOMALIA=round(m['cota_a'], 2) if np.isfinite(m['cota_a']) else '', ERROR_PROF=0.30, COINCIDENCIA=m['gpr'], DETALLE=', '.join(m['ids']) + f" · {m['pp']:.0f} nT p-p" + (f" · campañas {m['rep']}" if m.get('rep') else '')))
    for a in res['A']: rows.append(dict(ID=a['id'], TIPO=('GPR ' + str(a.get('mhz', '')) + ' MHz' if a['tipo'] == 'gpr' else 'MAG') + ' ' + a['fecha'], NORTE=round(a['N'], 3), ESTE=round(a['E'], 3), COTA_TERRENO=round(a['cota_t'], 2), PROF_m=round(a['z'], 2) if np.isfinite(a['z']) else '', COTA_ANOMALIA=round(a['cota_a'], 2) if np.isfinite(a['cota_a']) else '', ERROR_PROF=a['err'], COINCIDENCIA='', DETALLE=f"L{a['line']}" if a['tipo'] == 'gpr' else f"{a['pp']:.0f} nT p-p"))
    for q, r_ in zip(res['GJ'] + res['MJ'] + res['A'], rows):
        r_['PELIGRO_ELECTRICO'] = q.get('peligro', ''); r_['ELEMENTO_LINEAL'] = q.get('lineal', ''); r_['TIPO_PROBABLE'] = q.get('tipo_prob', '')
        r_['CONFIANZA'] = q.get('confianza', ''); r_['MOTIVO_CONFIANZA'] = q.get('conf_motivo', '')
        if q.get('tipo') == 'mag' or q in res['MJ']:
            r_['MASA_EQ_kg'] = '' if not np.isfinite(q.get('masa', np.nan)) else round(q['masa'], 2)
        if q.get('tipo') == 'gpr' or q in res['GJ']:
            r_['REVERB'] = '' if not np.isfinite(q.get('ring', np.nan)) else round(q['ring'], 2)
            r_['ANCHO_m'] = '' if not np.isfinite(q.get('ancho', np.nan)) else round(q['ancho'], 2); r_['POLARIDAD'] = q.get('pol', '')
            r_['Q_AIRE'] = '' if not np.isfinite(q.get('q_aire', np.nan)) else round(q['q_aire'], 2)
            r_['EPS_CURV'] = '' if not np.isfinite(q.get('eps_curv', np.nan)) else round(q['eps_curv'], 1)
    for L in res.get('LIN', []):
        for k, (e, n, z) in enumerate(L['P'], 1):
            ctec = L['cota_techo'][k - 1]
            rows.append(dict(ID=f"{L['id']}-P{k:02d}", TIPO='ELEMENTO LINEAL', NORTE=round(n, 3), ESTE=round(e, 3), COTA_TERRENO=round(L['cota_t'][k - 1], 2),
                             PROF_m=round(z, 2) if np.isfinite(z) else '', COTA_ANOMALIA=round(ctec, 2) if np.isfinite(ctec) else '', ERROR_PROF=0.10,
                             COINCIDENCIA='', DETALLE=L.get('nombre', '') + ' – profundidad y cota al techo', ELEMENTO_LINEAL=L['id']))
    pd.DataFrame(rows).to_csv(path, sep=';', index=False, encoding='utf-8-sig'); return path

def kml(res, path, titulo):
    ll = _ll(res); P = res['POLY']
    def tb(rows): return '<table border="1" cellpadding="3" style="border-collapse:collapse;font-size:12px">' + ''.join(f'<tr><td><b>{k}</b></td><td>{v}</td></tr>' for k, v in rows) + '</table>'
    def pm(name, sty, desc, E, N, vis=1): lo, la = ll(E, N); return f'<Placemark><name>{name}</name><visibility>{vis}</visibility><styleUrl>#{sty}</styleUrl><description><![CDATA[{desc}]]></description><Point><coordinates>{lo:.8f},{la:.8f}</coordinates></Point></Placemark>'
    s = [f'<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>{titulo}</name>',
         '<Style id="gpr"><IconStyle><color>ffd64f1f</color><scale>1.1</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png</href></Icon></IconStyle><LabelStyle><scale>0.75</scale></LabelStyle></Style>',
         '<Style id="gprmag"><IconStyle><color>ff00a5ff</color><scale>1.3</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/placemark_circle_highlight.png</href></Icon></IconStyle><LabelStyle><scale>0.75</scale></LabelStyle></Style>',
         '<Style id="mag"><IconStyle><color>ffb100b1</color><scale>1.0</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/open-diamond.png</href></Icon></IconStyle><LabelStyle><scale>0.75</scale></LabelStyle></Style>',
         '<Style id="raw"><IconStyle><color>ff999999</color><scale>0.7</scale><Icon><href>http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png</href></Icon></IconStyle><LabelStyle><scale>0.6</scale></LabelStyle></Style>',
         '<Style id="perim"><LineStyle><color>ff0000ff</color><width>3</width></LineStyle><PolyStyle><color>3300a5ff</color></PolyStyle></Style>']
    co = ' '.join('%.8f,%.8f' % ll(e, n) for e, n in np.r_[P, P[:1]])
    s.append(f'<Folder><name>Perímetro prospectado</name><Placemark><name>Perímetro</name><styleUrl>#perim</styleUrl><Polygon><outerBoundaryIs><LinearRing><tessellate>1</tessellate><coordinates>{co}</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Folder>')
    modo = res.get('modo', 'mixto')
    s.append(f'<Folder><name>Anomalías GPR conjuntas ({len(res["GJ"])})</name>')
    for g in res['GJ']:
        s.append(pm(f"{g['id']} ({g['z']:.2f} m)", 'gprmag' if g['mag'] else 'gpr', tb([('Norte', f"{g['N']:.3f}"), ('Este', f"{g['E']:.3f}"), ('Cota terreno', fmt(g['cota_t']) + ' m'), ('Profundidad', f"{g['z']:.2f} m (± {g['err']:.2f})"), ('Cota anomalía', fmt(g['cota_a']) + ' m'), ('Antena', ' + '.join(f'{m} MHz' for m in g['mhz'])), ] + ([('Coincide MAG', g['mag'] or '–')] if modo == 'mixto' else []) + [('Tipo probable', g.get('tipo_prob', '–')), ('Confianza', g.get('confianza', '–')), ('Motivo', g.get('conf_motivo', '–'))] + [('IDs origen', ', '.join(g['ids']))]), g['E'], g['N']))
    s.append('</Folder>')
    if modo == 'mag': s.pop(); s.pop()  # solo magnetómetro: sin carpeta GPR
    s.append(f'<Folder><name>Anomalías magnéticas conjuntas ({len(res["MJ"])})</name>')
    for m in res['MJ']:
        zt = (f"{m['z']:.2f} m" + (' (de GPR)' if m['zsrc'] == 'gpr' else '')) if np.isfinite(m['z']) else 'n.d.'
        s.append(pm(m['id'] + (f" ({m['z']:.2f} m)" if np.isfinite(m['z']) else ''), 'mag', tb([('Norte', f"{m['N']:.3f}"), ('Este', f"{m['E']:.3f}"), ('Cota terreno', fmt(m['cota_t']) + ' m'), ('Profundidad', zt), ('Amplitud', f"{m['pp']:.0f} nT p-p"), ('Masa equivalente (indicativa)', fmt_masa(m) + (' kg' if np.isfinite(m.get('masa', np.nan)) else '')), ] + ([('Coincide GPR', m['gpr'] or '–')] if modo == 'mixto' else []) + [('Confianza', m.get('confianza', '–')), ('Motivo', m.get('conf_motivo', '–'))] + [('IDs origen', ', '.join(m['ids']))]), m['E'], m['N']))
    if modo == 'gpr': s.pop(); s.append('<Folder><name>Anomalías por campaña</name><visibility>0</visibility>')  # solo GPR: sin carpeta MAG
    else: s.append('</Folder><Folder><name>Anomalías por campaña</name><visibility>0</visibility>')
    for a in res['A']:
        s.append(pm(a['id'], 'raw', tb([('Fecha', a['fecha']), ('Profundidad', fmt(a['z']) + ' m'), ('Norte', f"{a['N']:.3f}"), ('Este', f"{a['E']:.3f}")]), a['E'], a['N'], 0))
    s.append('</Folder>')
    for L in res.get('LIN', []):
        co = ' '.join('%.8f,%.8f' % ll(e, n) for e, n, _ in L['P']); nom = L.get('nombre', L['id']); zz = L['P'][:, 2]
        info = tb([('Largo', f"{L['largo']:.1f} m"), ('Profundidad al techo', f"{np.nanmin(zz):.2f}–{np.nanmax(zz):.2f} m" if np.isfinite(zz).any() else 'no determinada'), ('Material', L.get('material', '–'))] + ([('PELIGRO', 'Línea eléctrica con corriente: no excavar cerca sin desenergizar')] if L.get('electrico') else []))
        clin = 'ff0000d0' if L.get('electrico') else 'ff1f7ae0'
        s.append(f'<Folder><name>{nom} (interpretada)</name><Placemark><name>{nom}</name><Style><LineStyle><color>{clin}</color><width>4</width></LineStyle></Style>'
                 f'<description><![CDATA[{info}]]></description><LineString><tessellate>1</tessellate><coordinates>{co}</coordinates></LineString></Placemark>')
        for k, (e, n, z) in enumerate(L['P'], 1):
            if np.isfinite(z): s.append(pm(f"{z:.2f} m", 'raw', tb([('Punto', f"{L['id']}-P{k:02d}"), ('Norte', f"{n:.3f}"), ('Este', f"{e:.3f}"), ('Prof. techo', f"{z:.2f} m")]), e, n, 1))
        s.append('</Folder>')
    s.append('</Document></kml>')
    open(path, 'w', encoding='utf8').write('\n'.join(s)); return path

def dxf(res, path):
    import ezdxf
    from ezdxf import bbox
    doc = ezdxf.new('R2000', setup=True); msp = doc.modelspace(); doc.header['$INSUNITS'] = 6
    def asc(t): import unicodedata; return unicodedata.normalize('NFKD', str(t)).encode('ascii', 'ignore').decode()
    def txt(t, x, y, h, ly): msp.add_text(asc(t), dxfattribs={'layer': ly, 'height': h}).set_placement((x, y))
    COL = [5, 1, 3, 30, 4]; MC = [6, 34, 211, 8]; gi = mi = 0
    for n, c in {'PERIMETRO': 7, 'VERTICES': 7, 'ANOM_GPR_CONJUNTA': 5, 'ANOM_MAG_CONJUNTA': 6, 'ANOM_3D_COTA': 2, 'PERFIL_MARCO': 8, 'PERFIL_TERRENO': 32, 'PERFIL_ANOM': 1, 'PERFIL_TEXTO': 7}.items(): doc.layers.add(n, color=c)
    P = res['POLY']; msp.add_lwpolyline([tuple(p) for p in P], close=True, dxfattribs={'layer': 'PERIMETRO'})
    for L in res.get('LIN', []):
        lay = 'LINEAL_' + ''.join(ch if ch.isalnum() else '_' for ch in L.get('nombre', L['id']).upper())[:24]
        if lay in doc.layers: lay += '_' + L['id'].replace('-', '_')  # nombres largos que coinciden al truncar (p. ej. dos líneas eléctricas)
        doc.layers.add(lay, color=1 if L.get('electrico') else 30); doc.layers.add(lay + '_3D', color=30)
        if L.get('electrico'): txt('PELIGRO ELECTRICO - ' + L['id'], L['P'][0][0], L['P'][0][1] + .6, .4, lay)
        msp.add_lwpolyline([(e, n) for e, n, _ in L['P']], dxfattribs={'layer': lay, 'const_width': 0.08})
        ok = np.isfinite(L['cota_techo'])
        if ok.sum() >= 2: msp.add_polyline3d([(e, n, c) for (e, n, _), c, o in zip(L['P'], L['cota_techo'], ok) if o], dxfattribs={'layer': lay + '_3D'})
        for e, n, z in L['P']:
            if np.isfinite(z): msp.add_text(f"{z:.2f}", dxfattribs={'layer': lay, 'height': .22, 'insert': (e + .25, n)})
    for k, (e, n) in enumerate(P, 1): msp.add_circle((e, n), .25, dxfattribs={'layer': 'VERTICES'}); txt(f'V{k}', e + .3, n + .3, .5, 'VERTICES')
    for fd in res['FD']:
        c = COL[gi % 5] if fd['tipo'] == 'gpr' else MC[mi % 4]
        if fd['tipo'] == 'gpr': gi += 1
        else: mi += 1
        ll, la = f"LIN_{fd['tag']}", f"ANOM_{fd['tag']}"; doc.layers.add(ll, color=8); doc.layers.add(la, color=c)
        d = fd['g'] if fd['tipo'] == 'gpr' else fd['d']
        for l, g in d[d.line >= 0].groupby('line'):
            msp.add_lwpolyline(list(zip(g.E.values[::5], g.N.values[::5])), dxfattribs={'layer': ll}); txt(f'L{l+1}', g.E.iloc[0], g.N.iloc[0] - .6, .3, ll)
        for a in res['A']:
            if a['sensor'] != fd['tag']: continue
            if fd['tipo'] == 'gpr': msp.add_circle((a['E'], a['N']), .22, dxfattribs={'layer': la})
            else:
                r = .25; msp.add_lwpolyline([(a['E'], a['N'] + r), (a['E'] + r, a['N']), (a['E'], a['N'] - r), (a['E'] - r, a['N'])], close=True, dxfattribs={'layer': la})
            txt(a['id'] + (f" z={a['z']:.2f}" if np.isfinite(a['z']) else ''), a['E'] + .35, a['N'] + .1, .2, la)
        doc.layers.get(ll).off(); doc.layers.get(la).off()
    for g in res['GJ']:
        msp.add_circle((g['E'], g['N']), .3, dxfattribs={'layer': 'ANOM_GPR_CONJUNTA'}); txt(f"{g['id']} z={g['z']:.2f}", g['E'] + .4, g['N'] + .1, .25, 'ANOM_GPR_CONJUNTA')
        msp.add_point((g['E'], g['N'], g['cota_a']), dxfattribs={'layer': 'ANOM_3D_COTA'})
    for m in res['MJ']:
        r = .3; msp.add_lwpolyline([(m['E'], m['N'] + r), (m['E'] + r, m['N']), (m['E'], m['N'] - r), (m['E'] - r, m['N'])], close=True, dxfattribs={'layer': 'ANOM_MAG_CONJUNTA'})
        txt(m['id'] + (f" z={m['z']:.2f}" if np.isfinite(m['z']) else ''), m['E'] + .4, m['N'] - .45, .25, 'ANOM_MAG_CONJUNTA')
        if np.isfinite(m['cota_a']): msp.add_point((m['E'], m['N'], m['cota_a']), dxfattribs={'layer': 'ANOM_3D_COTA'})
    # perfiles longitudinales por línea GPR (a cota, exageración 2x)
    x0, x1, y0, y1 = res['ext']; VE = 2.0; X0 = x1 + 8; col = 0
    for fd in [f for f in res['FD'] if f['tipo'] == 'gpr']:
        Y = y1; W = max(x['along'][-1] for x in fd['L'].values()) + 2; zmx = min(fd['prm']['zmax'], 2.0)
        txt(f"PERFILES LONGITUDINALES GPR {fd['mhz']} MHz - {fd['fecha']} - VE {VE:.0f}x", X0 + col, Y + 1.5, .5, 'PERFIL_TEXTO')
        for k in sorted(fd['L']):
            x = fd['L'][k]; ct = np.array([res['cota'](e, n) for e, n in zip(x['E'][::10], x['N'][::10])]); s = x['along'][::10]
            base = np.floor(np.nanmin(ct) - zmx - .2); top = np.nanmax(ct) + .3; H = (top - base) * VE
            Yb = Y - H; f = lambda c: Yb + (c - base) * VE
            msp.add_lwpolyline([(X0 + col, Yb), (X0 + col + W, Yb), (X0 + col + W, Y), (X0 + col, Y)], close=True, dxfattribs={'layer': 'PERFIL_MARCO'})
            msp.add_lwpolyline([(X0 + col + 1 + a, f(c)) for a, c in zip(s, ct)], dxfattribs={'layer': 'PERFIL_TERRENO'})
            for cv in np.arange(np.ceil(base * 2) / 2, top, .5): txt(f'{cv:.1f}', X0 + col - 1.3, f(cv) - .1, .22, 'PERFIL_TEXTO')
            txt(f"L{k+1}  inicio E {x['E'][0]:.1f} N {x['N'][0]:.1f}", X0 + col, Y + .2, .3, 'PERFIL_TEXTO')
            for a in res['A']:
                if a['sensor'] == fd['tag'] and a['line'] - 1 == k:
                    c = np.interp(a['along'], s, ct); xx = X0 + col + 1 + a['along']
                    msp.add_line((xx, f(c)), (xx, f(c - a['z'])), dxfattribs={'layer': 'PERFIL_ANOM'}); msp.add_circle((xx, f(c - a['z'])), .2, dxfattribs={'layer': 'PERFIL_ANOM'})
                    txt(f"{a['id']} {a['z']:.2f}", xx + .25, f(c - a['z']) - .35, .2, 'PERFIL_ANOM')
            Y = Yb - 1.5
        col += W + 6
    bb = bbox.extents(msp); msp.dxf.extmin = tuple(bb.extmin); msp.dxf.extmax = tuple(bb.extmax)
    doc.set_modelspace_vport(height=(y1 - y0) * 1.3, center=((x0 + x1) / 2, (y0 + y1) / 2))
    doc.saveas(path); return path

def _table(ax, rows, head, widths, fs=7):
    ax.axis('off')
    t = ax.table(cellText=rows, colLabels=head, colWidths=widths, loc='upper center', cellLoc='center')
    t.auto_set_font_size(False); t.set_fontsize(fs); t.scale(1, 1.35)
    for (r, c), cell in t.get_celld().items():
        cell.set_edgecolor('k'); cell.set_linewidth(.4)
        if r == 0: cell.set_facecolor('#4A5312'); cell.get_text().set_color('w'); cell.get_text().set_fontweight('bold')

def pdf_anomalias(res, path, F, pie):
    G, M = tablas(res)
    with PdfPages(path) as pdf:
        fig = plt.figure(figsize=(16.54, 11.69)); a = fig.add_axes([.05, .07, .62, .85]); frame(a, res)
        for g in res['GJ']: a.plot(g['E'], g['N'], 'o', mfc='#1f4fd6', mec='k', ms=8); a.text(g['E'] + .3, g['N'] + .25, f"{g['id']} ({g['z']:.2f})", fontsize=7, color='#1f4fd6', fontweight='bold')
        for m in res['MJ']:
            a.plot(m['E'], m['N'], 'D', mfc='#b100b1', mec='k', ms=8); a.text(m['E'] + .3, m['N'] - .6, m['id'] + (f" ({m['z']:.2f})" if np.isfinite(m['z']) else ''), fontsize=7, color='#b100b1', fontweight='bold')
            if m['gpr']: a.add_patch(plt.Circle((m['E'], m['N']), 1.0, fc='#ffd27f', ec='#e08a00', alpha=.4, zorder=0))
        fig.text(.70, .88, 'PLANTA DE ANOMALÍAS CONJUNTAS', fontsize=13, fontweight='bold')
        modo = res.get('modo', 'mixto')
        cab = {'mag': f"Magnetómetro: {len(res['MJ'])} anomalías\nRombo morado: anomalía magnética",
               'gpr': f"GPR: {len(res['GJ'])} anomalías\nCírculo azul: anomalía GPR"}.get(modo, f"GPR: {len(res['GJ'])} anomalías · Magnetómetro: {len(res['MJ'])} · Coincidencias: {sum(1 for g in res['GJ'] if g['mag'])}\nCírculo azul: GPR · rombo morado: magnetómetro · halo naranjo: coincidencia GPR–MAG")
        fig.text(.70, .84, cab + f"\nEntre paréntesis: profundidad (m). Coordenadas WGS84 UTM {res['zone']}{res['hemi']}; cotas elipsoidales.", fontsize=9, va='top')
        fig.text(.05, .02, pie, fontsize=7.5); pdf.savefig(fig); plt.close(fig)
        tabs = []
        if modo != 'mag': tabs.append(('ANOMALÍAS GPR CONJUNTAS', ['ID', 'NORTE', 'ESTE', 'COTA TERR.', 'PROF. (m)', 'COTA ANOM.', 'ERROR', 'ANTENA (MHz)', 'COINC. MAG', 'CONFIANZA', 'IDs ORIGEN'], G, [.07, .11, .1, .07, .06, .07, .06, .08, .08, .07, .16]))
        if modo != 'gpr': tabs.append(('ANOMALÍAS MAGNÉTICAS CONJUNTAS', ['ID', 'NORTE', 'ESTE', 'COTA TERR.', 'PROF. (m)', 'COTA ANOM.', 'nT p-p', 'MASA EQ. (kg)', 'COINC. GPR', 'CONFIANZA', 'IDs ORIGEN'], M, [.07, .11, .10, .08, .08, .08, .06, .08, .09, .07, .14]))
        for title, head, rows, w in tabs:
            if modo != 'mixto':  # sin columna de coincidencia con el otro sensor
                k = head.index('COINC. MAG' if 'COINC. MAG' in head else 'COINC. GPR'); head = head[:k] + head[k + 1:]
                rows = [r[:k] + r[k + 1:] for r in rows]; w = w[:k] + w[k + 1:]
            for s in range(0, max(len(rows), 1), 32):
                fig = plt.figure(figsize=(16.54, 11.69)); ax = fig.add_axes([.04, .06, .92, .84]); _table(ax, rows[s:s + 32] or [['–'] * len(head)], head, w, 8)
                fig.text(.5, .94, title, ha='center', fontsize=14, fontweight='bold'); fig.text(.05, .02, pie + ('   (*) profundidad tomada de la anomalía GPR coincidente' if 'MAG' in title and modo == 'mixto' else ''), fontsize=7.5); pdf.savefig(fig); plt.close(fig)
        for key in ('prof', 'plano_campana'):
            im = plt.imread(F[key]); fig = plt.figure(figsize=(16.54, 11.69)); ax = fig.add_axes([.03, .05, .94, .88]); ax.imshow(im); ax.axis('off'); fig.text(.05, .02, pie, fontsize=7.5); pdf.savefig(fig); plt.close(fig)
    return path

def pdf_perfiles(res, path, pie):
    with PdfPages(path) as pdf:
        for fd in [f for f in res['FD'] if f['tipo'] == 'gpr']:
            ks = sorted(fd['L']); vm = np.percentile(np.abs(np.concatenate([fd['L'][k]['S'].ravel()[::50] for k in ks])), 99)
            for s in range(0, len(ks), 2):
                fig, ax = plt.subplots(2, 1, figsize=(16.54, 11.69)); fig.subplots_adjust(left=.06, right=.97, top=.9, bottom=.07, hspace=.3)
                for a, k in zip(ax, ks[s:s + 2]):
                    x = fd['L'][k]; ct = np.array([res['cota'](e, n) for e, n in zip(x['E'], x['N'])])
                    from scipy.ndimage import uniform_filter1d
                    ct = uniform_filter1d(ct, 15); zz = x['z']; m = zz <= min(fd['prm']['zmax'], 2.2)
                    Xg, Zg = np.meshgrid(x['along'], zz[m], indexing='ij')
                    a.pcolormesh(Xg, ct[:, None] - Zg, x['S'][:, m], cmap='gray', vmin=-vm, vmax=vm, shading='auto', rasterized=True)
                    a.plot(x['along'], ct, color='#8b4513', lw=1.5, label='Terreno')
                    for q in res['A']:
                        if q['sensor'] == fd['tag'] and q['line'] - 1 == k:
                            c = np.interp(q['along'], x['along'], ct); a.plot(q['along'], c - q['z'], 'o', mfc='none', mec='r', ms=10, mew=1.5)
                            a.annotate(f"{q['id']}\nprof {q['z']:.2f} · cota {c-q['z']:.2f}", (q['along'], c - q['z']), xytext=(8, -18), textcoords='offset points', fontsize=7, color='r', bbox=dict(fc='w', ec='r', lw=.4, pad=1))
                    a.set_title(f"GPR {fd['mhz']} MHz · {fd['fecha']} · L{k+1} (inicio E {x['E'][0]:.1f} N {x['N'][0]:.1f})", fontsize=9)
                    a.set_xlabel('Distancia a lo largo de la línea (m)', fontsize=8); a.set_ylabel('Cota (m)', fontsize=8); a.grid(ls=':', lw=.4); a.tick_params(labelsize=7)
                for a in ax[len(ks[s:s + 2]):]: a.axis('off')
                fig.text(.5, .95, 'PERFILES LONGITUDINALES GPR A COTA', ha='center', fontsize=13, fontweight='bold'); fig.text(.05, .02, pie, fontsize=7.5); pdf.savefig(fig, dpi=150); plt.close(fig)
    return path

def _ascii(s):
    import unicodedata
    s = unicodedata.normalize('NFKD', str(s)).encode('ascii', 'ignore').decode('ascii')
    return ' '.join(''.join(c if c.isalnum() or c in ' -_.+/' else ' ' for c in s).upper().split())

def replanteo(res, path, cfg=None):
    """CSV para replanteo en GNSS Trimble (R12i / Trimble Access): Punto,Norte,Este,Cota,Descripción;
    sin encabezado, separador coma, ASCII, fin de línea CRLF. Cota = cota elipsoidal del terreno sobre la anomalía.
    Numeración: magnéticas desde mag_base, GPR desde gpr_base y puntos de elementos lineales desde lin_base
    (si un grupo supera el paso entre bases, las bases pasan a múltiplos de 1000)."""
    c = dict(mag_base=100, gpr_base=200, lin_base=300, lineales=True, confianza=True); c.update(cfg or {})
    nlin = sum(len(L['P']) for L in res.get('LIN', [])) if c['lineales'] else 0
    paso = 100 if max(len(res['MJ']), len(res['GJ']), nlin) < 100 else 1000
    bases = {k: (c[k] if paso == 100 else c[k] * 10) for k in ('mag_base', 'gpr_base', 'lin_base')}
    def num(id_, base):
        try: return base + int(str(id_).split('-')[-1])
        except ValueError: return None
    filas = []
    for m in res['MJ']:
        d = m['id'] + (f" {m.get('confianza', '')}" if c['confianza'] and m.get('confianza') else '') + (f" COINC {m['gpr']}" if m.get('gpr') else '') + (' PELIGRO ELECTRICO' if m.get('peligro') else '')
        filas.append((num(m['id'], bases['mag_base']), m['N'], m['E'], m['cota_t'], d))
    for g in res['GJ']:
        d = g['id'] + (f" {g.get('confianza', '')}" if c['confianza'] and g.get('confianza') else '') + (f" COINC {g['mag']}" if g.get('mag') else '') + (f" {g['lineal']}" if g.get('lineal') else '') + (' PELIGRO ELECTRICO' if g.get('peligro') else '')
        filas.append((num(g['id'], bases['gpr_base']), g['N'], g['E'], g['cota_t'], d))
    if c['lineales']:
        k = bases['lin_base']
        for L in res.get('LIN', []):
            for i, (e, n, z) in enumerate(L['P'], 1):
                k += 1; filas.append((k, n, e, L['cota_t'][i - 1], f"{L['id']} P{i:02d} {L.get('nombre', '')}"))
    filas = [f for f in filas if f[0] is not None]; filas.sort(key=lambda f: f[0])
    with open(path, 'w', newline='', encoding='ascii') as fh:
        for p, n, e, z, d in filas:
            zs = f'{z:.3f}' if z is not None and np.isfinite(z) else ''
            fh.write(f'{p},{n:.3f},{e:.3f},{zs},{_ascii(d)}\r\n')
    return path
