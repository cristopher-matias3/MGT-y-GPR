#!/usr/bin/env python3
"""Lee proyectos crudos del Leica DS2000 / IDS Opera Duo (carpeta con RAW_000001.scan, Swath_0001.pos...).

Uso: python3 leer_ds2000.py carpeta_Data carpeta_salida [--ventana 70] [--dx 0.03430834] [--v 0.12]
Genera un radargrama PNG por pasada (canal 1 = 600 MHz, canal 2 = 200 MHz) y resumen.csv.

Formato deducido por ingenieria inversa con UN proyecto (1320-LSL2-PARTE-2, 08-04-2026), no es documentacion de Leica:
  bloque 'CH' 01 00: uint16 muestras en +4, uint32 trazas en +10; luego, por traza y canal, registro
  'D' 00 canal 00 + 8 bytes + 512 x int16 little-endian (1036 bytes).
--ventana (ns) y --dx (m/traza) son de ese proyecto: confirmarlos en OperaDuoV2.xml y en los .pos de cada proyecto.
"""
import argparse, csv, glob, os, re
import numpy as np
from scipy.signal import butter, sosfiltfilt
from scipy.ndimage import uniform_filter1d
BANDA = {1: (150, 1100), 2: (60, 450)}; FREC = {1: 600, 2: 200}


def scan(f):
    """-> {canal: matriz trazas x muestras}"""
    b = open(f, 'rb').read(); i = b.index(b'CH\x01\x00'); ns = int(np.frombuffer(b[i+4:i+6], '<u2')[0]); n = int(np.frombuffer(b[i+10:i+14], '<u4')[0])
    if ns != 512: raise ValueError(f'{f}: {ns} muestras; el lector solo se valido con 512')
    p = b.index(b'D\x00\x01\x00', i); out = {1: [], 2: []}; L = 12 + 2*ns
    for k in range(n):
        for c in (1, 2):
            if b[p:p+3] != bytes([0x44, 0, c]): raise ValueError(f'{f}: registro inesperado en traza {k}, canal {c}')
            out[c].append(np.frombuffer(b[p+12:p+L], '<i2')); p += L
    return {c: np.array(v, float) for c, v in out.items()}


def pos(f):
    """Secciones <...> del .pos como {nombre: [lineas]}"""
    sec, k = {}, None
    for l in open(f, errors='replace').read().splitlines():
        if l.startswith('<'): k = l.strip('<>'); sec[k] = []
        elif l.strip() and k: sec[k].append(l)
    return sec


def t0(a):
    m = a.mean(0); e = abs(m - np.median(m[:20])); return int(np.argmax(e > .1*e.max()))


def procesar(a, c, dt, k0):
    a = a - a[:, -150:].mean(1, keepdims=True); hi = min(BANDA[c][1], .45*1000/dt)
    a = sosfiltfilt(butter(3, [BANDA[c][0], hi], 'band', fs=1000/dt, output='sos'), a, axis=1)[:, k0:]
    a = a - np.median(a, 0); r = np.sqrt(uniform_filter1d((a**2).mean(0), 41)); return a/(r + np.percentile(r, 5) + 1e-9)


def main():
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    q = argparse.ArgumentParser(); q.add_argument('datos'); q.add_argument('salida'); q.add_argument('--ventana', type=float, default=70); q.add_argument('--dx', type=float, default=11*.00311894); q.add_argument('--v', type=float, default=.12); o = q.parse_args()
    os.makedirs(o.salida, exist_ok=True); F = sorted(glob.glob(f'{o.datos}/RAW_*.scan')); dt = o.ventana/512
    if not F: raise SystemExit('No hay RAW_*.scan en la carpeta (el .svy solo no trae trazas)')
    S = [(int(re.search(r'RAW_(\d+)', f)[1]), scan(f)) for f in F]; K = {c: int(np.median([t0(s[c]) for _, s in S])) for c in (1, 2)}   # tiempo cero comun
    with open(f'{o.salida}/resumen.csv', 'w', newline='') as g:
        w = csv.writer(g); w.writerow(['pasada', 'trazas', 'largo_m', 'secciones_pos'])
        for s, D in S:
            pf = f'{o.datos}/Swath_{s:04d}.pos'; w.writerow([s, len(D[1]), f'{(len(D[1])-1)*o.dx:.2f}', ' '.join(pos(pf)) if os.path.exists(pf) else 'sin .pos'])
            fig, ax = plt.subplots(2, 1, figsize=(11, 8)); fig.suptitle(f'Pasada {s}', x=.06, ha='left', weight='bold')
            for c, X, tm in ((1, ax[0], 24), (2, ax[1], 32)):
                a = procesar(D[c], c, dt, K[c]); X.imshow(a.T, aspect='auto', cmap='gray', vmin=-2.5, vmax=2.5, extent=[0, len(a)*o.dx, a.shape[1]*dt, 0], interpolation='bilinear'); X.set_ylim(min(tm, a.shape[1]*dt), 0); X.set_ylabel('Tiempo (ns)'); X.set_title(f'{FREC[c]} MHz', loc='left', fontsize=10)
                X.secondary_yaxis('right', functions=(lambda t: t*o.v/2, lambda z: z*2/o.v)).set_ylabel('Prof. aprox. (m)')
            ax[1].set_xlabel('Distancia (m)'); fig.tight_layout(); fig.savefig(f'{o.salida}/pasada_{s:02d}.png', dpi=150); plt.close(fig)
    print(f'{len(S)} pasadas; tiempo cero (muestra) {K}; v = {o.v} m/ns')


if __name__ == '__main__': main()
