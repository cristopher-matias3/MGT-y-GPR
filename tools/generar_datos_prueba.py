"""Genera vuelos SkyHub sintéticos (magnetómetro Sensys + GPR Zond) para probar la plataforma.
Uso: python tools/generar_datos_prueba.py <carpeta_salida>"""
import os, sys
import numpy as np, pandas as pd
from pyproj import Transformer

rng = np.random.default_rng(7)
EPSG = 32719; E0, N0 = 354750.0, 7377830.0  # Antofagasta, UTM 19S
T = Transformer.from_crs(EPSG, 4326, always_xy=True)


def mision(n_lineas, largo, esp, v, hz, agl, t_ini):
    """Líneas E-O ida/vuelta con giros; devuelve DataFrame con E, N, Next WP, t, AGL."""
    rows = []; t = t_ini; wp = 1
    def tramo(e1, n1, e2, n2, vel, wpn, h):
        nonlocal t
        L = np.hypot(e2 - e1, n2 - n1); n = max(int(L / vel * hz), 2)
        for k in range(n):
            f = k / n
            rows.append((e1 + f * (e2 - e1), n1 + f * (n2 - n1), wpn, t, h)); t += 1 / hz
    # despegue y llegada
    tramo(E0 - 8, N0 - 5, E0 - 8, N0 - 5, 1, 0, 0.0)
    tramo(E0 - 8, N0 - 5, E0, N0, 3, 1, agl)
    for i in range(n_lineas):
        n = N0 + i * esp
        a, b = (E0, E0 + largo) if i % 2 == 0 else (E0 + largo, E0)
        wp += 1; tramo(a, n, b, n, v, wp, agl)
        if i < n_lineas - 1:
            wp += 1; tramo(b, n, b, n + esp, 1, wp, agl)
    wp += 1; tramo(b, n, E0 - 8, N0 - 5, 4, wp, agl)
    d = pd.DataFrame(rows, columns=['E', 'N', 'Next WP', 't', 'Altitude AGL'])
    d['Altitude AGL'] += rng.normal(0, 0.03, len(d))
    return d


def comunes(d, fecha):
    lon, lat = T.transform(d.E.values, d.N.values)
    h = d.t.values
    out = pd.DataFrame({
        'Time': [f"{int(x // 3600):02d}:{int(x % 3600 // 60):02d}:{x % 60:06.3f}" for x in h],
        'Elapsed': np.round((h - h[0]) * 1000), 'Latitude': lat, 'Longitude': lon,
        'Altitude': d['Altitude AGL'].values,
        'Altitude AGL': d['Altitude AGL'].values,
        'Ellipsoidal Height': 38.2 + d['Altitude AGL'].values,
        'RTK Status': 'FIX', 'Next WP': d['Next WP'].values})
    return out


def dipolo(E, N, z, objs, inc=-23.0, dec=-1.0):
    I, D = np.radians(inc), np.radians(dec)
    f = np.array([np.cos(I) * np.sin(D), np.cos(I) * np.cos(D), np.sin(I)])  # E,N,Up
    tot = np.zeros_like(E)
    for (xo, yo, zo, m) in objs:
        r = np.stack([E - xo, N - yo, z - zo]); R = np.linalg.norm(r, axis=0)
        mdotr = (f[:, None] * r).sum(0)
        B = m * (3 * r * mdotr / R ** 5 - f[:, None] / R ** 3)
        tot += (B * f[:, None]).sum(0)
    return tot


