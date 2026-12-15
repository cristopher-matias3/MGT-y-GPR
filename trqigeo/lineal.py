"""Detección automática de elementos lineales (cañerías, ductos) en GPR.

Criterio: hipérbolas (vértices) en DISTINTAS líneas de vuelo que quedan alineadas en planta, cruzando las
líneas, y cuya profundidad al techo es la misma o varía con una pendiente pareja a lo largo del trazado.
Se trabaja por vuelo y luego se unen los trazados equivalentes de distintos vuelos."""
import numpy as np
from scipy.signal import hilbert, find_peaks

DEF = dict(tol_m=0.5, dz_m=0.15, min_lineas=4, max_hueco=2, ang_min=30.0, pend_max=0.20, max_cand=6, max_elementos=5, min_vuelos=2)


def candidatos(L, zmin=0.15, zmax=None, max_cand=6):
    """Vértices candidatos por línea: máximos locales (a lo largo de la línea) de la envolvente en profundidad."""
    C = []
    for l, x in L.items():
        z = x['z']; ztop = zmax if zmax is not None else z[-1]
        mz = (z >= max(zmin, float(np.nanmedian(x['blind'])) + 0.05)) & (z <= ztop)
        if mz.sum() < 3 or len(x['along']) < 15: continue
        e = np.abs(hilbert(x['S'], axis=1))[:, mz]
        amp = e.max(1)
        # techo = primera llegada fuerte (≥ 50 % del máximo de la traza); bajo un tubo metálico el máximo suele caer en la reverberación
        zat = z[mz][np.argmax(e >= 0.5 * amp[:, None], axis=1)]
        dtr = np.median(np.diff(x['along'])) or 0.08
        k = max(int(0.3 / dtr), 1); amp_s = np.convolve(amp, np.ones(k) / k, mode='same')
        base = np.median(amp_s); mad = 1.4826 * np.median(np.abs(amp_s - base)) or 1e-9
        pk, pr = find_peaks(amp_s, distance=max(int(1.0 / dtr), 1), prominence=mad)
        if not len(pk): continue
        pk = pk[np.argsort(-pr['prominences'])][:max_cand]
        for i in pk:
            if amp_s[i] < base + 1.5 * mad: continue
            C.append(dict(line=int(l), i=int(i), E=float(x['E'][i]), N=float(x['N'][i]), z=float(zat[i]), amp=float((amp_s[i] - base) / mad)))
    return C


def _ajuste(C, idx, u, p0, P):
    """Inliers de una recta (p0, u) con una sola hipérbola por línea, profundidad consistente y huecos acotados."""
    XY = np.array([[c['E'], c['N']] for c in C]); d = XY - p0
    perp = np.abs(d[:, 0] * u[1] - d[:, 1] * u[0]); s = d @ u
    best = {}
    for i in np.where(perp <= P['tol_m'])[0]:
        if i not in idx: continue
        l = C[i]['line']
        if l not in best or perp[i] < perp[best[l]]: best[l] = i
    if len(best) < P['min_lineas']: return None
    ii = np.array(list(best.values())); zz = np.array([C[i]['z'] for i in ii]); ss = s[ii]
    for _ in range(3):  # recta robusta z = a + b·s (misma altura o pendiente pareja)
        A = np.c_[np.ones(len(ii)), ss]; w = np.ones(len(ii))
        coef = np.linalg.lstsq(A, zz, rcond=None)[0]; r = zz - A @ coef
        ok = np.abs(r) <= P['dz_m']
        if ok.all(): break
        if ok.sum() < P['min_lineas']: return None
        ii, zz, ss = ii[ok], zz[ok], ss[ok]
    else:
        coef = np.polyfit(ss, zz, 1)
        if np.any(np.abs(zz - np.polyval(coef, ss)) > P['dz_m']): return None
    if len(ii) < P['min_lineas'] or abs(coef[1]) > P['pend_max']: return None
    # tramo continuo más largo en orden de líneas (huecos ≤ max_hueco líneas)
    lines = np.array([C[i]['line'] for i in ii]); o = np.argsort(lines); lines, ii = lines[o], ii[o]
    runs, cur = [], [0]
    for k in range(1, len(lines)):
        if lines[k] - lines[k - 1] <= P['max_hueco'] + 1: cur.append(k)
        else: runs.append(cur); cur = [k]
    runs.append(cur); run = max(runs, key=len)
    if len(run) < P['min_lineas']: return None
    ii = ii[run]; zz = np.array([C[i]['z'] for i in ii]); ss = s[ii]
    coef = np.polyfit(ss, zz, 1) if len(ii) > 1 else (0, zz[0])
    rms = float(np.sqrt(np.mean((zz - np.polyval(coef, ss)) ** 2)))
    return dict(idx=list(ii), n=len(ii), rms=rms, pend=float(coef[0]))


