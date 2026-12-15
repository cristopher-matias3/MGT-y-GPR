"""Vuelos de prueba / hover / sin líneas de prospección.

Un vuelo sin líneas rectas de misión (Next WP) no se puede procesar como prospección: aquí se
clasifica, se resumen sus fases (suelo, hover, traslación) y, si es de magnetómetro, se mide el
ruido del sensor por fase. Se entrega como control de calidad en lugar de informe."""
import os, json
import numpy as np
import pandas as pd
from . import core


NOMBRE = {'suelo': 'suelo', 'hover': 'hover', 'traslacion': 'traslación'}


class SoloPruebas(Exception):
    """Ningún vuelo tiene líneas de prospección: solo hay vuelos de prueba."""
    def __init__(self, qcs):
        super().__init__('Ningún vuelo tiene líneas de prospección (solo vuelos de prueba / hover).')
        self.qcs = qcs


def _contiguous(mask):
    """Índices [ini, fin) de tramos contiguos donde mask es True."""
    m = np.r_[False, mask, False].astype(int); dm = np.diff(m)
    return list(zip(np.where(dm == 1)[0], np.where(dm == -1)[0]))


def _bands(x, fs, segs, min_s=8.0):
    """Desviación estándar del TMI en bandas, filtrando cada tramo contiguo por separado."""
    from scipy.signal import butter, sosfiltfilt
    out = {}
    defs = [('0.2-1 Hz', (0.2, 1.0)), ('0.2-20 Hz', (0.2, min(20.0, 0.45 * fs))), ('45-55 Hz', (45.0, 55.0))]
    for name, (lo, hi) in defs:
        if hi >= 0.5 * fs or lo >= hi: continue
        sos = butter(4, [lo, hi], 'band', fs=fs, output='sos'); acc = []
        for a, b in segs:
            if (b - a) / fs < min_s: continue
            y = x[a:b] - np.mean(x[a:b]); acc.append(sosfiltfilt(sos, y)[int(fs):-int(fs) or None])
        # desviación robusta (1,4826·MAD): un pico aislado (paso junto a un objeto, ajuste de altura) no la domina
        z = np.concatenate(acc) if acc else None
        out[name] = float(1.4826 * np.median(np.abs(z - np.median(z)))) if acc else None
    return out


