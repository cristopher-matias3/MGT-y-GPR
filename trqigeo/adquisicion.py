"""Control de adquisición GPR (v1.11): saturación y zona ciega, retardo real del terreno, saltos de cota RTK,
muestreo, espectro de la antena y parámetros del system.log. Alimenta el proceso y el informe de errores de campo."""
import re
import numpy as np, pandas as pd

C0 = 0.2998
SAT = 2.1e9
RPS = [0.018, 0.036, 0.071, 0.089, 0.125, 0.143, 0.179, 0.25, 0.357, 0.5, 0.625, 0.714, 1.0, 1.25, 2.5]  # ns, manual SkyHub (#0–#14)
H_MAX = {300: 1.0, 150: 2.0}   # m, altura máxima recomendada por SPH Engineering
BANDA = {75: (38, 150), 100: (50, 200), 150: (75, 300), 300: (150, 600)}  # MHz a −12 dB, ficha Zond Aero LF
DIPOLO = {100: 0.75, 150: 0.50, 300: 0.25}  # m, ficha SPH
ZM_CALC = {300: 10.0, 150: 20.0}  # ns, zona muerta de la calculadora TWT de SPH

def trazas(D, p):
    q = p.copy(); q['a'] = pd.to_numeric(q['ALT:Altitude'], errors='coerce').ffill(); q = q.dropna(subset=['GPR:Trace', 'a'])
    tr = q['GPR:Trace'].astype(int).values; k = (tr >= 0) & (tr < len(D)); return tr[k], q['a'].values[k]

def saturacion(D, g, dt):
    """Último instante saturado (ns, mediana en las líneas) y altura mediana."""
    tr = g[g.line >= 0].tr.values; s = np.abs(D[tr]) >= SAT
    ult = np.array([np.max(np.where(r)[0]) * dt if r.any() else 0.0 for r in s])
    return float(np.median(ult)), float(100 * s.mean())

def retardo_terreno(D, p, dt, t0, minimo=30):
    """Retardo (ns) entre el pico de la reflexión del terreno y t0 + 2h/c, medido en ascensos y descensos, donde la
    reflexión cae fuera de la saturación. Necesita trazas a mayor altura como referencia. Devuelve (retardo, n) o (None, n)."""
    tr, a = trazas(D, p); alto = a > max(7.0, 0)
    if alto.sum() < 20: return None, 0
    ref = np.median(D[tr[alto]], 0); n = D.shape[1]; R = []
    for i in np.where((a > 1.0) & (a < 6.5))[0]:
        x = D[tr[i]]; e = t0 + 2 * a[i] / C0; j0 = int((e - 2) / dt); j1 = int((e + 10) / dt)
        if j0 < 0 or j1 >= n or (np.abs(x[j0:j1]) >= SAT).any() or (np.abs(ref[j0:j1]) >= SAT).any(): continue
        y = np.abs(x - ref)[j0:j1]; R.append(j0 * dt + y.argmax() * dt - e)
    if len(R) < minimo: return None, len(R)
    return float(np.median(R)), len(R)

def espectro(D, p, dt, t0):
    """Frecuencia central (MHz) de la reflexión del terreno con el dron alto. Indicativa (±20 %)."""
    tr, a = trazas(D, p); alto = a > 7
    if alto.sum() < 20: return None
    ref = np.median(D[tr[alto]], 0); S = []
    for i in np.where((a > 3.2) & (a < 5.5))[0]:
        x = D[tr[i]]; j = int((t0 + 2 * a[i] / C0 + 1) / dt) - 15; w = np.where((np.abs(x) >= SAT) | (np.abs(ref) >= SAT))[0]
        j = max(j, (w.max() + 2) if len(w) else 0); y = (x - ref)[j:]
        if len(y) < 90: continue
        y = y - y.mean(); S.append(np.abs(np.fft.rfft(y * np.hanning(len(y)), 4096)) ** 2 / max(np.sum(y ** 2), 1e-9))
    if len(S) < 20: return None
    f = np.fft.rfftfreq(4096, dt * 1e-9) / 1e6; S = np.mean(S, 0); m = (f > 20) & (f < 900); return float(f[m][S[m].argmax()])

def tiempo_ms(q):
    """Tiempo en ms: columna Elapsed o, si el position.csv no la trae, derivado de Time (hh:mm:ss.sss)."""
    if 'Elapsed' in q: return q['Elapsed'].values.astype(float)
    x = q['Time'].astype(str).str.extract(r'(\d+):(\d+):(\d+(?:\.\d+)?)').astype(float); s = (x[0] * 3600 + x[1] * 60 + x[2]).values
    return 1000 * (s + 86400 * np.cumsum(np.r_[0, np.diff(s) < -43200]))

