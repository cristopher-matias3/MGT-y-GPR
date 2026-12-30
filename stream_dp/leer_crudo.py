#!/usr/bin/env python3
"""Lee los datos crudos del IDS Stream DP (carpeta Survey_*), ubica por GNSS los puntos picados en IQMaps y verifica si son reflejos del suelo o del aire.

Uso: python3 leer_crudo.py salida --survey Survey_AAAA-MM-DD_hh-mm-ss --iqproj proyecto.iqproj [--datos datos.json] [--epsg 32719]
--datos: el de leer_stream.py (DWG). Sin el, las tuberias y camaras se arman solo con el .iqproj y el GNSS.
Salida: datos_rtk.json (coordenadas y cota GNSS, origen de cada punto), verificacion.csv, crudo.json (grilla y radargramas para el config),
        figuras/ y Verificacion_datos_crudos.pdf.
"""
import argparse, csv, glob, json, math, os, re, struct, sys, xml.etree.ElementTree as ET
import numpy as np
from scipy.ndimage import uniform_filter1d
from scipy.signal import butter, sosfiltfilt
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
T0 = 8.75                                             # ns: llegada directa medida (nominal SignalCalibrationPoint = 8)
VS = np.r_[np.arange(.06, .2, .005), np.arange(.2, .4, .01)]
COL = {'aire': '#d32f2f', 'suelo': '#2e7d32', 'no concluyente': '#f9a825'}


# ---------------------------------------------------------------- lectura
def equipo(d):
    r = ET.parse(d + '/Survey').getroot(); xy = {k: {int(e.get('Id')): [float(v) for v in e.get('xy').split(';')] for e in r.iter(k)} for k in ('TX', 'RX')}; ch = {}
    for c in r.iter('Channel'): t = xy['TX'][int(c.get('TX').split(';')[1])]; x = xy['RX'][int(c.get('RX').split(';')[1])]; ch[int(c.get('Id'))] = ((t[0]+x[0])/2, (t[1]+x[1])/2)
    f = lambda q: [float(v) for v in r.find(q).get('xyz').split(';')]; return dict(ch=ch, ant=f('.//Antenna'), gps=f('.//GPS'))


