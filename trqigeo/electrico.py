"""Cables eléctricos con corriente: señal de 50 Hz en el magnetómetro (Sensys R1, SkyHub).
El suavizado normal borra los 50 Hz, por eso se trabaja con TMI crudo. En cada línea se extrae la señal
compleja a la frecuencia de red y en cada cruce del eje se mide el desvío local respecto de su tendencia
(amplitud y fase) a los lados. Un cable = desvíos altos y alineados en muchas líneas, muy por sobre los que
da el mismo eje desplazado en paralelo. Solo detecta circuitos CON corriente durante el vuelo.
La ausencia de detección NO demuestra que no haya cables. Ver references/cables_electricos.md."""
import numpy as np
from scipy.ndimage import uniform_filter1d

DEF = dict(activo=True, f0=50.0, vent_s=0.24, rango_m=12.0, lat_m=1.2, dmin=2.0, dmax=4.5, min_cruces=6, min_nT=4.0,
           razon=5.0, frac=0.7, ang_min=30.0, max_cables=3, separacion_m=3.0, tol_m=1.0, franja_m=2.5)

def _tiempo(d):
    t = d['t'].values.astype(float); return t - t[0]

def demodular(d, f0=50.0, vent_s=0.24):
    """Señal compleja (nT) a f0 por muestra. Devuelve None si el muestreo no alcanza."""
    t = _tiempo(d); dt = np.diff(t); dt = dt[dt > 0]
    if len(dt) < 100: return None
    fs = 1 / np.median(dt)
    if fs < 2.4 * f0: return None
    x = d['TMI'].values.astype(float); x = np.where(np.isfinite(x), x, np.nanmedian(x))
    hp = x - uniform_filter1d(x, max(3, int(fs / 5))); c = 2 * np.exp(-2j * np.pi * f0 * t) * hp; k = max(3, int(fs * vent_s))
    return uniform_filter1d(c.real, k) + 1j * uniform_filter1d(c.imag, k)

def _lineas(d, Z, paso=0.10):
    """Una serie por línea de vuelo, remuestreada cada 'paso' metros."""
    out = []; ln = d['line'].values; E = d['E'].values.astype(float); N = d['N'].values.astype(float)
    for l in np.unique(ln[ln >= 0]):
        g = np.flatnonzero(ln == l)
        if len(g) < 100: continue
        s = np.r_[0, np.cumsum(np.hypot(np.diff(E[g]), np.diff(N[g])))]; ok = np.r_[True, np.diff(s) > 0]; g, s = g[ok], s[ok]
        if s[-1] < 6: continue
        q = np.arange(0, s[-1], paso); f = lambda v: np.interp(q, s, v)
        amp = np.abs(Z[g]); ph = np.unwrap(np.angle(Z[g]))
        out.append(dict(line=int(l), E=f(E[g]), N=f(N[g]), z=f(amp) * np.exp(1j * f(ph)), a=f(amp), p=f(ph), tapa=np.zeros(len(q), bool)))
    return out

def _desvio(L, lat, c):
    """Máximo desvío local en |lat| < lat_m respecto de la tendencia lineal a los lados; None si no cruza."""
    near = np.abs(lat) < c['lat_m']; far = (np.abs(lat) > c['dmin']) & (np.abs(lat) < c['dmax']) & ~L['tapa']
    if near.sum() < 5 or (far & (lat > 0)).sum() < 8 or (far & (lat < 0)).sum() < 8: return None
    A = np.c_[np.ones(far.sum()), lat[far]]; B = np.c_[np.ones(len(lat)), lat]
    bg = (B @ np.linalg.lstsq(A, L['a'][far], rcond=None)[0]) * np.exp(1j * (B @ np.linalg.lstsq(A, L['p'][far], rcond=None)[0]))
    r = np.abs(L['z'] - bg); near = near & ~L['tapa']
    if near.sum() < 5: return None
    i = np.flatnonzero(near)[np.argmax(r[near])]
    return float(r[i]), int(i)

