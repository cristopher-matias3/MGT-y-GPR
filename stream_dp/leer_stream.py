#!/usr/bin/env python3
"""Lee los datos de un levantamiento con georradar IDS Stream DP y arma datos.json para informe_stream.py.

Uso: python3 leer_stream.py salida --dwg exportado.dwg [--iqproj proyecto.iqproj]
DWG : polilineas 3D (z = -profundidad), achurados de camaras y puntos COGO de Civil 3D.
iqproj: nombre y profundidad de cada punto picado, velocidad, filtros y pasadas. No trae coordenadas.
Cruza ambos archivos e informa las diferencias en "avisos". No corrige nada en silencio.
"""
import argparse, base64, json, math, os, re, struct, subprocess, unicodedata, xml.etree.ElementTree as ET
AQUI = os.path.dirname(os.path.abspath(__file__)); DT = 0.125e-9      # s por muestra: deducido de un proyecto; se comprueba contra el DWG
asc = lambda s: unicodedata.normalize('NFD', s).encode('ascii', 'ignore').decode().upper()
COL = {1: '#c62828', 2: '#b8860b', 3: '#1a7f37', 4: '#00838f', 5: '#1f5fd0', 6: '#7b1fa2', 30: '#e65100'}


def dwg(f, tmp):
    node = os.environ.setdefault('TRQI_NODE', os.path.expanduser('~/.cache/trqi_dwg')); os.makedirs(node, exist_ok=True)
    if not os.path.isdir(node + '/node_modules/@mlightcad/libredwg-web'):
        subprocess.run(['npm', 'install', '--prefix', node, '@mlightcad/libredwg-web@0.7.9'], check=True, capture_output=True)
    subprocess.run(['node', '--max-old-space-size=6000', AQUI + '/volcar_dwg.mjs', f, tmp], check=True, capture_output=True)
    d = json.load(open(tmp)); os.remove(tmp); return d


def cogo(hx):
    """Punto COGO: cruz del simbolo (centro = posicion), cota y nombre, en la geometria grafica del objeto."""
    m = bytes.fromhex(hx); g = lambda o: struct.unpack_from('<d', m, o)[0]; s = m[358:]; e = 0
    while s[e:e+2] != b'\0\0': e += 2
    return dict(nombre=s[:e].decode('utf-16le'), E=(g(122)+g(146))/2, N=(g(130)+g(154))/2, z=g(138))


