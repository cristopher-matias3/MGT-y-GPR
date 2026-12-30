"""Motor de procesamiento GPR (Zond Aero LF / SkyHub) y magnetómetro (Sensys MagDrone R1).
TRQI – Torque Ingeniería SpA, Innovación y Desarrollo."""
import os, re, glob, json
import numpy as np, pandas as pd
from pyproj import Transformer
from scipy.signal import butter, filtfilt, hilbert, find_peaks
from scipy.ndimage import uniform_filter1d, median_filter, maximum_filter, gaussian_filter
from scipy.interpolate import griddata, LinearNDInterpolator, NearestNDInterpolator
from scipy.spatial import cKDTree
from scipy.optimize import least_squares
from matplotlib.path import Path as MPath

C0 = 0.2998  # m/ns
TS_RE = re.compile(r'(\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2})')

# ------------------------------------------------------------------ utilidades
def utm_epsg(lon, lat):
    z = int((lon + 180) // 6) + 1
    return (32700 if lat < 0 else 32600) + z, z, ('S' if lat < 0 else 'N')

def tsec(s):
    h, m, x = str(s).split(':'); return int(h) * 3600 + int(m) * 60 + float(x)

def discover(folder):
    """Agrupa archivos SkyHub por marca de tiempo y clasifica cada vuelo (gpr / mag)."""
    files = [f for f in glob.glob(os.path.join(folder, '**', '*'), recursive=True) if os.path.isfile(f)]
    groups = {}
    for f in files:
        m = TS_RE.search(os.path.basename(f))
        if not m: continue
        groups.setdefault(m.group(1), []).append(f)
    # el SkyHub puede crear el .sgy un segundo después que el position/sensys (p. ej. 17-21-41 vs 17-21-40):
    # se unen grupos cuyas marcas difieren en ≤ 5 s
    import datetime as _dt
    key = lambda ts: _dt.datetime.strptime(ts, '%Y-%m-%d-%H-%M-%S')
    merged = {}
    for ts in sorted(groups):
        prev = next((k for k in merged if abs((key(ts) - key(k)).total_seconds()) <= 5), None)
        if prev: merged[prev] += groups[ts]
        else: merged[ts] = list(groups[ts])
    groups = merged
    flights = []
    for ts, fs in sorted(groups.items()):
        # admite sufijos de copia/división: -sensys_1.csv, -position (2).csv, -system_1.log
        kind = lambda f, k, ext: re.search(k + r'(?:[ _-]?\(?\d+\)?)?\.' + ext + '$', os.path.basename(f).lower()) is not None
        sgy = sorted(f for f in fs if f.lower().endswith(('.sgy', '.segy')))
        pos = sorted(f for f in fs if kind(f, 'position', 'csv'))
        sen = sorted((f for f in fs if kind(f, 'sensys', 'csv') and os.path.getsize(f) > 2000), key=lambda f: -os.path.getsize(f))
        log = sorted(f for f in fs if kind(f, 'system', 'log'))
        if sgy and pos:
            flights.append(dict(id=ts, tipo='gpr', sgy=sgy[0], position=pos[0], log=log[0] if log else None))
        elif sen:
            flights.append(dict(id=ts, tipo='mag', sensys=sen[0], position=pos[0] if pos else None, log=log[0] if log else None))
    for f in flights:
        y, mo, d, hh, mi, ss = f['id'].split('-'); f['fecha'] = f'{d}-{mo}-{y}'; f['hora'] = f'{hh}:{mi}'
    return flights

def load_xy(path, epsg=None):
    d = pd.read_csv(path)
    d = d.dropna(subset=['Latitude', 'Longitude'])
    d = d[(d.Latitude != 0) & (d.Longitude != 0)].copy()
    if epsg is None: epsg = utm_epsg(d.Longitude.median(), d.Latitude.median())[0]
    T = Transformer.from_crs(4326, epsg, always_xy=True)
    d['E'], d['N'] = T.transform(d.Longitude.values, d.Latitude.values)
    d['t'] = d['Time'].map(tsec)
    return d.reset_index(drop=True), epsg

def _tramo_alineado(d, idx, az, tol_lat=1.0, minlen=6.0):
    """Tramo contiguo más largo del bloque que se mantiene sobre la línea: desvío lateral respecto del eje
    (rumbo az, por la mediana lateral del bloque) < tol_lat. La línea, volada lenta, domina la mediana; un
    traslado de llegada o salida a altura de prospección se aleja del eje y queda fuera. El vaivén normal
    (± 0,3 m) y los stop-and-hover no cortan la línea. None si el tramo queda < minlen."""
    g = d.loc[idx]; E, N = g.E.values, g.N.values
    u = np.array([np.sin(np.radians(az)), np.cos(np.radians(az))])
    lat = -E * u[1] + N * u[0]; lat = lat - np.median(lat)
    ok = np.r_[np.abs(lat) < tol_lat, False]
    best, i0 = (0.0, 0, 0), None
    al = E * u[0] + N * u[1]
    for i, v in enumerate(ok):
        if v and i0 is None: i0 = i
        elif not v and i0 is not None:
            L = abs(al[i - 1] - al[i0])
            if L > best[0]: best = (L, i0, i)
            i0 = None
    if best[0] < minlen: return None
    return idx[best[1]:best[2]]

def segment_lines(d, wpcol='Next WP', minlen=6.0, az=None, tol=10.0):
    """Divide el vuelo en líneas de prospección (bloques de Next WP rectos). Devuelve (d, azimut)."""
    d = d.copy(); d['line'] = -1
    key = d[wpcol].astype(str)
    if 'Altitude AGL' in d:
        # La última línea comparte Next WP con el ascenso y el regreso al despegue (y la primera, a veces, con
        # el traslado de llegada): se corta también donde la altura sale de la de prospección (mediana 1 s).
        agl = pd.to_numeric(d['Altitude AGL'], errors='coerce')
        hz = 1 / np.median(np.diff(d['t'].values[:2000])) if 't' in d and len(d) > 10 else 10
        aglm = agl.rolling(max(int(hz), 5), center=True, min_periods=1).median()
        h0 = float(aglm[aglm < 6].median()) if (aglm < 6).any() else np.nan
        if np.isfinite(h0):
            en_altura = (aglm - h0).abs() <= max(1.0, 0.6 * h0)
            key = key + '|' + en_altura.astype(int).astype(str)
    blk = (key != key.shift()).cumsum()
    segs = []
    for b, g in d.groupby(blk):
        if len(g) < 5: continue
        L = np.hypot(g.E.iloc[-1] - g.E.iloc[0], g.N.iloc[-1] - g.N.iloc[0])
        a = np.degrees(np.arctan2(g.E.iloc[-1] - g.E.iloc[0], g.N.iloc[-1] - g.N.iloc[0])) % 180
        # rectitud
        if L >= minlen:
            pth = np.sum(np.hypot(np.diff(g.E.values), np.diff(g.N.values)))
            # rectitud: recorrido < 1,25 × largo, o desvío lateral pequeño. Lo segundo rescata líneas con
            # stop-and-hover (OA): el dron frena, retrocede algo y retoma, y el recorrido crece sin salirse de la línea
            u = np.array([g.E.iloc[-1] - g.E.iloc[0], g.N.iloc[-1] - g.N.iloc[0]]) / L
            lat = np.abs(-(g.E.values - g.E.iloc[0]) * u[1] + (g.N.values - g.N.iloc[0]) * u[0]).max()
            if pth < 1.25 * L or lat <= max(0.5, 0.05 * L): segs.append((g.index, L, a))
    if not segs: return d, None
    if az is None:
        # peso por línea (longitud acotada a 2× la mediana): un traslado largo y recto (ida/regreso al
        # despegue) no debe imponer su rumbo sobre las líneas de la grilla
        Ls = np.array([s[1] for s in segs]); w = np.minimum(Ls, 2 * np.median(Ls))
        h, e = np.histogram([s[2] for s in segs], bins=36, range=(0, 180), weights=w)
        az = e[np.argmax(h)] + 2.5
        sel = [s[2] for s in segs if min(abs(s[2] - az), 180 - abs(s[2] - az)) < tol]
        az = float(np.degrees(np.arctan2(np.mean(np.sin(np.radians(2 * np.array(sel)))), np.mean(np.cos(np.radians(2 * np.array(sel)))))) / 2 % 180)
    lid = 0
    for idx, L, a in segs:
        idx = _tramo_alineado(d, idx, az, minlen=minlen)  # quita llegada/salida a altura de prospección
        if idx is None: continue
        g = d.loc[idx]; a = np.degrees(np.arctan2(g.E.iloc[-1] - g.E.iloc[0], g.N.iloc[-1] - g.N.iloc[0])) % 180
        if min(abs(a - az), 180 - abs(a - az)) < tol:
            d.loc[idx, 'line'] = lid; lid += 1
    if 't' in d and lid > 2:
        # un traslado a altura de prospección (llegada o salida a 3–5 m/s) no es una línea: se descartan las de
        # velocidad > 2× la mediana de las líneas
        v = {}
        for l, g in d[d.line >= 0].groupby('line'):
            dt_ = g.t.iloc[-1] - g.t.iloc[0]
            v[l] = np.sum(np.hypot(np.diff(g.E.values), np.diff(g.N.values))) / dt_ if dt_ > 0 else np.nan
        vm = np.nanmedian(list(v.values()))
        for l, vl in v.items():
            if np.isfinite(vl) and vl > 2 * vm: d.loc[d.line == l, 'line'] = -1
    if (d.line >= 0).sum() and d.line.max() >= 2:
        # un trozo fuera del rango a lo largo de las demás líneas (p. ej. la llegada al área con el Next WP
        # de la misión anterior) no es una línea: se descarta si solapa < 50 % de su largo con las otras
        u = np.array([np.sin(np.radians(az)), np.cos(np.radians(az))])
        rng = {l: ((g.E * u[0] + g.N * u[1]).min(), (g.E * u[0] + g.N * u[1]).max()) for l, g in d[d.line >= 0].groupby('line')}
        for l, (a0, a1) in rng.items():
            otros = [r for k, r in rng.items() if k != l]
            lo, hi = np.median([r[0] for r in otros]), np.median([r[1] for r in otros])
            lo, hi = min(lo, min(r[0] for r in otros)), max(hi, max(r[1] for r in otros))
            sol = max(0.0, min(a1, hi) - max(a0, lo))
            if a1 - a0 > 0 and sol < 0.5 * (a1 - a0): d.loc[d.line == l, 'line'] = -1
    # ordenar líneas espacialmente (perpendicular al azimut)
    nv = np.array([np.cos(np.radians(az)), -np.sin(np.radians(az))])
    if not (d.line >= 0).any(): return d, az
    cen = d[d.line >= 0].groupby('line')[['E', 'N']].mean()
    order = np.argsort(cen.values @ nv)
    remap = {int(cen.index[o]): k for k, o in enumerate(order)}
    d['line'] = d['line'].map(lambda x: remap.get(x, -1))
    return d, az

def min_rect(P):
    """Rectángulo mínimo orientado que contiene los puntos (vértices en sentido horario desde el NO)."""
    from scipy.spatial import ConvexHull
    H = P[ConvexHull(P).vertices]; best = None
    for i in range(len(H)):
        e = H[(i + 1) % len(H)] - H[i]; a = np.arctan2(e[1], e[0])
        R = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]]); Q = H @ R.T
        x0, y0 = Q.min(0); x1, y1 = Q.max(0); A = (x1 - x0) * (y1 - y0)
        if best is None or A < best[0]: best = (A, R, x0, y0, x1, y1)
    A, R, x0, y0, x1, y1 = best
    V = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]) @ R
    c = V.mean(0); ang = np.arctan2(V[:, 1] - c[1], V[:, 0] - c[0])
    V = V[np.argsort(-ang)]  # horario
    k = np.argmax(V[:, 1] - V[:, 0] * 0.3); V = np.roll(V, -k, axis=0)
    return V