def mag(out):
    ts = '2026-12-01-14-58-10'; hz = 250  # el MagDrone R1 muestrea rápido: permite ver los 50 Hz de la red
    d = mision(12, 30, 1.0, 2.0, hz, 2.2, 14 * 3600 + 58 * 60 + 10)
    zs = 38.2 + d['Altitude AGL'].values - 1.24 - 38.2  # sensor colgado 1,24 m bajo el altímetro
    objs = [(E0 + 8, N0 + 3.2, -0.5, 450), (E0 + 21, N0 + 7.5, -0.8, 900), (E0 + 14, N0 + 9.6, -0.3, 200),
            (E0 + 25, N0 + 2.1, -1.0, 1250)]
    tmi = 23150 + 0.02 * (d.E - E0) + dipolo(d.E.values, d.N.values, zs, objs) + rng.normal(0, 0.8, len(d))
    dx = (d.E - (E0 + 18)) * np.cos(np.radians(10)) - (d.N - N0) * np.sin(np.radians(10))  # cable con corriente que cruza las líneas (rumbo N10°E)
    tmi = tmi + 25 / (1 + (dx / 1.2) ** 2) * np.sin(2 * np.pi * 50 * d.t)
    df = comunes(d, ts); df['TMI'] = tmi.values if hasattr(tmi, 'values') else tmi
    df['Bx'] = df.TMI * 0.4; df['By'] = df.TMI * 0.1; df['Bz'] = -df.TMI * 0.9
    df.to_csv(os.path.join(out, f'{ts}-sensys.csv'), index=False)
    p = comunes(d.iloc[::25].reset_index(drop=True), ts); p.to_csv(os.path.join(out, f'{ts}-position.csv'), index=False)
    open(os.path.join(out, f'{ts}-system.log'), 'w').write('ROS_PAYLOADS/SENSYS=true\n')
    return ts


def gpr(out):
    import segyio
    ts = '2026-12-02-10-15-40'; hz = 10
    d = mision(10, 30, 1.0, 1.0, hz, 1.8, 10 * 3600 + 15 * 60 + 40)
    p = comunes(d, ts)
    ntr = len(d); ns = 512; dt = 0.18  # ns
    p['GPR:Trace'] = np.arange(ntr); p['ALT:Altitude'] = d['Altitude AGL'].values
    t = np.arange(ns) * dt; t0 = 10.0; eps = 9.0; v = 0.2998 / np.sqrt(eps)
    def ric(tt, fc=0.3):
        a = (np.pi * fc * tt) ** 2; return (1 - 2 * a) * np.exp(-a)
    objs = [(E0 + 10, N0 + 0, 0.5), (E0 + 18, N0 + 6, 0.7), (E0 + 5, N0 + 4, 0.4)]
    pipe_e = E0 + 15  # cañería N-S a 0,6 m
    D = np.zeros((ntr, ns))
    for i in range(ntr):
        h = d['Altitude AGL'].iloc[i]; e, n = d.E.iloc[i], d.N.iloc[i]
        tg = t0 + 2 * h / 0.2998
        D[i] += 2.5e9 * ric(t - t0, 0.6)
        D[i] += 4e8 * ric(t - tg)
        tgts = [(xo, yo, z) for xo, yo, z in objs] + [(pipe_e, n, 0.6)]
        for xo, yo, z in tgts:
            r = np.hypot(e - xo, n - yo)
            if r > 3: continue
            ta = tg + 2 * (np.hypot(r, z) - z * 0) / v * 0 + 2 * (np.hypot(r * 0.35, z)) / v
            D[i] += 6e8 * np.exp(-r ** 2 / 2) * (ric(t - ta) + 0.5 * ric(t - ta - 4) + 0.3 * ric(t - ta - 8))
        D[i] += rng.normal(0, 2e7, ns)
    D = np.clip(D, -2.147e9, 2.147e9).astype(np.int32)
    spec = segyio.spec(); spec.format = 2; spec.samples = list(range(ns)); spec.tracecount = ntr
    fn = os.path.join(out, f'{ts}-gpr-0.sgy')
    with segyio.create(fn, spec) as f:
        f.bin.update({segyio.BinField.Interval: int(dt * 1000)})
        for i in range(ntr): f.trace[i] = D[i]
    # el motor lee con endian='little': reescribir en little-endian
    with segyio.open(fn, ignore_geometry=True) as f:
        tr = f.trace.raw[:]; spec2 = segyio.tools.metadata(f)
    spec2.endian = 'little'
    with segyio.create(fn, spec2) as f:
        f.bin.update({segyio.BinField.Interval: int(dt * 1000)})
        for i in range(ntr): f.trace[i] = tr[i]
    p.to_csv(os.path.join(out, f'{ts}-position.csv'), index=False)
    open(os.path.join(out, f'{ts}-system.log'), 'w').write('ROS_PAYLOADS/ZGPR=true\n')
    return ts


if __name__ == '__main__':
    o = sys.argv[1] if len(sys.argv) > 1 else 'datos_prueba'; os.makedirs(o, exist_ok=True)
    print('MAG', mag(o)); print('GPR', gpr(o))