def _eje(LL, az, off, c0, c):
    u = np.array([np.sin(az), np.cos(az)]); n = np.array([u[1], -u[0]]); V = []
    for L in LL:
        lat = (L['E'] - c0[0]) * n[0] + (L['N'] - c0[1]) * n[1] - off
        if lat.min() > -c['dmin'] or lat.max() < c['dmin']: continue
        m = np.abs(np.dot(np.array([L['E'][-1] - L['E'][0], L['N'][-1] - L['N'][0]]), n)) / (np.hypot(L['E'][-1] - L['E'][0], L['N'][-1] - L['N'][0]) or 1)
        if m < np.sin(np.radians(c['ang_min'])): continue
        r = _desvio(L, lat, c)
        if r: V.append((r[0], L['E'][r[1]], L['N'][r[1]], lat[r[1]], L['line'], L['vuelo']))
    return np.array(V) if V else np.zeros((0, 6))

def detectar(FD, cfg=None, log=print):
    """FD: vuelos del pipeline. Devuelve (cables, resumen). Cada cable trae extremos, n cruces, nT y control."""
    c = dict(DEF, **(cfg or {})); res = dict(evaluado=False, motivo='', cables=0, f0=c['f0'], vuelos=[])
    if not c['activo']: res['motivo'] = 'desactivado en el config'; return [], res
    LL = []
    for k, fd in enumerate([f for f in FD if f['tipo'] == 'mag']):
        Z = demodular(fd['d'], c['f0'], c['vent_s']); nom = f"{fd['fecha']} {fd['hora']}"
        if Z is None: res['motivo'] = f"muestreo insuficiente para {c['f0']:.0f} Hz en {nom}"; continue
        l = _lineas(fd['d'], Z); [x.update(vuelo=k) for x in l]; LL += l
        res['vuelos'].append(dict(vuelo=nom, lineas=len(l), nivel_nT=round(float(np.median(np.concatenate([x['a'] for x in l]))), 2) if l else None))
    if len(LL) < c['min_cruces']: res['motivo'] = res['motivo'] or 'sin líneas suficientes'; return [], res
    res['evaluado'] = True; c0 = np.array([np.mean(np.concatenate([x[k] for x in LL])) for k in ('E', 'N')])
    R = max(np.hypot(x['E'] - c0[0], x['N'] - c0[1]).max() for x in LL)
    # búsqueda gruesa rumbo × posición; tras aceptar el cable más claro se tapa su franja y se repite
    out = []; debil = 0.0
    while len(out) < c['max_cables']:
        hall = []
        offs = np.arange(-R, R + .1, 1.0); T = []
        for az in np.radians(np.arange(0, 180, 5.0)):
            for o in offs:
                V = _eje(LL, az, o, c0, c)
                if len(V) >= c['min_cruces']: T.append((np.percentile(V[:, 0], 30) * np.sqrt(len(V)), az, o))
        T.sort(key=lambda x: -x[0]); cand = []
        for sc, az, o in T[:60]:
            if any(min(abs(az - a), np.pi - abs(az - a)) < np.radians(20) and abs(o - p) < c['separacion_m'] for _, a, p in cand): continue
            cand.append((sc, az, o))
            if len(cand) >= 6: break
        for sc, az, o in cand:
            best = (sc, az, o)
            for a in az + np.radians(np.arange(-5, 5.1, 1.0)):
                for p in np.arange(o - 1, o + 1.01, .25):
                    V = _eje(LL, a, p, c0, c)
                    if len(V) >= c['min_cruces']: best = max(best, (np.percentile(V[:, 0], 30) * np.sqrt(len(V)), a, p))
            _, az, o = best; V = _eje(LL, az, o, c0, c); med = float(np.median(V[:, 0]))
            # control: mismo rumbo, ejes paralelos fuera de la franja evaluada
            K = [np.median(W[:, 0]) for q in np.arange(-R, R, 1.0) if c['dmax'] + c['lat_m'] < abs(q) < 4 * c['dmax'] for W in [_eje(LL, az, o + q, c0, c)] if len(W) >= 4]
            if len(K) < 3: continue
            ctrl = float(np.median(K)); fr = float((V[:, 0] > max(c['min_nT'], 1.5 * ctrl)).mean())
            if med < c['min_nT'] or med < c['razon'] * ctrl or fr < c['frac']:
                debil = max(debil, med / ctrl) if med >= c['min_nT'] else debil; continue
            P = V[V[:, 0] > max(c['min_nT'], 1.5 * ctrl)][:, 1:3]
            for _ in range(3):  # recta por los cruces, sin los que se alejan
                m = P.mean(0); u = np.linalg.svd(P - m)[2][0]; n = np.array([u[1], -u[0]]); e = (P - m) @ n; ok = np.abs(e) < max(1.0, 2.5 * np.std(e))
                if ok.all() or ok.sum() < c['min_cruces']: break
                P = P[ok]
            u = u * (1 if u[0] >= 0 else -1); s = (P - m) @ u; A, B = m + u * s.min(), m + u * s.max(); mid = (A + B) / 2
            def cruza(q):  # mismo cable que uno ya aceptado
                du = q['u'] @ u; return abs(du) > np.cos(np.radians(25)) and abs((mid - q['m']) @ np.array([q['u'][1], -q['u'][0]])) < c['separacion_m']
            if any(cruza(q) for q in out): continue
            hall.append(dict(A=A.tolist(), B=B.tolist(), u=u, m=m, az=float(np.degrees(np.arctan2(*u)) % 180), n=len(V), claros=int(len(P)), vuelos=int(len(set(V[:, 5]))), nT=med, ctrl=ctrl, frac=fr, rms=float(np.std((P - m) @ np.array([u[1], -u[0]]))), largo=float(s.max() - s.min())))
        if not hall: break
        q = max(hall, key=lambda h: h['nT'] / h['ctrl'] * np.sqrt(h['n'])); out.append(q); w = np.array([q['u'][1], -q['u'][0]])
        for L in LL: L['tapa'] |= np.abs((L['E'] - q['m'][0]) * w[0] + (L['N'] - q['m'][1]) * w[1]) < c['separacion_m']
    res['razon_no_confirmada'] = round(debil, 1)
    res['cables'] = len(out)
    for q in out: log(f"  ⚠ CABLE CON CORRIENTE ({c['f0']:.0f} Hz): rumbo N{q['az']:.0f}°E, {q['largo']:.0f} m, {q['n']} cruces, {q['nT']:.1f} nT (control {q['ctrl']:.1f} nT), dispersión {q['rms']:.2f} m")
    if not out: log(f"  Señal de {c['f0']:.0f} Hz: sin cable con corriente detectable (no descarta cables sin carga)")
    return out, res