def arreglo(f):
    b = open(f+'.index', 'rb').read(); i, fr, nc, ns, dx, dt = struct.unpack_from('<4I2f', b, 36); ch = struct.unpack_from(f'<{nc}I', b, 60); o = 60+4*nc
    R = np.frombuffer(b[o:o+(len(b)-o)//20*20], dtype=[('i', '<u4'), ('t', '<u8'), ('s', '<f8')]); D = np.fromfile(f+'.data', dtype='<i2', offset=36); n = min(len(R), D.size//(nc*ns))
    return dict(ch=ch, dx=float(dx), dt=dt*1e9, R=R[:n], D=D[:n*nc*ns].reshape(n, nc, ns))


def pasada(f, epsg):
    A = [arreglo(x[:-6]) for x in sorted(glob.glob(f+'_Array*.index'))]; b = open(f+'.swath', 'rb').read(); P = dict(nom=os.path.basename(f), md5=b[4:36].decode(), A=A, n=len(A[0]['R']), s=A[0]['R']['s'], gnss=False)
    if not os.path.exists(f+'.nmea') or P['n'] < 5: return P
    g = lambda v, n: int(v[:n])+float(v[n:])/60; L = [l.split(',') for l in open(f+'.nmea', errors='replace')]; L = [l for l in L if l[0].endswith('GGA') and len(l) > 12 and l[2] and l[9]]
    G = np.array([(int(l[1][:2])*3600+int(l[1][2:4])*60+float(l[1][4:]), (1 if l[3] == 'N' else -1)*g(l[2], 2), (1 if l[5] == 'E' else -1)*g(l[4], 3), float(l[9]), float(l[11] or 0), int(l[6])) for l in L])
    if len(G) < 5: return P
    from pyproj import Transformer
    x, y = Transformer.from_crs(4326, epsg, always_xy=True).transform(G[:, 2], G[:, 1]); _, rd, re_ = struct.unpack_from('<QQQ', b, 165); t = (re_/1e6) % 86400+(A[0]['R']['t'].astype(float)-rd)/1e6; s = P['s']   # reloj del radar -> hora UTC
    X, Y, Z = [np.interp(t, G[:, 0], q) for q in (x, y, G[:, 3])]; k = max(1, min(3, int(s[-1]//4))); hx, hy = [np.polyval(np.polyder(np.polyfit(s, q, k)), s) for q in (X, Y)]; n = np.hypot(hx, hy)
    P.update(gnss=True, X=X, Y=Y, Z=Z, hx=hx/n, hy=hy/n, fix=float((G[:, 5] == 4).mean()), ondulacion=float(np.median(G[:, 4]))); return P


def posicion(P, S, i, c):
    """UTM y cota del terreno bajo el canal c (Id 1-30) en la traza i, con los brazos GNSS-antena del equipo."""
    dx = S['ant'][0]-S['gps'][0]+S['ch'][c][0]; dy = S['ch'][c][1]; return P['X'][i]+dx*P['hx'][i]-dy*P['hy'][i], P['Y'][i]+dx*P['hy'][i]+dy*P['hx'][i], P['Z'][i]-S['gps'][2]


# ---------------------------------------------------------------- proceso
def radar(P, c, bg=40, banda=(150e6, 850e6)):
    """Ganancia alta (muestras 64 en adelante), pasabanda, remocion de fondo movil y ganancia. Devuelve (muestra, traza)."""
    A = next(a for a in P['A'] if c in a['ch']); q = A['D'][:, list(A['ch']).index(c), 64:].astype(float); fs = 1e9/A['dt']; q = sosfiltfilt(butter(4, [banda[0], min(banda[1], .45*fs)], 'band', fs=fs, output='sos'), q-q.mean(1, keepdims=True), axis=1)
    q -= uniform_filter1d(q, min(bg, len(q)), axis=0, mode='nearest'); return (q/(np.sqrt(uniform_filter1d((q**2).mean(0), int(20/A['dt']), mode='nearest'))+1e-9)).T, A['dt'], A['dx']


def velocidad(P, c, i0, ta, ap=1.6, dtm=2.5, dxm=.5):
    """Coherencia de la hiperbola para cada velocidad. ta: tiempo doble del vertice (ns). Devuelve v, coherencia suelo, coherencia aire, tau, desplazamiento."""
    q, dt, dx = radar(P, c); q = q/np.sqrt(uniform_filter1d(q**2, 9, axis=0)+.05); n = int(ap/dx); C = np.zeros(len(VS)); best = (-1, 0, ta, 0)
    for j in range(-int(dxm/dx), int(dxm/dx)+1, 2):
        ix = i0+j+np.arange(-n, n+1); ok = (ix >= 0) & (ix < q.shape[1]); x = (np.arange(-n, n+1)*dx)[ok]; jx = ix[ok]
        if len(jx) < .8*n: continue
        for tau in np.arange(max(ta-dtm, 1), ta+dtm+.1, .5):
            for k, v in enumerate(VS):
                t = np.sqrt(tau**2+(2*x/v)**2)+T0; num = den = 0
                for w in (-1, -.5, 0, .5, 1): s = (t+w)/dt; i = s.astype(int); o = i < q.shape[0]-1; f = (s-i)[o]; a = q[i[o], jx[o]]*(1-f)+q[i[o]+1, jx[o]]*f; num += a.sum()**2/max(len(a), 1); den += (a**2).sum()
                e = num/(den+1e-9); C[k] = max(C[k], e)
                if e > best[0]: best = (e, v, tau, j*dx)
    return float(best[1]), float(C[VS <= .15].max()), float(C[VS >= .24].max()), float(best[2]), float(best[3])


def origen(su, ai): return 'aire' if ai > .2 and ai > 1.5*su else 'suelo' if su > .2 and su > 1.5*ai else 'no concluyente'


# ---------------------------------------------------------------- figuras
def dib_radar(a, P, c, pts, v, zmax=2.5, x0=None, x1=None):
    q, dt, dx = radar(P, c); a.imshow(q, aspect='auto', cmap='gray', vmin=-2.5, vmax=2.5, interpolation='bilinear', extent=[0, P['s'][-1], (q.shape[0]*dt-T0)*v/2, -T0*v/2]); a.set_ylim(zmax, -.1); a.set_xlim(x0 or 0, x1 or P['s'][-1]); a.set_xlabel('Distancia (m)', fontsize=7); a.set_ylabel(f'Profundidad (m), v = {v:.2f} m/ns'.replace('.', ','), fontsize=7); a.tick_params(labelsize=7)
    for r in pts: a.plot(P['s'][r['traza']], r['prof'], 'o', mfc='none', mec=COL.get(r.get('origen'), '#ffd600'), ms=11, mew=1.8); a.annotate(r['id'], (P['s'][r['traza']], r['prof']), xytext=(8, -3), textcoords='offset points', fontsize=7, color='#ffeb3b', weight='bold')


def dib_planta(a, W, S, R, D, viejo=True):
    E0, N0 = math.floor(min(r['E'] for r in R)), math.floor(min(r['N'] for r in R))
    for P in W.values():
        if P['gnss']: i = P['n']//2; l = [posicion(P, S, k, 1)[:2] for k in range(0, P['n'], 4)]+[posicion(P, S, k, 20)[:2] for k in range(P['n']-1, -1, -4)]; a.fill([p[0]-E0 for p in l], [p[1]-N0 for p in l], color='#90a4ae', alpha=.35, lw=0)
    V = D.get('vertices') or []; a.plot([v['E']-E0 for v in V], [v['N']-N0 for v in V], '^', color='k', ms=4, label='Vértice'); [a.annotate(v['id'], (v['E']-E0, v['N']-N0), xytext=(3, 3), textcoords='offset points', fontsize=6) for v in V]
    for o, c in COL.items():
        q = [r for r in R if r.get('origen') == o]; q and a.plot([r['E']-E0 for r in q], [r['N']-N0 for r in q], 'o', color=c, ms=4, label=f'Punto: {o}')
    if viejo and any('E_dwg' in r for r in R): a.plot([r['E_dwg']-E0 for r in R if 'E_dwg' in r], [r['N_dwg']-N0 for r in R if 'N_dwg' in r], 'x', color='#1565c0', ms=4, label='Posición en el DWG')
    a.set_aspect('equal'); a.grid(alpha=.25); a.tick_params(labelsize=7); a.set_xlabel(f'Este − {E0} (m)', fontsize=7); a.set_ylabel(f'Norte − {N0} (m)', fontsize=7); a.legend(fontsize=6.5, loc='upper left', bbox_to_anchor=(1.01, 1), frameon=False)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); p.add_argument('salida'); p.add_argument('--survey', required=True); p.add_argument('--iqproj', required=True); p.add_argument('--datos'); p.add_argument('--epsg', type=int, default=32719); a = p.parse_args()
    from leer_stream import iqproj, asc
    fig = a.salida+'/figuras/'; os.makedirs(fig, exist_ok=True); S = equipo(a.survey); W = {}; av = []
    for f in sorted(glob.glob(a.survey+'/*.swath')): P = pasada(f[:-6], a.epsg); W[P['md5'][:8]] = P
    G = [P for P in W.values() if P['gnss']]
    if not G: raise SystemExit('El levantamiento no trae GNSS (.nmea): solo coordenadas locales; no se pueden ubicar los puntos')
    fx = np.average([P['fix'] for P in G], weights=[P['n'] for P in G]); av.append(f'RTK fijo en {fx*100:.0f} % del recorrido ({len(G)} pasadas)' + ('' if fx > .95 else ': posiciones poco confiables donde no hay fijo')); Q = iqproj(a.iqproj); v = Q['velocidad_m_ns']
    D = json.load(open(a.datos, encoding='utf-8')) if a.datos else None; R = []; falta = {q['pasada'] for o in Q['objetos'] for q in o['puntos']}-set(W)
    if falta: av.append(f'{len(falta)} pasada(s) del .iqproj no están en la carpeta Survey')
    def loc(q): P = W[q['pasada']]; i = min(q['traza'], P['n']-1); E, N, Z = posicion(P, S, i, q['canal']); return dict(E=E, N=N, Z=round(Z, 3), canal=q['canal'], traza=i, pasada=q['pasada'])
    OB = [dict(n=int((re.findall(r'\d+', o['nombre']) or [0])[0]), cam=asc(o['nombre']).startswith('CAM'), **o) for o in Q['objetos']]; [o.update(puntos=[{**q, **loc(q)} for q in o['puntos'] if q['pasada'] in W and W[q['pasada']]['gnss']]) for o in OB]
    if D is None:
        num = {}; T = []
        for o in sorted([o for o in OB if not o['cam'] and len(o['puntos']) > 1], key=lambda o: o['n']): n = o['n'] if o['n'] and o['n'] not in num else max(list(num)+[0])+1; num[n] = 1; T.append(dict(id=n, puntos=[{**q, 'id': f'TUB{n}-V{k}'} for k, q in enumerate(o['puntos'], 1)]))
        K = [dict(id=o['n'], E=float(np.mean([q['E'] for q in o['puntos']])), N=float(np.mean([q['N'] for q in o['puntos']])), prof=o['prof_objeto'], vertices=[[q['E'], q['N']] for q in o['puntos']]) for o in OB if o['cam'] and o['puntos']]
        D = dict(tuberias=T, camaras=sorted(K, key=lambda k: k['id']), vertices=[], crs_dwg=None, iqmaps={k: x for k, x in Q.items() if k != 'objetos'}, avisos=['Datos armados sin DWG: agregar los vértices del perímetro']); R = [q for t in T for q in t['puntos']]
    else:
        X = [q for o in OB if not o['cam'] for q in o['puntos']]; d = []
        for t in D['tuberias']:
            for q in t['puntos']:
                m = [x for x in X if x['pasada'] == q.get('pasada') and abs(x['prof']-q['prof']) < .004]
                if len(m) == 1: d.append((m[0]['E']-q['E'], m[0]['N']-q['N'])); q.update(E_dwg=q['E'], N_dwg=q['N'], **{k: m[0][k] for k in ('E', 'N', 'Z', 'canal', 'traza')}); R.append(q)
                else: av.append(f"{q['id']}: sin correspondencia única en los datos crudos; conserva la coordenada del DWG")
            for q in t.get('por_verificar', []):
                m = [x for x in X if abs(x['prof']-q['prof']) < .004]; len(m) == 1 and q.update({k: m[0][k] for k in ('E', 'N', 'Z')})
        if not d: raise SystemExit('Ningún punto del DWG calza con los datos crudos: revisar que sean del mismo levantamiento')
        o = np.median(d, 0); s = np.std(d, 0); D['desfase_dwg'] = dict(dE=round(float(o[0]), 3), dN=round(float(o[1]), 3), desv=round(float(np.hypot(*s)), 3)); L = math.hypot(*o)
        av.append(f'DWG contra RTK: {L:.2f} m de desfase (sumar {o[0]:+.2f} m al Este y {o[1]:+.2f} m al Norte; dispersión {np.hypot(*s):.2f} m)' + ('. Se usan las coordenadas RTK' if L > .15 else ': coinciden'))
        for c in D['camaras']: c['E'] += float(o[0]); c['N'] += float(o[1]); c['vertices'] = [[x+float(o[0]), y+float(o[1])] for x, y in c['vertices']]
        D['avisos'] = [x for x in D.get('avisos', []) if 'RTK Fix' not in x]
    for r in R: r['v_hip'], r['coh_suelo'], r['coh_aire'], r['tau'], r['dx'] = [round(x, 3) for x in velocidad(W[r['pasada']], r['canal'], r['traza'], 2*r['prof']/v)]; r['origen'] = origen(r['coh_suelo'], r['coh_aire'])
    n = {k: sum(r['origen'] == k for r in R) for k in COL}; med = np.median([r['v_hip'] for r in R if r['origen'] == 'aire']) if n['aire'] else 0; D['origen'] = n
    av.append(f"Origen de los {len(R)} puntos: {n['suelo']} de suelo, {n['aire']} de onda aérea, {n['no concluyente']} no concluyentes" + (f". Velocidad mediana de las aéreas: {med:.2f} m/ns (aire = 0,30). NO son tuberías enterradas" if n['aire'] else ''))
    with open(a.salida+'/verificacion.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f, delimiter=';'); w.writerow('ID PASADA CANAL TRAZA PROF_IQMAPS_m ESTE_RTK NORTE_RTK COTA_TERRENO V_HIPERBOLA_m_ns COHERENCIA_SUELO COHERENCIA_AIRE ORIGEN DISTANCIA_EN_AIRE_m'.split())
        for r in R: w.writerow([r['id'], W[r['pasada']]['nom'], r['canal'], r['traza'], f"{r['prof']:.2f}", f"{r['E']:.3f}", f"{r['N']:.3f}", f"{r['Z']:.2f}", f"{r['v_hip']:.2f}", f"{r['coh_suelo']:.2f}", f"{r['coh_aire']:.2f}", r['origen'], f"{r['tau']*.15:.2f}" if r['origen'] == 'aire' else ''])
    plt.rcParams['font.family'] = 'DejaVu Sans'; RG = []; F, x = plt.subplots(figsize=(6.5, 7.5)); dib_planta(x, W, S, R, D, False); F.tight_layout(); F.savefig(fig+'pasadas_rtk.png', dpi=220); plt.close(F)
    for P in W.values():
        pt = [r for r in R if W[r['pasada']] is P]
        if not pt: continue
        c = max(pt, key=lambda r: max(r['coh_aire'], r['coh_suelo']))['canal']; F, x = plt.subplots(figsize=(7, 3.4)); dib_radar(x, P, c, pt, v); F.tight_layout(); g = f"{fig}radargrama_{P['nom']}.png"; F.savefig(g, dpi=200); plt.close(F); RG.append(dict(archivo=os.path.abspath(g), pie=f"{P['nom']}, canal {c}"))
    json.dump(dict(grilla=os.path.abspath(fig+'pasadas_rtk.png'), radargramas=RG), open(a.salida+'/crudo.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1); json.dump(D, open(a.salida+'/datos_rtk.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    with PdfPages(a.salida+'/Verificacion_datos_crudos.pdf') as pdf:
        F, x = plt.subplots(figsize=(8.27, 11.69)); F.subplots_adjust(.1, .07, .76, .86); dib_planta(x, W, S, R, D); F.text(.08, .95, 'Posición de los puntos según el GNSS', fontsize=14, weight='bold'); F.text(.08, .915, '\n'.join(q for q in av if q.startswith(('RTK', 'DWG'))), fontsize=8, va='top', wrap=True); pdf.savefig(F); plt.close(F)
        F, A = plt.subplots(3, 2, figsize=(8.27, 11.69)); F.subplots_adjust(.09, .05, .97, .85, hspace=.32, wspace=.25); B = sorted([r for r in R if abs(W[r['pasada']]['s'][r['traza']]-W[r['pasada']]['s'][-1]/2) < W[r['pasada']]['s'][-1]/2-1.2], key=lambda r: -max(r['coh_aire'], r['coh_suelo'])); us = []
        for r in B:
            if len(us) < 6 and r['id'].split('-')[0] not in [u['id'].split('-')[0] for u in us]: us.append(r)
        us += [r for r in B if r not in us][:6-len(us)]
        for x, r in zip(A.ravel(), us):
            P = W[r['pasada']]; s0 = P['s'][r['traza']]+r['dx']; dib_radar(x, P, r['canal'], [r], v, min(2.5, r['prof']+1.3), max(0, s0-3), min(P['s'][-1], s0+3)); u = np.linspace(-3, 3, 200)
            for vv, cc, l in ((v, '#ff5252', f'Suelo {v:.2f} m/ns'), (.3, '#00e5ff', 'Aire 0.30 m/ns')): x.plot(s0+u, np.sqrt(r['tau']**2+(2*u/vv)**2)*v/2, '--', color=cc, lw=1.4, label=l)
            x.set_title(f"{r['id']} · {P['nom']} · ajuste {r['v_hip']:.2f} m/ns", fontsize=8)
        A.ravel()[0].legend(fontsize=6.5, loc='lower left'); F.text(.08, .95, 'Forma de las hipérbolas: ¿suelo o aire?', fontsize=14, weight='bold'); F.text(.08, .925, 'Una tubería enterrada seguiría la curva roja. Un objeto en superficie, al costado del equipo, sigue la celeste.', fontsize=8.5); F.text(.08, .905, f"Resultado: {n['suelo']} de suelo, {n['aire']} de aire, {n['no concluyente']} no concluyentes, de {len(R)} puntos.", fontsize=8.5); pdf.savefig(F, dpi=200); plt.close(F)
        for k in range(0, len(R), 45):
            F = plt.figure(figsize=(8.27, 11.69)); F.text(.08, .95, 'Resultado por punto', fontsize=14, weight='bold'); x = F.add_axes([.06, .04, .88, .88]); x.axis('off'); tb = x.table([[r['id'], W[r['pasada']]['nom'], f"{r['prof']:.2f}", f"{r['E']:.2f}", f"{r['N']:.2f}", f"{r['Z']:.2f}", f"{r['v_hip']:.2f}", f"{r['coh_suelo']:.2f}", f"{r['coh_aire']:.2f}", r['origen']] for r in R[k:k+45]], colLabels=['Punto', 'Pasada', 'Prof. (m)', 'Este', 'Norte', 'Cota', 'v (m/ns)', 'Coh. suelo', 'Coh. aire', 'Origen'], loc='upper center', cellLoc='center', colWidths=[.09, .1, .08, .11, .12, .07, .08, .09, .09, .15]); tb.auto_set_font_size(False); tb.set_fontsize(7.5); tb.scale(1, 1.35)
            for (i, j), c in tb.get_celld().items():
                c.set_linewidth(.3)
                if i == 0: c.set_facecolor('#4A5312'); c.get_text().set_color('w')
                elif j == 9: c.get_text().set_color(COL[R[k+i-1]['origen']]); c.get_text().set_weight('bold')
            pdf.savefig(F); plt.close(F)
    print(f"{len(D['tuberias'])} tuberías, {len(R)} puntos ubicados, {len(D['camaras'])} cámaras | cota de terreno {min(r['Z'] for r in R):.2f} a {max(r['Z'] for r in R):.2f} m (ortométrica del receptor; ondulación {G[0]['ondulacion']:.2f} m)"); [print('AVISO:', x) for x in av]


if __name__ == '__main__': main()