def detectar(C, az_lineas, P):
    """RANSAC determinista sobre pares de candidatos de líneas cercanas. Devuelve lista de trazados."""
    P = dict(DEF, **(P or {})); libres = set(range(len(C))); out = []
    ul = np.array([np.sin(np.radians(az_lineas)), np.cos(np.radians(az_lineas))]) if az_lineas is not None else None
    while len(out) < P['max_elementos']:
        best = None
        L = sorted(libres)
        for a in L:
            for b in L:
                if b <= a: continue
                dl = abs(C[a]['line'] - C[b]['line'])
                if dl < 1 or dl > P['max_hueco'] + 1: continue
                v = np.array([C[b]['E'] - C[a]['E'], C[b]['N'] - C[a]['N']]); n = np.hypot(*v)
                if n < 0.3: continue
                u = v / n
                if ul is not None and np.degrees(np.arcsin(min(1, abs(u[0] * ul[1] - u[1] * ul[0])))) < P['ang_min']: continue
                r = _ajuste(C, libres, u, np.array([C[a]['E'], C[a]['N']]), P)
                if r and (best is None or (r['n'], -r['rms']) > (best['n'], -best['rms'])): best = r
        if not best: break
        # reajuste de la recta con todos los inliers (componente principal)
        XY = np.array([[C[i]['E'], C[i]['N']] for i in best['idx']]); c0 = XY.mean(0)
        u = np.linalg.svd(XY - c0)[2][0]
        r = _ajuste(C, libres, u, c0, P) or best
        pts = [C[i] for i in r['idx']]
        out.append(dict(c0=c0, u=u, pts=pts, n=r['n'], rms=r['rms'], pend=r['pend']))
        libres -= set(r['idx'])
    return out


def unir(trazados, ang_max=10.0, dist_max=0.8, ext_m=1.5):
    """Une trazados de distintos vuelos que representan el mismo elemento."""
    G = []
    for t in trazados:
        for g in G:
            cosang = abs(float(np.dot(t['u'], g['u'])))
            d = g['c0'] - t['c0']; perp = abs(d[0] * t['u'][1] - d[1] * t['u'][0])
            if np.degrees(np.arccos(min(1, cosang))) <= ang_max and perp <= dist_max:
                g['miembros'].append(t); break
        else:
            G.append(dict(u=t['u'], c0=t['c0'], miembros=[t]))
    res = []
    for g in G:
        pts = [p for t in g['miembros'] for p in t['pts']]
        XY = np.array([[p['E'], p['N']] for p in pts]); c0 = XY.mean(0); u = np.linalg.svd(XY - c0)[2][0]
        if u[1] < 0: u = -u  # orientado hacia el norte
        s = (XY - c0) @ u; z = np.array([p['z'] for p in pts]); o = np.argsort(s); s, z = s[o], z[o]
        # un punto por cruce: agrupa por posición a lo largo (≤ 0,4 m) y toma la mediana de profundidad
        bins, cur = [], [0]
        for k in range(1, len(s)):
            if s[k] - s[cur[0]] <= 0.4: cur.append(k)
            else: bins.append(cur); cur = [k]
        bins.append(cur)
        puntos = [[float(c0[0] + u[0] * np.median(s[b])), float(c0[1] + u[1] * np.median(s[b])), round(float(np.median(z[b])), 2)] for b in bins]
        if ext_m > 0:  # prolonga ambos extremos (sin profundidad): el último cruce detectado no es el fin del elemento
            s0, s1 = s[0] - ext_m, s[-1] + ext_m
            puntos = [[float(c0[0] + u[0] * s0), float(c0[1] + u[1] * s0), None]] + puntos + [[float(c0[0] + u[0] * s1), float(c0[1] + u[1] * s1), None]]
        vuelos = sorted({t['vuelo'] for t in g['miembros']})
        cands = [dict(p, vuelo=t['vuelo']) for t in g['miembros'] for p in t['pts']]
        res.append(dict(puntos=puntos, vuelos=vuelos, cands=cands, n_cruces=len(bins), rms=float(np.median([t['rms'] for t in g['miembros']])),
                        pend=float(np.median([t['pend'] for t in g['miembros']])), az=float(np.degrees(np.arctan2(u[0], u[1])) % 180)))
    return res