def franja(cfg): return float(dict(DEF, **(cfg.get('electrico') or {}))['franja_m'])

def extender(q, POLY, cfg=None):
    """Prolonga el eje medido hasta el perímetro."""
    m, u = np.asarray(q['m']), np.asarray(q['u']); T = []
    for a, b in zip(POLY, np.roll(POLY, -1, axis=0)):
        e = b - a; M = np.array([[u[0], -e[0]], [u[1], -e[1]]])
        if abs(np.linalg.det(M)) < 1e-9: continue
        t, s = np.linalg.solve(M, a - m)
        if -1e-6 <= s <= 1 + 1e-6: T.append(t)
    sA, sB = (np.array(q['A']) - m) @ u, (np.array(q['B']) - m) @ u; lo, hi = min(sA, sB), max(sA, sB)
    if len(T) >= 2: lo, hi = min(lo, min(T)), max(hi, max(T))
    return [(m + u * lo).tolist(), (m + u * hi).tolist()]

def mismo(q, pts):
    """True si un elemento eléctrico del config ya describe este cable."""
    a, b = np.array(pts[0][:2], float), np.array(pts[-1][:2], float); u = (b - a) / (np.hypot(*(b - a)) or 1); n = np.array([u[1], -u[0]])
    return abs(np.dot(u, q['u'])) > np.cos(np.radians(20)) and abs((np.asarray(q['m']) - a) @ n) < 2.0

def limitacion(res):
    """Frase de alcance para el informe: qué se comprobó y qué no."""
    e = res.get('ELEC') or {}
    if not e.get('evaluado'): return f"No se pudo buscar cables eléctricos con corriente ({e.get('motivo') or 'sin datos'}). Antes de excavar se deben identificar las redes eléctricas del sector con un detector de cables."
    t = f"La búsqueda de cables por su señal de {e['f0']:.0f} Hz solo detecta circuitos con corriente durante el vuelo y cruzados por varias líneas a más de 30°. Un resultado sin cables no asegura que no existan: los circuitos sin carga, apagados o con conductores muy juntos pueden no aparecer."
    if e.get('razon_no_confirmada', 0) >= 3 and not e.get('cables'): t += " Se observó además un indicio débil de señal de red alineada, sin confirmar: conviene revisar el sector con un detector de cables."
    return t