def saltos_rtk(p, umbral=0.4):
    """Escalones de la altura elipsoidal (≤ 1 s) que no acompañan ni la altura sobre el despegue ni el altímetro."""
    if 'Ellipsoidal Height' not in p or 'Altitude' not in p: return []
    q = p.dropna(subset=['Ellipsoidal Height', 'Altitude'])
    if len(q) < 200: return []
    s = tiempo_ms(q); s = (s - s[0]) / 1000; d = (q['Ellipsoidal Height'] - q.Altitude).values
    k = np.r_[True, np.diff(q['Ellipsoidal Height'].values) != 0]; h, al = q['Ellipsoidal Height'].values[k], q.Altitude.values[k]; s, d, T = s[k], d[k], q.Time.astype(str).values[k]; out = []; i = 1
    while i < len(d):
        # el escalón debe estar en la altura elipsoidal, no en la altura barométrica/fusionada sobre el despegue
        if abs(h[i] - h[i-1]) > umbral and abs(al[i] - al[i-1]) < 0.25 and s[i] - s[i-1] < 1.5:
            a = (s >= s[i] - 4) & (s < s[i]); b = (s >= s[i] + .8) & (s < s[i] + 5)
            if a.sum() > 4 and b.sum() > 4:
                dh = float(np.median((h - al)[b]) - np.median((h - al)[a]))
                if abs(dh) > umbral: out.append(dict(desde=T[i], dH=-round(dh, 2), t=float(s[i])))
            while i < len(d) - 1 and s[i] < (out[-1]['t'] + 5 if out else s[i]): i += 1
        i += 1
    return out

def parametros(log):
    """Parámetros CLAVE=valor del system.log y eventos."""
    if not log: return {}, {}
    t = open(log, encoding='utf8', errors='replace').read()
    P = {m[0]: m[1].strip() for m in re.findall(r'\] ([A-Z0-9_]+/[A-Z0-9_]+)=(.*)', t)}
    ob = re.findall(r'\[(\d\d:\d\d:\d\d)[^\]]*\] \[safety_monitor\].*?Obstacle at ([\d.]+) m.*?sensor: (\w+)', t)
    return P, dict(obstaculos=ob)

def medir(f, D, g, p, dt, t0, mhz, v):
    """Resumen de adquisición de un vuelo GPR."""
    gl = g[g.line >= 0]; h = float(gl['ALT:Altitude'].median()); ult, pct = saturacion(D, g, dt); ret, nret = retardo_terreno(D, p, dt, t0)
    r = ret if ret is not None else 2.4
    ds = np.concatenate([np.hypot(np.diff(x.E), np.diff(x.N)) for _, x in gl.groupby('line')]); ts = np.concatenate([np.diff(tiempo_ms(x)) / 1000 for _, x in gl.groupby('line')])
    tr7, a7 = trazas(D, p); alto = tr7[a7 > 7]; zma = None
    if len(alto) >= 20: zma = float(np.median([np.max(np.where(np.abs(D[i]) >= SAT)[0]) * dt if (np.abs(D[i]) >= SAT).any() else 0 for i in alto]) - t0)
    P, ev = parametros(f.get('log')); tg = t0 + 2 * h / C0 + r
    lam4 = C0 / (4 * mhz / 1000) * (v / C0)
    return dict(zm_aire=zma, n_aire=int(len(alto)), h=h, dt=dt, n=D.shape[1], ventana=D.shape[1] * dt, t0=t0, t_sat=ult, sat_pct=pct, zm=ult - t0, retardo=ret, n_ret=nret, r=r, t_terreno=tg, oculto=bool(tg < ult),
                f_med=espectro(D, p, dt, t0), traza_m=float(np.median(ds)), tps=float(1 / np.median(ts)), lam4=lam4, vel=float(gl.Velocity.median()) if 'Velocity' in gl else np.nan,
                saltos=saltos_rtk(p), P=P, ev=ev, alt_datos={c: int(p[c].notna().sum()) for c in p.columns if c.startswith('ALT:') and c != 'ALT:Altitude'})

def ventana_necesaria(h, prof, v, t0=2.5, r=2.5, margen=5.0):
    """Ventana (ns) y opción # de rango por muestra con 512 muestras."""
    w = t0 + 2 * h / C0 + r + 2 * prof / v + margen
    k = next(i for i, x in enumerate(RPS) if x * 512 >= w); return w, k, RPS[k], RPS[k] * 512