def flight_qc(f, nlin, epsg=None):
    """Resumen de un vuelo sin líneas. f: dict de core.discover; nlin: líneas detectadas."""
    src = f['sensys'] if f['tipo'] == 'mag' else f['position']
    d, epsg = core.load_xy(src, epsg)
    agl_col = next((c for c in ('Altitude AGL', 'ALT:Altitude', 'Altitude') if c in d and d[c].notna().any()), None)
    t = d['t'].values; t = t - t[0]
    fs = 1.0 / np.median(np.diff(t)) if len(t) > 2 else np.nan
    agl_raw = d[agl_col].astype(float).interpolate().bfill().ffill().values if agl_col else np.zeros(len(d))
    w = max(1, int(round(fs))) if np.isfinite(fs) else 1
    # altímetro: caídas de lectura = > 1 m bajo el percentil 90 de los 5 s vecinos (en vuelo); se interpolan
    ref = pd.Series(agl_raw).rolling(5 * w, center=True, min_periods=1).quantile(0.9).values
    caida = (ref > 1.5) & (ref - agl_raw > 1.0)
    agl = pd.Series(np.where(caida, np.nan, agl_raw)).interpolate().bfill().ffill().rolling(w, center=True, min_periods=1).median().values
    n_caidas = sum(1 for a, b in _contiguous(caida))
    # velocidad horizontal suavizada en 1 s
    E = pd.Series(d.E.values).rolling(w, center=True, min_periods=1).mean().values
    N = pd.Series(d.N.values).rolling(w, center=True, min_periods=1).mean().values
    v = np.hypot(np.gradient(E, t, edge_order=1), np.gradient(N, t, edge_order=1)) if len(t) > 2 else np.zeros(len(d))
    v = pd.Series(v).rolling(w, center=True, min_periods=1).median().values
    aire = agl > 0.5
    if 'Altitude' in d and d['Altitude'].notna().mean() > 0.5:
        # 'Altitude' = altura sobre el despegue: en suelo ≈ 0 aunque el radar altímetro marque 1–2,5 m
        # (caso 06-05-2026 18:17:10: altímetro 2,4 m con el dron posado y TMI de 29 000 nT junto al dron)
        alt_rel = pd.Series(d['Altitude'].astype(float).values).interpolate().bfill().ffill().rolling(w, center=True, min_periods=1).median().values
        aire &= alt_rel > 0.5
    # despegue y aterrizaje (3 s a cada lado del suelo): el sensor pasa junto al dron y al terreno
    if np.isfinite(fs):
        k = int(3 * fs); suelo = ~aire
        cerca = pd.Series(suelo.astype(float)).rolling(2 * k + 1, center=True, min_periods=1).max().values > 0
    else:
        cerca = ~aire
    fase = np.where(~aire, 'suelo', np.where(v < 0.3, 'hover', 'traslacion'))
    wp = pd.read_csv(f['position'])['Next WP'] if f.get('position') else d.get('Next WP')
    mision = bool(wp is not None and pd.Series(wp).fillna(0).ne(0).any())
    da = d[aire]
    ext = (float(da.E.max() - da.E.min()), float(da.N.max() - da.N.min())) if len(da) else (0.0, 0.0)
    q = dict(id=f['id'], tipo=f['tipo'], fecha=f['fecha'], hora=f['hora'], lineas=int(nlin), mision=mision,
             duracion_total_s=float(t[-1]) if len(t) else 0.0, duracion_aire_s=float(aire.sum() / fs) if np.isfinite(fs) else None,
             extension_m=ext, area_m2=float(ext[0] * ext[1]), agl_mediana_m=float(np.median(agl[aire])) if aire.any() else 0.0,
             agl_max_m=float(agl.max()) if len(agl) else 0.0, vel_max_ms=float(np.nanmax(v)) if len(v) else 0.0,
             fases={k: float((fase == k).sum() / fs) for k in ('suelo', 'hover', 'traslacion')} if np.isfinite(fs) else {},
             caidas_altimetro=int(n_caidas),
             rtk=(pd.read_csv(f['position'])['RTK Status'].dropna().value_counts().to_dict() if f.get('position') else {}))
    motivos = []
    if not mision: motivos.append('sin misión (Next WP = 0 en todo el vuelo: vuelo manual)')
    if nlin == 0: motivos.append('ninguna línea recta ≥ 6 m')
    elif nlin == 1: motivos.append('una sola línea de vuelo')
    if max(ext) < 30: motivos.append(f'área volada muy pequeña ({ext[0]:.0f} × {ext[1]:.0f} m)')
    q['motivos'] = motivos
    if f['tipo'] == 'mag' and 'TMI' in d and np.isfinite(fs):
        x = d['TMI'].astype(float).interpolate().values
        q['fs_hz'] = float(fs)
        q['tmi'] = {k: dict(media=float(np.mean(x[fase == k])), rango=float(np.ptp(x[fase == k]))) for k in ('suelo', 'hover', 'traslacion') if (fase == k).sum() > fs}
        q['ruido'] = {k: _bands(x, fs, _contiguous((fase == k) & (~cerca if k != 'suelo' else True))) for k in ('suelo', 'hover', 'traslacion')}
        en_vuelo = [r.get('0.2-20 Hz') for k, r in q['ruido'].items() if k != 'suelo' and r.get('0.2-20 Hz') is not None]
        nv = float(np.mean(en_vuelo)) if en_vuelo else None
        q['ruido_vuelo_nT'] = nv
        q['estado_sensor'] = None if nv is None else ('bueno' if nv < 2 else 'aceptable' if nv < 5 else 'alto: revisar montaje, vibraciones o compensación')
        hz50 = [r.get('45-55 Hz') for k, r in q['ruido'].items() if k != 'suelo' and r.get('45-55 Hz') is not None]
        q['ruido_50hz_nT'] = float(np.mean(hz50)) if hz50 else None
    q['_d'] = dict(E=d.E.values, N=d.N.values, t=t, agl=agl, agl_raw=agl_raw, fase=fase, tmi=d['TMI'].values if 'TMI' in d else None)
    return q


def figure(q, path):
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    D = q['_d']; col = {'suelo': '#8c8c8c', 'traslacion': '#2e86ab', 'hover': '#d1495b'}
    nrow = 3 if D['tmi'] is not None else 2
    fig = plt.figure(figsize=(11, 3.2 * nrow / 1.3)); gs = fig.add_gridspec(nrow, 2, width_ratios=[1, 2.2])
    ax = fig.add_subplot(gs[:, 0]); E0, N0 = np.median(D['E']), np.median(D['N'])
    for k, c in col.items():
        m = D['fase'] == k; ax.plot(D['E'][m] - E0, D['N'][m] - N0, '.', ms=1.5 if k != 'hover' else 2.5, color=c, label=NOMBRE[k])
    ax.set_aspect('equal'); ax.set_xlabel('Este relativo (m)'); ax.set_ylabel('Norte relativo (m)'); ax.legend(markerscale=6, fontsize=8)
    ax.set_title('Trayectoria por fase', fontsize=10); ax.grid(alpha=.3)
    a1 = fig.add_subplot(gs[0, 1]); a1.plot(D['t'], D['agl'], color='k', lw=.8); a1.set_ylabel('Altura AGL (m)'); a1.grid(alpha=.3)
    for k, c in col.items():
        for a, b in _contiguous(D['fase'] == k): a1.axvspan(D['t'][a], D['t'][b - 1], color=c, alpha=.15, lw=0)
    if D['tmi'] is not None:
        a1.plot(D['t'], D['agl_raw'], color='#e07a1f', lw=.4, alpha=.6, zorder=0, label='lectura cruda'); a1.legend(fontsize=7, loc='upper right')
        a2 = fig.add_subplot(gs[1, 1], sharex=a1); a2.plot(D['t'], D['tmi'], color='#2e86ab', lw=.4); a2.set_ylabel('TMI (nT)'); a2.grid(alpha=.3)
        a3 = fig.add_subplot(gs[2, 1]); r = q.get('ruido', {})
        lab = [k for k in ('suelo', 'hover', 'traslacion') if r.get(k) and any(v is not None for v in r[k].values())]
        xs = np.arange(len(lab)); wdt = .27
        for i, b in enumerate(('0.2-1 Hz', '0.2-20 Hz', '45-55 Hz')):
            a3.bar(xs + (i - 1) * wdt, [r[k].get(b) or 0 for k in lab], wdt, label=b)
        a3.set_xticks(xs); a3.set_xticklabels([NOMBRE[k] for k in lab]); a3.set_ylabel('Ruido σ (nT)'); a3.legend(fontsize=8); a3.grid(alpha=.3, axis='y')
        a2.set_xlabel('Tiempo desde inicio del registro (s)')
    else:
        a1.set_xlabel('Tiempo desde inicio del registro (s)')
    a1.set_title(f"Vuelo {q['tipo'].upper()} {q['fecha']} {q['hora']} — prueba / sin líneas", fontsize=10)
    fig.tight_layout(); fig.savefig(path, dpi=150); plt.close(fig)
    return path


