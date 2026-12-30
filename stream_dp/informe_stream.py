#!/usr/bin/env python3
"""Informe tecnico y entregables de prospeccion con georradar IDS Stream DP (formato base: Ruta Minera Km 42).

Uso: python3 informe_stream.py config.json carpeta_salida
Genera los mismos entregables que los flujos de dron y DS2000: informe Word, DXF (planta, 3D y perfiles), PDF resumen,
CSV de anomalias, CSV de replanteo, KML, ZIP y figuras. Config: ver references/stream_dp.md y ejemplo_orlando_varas/.
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ds2000'))
from informe_ds2000 import *            # plantilla, estilos y utilidades del formato Km 42
from informe_ds2000 import Inf
from salidas_ds2000 import asc, limpio, epsg, PdfPages, escape, zipfile

DEF = {'datum': 'SIRGAS-CHILE 2021', 'zona': '19 Sur', 'epsg': None, 'areas': [], 'trazados': {}, 'gnss': None, 'velocidad_m_ns': None, 'velocidad_calibrada': False, 'margen_v': 0.2,
       'introduccion': [], 'sector_interes': '', 'metodologia_extra': [], 'conclusiones_extra': [], 'consideraciones_extra': [], 'posicion': None, 'ubicacion': None, 'grilla': None, 'vista_iqmaps': None,
       'radargramas': [], 'fotos': [], 'camaras_texto': '', 'pendiente_aviso': 10, 'replanteo': {}, 'vista_3d': [35, -62], 'crudo': None, 'onda_aerea': None}
r2 = lambda z: f'{z+1e-6:.2f}'
rc = lambda z: r2(z).replace('.', ',')
fem = lambda n: 'un' if n == 1 else num(n, True)


def cargar(cj):
    cfg = {**DEF, **json.load(open(cj, encoding='utf-8'))}; raiz = os.path.dirname(os.path.abspath(cj)); ab = lambda f: f if not f or os.path.isabs(f) else os.path.join(raiz, f); p = cfg['proyecto']
    D = json.load(open(ab(cfg.get('datos', 'datos.json')), encoding='utf-8')); iq = D.get('iqmaps') or {}; av = []
    if not p.get('sector'): raise SystemExit('Falta proyecto.sector')
    p['fecha'] = p.get('fecha') or iq.get('fecha')
    for k in ('solicitante', 'fecha', 'personal'):
        if not p.get(k): p[k] = 'Por completar'; av.append(f'Falta proyecto.{k}: quedó «Por completar» en la portada')
    if cfg['crudo']:                     # grilla y radargramas generados por leer_crudo.py
        c = json.load(open(ab(cfg['crudo']), encoding='utf-8')); [cfg.update({k: c[k]}) for k in ('grilla', 'radargramas') if not cfg[k]]
    for k in ('ubicacion', 'grilla', 'vista_iqmaps'): cfg[k] = ab(cfg[k])
    for k in ('radargramas', 'fotos'): cfg[k] = [{**x, 'archivo': ab(x['archivo'])} for x in cfg[k]]
    cfg['v'] = cfg['velocidad_m_ns'] or iq.get('velocidad_m_ns'); cfg['iq'] = iq
    if not cfg['v']: av.append('No se conoce la velocidad de propagación: pedirla')
    elif not cfg['velocidad_calibrada']: av.append(f"Velocidad {cfg['v']} m/ns sin calibrar: el informe la declara con ±{cfg['margen_v']*100:.0f} %")
    mal = [t for t in D['tuberias'] if 2*sum(q.get('origen') == 'aire' for q in t['puntos']) >= len(t['puntos'])]
    if mal and cfg['onda_aerea'] != 'excluir': raise SystemExit(f"DETENIDO: las tuberías {', '.join(str(t['id']) for t in mal)} son reflejos de onda aérea (leer_crudo.py), no tuberías enterradas. Muéstrale la verificación al usuario. Para emitir solo con el resto: \"onda_aerea\": \"excluir\".")
    if mal:
        D['tuberias'] = [t for t in D['tuberias'] if t not in mal]; av.append(f'Se excluyeron {len(mal)} tuberías por ser onda aérea')
        if not D['tuberias']: raise SystemExit('No queda ninguna tubería tras excluir la onda aérea: es un informe de resultado negativo; acordar el texto con el usuario.')
    if not any(q.get('origen') for t in D['tuberias'] for q in t['puntos']): av.append('Sin verificación con datos crudos: no se sabe si los puntos son reflejos del suelo o del aire. Pedir la carpeta Survey')
    T = D['tuberias']; X = [q for t in T for q in t['puntos']]
    if not X: raise SystemExit('datos.json no tiene puntos de tubería')
    for t in T:
        P = t['puntos']; s = 0; c = cfg['trazados'].get(str(t['id']), {}); t['color'] = c.get('color', t.get('color', '#1a7f37')); t['servicio'] = c.get('servicio', 'No identificado'); t['nombre'] = f"Tubería {t['id']}"
        for i, q in enumerate(P): s += math.hypot(q['E']-P[i-1]['E'], q['N']-P[i-1]['N']) if i else 0; q['s'] = s
        t['L'] = s; a = np.array([(q['E'], q['N']) for q in P]); v = np.linalg.svd(a-a.mean(0))[2][0] if len(P) > 1 else np.array([1., 0]); t['az'] = math.degrees(math.atan2(v[0], v[1])) % 180
        t['pend'] = 100*abs(P[-1]['prof']-P[0]['prof'])/s if s else 0; t['ns'] = t['az'] < 45 or t['az'] > 135
        if len(P) < 3: av.append(f"{t['nombre']}: solo {len(P)} punto(s); es poco para afirmar un trazado")
        if t['servicio'] != 'No identificado': av.append(f"{t['nombre']} figura como «{t['servicio']}»: confirmar en qué se basa")
    V = {v['id']: v for v in D['vertices']}; AR = cfg['areas'] or ([dict(nombre='área prospectada', articulo='el', vertices=list(V))] if len(V) > 2 else [])
    for a in AR:
        P = [V[i] for i in a['vertices']]; x0, y0 = P[0]['E'], P[0]['N']; q = [(r['E']-x0, r['N']-y0) for r in P]; a['P'] = P; a['m2'] = abs(sum(i[0]*j[1]-j[0]*i[1] for i, j in zip(q, q[1:]+q[:1])))/2; a['path'] = Path([(r['E'], r['N']) for r in P])
    dentro = lambda r: any(a['path'].contains_point((r['E'], r['N']), radius=d) for a in AR for d in (.3, -.3))
    for q in X + D['camaras']: q['dentro'] = dentro(q) if AR else None
    f = [q['id'] for q in X if q['dentro'] is False]; fc = [c['id'] for c in D['camaras'] if c['dentro'] is False]; cfg['desfase'] = bool(AR) and (len(f) > .15*len(X) or (len(fc) > 0 and len(fc) == len(D['camaras'])))
    if f or fc: av.append(f"Fuera del perímetro: {len(f)} de {len(X)} puntos de tubería y {len(fc)} de {len(D['camaras'])} cámaras." + (' Posible desfase entre vértices y detecciones: no replantear hasta verificar la georreferenciación' if cfg['desfase'] else ''))
    if not AR: av.append('Sin vértices: el informe no declara área prospectada')
    for k, n in (('grilla', 'lámina de pasadas de IQMaps'), ('radargramas', 'radargramas'), ('fotos', 'fotos')): cfg[k] or av.append(f'Faltan imágenes: {n}')
    cfg['cota'] = all(q.get('Z') is not None for q in X)
    if not cfg['cota']: av.append('Sin cota de terreno: profundidades bajo superficie, replanteo sin cota')
    return cfg, D, AR, av + [x for x in D.get('avisos', []) if 'punto a' in x or 'RTK' in x]


# ------------------------------------------------------------------ figuras
def marco(a, x, y, O):
    a.set_aspect('equal'); a.set_xlim(*x); a.set_ylim(*y); st = next(s for s in (2, 5, 10, 20, 50, 100, 200) if max(x[1]-x[0], y[1]-y[0])/s <= 10)
    e = np.arange(math.ceil((x[0]+O[0])/st)*st, x[1]+O[0], st); n = np.arange(math.ceil((y[0]+O[1])/st)*st, y[1]+O[1], st); a.set_xticks(e-O[0], [f'E {ent(v)}' for v in e], fontsize=6.5, color='#555', rotation=90); a.set_yticks(n-O[1], [f'N {ent(v)}' for v in n], fontsize=6.5, color='#555')
    a.grid(color='#d9d9d9', lw=.6); a.set_axisbelow(True); a.tick_params(length=0); [s.set_visible(False) for s in a.spines.values()]
    a.annotate('', (.97, .985), (.97, .915), xycoords='axes fraction', arrowprops=dict(arrowstyle='-|>', color='k')); a.text(.97, .99, 'N', transform=a.transAxes, ha='center', va='bottom', fontsize=9, weight='bold')


def encuadre(D, O, mg=.12):
    P = [(q['E']-O[0], q['N']-O[1]) for t in D['tuberias'] for q in t['puntos']] + [(c['E']-O[0], c['N']-O[1]) for c in D['camaras']]; a, b = np.min(P, 0), np.max(P, 0); m = max(1.5, mg*max(b-a)); return (a[0]-m*1.3, b[0]+m*1.3), (a[1]-m, b[1]+m)


def figura_plano(D, AR, cfg, O, out):
    x, y = encuadre(D, O); r = (y[1]-y[0])/(x[1]-x[0]); fig, a = plt.subplots(figsize=(7.2, min(max(7.2*r, 4.5), 9)) if r < 1.25 else (min(9/r+1, 7.2), 9)); cen = np.mean([(q['E']-O[0], q['N']-O[1]) for t in D['tuberias'] for q in t['puntos']], 0)
    if AR and not cfg['desfase']:
        for q in AR: P = q['P']+q['P'][:1]; a.plot([r['E']-O[0] for r in P], [r['N']-O[1] for r in P], '--', color='#4c9900', lw=1.1)
    for t in D['tuberias']:
        P = np.array([(q['E']-O[0], q['N']-O[1]) for q in t['puntos']]); a.plot(*P.T, color=t['color'], lw=1.6); a.plot(*P.T, 'x', color='r', ms=5, mew=1)
        sg = 1 if P[:, 0].mean() >= cen[0] else -1; o, h = ((6*sg, 0), 'left' if sg > 0 else 'right') if t['ns'] else ((0, 7), 'center')
        for k, (p, q) in enumerate(zip(P, t['puntos'])): a.annotate(r2(q['prof']), p, xytext=o, textcoords='offset points', ha=h, va='center', fontsize=6.3, color=t['color'], weight='bold')
        i = int(np.argmax(np.hypot(*np.diff(P, axis=0).T))) if len(P) > 1 else 0; m = (P[i]+P[min(i+1, len(P)-1)])/2 if t['ns'] else P.mean(0); ha = h if t['ns'] else 'center'
        a.annotate(t['nombre'].upper(), m, xytext=(10*sg, 0) if t['ns'] else (0, -11), textcoords='offset points', ha=ha, va='center', fontsize=6.8, weight='bold')
    for c in D['camaras']:
        if c['vertices']: a.fill([v[0]-O[0] for v in c['vertices']], [v[1]-O[1] for v in c['vertices']], fc='#e3c6ee', ec='#7b1fa2', lw=1)
        else: a.plot(c['E']-O[0], c['N']-O[1], 's', color='#7b1fa2', ms=5)
        sg = 1 if c['E']-O[0] > cen[0] else -1; a.annotate(f"CÁMARA {c['id']}" + (f"\n{r2(c['prof'])} m" if c['prof'] else ''), (c['E']-O[0], c['N']-O[1]), xytext=(9*sg, 0), textcoords='offset points', fontsize=5.8, color='#7b1fa2', weight='bold', va='center', ha='left' if sg > 0 else 'right')
    marco(a, x, y, O); fig.tight_layout(); fig.savefig(out, dpi=300); plt.close(fig)


def pasadas(D):
    P = {}
    for t in D['tuberias']:
        for q in t['puntos']: q.get('pasada') and P.setdefault(q['pasada'], []).append((q, t['ns']))
    return P


def figura_esquema(D, O, out):
    """Solo si no hay lamina de IQMaps: une los puntos detectados en una misma pasada."""
    P = pasadas(D); x, y = encuadre(D, O); r = (y[1]-y[0])/(x[1]-x[0]); fig, a = plt.subplots(figsize=(5.4, min(5.4*r, 7)))
    for L in P.values():
        q = np.array(sorted([(i['E']-O[0], i['N']-O[1]) for i, _ in L], key=lambda i: i[0 if L[0][1] else 1])); a.plot(*q.T, color='#f0a020' if L[0][1] else '#2b7de9', lw=6, alpha=.35); a.plot(*q.T, 'x', color='r', ms=5)
    marco(a, x, y, O); fig.tight_layout(); fig.savefig(out, dpi=300); plt.close(fig)


def figura_perfil(G, cfg, out):
    fig, A = plt.subplots(len(G), 1, figsize=(7.2, 2.35*len(G)+.2), squeeze=False); M = 0 if cfg['velocidad_calibrada'] else cfg['margen_v']; zm = max(q['prof'] for t in G for q in t['puntos'])*(1+M)
    for a, t in zip(A[:, 0], G):
        s = [q['s'] for q in t['puntos']]; z = [q['prof'] for q in t['puntos']]; a.axhline(0, color='#ff7f00', lw=1.4); M and a.fill_between(s, [v*(1-M) for v in z], [v*(1+M) for v in z], color=t['color'], alpha=.13, lw=0); a.plot(s, z, color=t['color'], lw=1.4); a.plot(s, z, 'x', color='r', ms=5, mew=1)
        for k, (u, v) in enumerate(zip(s, z)): a.plot([u, u], [0, v], color='#aaa', lw=.5); a.text(u, -.03*zm, f'V{k+1}', ha='center', va='bottom', fontsize=6.5, color='#cc6600'); a.text(u, v*(1+M)+.03*zm, r2(v)+' m', ha='center', va='top', fontsize=6.5, weight='bold')
        for j in range(len(z)-1): a.text((s[j]+s[j+1])/2, (z[j]+z[j+1])/2-.03*zm, f'{100*abs(z[j+1]-z[j])/max(s[j+1]-s[j], .01):.0f} %', ha='center', va='bottom', fontsize=5.8, color='#555')
        W = max(s[-1], .5); st = .25 if zm < 1 else .5 if zm < 3 else 1; a.set_yticks(np.arange(0, 1.17*zm, st)); a.set_ylim(1.17*zm, -.17*zm); a.set_xlim(-.04*W, W*1.04); a.set_title(f"PERFIL LONGITUDINAL – {t['nombre'].upper()}", fontsize=8, weight='bold', loc='left'); a.grid(color='#ddd', lw=.5); a.set_ylabel('PROF. (m)', fontsize=6, color='#555'); a.set_xlabel('DISTANCIA (m)', fontsize=6, color='#555'); a.tick_params(labelsize=6, length=0, colors='#555'); [q.set_visible(False) for q in a.spines.values()]
    fig.tight_layout(); fig.savefig(out, dpi=300); plt.close(fig)


def figura_3d(D, cfg, O, out):
    x, y = encuadre(D, O, .04); fig = plt.figure(figsize=(9, 8)); a = fig.add_subplot(projection='3d', proj_type='ortho', computed_zorder=False)
    for k in np.linspace(0, 1, 11): u = x[0]+(x[1]-x[0])*k; a.plot([u, u], y, [0, 0], color='#ff7f00', lw=.5, alpha=.5); u = y[0]+(y[1]-y[0])*k; a.plot(x, [u, u], [0, 0], color='#ff7f00', lw=.5, alpha=.5)
    for t in D['tuberias']:
        q = np.array([(i['E']-O[0], i['N']-O[1], -i['prof']) for i in t['puntos']]); a.plot(*q.T, color=t['color'], lw=5, solid_capstyle='round'); [a.plot([p[0]]*2, [p[1]]*2, [p[2], 0], color='#999', lw=.6) for p in q]
        if t['ns']: e = q[np.argmin(q[:, 1])]; a.text(e[0], y[0]-.03*(y[1]-y[0]), 0, t['nombre'].upper(), fontsize=8, weight='bold', color=t['color'], ha='center', va='top')
        else: e = q[np.argmax(q[:, 0])]; a.text(x[1]+.02*(x[1]-x[0]), e[1], 0, t['nombre'].upper(), fontsize=8, weight='bold', color=t['color'])
    for c in D['camaras']:
        w = c['vertices'] or [[c['E']+i, c['N']+j] for i, j in ((-.3, -.3), (.3, -.3), (.3, .3), (-.3, .3))]; w = [(p[0]-O[0], p[1]-O[1]) for p in w+w[:1]]; h = c['prof'] or 0
        for z in (0, -h): a.plot(*zip(*w), [z]*len(w), color='#7b1fa2', lw=1.3)
        for p in w: a.plot([p[0]]*2, [p[1]]*2, [0, -h], color='#7b1fa2', lw=1)
        a.text(x[0]-.02*(x[1]-x[0]), c['N']-O[1]+(.04*(y[1]-y[0]) if any(0 < c['N']-k['N'] < 2 for k in D['camaras']) else 0), 0, f"CÁMARA {c['id']}", fontsize=8, weight='bold', color='#7b1fa2', ha='right')
    a.set_box_aspect([b-c for c, b in (a.get_xlim(), a.get_ylim(), a.get_zlim())], zoom=1.05); a.view_init(*cfg['vista_3d']); a.set_axis_off(); fig.savefig(out, dpi=300); plt.close(fig)
    from PIL import Image, ImageOps
    im = Image.open(out).convert('RGB'); b = ImageOps.invert(im).getbbox(); im.crop((b[0]-20, b[1]-20, b[2]+20, b[3]+20)).save(out)


# ------------------------------------------------------------------ Word
def componer(D, AR, cfg, F, out, pag):
    p = cfg['proyecto']; T = D['tuberias']; C = D['camaras']; sis = f"{cfg['datum']}, UTM {cfg['zona']}".upper(); M = f"{cfg['margen_v']*100:.0f} %"; X = [q for t in T for q in t['puntos']]
    I = Inf({**p, 'activo': p.get('activo', 'Prospección ' + p['sector']), 'encabezado': p.get('encabezado', 'INFORME TÉCNICO PROSPECCIÓN STREAM DP')}); d = I.d; nt = lambda L: lista([str(t['id']) for t in L]); art = p.get('sector_articulo', p['sector'])
    for q in d.paragraphs:
        if 'Leica DS-2000' in q.text: q.runs[0].text = 'Prospección Geofísica con Georradar IDS Stream DP'; [setattr(x, 'text', '') for x in q.runs[1:]]
    q = d.add_paragraph(); q.paragraph_format.page_break_before = True; q.paragraph_format.space_after = Pt(10); r = q.add_run('ÍNDICE'); r.font.size = Pt(16); r.font.name = 'Cairo ExtraBold'; r.font.color.rgb = RGBColor.from_string(VERDE); marca = q
    a2 = lista([f"{a.get('articulo', 'la')} {a['nombre']}, de aproximadamente {ent(a['m2'])} m²" for a in AR]) if AR else ''; NS = [t for t in T if t['ns']]; EO = [t for t in T if not t['ns']]; n1 = len(T) == 1; zz = [q['prof'] for q in X]
    I.H('GLOSARIO', salto=True)
    G = [('GPR (Ground Penetrating Radar / Georradar)', 'Instrumento geofísico que utiliza ondas electromagnéticas para detectar estructuras subterráneas sin necesidad de excavación.'),
         ('Georradar IDS Stream DP', 'Equipo de prospección GPR terrestre multicanal, de 600 MHz, con 30 canales en doble polarización (19 VV y 11 HH). Registra una franja de terreno en cada pasada.'),
         ('Grilla de prospección', 'Conjunto de pasadas realizadas con el georradar sobre el área de interés, que permite cubrir la superficie de forma sistemática.'),
         ('UTM (Universal Transverse Mercator)', 'Sistema de coordenadas cartográficas que divide la superficie terrestre en zonas para representar posiciones con precisión.')]
    if cfg['gnss']: G.append(('RTK (Real Time Kinematic)', 'Método de posicionamiento satelital en tiempo real que corrige las coordenadas del receptor con precisión centimétrica.'))
    G += [('Radargrama', 'Imagen generada por el GPR que muestra las reflexiones de las ondas electromagnéticas en el subsuelo.'), ('Hipérbola (en radargrama)', 'Forma característica de las reflexiones en los registros GPR que evidencian tuberías, otras estructuras lineales u objetos puntuales enterrados.'),
          ('Clave (top) de la tubería', 'Parte superior de la tubería. Corresponde a la reflexión registrada por el georradar y es el punto hasta donde se mide la profundidad informada.'), ('Velocidad de propagación', 'Velocidad de la onda electromagnética en el suelo. Se utiliza para convertir el tiempo de viaje registrado en profundidad.'),
          ('Prospección Geofísica No Invasiva', 'Método de exploración del subsuelo que no requiere excavaciones ni perforaciones, adecuado para estudios preventivos o de infraestructura.'), ('Replanteo', 'Marcado en terreno de los elementos detectados para su verificación física.')]
    for a, b in G: I.B(b, a)
    I.H('INTRODUCCIÓN', salto=True)
    for x in cfg['introduccion'] or [f"En el presente informe se expone la metodología de trabajo aplicada en la prospección geofísica realizada en {art} y los resultados obtenidos." + (f" Se prospect{'ó' if len(AR) == 1 else 'aron'} {a2}." if AR else '')]: I.P(x.replace('{areas}', a2))
    I.P(f"Se identific{'ó un trazado lineal compatible' if n1 else 'aron '+fem(len(T))+' trazados lineales compatibles'} con tuberías enterradas" + (f" y se registr{'ó una cámara' if len(C) == 1 else 'aron '+num(len(C))+' cámaras'}" if C else '') + '. Estas señales no deben descartarse, ya que su análisis permite mantener un enfoque preventivo y reducir el riesgo de daños durante futuras intervenciones.')
    I.H('OBJETIVO')
    for x in cfg.get('objetivos') or ['Documentar el procedimiento de prospección realizado en el área definida.', 'Determinar la ubicación en planta y la profundidad de las tuberías enterradas presentes en el área.', 'Analizar las señales registradas e indicar las que requieren verificación.', 'Contribuir a la prevención de riesgos asociados a futuras actividades de intervención en el sector.']: I.B(x)
    I.H('SECTOR DE INTERÉS Y EQUIPO UTILIZADO', 2)
    I.P(f"{cfg['sector_interes'] or 'El sector de interés corresponde a ' + art + '.'} Para la prospección se empleó un georradar terrestre multicanal IDS Stream DP, de Leica Geosystems" + (f", y un receptor GNSS {cfg['gnss']} para la georreferenciación" if cfg['gnss'] else '') + '.' + (f" La conversión de tiempo a profundidad se realizó con una velocidad de propagación de {co(cfg['v'])} m/ns." if cfg['v'] else '') + f" Las coordenadas se encuentran referidas al sistema UTM, Datum {cfg['datum']}, Zona {cfg['zona']}.")
    if cfg['ubicacion']: I.img(cfg['ubicacion'], 13, 9.5); I.cap('Ubicación del sector prospectado.')
    I.H('METODOLOGÍA DE TRABAJOS REALIZADOS', salto=True); I.P('El levantamiento geofísico de carácter no destructivo se ejecutó de la siguiente manera:')
    PS = pasadas(D); lo, tr = [sum(L[0][1] is b for L in PS.values()) for b in (False, True)]
    for x in (['Se definieron los vértices de las áreas de estudio (ver Tabla 1).'] if AR else []) + ['Se recorrió el área con el georradar IDS Stream DP mediante pasadas ' + ('en dos direcciones' if lo and tr else 'paralelas') + (', con georreferenciación RTK.' if cfg['gnss'] else '.'), 'Los datos se procesaron en el software IQMaps, donde se identificaron las reflexiones y se asociaron en trazados, registrando la profundidad de cada punto.', 'Las detecciones se exportaron a un plano georreferenciado' + (', junto con las cámaras.' if C else '.'), 'Con esta información se elaboraron el plano de prospección, los perfiles longitudinales y la modelación 3D.'] + cfg['metodologia_extra']: I.B(x)
    if not cfg['cota']: I.P('El levantamiento no incluye la cota de terreno, por lo que en este informe las profundidades se expresan respecto de la superficie.')
    if AR:
        I.tabla(f'COORDENADAS DE LOS VÉRTICES ({sis})', ['VÉRTICE', 'NORTE', 'ESTE', 'ÁREA'], [[v['id'], f"{v['N']:.3f}", f"{v['E']:.3f}", a['nombre'].upper()] for a in AR for v in a['P']], [1400, 2500, 2500, 2200])
        if cfg['desfase'] or cfg['posicion']: I.cap('Coordenadas sujetas a verificación: ver consideración de posición en las conclusiones.', False)
    I.H('GRILLA DE PROSPECCIÓN Y PROCESAMIENTO' if not cfg['radargramas'] else 'GRILLA DE PROSPECCIÓN Y RADARGRAMAS', salto=True)
    if PS: I.P(f"Las tuberías se identificaron en {len(PS)} pasada{'s' if len(PS) > 1 else ''}" + (f": {num(lo)} que cruza{'n' if lo > 1 else ''} las tuberías de orientación este–oeste y {num(tr)} que cruza{'n' if tr > 1 else ''} las de orientación norte–sur. Recorrer el área en dos direcciones permite detectar estructuras con distinta orientación." if lo and tr else '.'))
    if cfg['grilla']: I.img(cfg['grilla'], 14, 12.5); I.cap('Pasadas realizadas con georradar IDS Stream DP.')
    elif F.get('esq'): I.img(F['esq'], 10.5, 12); I.cap('Esquema de las pasadas con detecciones, dibujado a partir de la posición de los puntos identificados.')
    I.P('Las estructuras lineales enterradas se representan en los radargramas como reflejos hiperbólicos. Su repetición en pasadas sucesivas permite estimar la ubicación y continuidad de cada trazado. La profundidad se mide hasta el vértice de la hipérbola, que corresponde a la clave de la tubería.')
    if cfg['radargramas']: I.rejilla(cfg['radargramas'], 7); I.cap('Radargramas obtenidos con georradar IDS Stream DP.')
    if cfg['iq'].get('filtros'):
        FN = {'Filtro pasabanda': 'Reducir el ruido fuera de la banda útil', 'Ajuste de superficie': 'Referir la profundidad al nivel del suelo', 'Remoción de fondo': 'Atenuar bandas horizontales', 'Ganancia suavizada': 'Compensar la atenuación con la profundidad', 'Migración': 'Concentrar las hipérbolas en su origen'}
        I.tabla('PROCESAMIENTO APLICADO EN IQMAPS', ['ETAPA', 'PARÁMETRO', 'FINALIDAD'], [[k, v, FN[k]] for k, v in cfg['iq']['filtros'].items()] + [['Velocidad', f"{co(cfg['v'])} m/ns", 'Convertir tiempo en profundidad']], [2100, 3900, 3300])
    I.H('ANÁLISIS DE LA PROSPECCIÓN', salto=True); I.P('En esta sección se presentan el plano con la ubicación de las detecciones (6.1), los perfiles longitudinales de cada tubería (6.2) y la modelación 3D (6.3).')
    I.H('PLANO DE PROSPECCIÓN', 2); ori = lista([f"{'la tubería' if len(L) == 1 else 'las tuberías'} {nt(L)} {'sigue' if len(L) == 1 else 'siguen'} una orientación aproximada {o}" for L, o in ((NS, 'norte–sur'), (EO, 'este–oeste')) if L])
    I.P(f"En planta, {ori}. {cfg['camaras_texto'] + ' ' if cfg['camaras_texto'] else ''}El georradar registra la clave, por lo que la posición en planta puede presentar un leve desplazamiento respecto del eje de la tubería.")
    sv = [t for t in T if t['servicio'] != 'No identificado']
    I.tabla('RESUMEN DE TUBERÍAS DETECTADAS', ['TUBERÍA', 'ORIENTACIÓN', 'PUNTOS', 'LARGO (m)', 'PROFUNDIDAD (m)', 'SERVICIO'], [[str(t['id']), rumbo(t['az']).capitalize(), len(t['puntos']), co(t['L']), f"{rc(min(q['prof'] for q in t['puntos']))} – {rc(max(q['prof'] for q in t['puntos']))}", t['servicio'] + (' (*)' if t in sv else '')] for t in T], [1100, 1700, 1000, 1200, 1800, 2600])
    if sv: I.cap(cfg.get('nota_servicio', '(*) Servicio asignado durante la interpretación; requiere respaldo con planos de redes o inspección.'), False)
    I.img(F['plano'], 16, 19); I.cap('Plano de prospección: tuberías con su profundidad a la clave en metros' + (' y cámaras.' if C else '.'))
    I.H('PERFILES LONGITUDINALES', 2)
    I.P('Los perfiles muestran la profundidad de la clave bajo la superficie del terreno, representada como un nivel horizontal. Entre puntos medidos la tubería se dibuja en línea recta.' + ('' if cfg['velocidad_calibrada'] else f' La franja sombreada indica la variación de profundidad con una velocidad {M} menor o mayor.') + ' Los porcentajes indican la pendiente de cada tramo, válida solo si sus puntos pertenecen al mismo elemento. La escala vertical está exagerada.').paragraph_format.keep_with_next = True
    for G_, f in F['perf']: I.img(f, 16.5, 17.5); I.cap(f"Perfil{'es' if len(G_) > 1 else ''} longitudinal{'es' if len(G_) > 1 else ''} de {'las tuberías' if len(G_) > 1 else 'la tubería'} {nt(G_)}.")
    I.H('MODELACIÓN 3D', 2); I.P('La modelación 3D integra las tuberías, ubicadas según las profundidades medidas' + (', y las cámaras' if C else '') + '. La superficie se representa plana y sin exageración vertical.').paragraph_format.keep_with_next = True
    I.img(F['3d'], 16, 13); I.cap('Modelación 3D de los elementos detectados bajo la superficie.')
    if cfg['vista_iqmaps']: I.img(cfg['vista_iqmaps'], 14, 8.5); I.cap('Visualización 3D de los elementos en IQMaps.')
    if cfg['fotos']: I.H('APOYO FOTOGRÁFICO', salto=True); I.rejilla(cfg['fotos'], 8); I.cap('Imágenes de apoyo del sector prospectado.')
    I.H('TABLA DE PROFUNDIDADES' + (' Y CÁMARAS' if C else ''), salto=True); I.P(f"Las tablas siguientes presentan las coordenadas de los puntos detectados, en sistema {cfg['datum']} UTM Zona {cfg['zona']}, con la profundidad medida hasta la clave.")
    z = cfg['cota']; I.tabla('COORDENADAS Y PROFUNDIDAD DE LOS PUNTOS DE TUBERÍA', ['PUNTO', 'NORTE', 'ESTE'] + (['COTA'] if z else []) + ['DESCRIPTOR', 'PROF. (m)'], [[q['id'], f"{q['N']:.3f}", f"{q['E']:.3f}"] + ([f"{q['Z']:.3f}"] if z else []) + [t['nombre'].upper(), r2(q['prof'])] for t in T for q in t['puntos']], [1500, 1900, 1900] + ([1300] if z else []) + [1800, 1300])
    if cfg['v']: I.cap(f"Profundidades calculadas con velocidad de {co(cfg['v'])} m/ns" + (', calibrada en terreno.' if cfg['velocidad_calibrada'] else ', sin calibración en terreno.'), False)
    if C: I.tabla('COORDENADAS Y PROFUNDIDAD DE LAS CÁMARAS', ['CÁMARA', 'NORTE', 'ESTE', 'PROF. (m)'], [[f"CÁMARA {c['id']}", f"{c['N']:.3f}", f"{c['E']:.3f}", r2(c['prof']) if c['prof'] else '–'] for c in C], [1900, 2200, 2200, 1500]); I.cap('Coordenadas del centro de cada cámara. Profundidad según el registro del proyecto.', False)
    I.H('CONCLUSIONES', salto=True)
    I.P(f"En {art} se identific{'ó un trazado compatible' if n1 else 'aron '+fem(len(T))+' trazados compatibles'} con tuberías enterradas, con profundidades a la clave {rango([float(r2(v)) for v in zz])}. En planta, {ori}." + (' ' + ' '.join(f"La {t['nombre'].lower()} se interpreta como {t['servicio'].lower()}." for t in sv) if sv else '') + (f" También se registr{'ó una cámara' if len(C) == 1 else 'aron '+num(len(C))+' cámaras'}." if C else ''))
    s3 = sorted(X, key=lambda q: q['prof'])[:3]; I.P(f"Los puntos más superficiales son {lista([q['id']+' ('+rc(q['prof'])+' m)' for q in s3])}. Son los de mayor exposición ante una excavación y deben verificarse primero.")
    I.P('Los resultados deben interpretarse con las siguientes consideraciones:')
    if cfg['posicion'] or cfg['desfase']: I.B(cfg['posicion'] or 'Parte de las detecciones queda fuera del perímetro definido por los vértices, lo que puede indicar un desfase de georreferenciación. Debe verificarse la posición en terreno antes de replantear o excavar.', 'Posición')
    if cfg['v'] and not cfg['velocidad_calibrada']: I.B(f"La velocidad de {co(cfg['v'])} m/ns no fue calibrada en terreno. Si la velocidad real fuera hasta {M} menor o mayor, las profundidades variarían en la misma proporción.", 'Profundidad')
    pe = [t for t in T if t['pend'] >= cfg['pendiente_aviso'] and len(t['puntos']) > 1]
    if pe: I.B(f"{'La tubería' if len(pe) == 1 else 'Las tuberías'} {nt(pe)} presenta{'' if len(pe) == 1 else 'n'} pendientes medias " + (f"de {pe[0]['pend']:.0f} %" if len(pe) == 1 else f"de {min(t['pend'] for t in pe):.0f} a {max(t['pend'] for t in pe):.0f} %") + ', inusuales para una red enterrada. Debe verificarse que los puntos de cada trazado correspondan al mismo elemento.', 'Continuidad')
    for t in T:
        for q in t.get('por_verificar', []): I.B(f"En la {t['nombre'].lower()} se registró un punto adicional a {rc(q['prof'])} m, entre V{q['entre'][0]} y V{q['entre'][1]}. No se incorporó al trazado y podría corresponder a otro elemento.", 'Punto por verificar')
    I.B('Los trazados son interpretaciones geofísicas y no una verificación directa. El georradar no determina material, diámetro ni contenido. El servicio de cada tubería debe confirmarse con planos de redes.', 'Identificación')
    for x in cfg['consideraciones_extra']: I.B(x)
    I.P('Se recomienda ejecutar calicatas o excavaciones controladas, comenzando por los puntos más superficiales.' + ('' if cfg['velocidad_calibrada'] else ' Medir la profundidad real de una tubería descubierta permitirá calibrar la velocidad y ajustar todas las profundidades de este informe.'))
    for x in cfg['conclusiones_extra']: I.P(x)
    if not z: I.P('Asimismo, se recomienda incorporar la cota de terreno mediante un levantamiento topográfico, de modo de obtener cotas de clave y mejorar la planificación de futuros trabajos en el sector.')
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
    d.core_properties.title = f"Informe Técnico Prospección Geofísica con Georradar IDS Stream DP - {p['sector']}"; d.core_properties.author = 'Torque Ingeniería SpA'; d.save(out); return [t for _, t in I.toc]


# ------------------------------------------------------------------ entregables
def s_dxf(D, AR, cfg, path):
    import ezdxf
    from ezdxf import bbox, colors
    d = ezdxf.new('R2010', setup=True); m = d.modelspace(); d.header['$INSUNITS'] = 6; d.header['$PDMODE'] = 35; d.header['$PDSIZE'] = .15; T = D['tuberias']; VE = 2
    for n, c in {'PERIMETRO': 3, 'VERTICES': 7, 'CAMARAS': 6, 'PERFIL_MARCO': 8, 'PERFIL_TERRENO': 32, 'PERFIL_CLAVE': 5, 'PERFIL_TEXTO': 7}.items(): d.layers.add(n, color=c)
    tx = lambda s, x, y, h, l: m.add_text(asc(s), dxfattribs={'layer': l, 'height': h}).set_placement((x, y)); zc = lambda q: (q['Z'] if cfg['cota'] else 0)-q['prof']
    for a in AR:
        m.add_lwpolyline([(v['E'], v['N']) for v in a['P']], close=True, dxfattribs={'layer': 'PERIMETRO'})
        for v in a['P']: m.add_circle((v['E'], v['N']), .1, dxfattribs={'layer': 'VERTICES'}); tx(v['id'], v['E']+.15, v['N']+.15, .2, 'VERTICES')
    for c in D['camaras']:
        if c['vertices']: m.add_lwpolyline([tuple(v) for v in c['vertices']], close=True, dxfattribs={'layer': 'CAMARAS'})
        m.add_point((c['E'], c['N'], -(c['prof'] or 0)), dxfattribs={'layer': 'CAMARAS'}); tx(f"CAM{c['id']}" + (f" h={c['prof']:.2f}" if c['prof'] else ''), c['E']+.15, c['N']+.15, .15, 'CAMARAS')
    XX = [q['E'] for t in T for q in t['puntos']] + [v['E'] for a in AR for v in a['P']]; YY = [q['N'] for t in T for q in t['puntos']] + [v['N'] for a in AR for v in a['P']]; x0 = max(XX)+6; y0 = max(YY)
    for t in T:
        la = f"LINEAL_TUBERIA_{t['id']}"; rgb = colors.rgb2int(tuple(int(t['color'][i:i+2], 16) for i in (1, 3, 5)))
        for n in (la, la+'_3D'): l = d.layers.add(n); l.dxf.true_color = rgb
        P = t['puntos']; len(P) > 1 and (m.add_lwpolyline([(q['E'], q['N']) for q in P], dxfattribs={'layer': la}), m.add_polyline3d([(q['E'], q['N'], zc(q)) for q in P], dxfattribs={'layer': la+'_3D'}))
        for q in P: m.add_point((q['E'], q['N'], zc(q)), dxfattribs={'layer': la+'_3D'}); tx(f"{q['id']} h={r2(q['prof'])}", q['E']+.12, q['N']+.12, .15, la)
        if len(P) < 2: continue
        H = math.ceil(max(q['prof'] for q in P)*2+.5)/2*VE; W = t['L']; m.add_lwpolyline([(x0, y0), (x0+W, y0), (x0+W, y0-H), (x0, y0-H)], close=True, dxfattribs={'layer': 'PERFIL_MARCO'}); tx(f"PERFIL LONGITUDINAL - TUBERIA {t['id']} - EXAGERACION VERTICAL {VE}X", x0, y0+.7, .25, 'PERFIL_TEXTO')
        for h in np.arange(0, H/VE+.01, .5): m.add_line((x0, y0-h*VE), (x0+W, y0-h*VE), dxfattribs={'layer': 'PERFIL_MARCO'}); tx(f'{h:.2f}', x0-.7, y0-h*VE-.08, .18, 'PERFIL_TEXTO')
        m.add_line((x0, y0), (x0+W, y0), dxfattribs={'layer': 'PERFIL_TERRENO'}); m.add_lwpolyline([(x0+q['s'], y0-q['prof']*VE) for q in P], dxfattribs={'layer': 'PERFIL_CLAVE'})
        for k, q in enumerate(P, 1): m.add_line((x0+q['s'], y0), (x0+q['s'], y0-q['prof']*VE), dxfattribs={'layer': 'PERFIL_MARCO'}); tx(f'V{k}', x0+q['s'], y0+.15, .18, 'PERFIL_TEXTO'); tx(r2(q['prof']), x0+q['s']+.06, y0-q['prof']*VE-.28, .18, 'PERFIL_TEXTO')
        y0 -= H+2
    b = bbox.extents(m); d.set_modelspace_vport(height=b.size.y*1.1, center=(b.center.x, b.center.y)); d.saveas(path)


def s_csv(D, cfg, path):
    M = 0 if cfg['velocidad_calibrada'] else cfg['margen_v']
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f, delimiter=';'); w.writerow('ID TIPO NORTE ESTE COTA_TERRENO PROF_m COTA_ANOMALIA ERROR_PROF DETALLE ELEMENTO_LINEAL TIPO_PROBABLE CONFIANZA MOTIVO_CONFIANZA DENTRO_PERIMETRO'.split()); si = lambda q: {True: 'SI', False: 'NO'}.get(q['dentro'], '')
        for t in D['tuberias']:
            for q in t['puntos']: z = q.get('Z'); w.writerow([q['id'], 'ELEMENTO LINEAL', f"{q['N']:.3f}", f"{q['E']:.3f}", '' if z is None else f'{z:.3f}', r2(q['prof']), '' if z is None else f"{z-q['prof']:.3f}", f"{q['prof']*M:.2f}" if M else '', 'profundidad a la clave', t['nombre'].upper(), t['servicio'], q.get('confianza') or '', q.get('motivo') or '', si(q)])
            for q in t.get('por_verificar', []): w.writerow([f"TUB{t['id']}-PV", 'POR VERIFICAR', '', '', '', r2(q['prof']), '', '', f"en IQMaps entre V{q['entre'][0]} y V{q['entre'][1]}; sin posición en el DWG", t['nombre'].upper(), '', '', '', ''])
        for c in D['camaras']: w.writerow([f"CAM{c['id']}", 'CAMARA', f"{c['N']:.3f}", f"{c['E']:.3f}", '', r2(c['prof']) if c['prof'] else '', '', '', 'centro de la cámara; profundidad según el proyecto', '', 'Cámara', '', '', si(c)])


def s_rep(D, cfg, path):
    """Trimble Access: Punto,Norte,Este,Cota,Descripcion. Lineales 301..., camaras 801...; cota vacia si no se midio."""
    c = {'lin_base': 300, 'cam_base': 800, **cfg['replanteo']}; X = [(t, q) for t in D['tuberias'] for q in t['puntos']]; k = 10 if len(X) > 99 else 1
    with open(path, 'w', newline='', encoding='ascii') as f:
        for i, (t, q) in enumerate(X, 1): f.write(f"{c['lin_base']*k+i},{q['N']:.3f},{q['E']:.3f},{'' if q.get('Z') is None else '%.3f' % q['Z']},{limpio(q['id']+' PROF '+r2(q['prof']))}\r\n")
        for i, q in enumerate(D['camaras'], 1): f.write(f"{c['cam_base']*k+i},{q['N']:.3f},{q['E']:.3f},,{limpio('CAM'+str(q['id'])+(' PROF '+r2(q['prof']) if q['prof'] else ''))}\r\n")


def s_kml(D, AR, cfg, path):
    from pyproj import Transformer
    T = Transformer.from_crs(epsg(cfg), 4326, always_xy=True); co_ = lambda P: ' '.join('%.8f,%.8f,0' % T.transform(*p) for p in P); L = ['<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document>', f"<name>{escape('Prospección Stream DP – '+cfg['proyecto']['sector'])}</name>"]
    po = lambda n, P, c, ds='': f'<Placemark><name>{escape(n)}</name><description>{escape(ds)}</description><Style><LineStyle><color>{c}</color><width>2</width></LineStyle><PolyStyle><color>22{c[2:]}</color></PolyStyle></Style><Polygon><outerBoundaryIs><LinearRing><coordinates>{co_(P+P[:1])}</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>'
    pt = lambda n, q, ds: f'<Placemark><name>{escape(n)}</name><description>{escape(ds)}</description><Style><IconStyle><scale>0.5</scale></IconStyle><LabelStyle><scale>0.6</scale></LabelStyle></Style><Point><coordinates>{co_([(q["E"], q["N"])])}</coordinates></Point></Placemark>'
    if AR: L += ['<Folder><name>Perímetro</name>'] + [po(a['nombre'].capitalize(), [(v['E'], v['N']) for v in a['P']], 'ff2d9a6a', f"{a['m2']:.0f} m²" + ('. Posición por verificar' if cfg['desfase'] else '')) for a in AR] + ['</Folder>']
    for t in D['tuberias']:
        c = t['color']; P = t['puntos']; z = [q['prof'] for q in P]; L.append(f"<Folder><name>{t['nombre']}</name>")
        if len(P) > 1: L.append(f"<Placemark><name>{t['nombre']}</name><description>{escape(t['servicio'])}. Largo {t['L']:.2f} m. Profundidad {r2(min(z))} a {r2(max(z))} m</description><Style><LineStyle><color>ff{c[5:7]}{c[3:5]}{c[1:3]}</color><width>4</width></LineStyle></Style><LineString><tessellate>1</tessellate><coordinates>{co_([(q['E'], q['N']) for q in P])}</coordinates></LineString></Placemark>")
        L += [pt(q['id'], q, f"Profundidad {r2(q['prof'])} m") for q in P] + ['</Folder>']
    for c in D['camaras']: n, ds = f"Cámara {c['id']}", f"Profundidad {r2(c['prof'])} m" if c['prof'] else ''; L.append(po(n, [tuple(v) for v in c['vertices']], 'ffa21f7b', ds) if c['vertices'] else pt(n, c, ds))
    open(path, 'w', encoding='utf-8').write('\n'.join(L)+'</Document></kml>')


def s_pdf(D, AR, cfg, F, path):
    p = cfg['proyecto']; T = D['tuberias']; n = [0]; pie = f"Torque Ingeniería SpA · {p['sector']} · Georradar IDS Stream DP · Levantamiento {p['fecha']} · {cfg['datum']} UTM {cfg['zona']}"
    with PdfPages(path) as pdf:
        def hoja(t): f = plt.figure(figsize=(16.54, 11.69)); n[0] += 1; f.text(.05, .95, t, fontsize=15, weight='bold', color='#4A5312'); f.text(.05, .025, pie, fontsize=8); f.text(.95, .025, str(n[0]), fontsize=8, ha='right'); return f
        def im(f, q, c, t=''): a = f.add_axes(c); a.imshow(plt.imread(q), interpolation='lanczos'); a.axis('off'); a.set_anchor('N'); t and a.set_title(t, y=-.06, fontsize=10, style='italic')
        fin = lambda f: (pdf.savefig(f, dpi=200), plt.close(f))
        f = hoja('PLANTA DE TUBERÍAS Y CÁMARAS' if D['camaras'] else 'PLANTA DE TUBERÍAS'); im(f, F['plano'], [.03, .06, .60, .86]); L = [f"{a['nombre'].capitalize()}: {ent(a['m2'])} m²" for a in AR] + ['']
        for t in T: L += [f"{t['nombre']} – {t['servicio']}", f"  {len(t['puntos'])} puntos · {co(t['L'])} m · clave entre {rc(min(q['prof'] for q in t['puntos']))} y {rc(max(q['prof'] for q in t['puntos']))} m"]
        L += ['', 'Números: profundidad a la clave (m)'] + ([f"Velocidad {co(cfg['v'])} m/ns" + ('' if cfg['velocidad_calibrada'] else ', sin calibrar')] if cfg['v'] else []) + (['Posición por verificar antes de replantear'] if cfg['desfase'] or cfg['posicion'] else []); f.text(.66, .88, '\n'.join(L), fontsize=10.5, va='top', linespacing=1.55); fin(f)
        for G, q in F['perf']: f = hoja('PERFILES LONGITUDINALES'); im(f, q, [.06, .06, .88, .86]); fin(f)
        f = hoja('MODELACIÓN 3D (SIN EXAGERACIÓN VERTICAL)'); im(f, F['3d'], [.08, .07, .84, .85]); fin(f)
        g = cfg['grilla'] or F.get('esq')
        if g: f = hoja('PASADAS REALIZADAS' if cfg['grilla'] else 'ESQUEMA DE PASADAS CON DETECCIONES'); im(f, g, [.08, .07, .84, .85]); fin(f)
        for t, K in (('RADARGRAMAS', cfg['radargramas']), ('APOYO FOTOGRÁFICO', cfg['fotos'])):
            for i in range(0, len(K), 4):
                f = hoja(t); G = K[i:i+4]
                for k, q in enumerate(G): im(f, q['archivo'], [.05+.46*(k % 2), (.53 if len(G) > 2 else .12)-.44*(k//2), .44, .38 if len(G) > 2 else .78], q['pie'])
                fin(f)
        R = [[q['id'], f"{q['N']:.3f}", f"{q['E']:.3f}", r2(q['prof']), t['nombre'].upper()] for t in T for q in t['puntos']] + [[f"CAM{c['id']}", f"{c['N']:.3f}", f"{c['E']:.3f}", r2(c['prof']) if c['prof'] else '–', 'CÁMARA'] for c in D['camaras']]
        for i in range(0, len(R), 34):
            f = hoja('TABLA DE PUNTOS'); a = f.add_axes([.05, .06, .9, .85]); a.axis('off'); tb = a.table(R[i:i+34], colLabels=['PUNTO', 'NORTE', 'ESTE', 'PROF. (m)', 'DESCRIPTOR'], colWidths=[.12, .17, .17, .12, .18], loc='upper center', cellLoc='center'); tb.auto_set_font_size(False); tb.set_fontsize(9.5); tb.scale(1, 1.5)
            for (u, _), c in tb.get_celld().items():
                c.set_linewidth(.4); c.set_facecolor('#4A5312' if u == 0 else '#E7E6E6' if u % 2 == 0 else 'w')
                if u == 0: c.get_text().set_color('w'); c.get_text().set_weight('bold')
            fin(f)


def main():
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    cfg, D, AR, av = cargar(sys.argv[1]); sal = sys.argv[2]; f = f'{sal}/figuras/'; os.makedirs(f, exist_ok=True); T = D['tuberias']; X = [q for t in T for q in t['puntos']]; O = (math.floor(min(q['E'] for q in X)), math.floor(min(q['N'] for q in X))); plt.rcParams['font.family'] = 'DejaVu Sans'
    F = {'plano': f+'plano.png', '3d': f+'modelo_3d.png', 'perf': []}; figura_plano(D, AR, cfg, O, F['plano']); figura_3d(D, cfg, O, F['3d'])
    if not cfg['grilla'] and pasadas(D): F['esq'] = f+'pasadas.png'; figura_esquema(D, O, F['esq'])
    for L in ([t for t in T if t['ns'] and len(t['puntos']) > 1], [t for t in T if not t['ns'] and len(t['puntos']) > 1]):
        for i in range(0, len(L), 3): q = f"{f}perfil_{len(F['perf'])+1}.png"; figura_perfil(L[i:i+3], cfg, q); F['perf'].append((L[i:i+3], q))
    base = re.sub(r'[^A-Za-z0-9]+', '_', sin_tildes(cfg['proyecto']['sector'])).strip('_'); j = lambda n: os.path.join(sal, n); out = j(f'Informe_Tecnico_StreamDP_{base}.docx'); tit = componer(D, AR, cfg, F, out, {}); pg = paginas(out, tit)
    if pg: componer(D, AR, cfg, F, out, pg)
    S = [j(f"Anomalias{'_Perfiles' if F['perf'] else ''}_{base}.dxf"), j(f'Anomalias_{base}.pdf'), j(f'Anomalias_{base}.csv'), j(f'Replanteo_{base}.csv'), j(f'Anomalias_{base}.kml')]
    s_dxf(D, AR, cfg, S[0]); s_pdf(D, AR, cfg, F, S[1]); s_csv(D, cfg, S[2]); s_rep(D, cfg, S[3]); s_kml(D, AR, cfg, S[4]); z = j(f'Entregables_{base}.zip')
    with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as q: [q.write(i, os.path.basename(i)) for i in [out, *S]]
    oc = None
    if cfg.get('informe_cliente', True):                    # Informe Entrega Cliente (cliente/informe_cliente.py)
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cliente')); import informe_cliente as IC
        oc = j(f'Informe_Entrega_Cliente_StreamDP_{base}.docx'); raiz = os.path.dirname(os.path.abspath(sys.argv[1]))
        C = IC.desde_stream(D, AR, cfg, F, raiz, dict(zip(['informe', 'dxf', 'pdf', 'csv', 'rep', 'kml'], [out, *S])), sys.modules[__name__])
        LC = IC.generar_km42(C, oc, {**cfg['proyecto'], 'activo': cfg['proyecto'].get('activo', 'Prospección ' + cfg['proyecto']['sector'])}, 'Georradar IDS Stream DP', (cfg.get('cliente') or {}).get('encabezado') or 'INFORME ENTREGA CLIENTE STREAM DP',
                        f"Informe Entrega Cliente - Prospección con Georradar IDS Stream DP - {cfg['proyecto']['sector']}")
        with zipfile.ZipFile(z, 'a', zipfile.ZIP_DEFLATED) as q: [q.write(x, os.path.basename(x)) for x in LC]
    print('Archivos:', *[os.path.basename(i) for i in [out, *(LC if oc else []), *S, z]], sep='\n  '); [print(f"  {t['nombre']}: {len(t['puntos'])} puntos, {t['L']:.2f} m, azimut {t['az']:.0f}, pendiente media {t['pend']:.0f} %") for t in T]; [print(f"  {a['nombre']}: {a['m2']:.1f} m2") for a in AR]; [print('AVISO:', a) for a in av]


if __name__ == '__main__': main()