def iqproj(f):
    t = open(f, encoding='utf-8').read(); r = ET.fromstring(t.encode()); sw = r.find('SwathGroup'); v = float(sw.find('PropagationVelocity').get('value'))/1e9
    b = base64.b64decode(r.findtext('Features') or ''); k = v*1e9*DT/2
    ev = sorted([(m.start(), 0, m.group().decode()) for m in re.finditer(rb'[0-9a-f]{32}', b)] + [(m.start(), 1, m.group().decode('utf-16le')) for m in re.finditer(rb'(?:[\x20-\x7e\xc0-\xff]\x00){4,}', b)])
    F = []
    for o, n, s in ev:
        if n: F.append(dict(nombre=s.strip(), puntos=[]))
        elif F: c, i, _, z = struct.unpack_from('<4i', b, o+32); F[-1]['puntos'].append(dict(pasada=s[:8], canal=c, traza=i, prof=round(z*k, 5)))
    cota = [struct.unpack_from('<f', b, i)[0] for i in range(len(b)-3)]      # prof. de camaras: float negativo tras el nombre
    for x, (o, n, s) in zip(F, [e for e in ev if e[1]]):
        q = [c for c in cota[o+len(s)*2:o+len(s)*2+48] if -10 < c < -.05 and abs(c*100-round(c*100)) < 1e-4]; x['prof_objeto'] = -q[-1] if q else None
    H = {'FilterFIR_New': 'Filtro pasabanda', 'FilterFIR_BandPass': 'Filtro pasabanda', 'FilterSoilSample': 'Ajuste de superficie', 'FilterBackgroundRemove': 'Remoción de fondo', 'FilterSTCSmoothed': 'Ganancia suavizada', 'FilterMigrationTD': 'Migración'}; P = {}
    for q in sw.iter('DataProcessingParameters'):
        cor = q.get('cutType') == 'depth'
        for i in q.iter('FilterItem'):
            if i.get('enabled') != '1' or i.get('name') not in H: continue
            a = {p.get('name'): p.get('value') for p in i.iter('Parameter')}; n = H[i.get('name')]; mh = lambda c: f'{float(a[c])/1e6:.0f}'
            x = (f"{mh('LowCutFrequency')} – {mh('HighCutFrequency')} MHz en cortes de profundidad" if 'LowCutFrequency' in a else f"{mh('BeginCutFrequency')} – {mh('EndCutFrequency')} MHz en radargramas" if 'BeginCutFrequency' in a else
                 'Automático' if 'Soil' in i.get('name') else f"Ancho de {a['Width'].replace('.', ',')} m{', en cortes de profundidad' if cor else ''}" if 'Width' in a else f"Ventana de {a.get('WindowSize')}")
            P.setdefault(n, []); x in P[n] or P[n].append(x)
    m = re.search(r'(\d{4})-(\d\d)-(\d\d)', sw.get('name') or ''); rtk = sw.find('PathProcessorParameters/RTKFixFilter')
    return dict(velocidad_m_ns=v, fecha=f'{m[3]}-{m[2]}-{m[1]}' if m else None, filtros={a: '; '.join(b) for a, b in P.items()}, filtro_rtk_fix=rtk is not None and rtk.get('isEnabled') == '1', objetos=F)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); p.add_argument('salida'); p.add_argument('--dwg', required=True); p.add_argument('--iqproj'); a = p.parse_args()
    os.makedirs(a.salida, exist_ok=True); d = dwg(a.dwg, a.salida + '/_dwg.json'); Q = iqproj(a.iqproj) if a.iqproj else None; av = []
    C = [cogo(h) for h in d['cogo']]; cl = {l['name']: l.get('colorIndex') for l in d['layers']}; dist = lambda p, q: math.hypot(p['E']-q['E'], p['N']-q['N'])
    if d['insunits'] != 6: av.append(f"El DWG no declara metros como unidad (INSUNITS = {d['insunits']}): confirmar unidades")
    OB = [o for o in Q['objetos'] if not asc(o['nombre']).startswith('CAM')] if Q else []; us = set(); T = []
    for e in d['entities']:
        if e['type'] == 'LWPOLYLINE':
            v = e['vertices']; L = sum(math.hypot(a['x']-b['x'], a['y']-b['y']) for a, b in zip(v, v[1:])); av.append(f"Polilínea 2D de {L:.1f} m en la capa {e['layer']}, sin profundidad: no se incluyó; revisar si es un trazado o una línea auxiliar")
        if e['type'] not in ('POLYLINE3D', 'POLYLINE_3D'): continue
        V = [dict(E=q['x'], N=q['y'], prof=-q['z']) for q in e['vertices']]
        if any(not 0 < q['prof'] < 6 for q in V): av.append(f"Polilínea {e['handle']} (capa {e['layer']}): profundidades fuera de 0–6 m; revisar signo o unidades")
        t = dict(capa=e['layer'], color=COL.get(cl.get(e['layer']) if e['colorIndex'] == 256 else e['colorIndex'], '#37474f'), puntos=V)
        for j, o in enumerate(OB):                                       # calce por secuencia de profundidades
            if j in us: continue
            z = [q['prof'] for q in o['puntos']]; i = 0
            for q in z: i += i < len(V) and abs(q-V[i]['prof']) < .004
            if i == len(V) and len(V) > 1:
                us.add(j); t['nombre'] = o['nombre']; i = 0
                for q in o['puntos']:
                    if i < len(V) and abs(q['prof']-V[i]['prof']) < .004: V[i]['pasada'] = q['pasada']; i += 1
                    else: t.setdefault('por_verificar', []).append(dict(prof=q['prof'], entre=[i, i+1])); av.append(f"{o['nombre']}: IQMaps tiene un punto a {q['prof']:.2f} m entre V{i} y V{i+1} que no está en el DWG")
                break
        else:
            if Q: av.append(f"Polilínea {e['handle']} (capa {e['layer']}): no calza con ningún objeto de IQMaps")
        T.append(t)
    for j, o in enumerate(OB):
        if j not in us: av.append(f"«{o['nombre']}» ({len(o['puntos'])} punto(s), {', '.join('%.2f' % q['prof'] for q in o['puntos'])} m) está en IQMaps y no en el DWG")
    num = lambda t: int((re.findall(r'\d+', t.get('nombre', '')) or [999])[0]); T.sort(key=num)
    for i, t in enumerate(T, 1):
        t['id'] = num(t) if num(t) < 999 else i; t.pop('nombre', None)
        for k, q in enumerate(t['puntos'], 1): q['id'] = f"TUB{t['id']}-V{k}"
    if len({t['id'] for t in T}) < len(T): av.append('Hay tuberías con el mismo número: se renumeraron en orden'); [t.update(id=i) or [q.update(id=f'TUB{i}-V{k}') for k, q in enumerate(t['puntos'], 1)] for i, t in enumerate(T, 1)]
    pies, mal = 0, []                                                   # cotas de los puntos COGO
    for c in C:
        q = min((q for t in T for q in t['puntos']), key=lambda q: dist(c, q), default=None)
        if not q or dist(c, q) > .05 or abs(c['z']+q['prof']) < .02: continue
        if abs(c['z']/.3048-q['prof']) < .02: pies += 1
        else: mal.append(f"{c['nombre']} ({c['z']:.2f} m; se esperaba {-q['prof']:.2f})")
    if pies: av.append(f'{pies} puntos COGO tienen la cota importada en pies y en positivo: no usar las cotas COGO del DWG')
    if mal: av.append('Cota COGO errónea: ' + ', '.join(mal))
    K = []; CQ = {num(o): o['prof_objeto'] for o in Q['objetos'] if asc(o['nombre']).startswith('CAM')} if Q else {}
    H = [[dict(E=v['x'], N=v['y']) for v in e['boundaryPaths'][0]['vertices']] for e in d['entities'] if e['type'] == 'HATCH' and e['boundaryPaths'] and e['boundaryPaths'][0].get('vertices')]
    for c in C:
        if not asc(c['nombre']).startswith('CAM'): continue
        n = int(re.findall(r'\d+', c['nombre'])[0]); h = min(H, key=lambda h: dist(c, dict(E=sum(q['E'] for q in h)/len(h), N=sum(q['N'] for q in h)/len(h))), default=None); m = re.search(r'CAM\D*\d+\s+(\d+(?:[.,]\d+)?)\s*M', asc(c['nombre'])); z = CQ.get(n) or (float(m[1].replace(',', '.')) if m else None)
        if h and h[0] == h[-1]: h = h[:-1]
        if m and CQ.get(n) and abs(float(m[1].replace(',', '.'))-CQ[n]) > .02: av.append(f"Cámara {n}: {m[1]} m en el DWG y {CQ[n]} m en IQMaps")
        g = dict(E=sum(q['E'] for q in h)/len(h), N=sum(q['N'] for q in h)/len(h)) if h else c; K.append(dict(id=n, E=g['E'], N=g['N'], prof=z, vertices=[[q['E'], q['N']] for q in h] if h else []))
    for o in CQ: o in [k['id'] for k in K] or av.append(f'Cámara {o}: está en IQMaps sin posición en el DWG')
    V = sorted([dict(id=c['nombre'], E=c['E'], N=c['N']) for c in C if re.fullmatch(r'V\d+', c['nombre'])], key=lambda v: int(v['id'][1:]))
    if not V: av.append('El DWG no trae vértices de perímetro (puntos COGO V1, V2…): pedirlos')
    if Q and not Q['filtro_rtk_fix']: av.append('IQMaps tiene desactivado el filtro RTK Fix: confirmar que el GNSS estuvo en fijo durante las pasadas')
    for o in d['entities']:                                            # imagen de fondo incrustada (OLE > metafile > DIB)
        if o['type'] == 'OLE2FRAME':
            b = bytes.fromhex(o['binaryData']); i = b.find(b'\xd0\xcf\x11\xe0')
            try:
                import io, olefile; from PIL import Image; c = olefile.OleFileIO(io.BytesIO(b[i:])).openstream('CONTENTS').read(); j = c.find(struct.pack('<I', 40)); _, w, h, _, bp = struct.unpack('<IiiHH', c[j:j+16]); st = (w*bp//8+3) & ~3
                Image.frombuffer('RGB', (w, h), c[j+40:j+40+st*h], 'raw', 'BGR' if bp == 24 else 'BGRX', st, -1).save(a.salida + '/imagen_dwg.png'); l, r = o['leftUpPoint'], o['rightDownPoint']
                json.dump(dict(E=[l['x'], r['x']], N=[r['y'], l['y']]), open(a.salida + '/imagen_dwg.json', 'w')); av.append('El DWG trae una imagen de fondo (imagen_dwg.png): mirarla antes de usarla como ortofoto')
            except Exception as e: av.append(f'No se pudo extraer la imagen incrustada del DWG: {e}')
    crs = re.search(r'<Description>([^<]+)', d['crs'] or ''); R = dict(tuberias=T, camaras=sorted(K, key=lambda k: k['id']), vertices=V, crs_dwg=crs[1] if crs else None, iqmaps={k: v for k, v in (Q or {}).items() if k != 'objetos'}, avisos=av)
    json.dump(R, open(a.salida + '/datos.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f"{len(T)} tuberías ({sum(len(t['puntos']) for t in T)} puntos), {len(K)} cámaras, {len(V)} vértices | CRS del DWG: {R['crs_dwg']} | v = {Q and Q['velocidad_m_ns']} m/ns | fecha {Q and Q['fecha']}"); [print('AVISO:', x) for x in av]


if __name__ == '__main__': main()