def lineal(q, k, tot, cfg=None):
    """Convierte un cable en elemento lineal del informe."""
    c = dict(DEF, **(cfg or {})); f = lambda v, d=1: f'{v:.{d}f}'.replace('.', ',')
    return dict(nombre='Línea eléctrica con corriente' + (f' {k}' if tot > 1 else ''), auto=True, electrico=True, tol_m=c['tol_m'], puntos=[list(p) + [None] for p in q.get('P', [q['A'], q['B']])],
        descripcion=(f"Detectada por su señal de {c['f0']:.0f} Hz (frecuencia de la red) en el magnetómetro, en {q['n']} cruces de líneas de vuelo"
                     + (f" de {q['vuelos']} vuelos o grillas" if q['vuelos'] > 1 else '') + f": desvío mediano de {f(q['nT'])} nT sobre el eje y de {f(q['ctrl'])} nT en ejes paralelos. Rumbo N{q['az']:.0f}°E, dispersión de los cruces {f(q['rms'], 2)} m. "
                     "Llevaba corriente durante el vuelo; la tensión, la corriente y la profundidad no se conocen. Alternativa menos probable: corriente de retorno por un conductor metálico (cañería o malla de tierra)."), _info={k_: v for k_, v in q.items() if k_ not in ('u', 'm')})

def aviso(L, cfg=None):
    c = dict(DEF, **((cfg or {}).get('electrico') or {})); f = f"{c['franja_m']:.1f}".replace('.', ',')
    return (f"**PELIGRO ELÉCTRICO – {L['id']}:** no excavar, hincar ni abrir calicatas a menos de {f} m del trazado sin identificar el circuito, desenergizarlo y verificar ausencia de tensión. "
            "No introducir manos ni herramientas en cámaras cercanas. La distancia es un criterio preventivo de este informe: la definitiva la fijan prevención de riesgos y el dueño de la línea.")

def figura(res, ruta):
    """Mapa del desvío local de la señal de red; una lámina por vuelo."""
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    c = dict(DEF, **(res['cfg'].get('electrico') or {})); M = [f for f in res['FD'] if f['tipo'] == 'mag']; H = []
    for f in M:
        Z = demodular(f['d'], c['f0'], c['vent_s'])
        if Z is None: continue
        for L in _lineas(f['d'], Z):
            w = int(4 / .1) + 1; k = min(w, len(L['a'])); z = L['z']; bg = uniform_filter1d(z.real, k) + 1j * uniform_filter1d(z.imag, k); H.append((f"{f['fecha']} {f['hora']}", L['E'], L['N'], np.abs(z - bg)))
    if not H: return None
    V = list(dict.fromkeys(h[0] for h in H)); vm = max(5, np.percentile(np.concatenate([h[3] for h in H]), 97)); fig, ax = plt.subplots(1, len(V), figsize=(7 * len(V), 6.6), squeeze=False, constrained_layout=True)
    for a, v in zip(ax[0], V):
        for h in H:
            if h[0] == v: sc = a.scatter(h[1], h[2], c=h[3], s=7, cmap='magma_r', vmin=0, vmax=vm)
        P = np.vstack([res['POLY'], res['POLY'][:1]]); a.plot(P[:, 0], P[:, 1], color='#555555', lw=1)
        for L in res['LIN']:
            if L.get('electrico'): a.plot(L['P'][:, 0], L['P'][:, 1], color='#00A0C8', lw=2.2, ls='--', label=f"{L['id']}: {L['nombre']}")
        a.set_aspect('equal'); a.set_title(f'Magnetómetro {v}', loc='left'); a.ticklabel_format(useOffset=False, style='plain'); a.xaxis.set_major_locator(plt.MaxNLocator(5)); a.set_xlabel('Este (m)'); a.set_ylabel('Norte (m)')
        if a.get_legend_handles_labels()[0]: a.legend(loc='upper center', bbox_to_anchor=(.5, -.1), frameon=False)
    fig.colorbar(sc, ax=ax[0].tolist(), label=f"Desvío local de la señal de {c['f0']:.0f} Hz (nT)", shrink=.75); fig.savefig(ruta, dpi=130); plt.close(fig); return ruta