def texto(q):
    L = [f"Vuelo {q['tipo'].upper()} {q['fecha']} {q['hora']} ({q['id']}) — NO PROCESADO COMO PROSPECCIÓN",
         '  Motivo: ' + '; '.join(q['motivos'] or ['menos líneas que el mínimo configurado']),
         f"  En el aire {q['duracion_aire_s']/60:.1f} min de {q['duracion_total_s']/60:.1f} min registrados; altura mediana {q['agl_mediana_m']:.1f} m (máx. {q['agl_max_m']:.1f} m); "
         f"velocidad máx. {q['vel_max_ms']:.1f} m/s; área {q['extension_m'][0]:.0f} × {q['extension_m'][1]:.0f} m.",
         '  Fases: ' + ', '.join(f"{NOMBRE[k]} {v/60:.1f} min" for k, v in q['fases'].items() if v > 0)]
    if q['caidas_altimetro']:
        L.append(f"  Altímetro: {q['caidas_altimetro']} caídas puntuales de lectura en vuelo (interpoladas); si se repiten en prospección, revisar montaje/ángulo del radar altímetro.")
    if q['rtk']: L.append('  RTK: ' + ', '.join(f'{k} {v}' for k, v in q['rtk'].items()))
    if q.get('ruido'):
        if q.get('ruido_vuelo_nT') is None:
            L.append(f"  Magnetómetro ({q['fs_hz']:.0f} Hz): sin tramos en el aire de ≥ 8 s para medir el ruido (registro en suelo o muy corto).")
        else:
            L.append(f"  Magnetómetro ({q['fs_hz']:.0f} Hz): estado del sensor en vuelo: {q['estado_sensor']} (ruido 0,2–20 Hz ≈ {q['ruido_vuelo_nT']:.2f} nT)")
        for k, r in q['ruido'].items():
            if not any(v is not None for v in r.values()): continue
            tm = q['tmi'].get(k, {})
            L.append(f"    {NOMBRE[k]:<11} " + ' | '.join(f"{b} {v:.2f} nT" for b, v in r.items() if v is not None) + (f" | TMI medio {tm['media']:.1f} nT" if tm else ''))
        if q.get('ruido_50hz_nT') and q['ruido_50hz_nT'] > 2 * (q['ruido_vuelo_nT'] or 0):
            L.append(f"    Interferencia de 50 Hz (red eléctrica / electrónica) ≈ {q['ruido_50hz_nT']:.1f} nT: se elimina con el filtrado; no afecta la detección.")
        if 'suelo' in q['tmi'] and 'hover' in q['tmi']:
            L.append(f"    Diferencia suelo – vuelo {q['tmi']['suelo']['media'] - q['tmi']['hover']['media']:+.0f} nT (en suelo el sensor está junto al dron y al terreno).")
    return '\n'.join(L)


def write(qcs, salida, log=print):
    """Escribe QC_vuelos_prueba.txt, .json y una figura por vuelo. Devuelve lista de rutas."""
    os.makedirs(os.path.join(salida, 'figuras'), exist_ok=True); paths = []
    for q in qcs:
        paths.append(figure(q, os.path.join(salida, 'figuras', f"fig_qc_prueba_{q['id']}.png")))
    txt = os.path.join(salida, 'QC_vuelos_prueba.txt')
    with open(txt, 'w', encoding='utf8') as fh:
        fh.write('TRQI-GEO · Control de calidad de vuelos de prueba (sin líneas de prospección)\n\n')
        fh.write('\n\n'.join(texto(q) for q in qcs) + '\n')
    js = os.path.join(salida, 'QC_vuelos_prueba.json')
    json.dump([{k: v for k, v in q.items() if k != '_d'} for q in qcs], open(js, 'w', encoding='utf8'), ensure_ascii=False, indent=1, default=float)
    for q in qcs: log(texto(q))
    return [txt, js] + paths