def read_kml_polygon(path, epsg):
    txt = open(path, encoding='utf8', errors='ignore').read()
    m = re.findall(r'<coordinates>(.*?)</coordinates>', txt, re.S)
    if not m: return None
    pts = max(m, key=len).split()
    ll = np.array([[float(v) for v in p.split(',')[:2]] for p in pts])
    T = Transformer.from_crs(4326, epsg, always_xy=True)
    E, N = T.transform(ll[:, 0], ll[:, 1]); P = np.c_[E, N]
    if '<Polygon' not in txt and '<LineString' in txt and len(P) > 6:
        # ruta de misión de UgCS (no polígono): el perímetro sale solo de las líneas de prospección, sin el
        # despegue, la llegada ni el regreso. Líneas = tramos ≥ 50 % del más largo, paralelos al rumbo dominante
        d = np.diff(P, axis=0); L = np.hypot(d[:, 0], d[:, 1]); az = np.degrees(np.arctan2(d[:, 0], d[:, 1])) % 180
        larg = L >= 0.5 * L.max()
        az0 = np.median(az[larg])
        ok = larg & (np.minimum(abs(az - az0), 180 - abs(az - az0)) < 5)
        if ok.sum() >= 2:
            idx = np.where(ok)[0]; P = np.vstack([P[idx], P[idx + 1]])
    return min_rect(P) if len(P) > 4 else P

# ------------------------------------------------------------------ GPR
def gpr_params(mhz):
    if mhz <= 150:
        return dict(band=(0.02, 0.30), zmax=3.0, zr=(1.0, 1.7), zap=(0.0, 1.6), trim=1.5, rmin=1.3, err=0.30,
                    bands=[(0.3, 0.9), (0.6, 1.2), (0.9, 1.5), (1.2, 1.8)])  # ≥ λ/2 (≈ 0,65 m a 75 MHz, ε 9), superpuestos (Conyers y Martínez 2021 §7)
    return dict(band=(0.03, 0.45), zmax=2.5, zr=(0.9, 2.0), zap=(0.0, 1.3), trim=1.0, rmin=1.2, err=0.10,
                bands=[(0.3, 0.5), (0.5, 0.7), (0.7, 0.9), (0.9, 1.2)])

def guess_antenna(D, dt, agl=None):
    """Estimación de la antena (75 o 300 MHz) por el pico espectral y la altura de vuelo. Verificar siempre."""
    B = D[::max(len(D) // 400, 1)].astype(float)
    B[np.abs(B) >= 2.1e9] = 0
    B = B - uniform_filter1d(B, max(int(5 / dt), 3), axis=1)
    Sp = np.abs(np.fft.rfft(B, axis=1)).mean(0); f = np.fft.rfftfreq(B.shape[1], dt) * 1000
    m = f > 20; fc = f[m][np.argmax(gaussian_filter(Sp[m], 2))]
    if agl is not None and agl > 3.0: return 75
    return 75 if fc < 220 else 300

def load_gpr(fl, epsg=None, az=None):
    import segyio
    with segyio.open(fl['sgy'], ignore_geometry=True, endian='little') as f:
        D = f.trace.raw[:].astype(float); dt = f.bin[segyio.BinField.Interval] / 1000.0
    p, epsg = load_xy(fl['position'], epsg)
    p, az = segment_lines(p, az=az)
    g = p.dropna(subset=['GPR:Trace']).copy(); g['tr'] = g['GPR:Trace'].astype(int)
    g = g[(g.tr >= 0) & (g.tr < len(D))]
    sat = np.abs(D[:: max(len(D) // 500, 1)]) >= 2.1e9
    fs = [np.argmax(r) for r in sat if r.any()]
    if fs: z0 = int(np.median(fs))
    else:
        m = np.abs(D[::50]).mean(0); z0 = int(np.argmax(m > 0.3 * m.max()))
    return D, g, dt, z0 * dt, epsg, az, p

def process_line(D, gl, dt, t0, prm, v=0.1, dz=0.01, toff=1.0, bg_m=4.8):
    tr = gl.tr.values; B = D[tr].copy(); sat = np.abs(B) >= 2.1e9
    t = np.arange(B.shape[1]) * dt
    B = B - uniform_filter1d(B, max(int(5 / dt), 3), axis=1); B[sat] = 0
    fs = 1 / dt; b, a = butter(3, [prm['band'][0] / (fs / 2), prm['band'][1] / (fs / 2)], btype='band')
    B = filtfilt(b, a, B, axis=1)
    along = np.r_[0, np.cumsum(np.hypot(np.diff(gl.E.values), np.diff(gl.N.values)))]
    dtr = np.median(np.diff(along)) if len(along) > 2 else 0.08; dtr = dtr if dtr > 0 else 0.08
    agl = pd.Series(gl['ALT:Altitude'].values).interpolate().bfill().ffill().values
    agl = uniform_filter1d(agl, 9)
    ts_alt = t0 + 2 * agl / C0
    toff = prm.get('retardo_ns', toff)
    ts = ts_alt + toff; dts = np.zeros(len(tr))
    if prm.get('superficie', 'reflexion') == 'reflexion':
        # superficie = pico de la reflexión del terreno en cada traza (antes de quitar el fondo), buscado
        # entre −4 y +12 ns de lo predicho por el altímetro; se suaviza a lo largo de la línea (~1,5 m).
        # El tiempo cero estimado y el altímetro pueden diferir varios ns de la llegada real (17-06-2026: +6 ns ≈ +0,3 m de sesgo).
        env = np.abs(hilbert(B, axis=1)); tg = np.empty(len(tr))
        for i in range(len(tr)):
            m = (t > ts_alt[i] - 4) & (t < ts_alt[i] + 12)
            tg[i] = t[m][np.argmax(env[i, m])] if m.any() else ts_alt[i]
        w = max(int(1.5 / dtr) | 1, 5); med = pd.Series(tg).rolling(w, center=True, min_periods=1).median().values
        tg = np.where(np.abs(tg - med) > 2.0, med, tg); tg = uniform_filter1d(tg, max(w // 3, 3))
        dts = tg - ts_alt; ts = tg
    # polaridad de la reflexión del terreno (signo del pico en la traza filtrada, antes de quitar el fondo)
    it = np.clip(np.searchsorted(t, ts), 0, len(t) - 1)
    def _first_lobe(sig):  # signo del primer lóbulo que supera el 50 % del máximo absoluto de la ventana
        if not len(sig): return 0.0
        k = int(np.argmax(np.abs(sig) >= 0.5 * np.abs(sig).max())); return float(np.sign(sig[k]))
    wg = max(int(3 / dt), 3)
    gpol = float(np.sign(np.median([_first_lobe(B[i, max(it[i] - wg, 0):it[i] + 2]) for i in range(len(tr))])) or 1.0)
    if 'zmax_vis' in prm: prm = dict(prm, zmax=prm['zmax_vis'])
    B = B - uniform_filter1d(B, max(int(bg_m / dtr) | 1, 5), axis=0, mode='nearest')
    z = np.arange(0, prm['zmax'], dz); tz = 2 * z / v
    S = np.zeros((len(tr), len(z)))
    for i in range(len(tr)): S[i] = np.interp(ts[i] + tz, t, B[i], left=0, right=0)
    # fin de la ventana de registro bajo el terreno (depende del tiempo cero y de la altura de vuelo):
    # se atenúa con un coseno en los últimos 0,15 m para que el corte no genere falsas anomalías
    zend = np.clip((t[-1] - ts) * v / 2, 0, None)
    for i in range(len(tr)):
        tap = np.clip((zend[i] - z) / 0.15, 0, 1); S[i] *= 0.5 - 0.5 * np.cos(np.pi * tap)
    S = S * (z + 0.2) ** 1.6
    lastsat = np.array([(np.max(np.where(r)[0]) * dt if r.any() else 0) for r in sat])
    blind = np.clip((lastsat - ts) * v / 2, 0, None) + 0.06
    for i in range(len(tr)): S[i, z < blind[i]] = 0
    ell = gl['Ellipsoidal Height'].values if 'Ellipsoidal Height' in gl else np.full(len(tr), np.nan)
    # altura geométrica de la antena = altímetro (la llegada del terreno incluye retardos del sistema: en Auto Club,
    # 02-12-2026, llegaba +8 ns después de lo predicho, lo que daría 3,0 m en vez de 1,8 m). Eco múltiple
    # antena–terreno: todo reflector se repite Δz = h·v/c más abajo (≈ h/√ε; Daniels 2004, §7.2.6)
    hair = np.clip(agl, 0.05, None); dzm = hair * v / C0
    return dict(blind=blind, S=S, z=z, along=along, E=gl.E.values, N=gl.N.values, agl=agl, ell=ell, zend=zend, dts=dts, gpol=gpol,
                v=float(v), hair=hair, dzm=dzm)

def depth_window(L, margen=0.2):
    """Profundidad útil del vuelo: percentil 10 del fin de ventana por traza menos un margen (m)."""
    ze = np.concatenate([x['zend'] for x in L.values()]) if L else np.array([np.inf])
    return float(np.percentile(ze, 10) - margen)

def process_gpr_stages(D, gl, dt, t0, prm):
    """Etapas para la figura de post-proceso (bruto, dewow+pasabanda, fondo, final)."""
    tr = gl.tr.values; B0 = D[tr].copy(); sat = np.abs(B0) >= 2.1e9
    B1 = B0 - uniform_filter1d(B0, max(int(5 / dt), 3), axis=1); B1[sat] = 0
    fs = 1 / dt; b, a = butter(3, [prm['band'][0] / (fs / 2), prm['band'][1] / (fs / 2)], btype='band')
    B1 = filtfilt(b, a, B1, axis=1)
    B2 = B1 - uniform_filter1d(B1, 61, axis=0, mode='nearest')
    return B0, B1, B2

def gpr_picks(L, prm, ksig=3.0, win_m=4.0, sep_m=1.5, zutil=None):
    """Detección de anomalías: reverberación (metal) y contraste de envolvente respecto del entorno lateral.
    zutil: profundidad útil (m); si la ventana de registro es corta, las zonas de búsqueda se limitan a ella."""
    prm = dict(prm)
    if zutil is not None and np.isfinite(zutil):
        z0, z1 = prm['zr']
        if zutil < z1: prm['zr'] = (min(z0, 0.55 * zutil), zutil)
        prm['zap'] = (prm['zap'][0], min(prm['zap'][1], zutil))
    idx = {}
    for l, x in L.items():
        e = np.abs(hilbert(x['S'], axis=1)); a = x['along']; z = x['z']
        dtr = np.median(np.diff(a)) or 0.08
        w = max(int(win_m / dtr), 5); bgm = median_filter(e, size=(w, 1), mode='nearest'); c = e - bgm
        m = (z >= prm['zr'][0]) & (z <= prm['zr'][1])
        r = uniform_filter1d(c[:, m].mean(1), max(int(0.4 / dtr), 3)) if m.any() else np.zeros(len(a))
        r[(a < prm['trim']) | (a > a[-1] - prm['trim'])] = 0
        idx[l] = (r, c, dtr)
    allr = np.concatenate([v[0] for v in idx.values()])
    med = np.median(allr); mad = np.median(abs(allr - med)); thr = med + ksig * 1.4826 * mad
    rows = []
    for l, (r, c, dtr) in idx.items():
        x = L[l]; z = x['z']
        pk, _ = find_peaks(r, height=thr, distance=max(int(sep_m / dtr), 3))
        for i in pk:
            ma = (z >= x['blind'][i] + 0.04) & (z <= prm['zap'][1])
            if not ma.any(): continue
            cc = c[max(i - 3, 0):i + 4][:, ma].mean(0); j = np.argmax(cc)
            rows.append(dict(line=int(l), i=int(i), along=float(x['along'][i]), z=float(z[ma][j]),
                             E=float(x['E'][i]), N=float(x['N'][i]), ind=float(r[i] / thr)))
    rows = [q for q in rows if q['ind'] >= prm['rmin']]
    if zutil is not None and np.isfinite(zutil): rows = [q for q in rows if q['z'] <= zutil - 0.03]
    return sorted(rows, key=lambda q: (q['line'], q['along']))

def depth_slices(L, bands, ext, dx=0.15, win_m=4.0):
    pts = []; vals = {b: [] for b in bands}
    for l, x in L.items():
        e = np.abs(hilbert(x['S'], axis=1)); a = x['along']; dtr = np.median(np.diff(a)) or 0.08
        bgm = median_filter(e, size=(max(int(win_m / dtr), 5), 1), mode='nearest'); c = np.clip(e - bgm, 0, None)
        for i in range(len(a)): c[i, x['z'] < x['blind'][i] + 0.03] = np.nan
        pts.append(np.c_[x['E'], x['N']])
        for b in bands:
            m = (x['z'] >= b[0]) & (x['z'] < b[1]); vals[b].append(np.nanmean(c[:, m], 1) if m.any() else np.full(len(a), np.nan))
    P = np.vstack(pts)
    gx, gy = np.meshgrid(np.arange(ext[0], ext[1], dx), np.arange(ext[2], ext[3], dx))
    dist, _ = cKDTree(P).query(np.c_[gx.ravel(), gy.ravel()]); mask = (dist < 1.3).reshape(gx.shape)
    out = {}
    for b in bands:
        v = np.concatenate(vals[b]); ok = ~np.isnan(v)
        G = griddata(P[ok], v[ok], (gx, gy), method='linear'); G[~mask] = np.nan; out[b] = G
    return gx, gy, out

# ------------------------------------------------------------------ MAGNETÓMETRO
def igrf_angles(lat, lon):
    try:
        import ppigrf, datetime
        Be, Bn, Bu = ppigrf.igrf(lon, lat, 0, datetime.datetime.now())
        Be, Bn, Bu = float(np.ravel(Be)[0]), float(np.ravel(Bn)[0]), float(np.ravel(Bu)[0])
        H = np.hypot(Be, Bn); return np.degrees(np.arctan2(-Bu, H)), np.degrees(np.arctan2(Be, Bn))
    except Exception:
        # aproximación dipolar (suficiente para el ajuste de profundidad)
        return np.degrees(np.arctan(2 * np.tan(np.radians(lat)))) * 0.75, 0.0

def load_mag(fl, epsg=None, az=None):
    d, epsg = load_xy(fl['sensys'], epsg)
    d, az = segment_lines(d, az=az)
    return d, epsg, az

def _line_background(s, col, ventana_m):
    """Fondo por línea: mediana móvil con ventana en metros (no en muestras)."""
    out = pd.Series(np.nan, index=s.index)
    for l, g in s.groupby('line'):
        al = np.r_[0, np.cumsum(np.hypot(np.diff(g.E.values), np.diff(g.N.values)))]
        ds = al[-1] / max(len(g) - 1, 1)
        w = max(3, int(round(ventana_m / ds)) if ds > 0 else 3); w += (w + 1) % 2
        out.loc[g.index] = g[col].rolling(w, center=True, min_periods=1).median().values
    return out

def line_candidates(s, k_sigma=6.0, min_width_m=0.3, smooth_m=0.2):
    """Detección a lo largo de cada línea: picos de señal analítica 1D (|hilbert(dT/dx)|).
    Sirve para confirmar los máximos de la grilla 2D (descarta artefactos de grillado y ruido)."""
    per = []
    for l, g in s.groupby('line'):
        if len(g) < 30: continue
        al = np.r_[0, np.cumsum(np.hypot(np.diff(g.E.values), np.diff(g.N.values)))]
        ds = al[-1] / (len(g) - 1)
        if ds <= 0: continue
        r = g.res.values
        if smooth_m / ds >= 0.5: r = gaussian_filter1d_safe(r, smooth_m / ds)
        dT = np.gradient(r) / ds; pad = min(len(r) - 1, 200)
        a = np.abs(hilbert(np.pad(dT, pad, mode='reflect')))[pad:pad + len(r)]
        per.append((g, a, ds, r))
    if not per: return [], np.nan
    allA = np.concatenate([p[1] for p in per]); med = np.median(allA)
    thr = med + k_sigma * 1.4826 * np.median(np.abs(allA - med))
    out = []
    for g, a, ds, r in per:
        pk, pr = find_peaks(a, height=thr, width=max(1, int(min_width_m / ds)), distance=max(1, int(1.0 / ds)))
        h = max(1, int(1.5 / ds))
        for i, wd in zip(pk, pr['widths']):
            seg = r[max(0, i - h):i + h + 1]
            out.append(dict(E=float(g.E.values[i]), N=float(g.N.values[i]), AS1=float(a[i]), pp=float(seg.max() - seg.min()),
                            line=int(g.line.iloc[0]), fwhm=float(wd * ds)))
    return out, float(thr)

def gaussian_filter1d_safe(x, sigma):
    from scipy.ndimage import gaussian_filter1d
    return gaussian_filter1d(x, sigma)

def process_mag(d, poly, ext, dx=0.2, fondo='mediana', ventana_m=15.0, k_linea=6.0, offset_sensor_m=0.0):
    """fondo='mediana': mediana móvil por línea (ventana en m) — quita geología y deriva;
       fondo='plano'  : plano regional robusto (método original)."""
    s = d[d.line >= 0].copy()
    if offset_sensor_m and 'Altitude AGL' in s: s['Altitude AGL'] = s['Altitude AGL'] - offset_sensor_m  # altura del sensor, no del altímetro
    hz = 1 / np.median(np.diff(s.t.values[:2000])) if len(s) > 100 else 250
    nsm = max(int(0.1 * hz), 3)
    # despike (mediana de 5 muestras) y luego suavizado 0,1 s
    s['tmi_s'] = s.groupby('line').TMI.transform(lambda x: uniform_filter1d(median_filter(x.values, 5, mode='nearest'), nsm))
    az = None
    s['dir'] = 0
    for l, g in s.groupby('line'):
        v = np.array([g.E.iloc[-1] - g.E.iloc[0], g.N.iloc[-1] - g.N.iloc[0]])
        if az is None: az = v
        s.loc[g.index, 'dir'] = 1 if v @ az > 0 else -1
    off = (s[s.dir == 1].tmi_s.median() - s[s.dir == -1].tmi_s.median()) / 2
    if not np.isfinite(off): off = 0.0
    s['tmi_c'] = s.tmi_s - s.dir * off
    if fondo == 'mediana':
        s['res'] = s.tmi_c - _line_background(s, 'tmi_c', ventana_m)
    else:
        A = np.c_[s.E - s.E.mean(), s.N - s.N.mean(), np.ones(len(s))]
        m = (s.tmi_c > s.tmi_c.quantile(.2)) & (s.tmi_c < s.tmi_c.quantile(.8))
        coef = np.linalg.lstsq(A[m.values], s.tmi_c[m].values, rcond=None)[0]
        s['res'] = s.tmi_c - A @ coef
    lc, thr1 = line_candidates(s, k_sigma=k_linea)
    noise = float(1.4826 * np.median(np.abs(s.res - s.res.median())))
    sd = s.iloc[::max(int(hz / 25), 1)]
    gx, gy = np.meshgrid(np.arange(ext[0], ext[1], dx), np.arange(ext[2], ext[3], dx))
    G = griddata((sd.E, sd.N), sd.res, (gx, gy), method='linear')
    inside = MPath(poly).contains_points(np.c_[gx.ravel(), gy.ravel()]).reshape(gx.shape)
    dist, _ = cKDTree(np.c_[sd.E, sd.N]).query(np.c_[gx.ravel(), gy.ravel()]); dist = dist.reshape(gx.shape)
    mask = (dist < 1.6) & ~np.isnan(G)
    Gf = gaussian_filter(np.where(mask, G, 0.0), 1.5)
    ky, kx = np.meshgrid(np.fft.fftfreq(gx.shape[0], dx), np.fft.fftfreq(gx.shape[1], dx), indexing='ij')
    K = 2 * np.pi * np.hypot(kx, ky); F = np.fft.fft2(Gf)
    dzx = np.real(np.fft.ifft2(F * K)); dxx = np.real(np.fft.ifft2(F * 2j * np.pi * kx)); dyy = np.real(np.fft.ifft2(F * 2j * np.pi * ky))
    AS = np.sqrt(dxx ** 2 + dyy ** 2 + dzx ** 2)
    agl = float(sd['Altitude AGL'].median()) if 'Altitude AGL' in sd else 1.5
    # control de ancho: una fuente puntual a distancia r da |AS| con FWHM ≈ 1,29·r (r ≥ altura del sensor)
    fw = np.array([c['fwhm'] for c in lc]) if lc else np.array([])
    fw_med = float(np.median(fw)) if len(fw) else np.nan
    r_ef = fw_med / 1.29 if np.isfinite(fw_med) else np.nan
    return dict(s=sd, gx=gx, gy=gy, G=np.where(mask, G, np.nan), AS=np.where(mask, AS, np.nan), mask=mask, inside=inside,
                agl=agl, off=float(off), dx=dx, hz=hz, lc=lc, thr_linea=thr1, ruido=noise, fondo=fondo, ventana_m=ventana_m,
                fwhm_med=fw_med, r_ef=r_ef, offset=offset_sensor_m)

def dip_kernel(xo, yo, ho, x0, y0, zs, Fh):
    r = np.c_[xo - x0, yo - y0, ho + zs]; R = np.linalg.norm(r, axis=1)[:, None]; rf = r @ Fh
    return 100 * (3 * r * rf[:, None] / R ** 5 - Fh[None, :] / R ** 3)

def fit_dipole(R, E0, N0, inc, dec, rad=2.5):
    I, Dd = np.radians(inc), np.radians(dec)
    Fh = np.array([np.cos(I) * np.sin(Dd), np.cos(I) * np.cos(Dd), -np.sin(I)])
    s = R['s']; m = np.hypot(s.E - E0, s.N - N0) < rad
    xo, yo, T = s.E[m].values, s.N[m].values, s.res[m].values
    ho = s['Altitude AGL'][m].values if 'Altitude AGL' in s else np.full(m.sum(), R['agl'])
    if len(T) < 30: return None
    def resid(p):
        K = dip_kernel(xo, yo, ho, p[0], p[1], p[2], Fh); A = np.c_[K, np.ones_like(T)]
        c, *_ = np.linalg.lstsq(A, T, rcond=None); return A @ c - T
    best = None
    for z0 in (0.2, 0.6, 1.2):
        r = least_squares(resid, [E0, N0, z0], bounds=([E0 - 1.5, N0 - 1.5, -0.3], [E0 + 1.5, N0 + 1.5, 4.0]))
        if best is None or r.cost < best.cost: best = r
    p = best.x; K = dip_kernel(xo, yo, ho, *p, Fh); A = np.c_[K, np.ones_like(T)]; c, *_ = np.linalg.lstsq(A, T, rcond=None)
    fT = A @ c; r2 = 1 - np.sum((T - fT) ** 2) / np.sum((T - T.mean()) ** 2)
    # amplitud del modelo (sin el nivel de fondo) y distancia sensor–fuente sobre el dipolo, para la masa equivalente
    amp = float(np.max(np.abs(fT - c[1])))
    near = np.hypot(xo - p[0], yo - p[1]) < 0.75
    h = float(np.median(ho[near])) if near.sum() >= 3 else float(np.median(ho))
    return dict(E=float(p[0]), N=float(p[1]), z=float(p[2]), r2=float(r2), amp=amp, dist=h + max(float(p[2]), 0.1))

LB_TO_KG = 0.453592

def fmt_masa(m, coma=True):
    """Texto de la masa equivalente: 'n.d.' sin ajuste de dipolo, '< 0,1' si es muy chica; † si la profundidad está en su cota."""
    v = m.get('masa', np.nan) if isinstance(m, dict) else m
    if not np.isfinite(v): return 'n.d.'
    t = '< 0.1' if v < 0.1 else (f'{v:.1f}' if v < 10 else f'{v:.0f}')
    if coma: t = t.replace('.', ',')
    return t

def masa_equivalente(amp_nT, dist_m):
    """Masa equivalente de hierro (kg), indicativa, con la regla empírica que usa GeoHammer en sus
    scripts de distancia/profundidad/peso: |ΔT| (nT) × d³ (pies) / 1000 → libras → kg.
    No es la masa real del objeto: la respuesta depende de su forma, orientación, remanencia y material."""
    if not (np.isfinite(amp_nT) and np.isfinite(dist_m)) or dist_m <= 0: return np.nan
    return float(abs(amp_nT) * (dist_m / 0.3048) ** 3 / 1000.0 * LB_TO_KG)

def mag_picks(R, inc, dec, thr_sigma=2.5, sep=2.0, maxn=40, min_pp=2.0, confirmar=True, dist_conf=1.5):
    """Máximos de la señal analítica 2D. Con confirmar=True una anomalía se acepta sólo si
    (a) hay una detección a lo largo de línea a < dist_conf m, o (b) el dipolo ajusta (R² ≥ 0,6),
    y además su amplitud pico-a-pico supera min_pp nT."""
    AS = np.nan_to_num(R['AS']); dx = R['dx']; valid = R['mask'] & R['inside']
    v = AS[valid]
    if len(v) == 0: return []
    thr = np.median(v) + thr_sigma * 1.4826 * np.median(abs(v - np.median(v)))
    mx = maximum_filter(AS, size=int(sep / dx))
    pk = np.argwhere((AS == mx) & (AS > thr) & valid)
    lc = R.get('lc') or []
    tl = cKDTree(np.array([[c['E'], c['N']] for c in lc])) if lc else None
    out = []
    for i, j in sorted(pk, key=lambda p: -AS[p[0], p[1]]):
        if len(out) >= maxn: break
        G = R['G']; rr = int(1.5 / dx); win = G[max(i - rr, 0):i + rr, max(j - rr, 0):j + rr]
        E, N = float(R['gx'][i, j]), float(R['gy'][i, j])
        pp = float(np.nanmax(win) - np.nanmin(win))
        if pp < min_pp: continue
        en_linea = bool(tl is not None and tl.query_ball_point([E, N], dist_conf))
        f = fit_dipole(R, E, N, inc, dec)
        good = f is not None and f['r2'] >= 0.6 and np.hypot(f['E'] - E, f['N'] - N) < 1.5
        if confirmar and not (en_linea or good): continue
        conf = 'línea+dipolo' if en_linea and good else ('línea' if en_linea else ('dipolo' if good else '–'))
        out.append(dict(E=E, N=N, AS=float(AS[i, j]), pp=pp, conf=conf,
                        z=max(f['z'], 0.1) if good else np.nan, r2=f['r2'] if f else np.nan,
                        # sin masa si la profundidad quedó en la cota del ajuste: d³ la volvería absurda
                        masa=masa_equivalente(f['amp'], f['dist']) if good and 0.12 < f['z'] < 3.9 else np.nan))
    return out

# ------------------------------------------------------------------ control de cobertura
def coverage(d, az, agl, poly, ext, dx=0.25):
    """Espaciado real entre líneas, desfase ida/vuelta y área con sensibilidad reducida.
    Se considera sensibilidad reducida donde la línea más cercana está a más de agl/2
    (a esa distancia horizontal la señal de un objeto puntual cae ~30 %)."""
    q = d[d.line >= 0]
    if q.empty or az is None: return None
    nv = np.array([np.cos(np.radians(az)), -np.sin(np.radians(az))]); u = np.array([np.sin(np.radians(az)), np.cos(np.radians(az))])
    info = []
    for l, g in q.groupby('line'):
        P = g[['E', 'N']].values; al = P @ u
        info.append((float(np.median(P @ nv)), 1 if al[-1] > al[0] else -1))
    info.sort(); pos = np.array([i[0] for i in info]); sp = np.diff(pos)
    # desfase lateral que depende del sentido de vuelo: espaciados alternados
    alt = float(abs(np.median(sp[0::2]) - np.median(sp[1::2])) / 2) if len(sp) >= 4 else 0.0
    qd = q.iloc[::max(1, len(q) // 20000)]
    tree = cKDTree(qd[['E', 'N']].values)
    gx, gy = np.meshgrid(np.arange(ext[0], ext[1], dx), np.arange(ext[2], ext[3], dx))
    inside = MPath(poly).contains_points(np.c_[gx.ravel(), gy.ravel()]).reshape(gx.shape)
    dist, _ = tree.query(np.c_[gx.ravel(), gy.ravel()]); dist = dist.reshape(gx.shape)
    lim = agl / 2.0
    frac = float(np.mean(dist[inside] > lim)) if inside.any() else np.nan
    return dict(pos=pos, sp=sp, sp_med=float(np.median(sp)) if len(sp) else np.nan, sp_max=float(sp.max()) if len(sp) else np.nan,
                sp_min=float(sp.min()) if len(sp) else np.nan, alt=alt, lim=lim, frac=frac, gx=gx, gy=gy, dist=np.where(inside, dist, np.nan),
                tree=tree, agl=agl, ok=bool(len(sp) and sp.max() <= agl))

def dist_to_track(cob, E, N):
    return float(cob['tree'].query([E, N])[0]) if cob else np.nan

# ------------------------------------------------------------------ cotas y conjunto
def ground_model(flights_data):
    """Superficie de referencia (cota elipsoidal) = altura elipsoidal – altímetro. Usa el vuelo con menor dispersión."""
    best = None
    for fd in flights_data:
        p = fd.get('pos')
        if p is None or 'Ellipsoidal Height' not in p: continue
        altc = 'ALT:Altitude' if 'ALT:Altitude' in p else ('Altitude AGL' if 'Altitude AGL' in p else None)
        if altc is None: continue
        q = p[(p.line >= 0)].dropna(subset=['Ellipsoidal Height', altc]); q = q[(q[altc] > 0.5) & (q[altc] < 8)]
        if len(q) < 50: continue
        g = q['Ellipsoidal Height'] - q[altc]
        sc = float(np.std(g - uniform_filter1d(g.values, 25)))
        pri = (0 if fd['tipo'] == 'gpr' else 1, sc)
        if best is None or pri < best[0]: best = (pri, q.E.values, q.N.values, g.values, fd['id'])
    if best is None:
        return (lambda E, N: 0.0), None
    _, E, N, g, src = best
    fz = LinearNDInterpolator(np.c_[E, N], g); fzn = NearestNDInterpolator(np.c_[E, N], g)
    def cota(e, n):
        v = fz(e, n); v = float(np.ravel(v)[0]); return v if np.isfinite(v) else float(np.ravel(fzn(e, n))[0])
    return cota, src

def cluster(items, dist):
    from scipy.sparse.csgraph import connected_components
    from scipy.sparse import csr_matrix
    from scipy.spatial.distance import cdist
    if not items: return []
    P = np.array([[a['E'], a['N']] for a in items]); nc, lab = connected_components(csr_matrix(cdist(P, P) < dist))
    return [[items[i] for i in np.where(lab == k)[0]] for k in range(nc)]
