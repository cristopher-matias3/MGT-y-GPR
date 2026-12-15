"""
UXO Anomaly Marker v2

Mejoras respecto a v1:
  * Procesa por linea de vuelo (Next WP / saltos de tiempo / saltos de posicion),
    asi la mediana movil no mezcla datos de lineas distintas ni giros.
  * Ventana de fondo en METROS (no en muestras): no depende de velocidad ni frecuencia.
  * Umbral automatico opcional: k * sigma de ruido (MAD robusto) en vez de nT fijos.
  * Filtro de ancho minimo: descarta spikes de 1-2 muestras.
  * Excluye bordes de linea y tramos en giro (rumbo distinto al de la linea).
  * Emparejamiento de dipolos: el lobulo + y - de un mismo objeto => UNA marca,
    ubicada en el maximo de la senal analitica (sobre la fuente).
  * Metodo alternativo: picos de Senal Analitica 1D (independiente de la
    inclinacion magnetica; muy util en Chile, donde las anomalias son muy dipolares).
  * Agrupacion espacial por supresion de no-maximos (NMS): evita el "encadenamiento"
    del DFS de v1 que podia fusionar objetos distintos.
  * Corrige el error de Auto-Marked con valores vacios.
  * Sigue las convenciones de los scripts de GeoHammer: lee el CSV con
    script_utils.read_input_csv y lo reescribe con el mismo separador; las columnas
    de latitud/longitud llegan desde la plantilla (parametros semanticos).
"""
import argparse
from typing import List, Tuple

import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks, hilbert
from scipy.spatial import cKDTree

try:  # disponible cuando el script corre dentro de GeoHammer
    from script_utils import read_input_csv
except ImportError:  # ejecucion fuera de GeoHammer: detecta el separador
    import csv as _csv

    def read_input_csv(path):
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            head = f.read(65536)
        try:
            sep = _csv.Sniffer().sniff(head.split("\n", 1)[0], delimiters=",;\t|").delimiter
        except _csv.Error:
            sep = ","
        return pd.read_csv(path, sep=sep), sep

R_EARTH = 6_371_000.0
MAD_K = 1.4826


# ---------------------------------------------------------------------------
# Geometria y lineas
# ---------------------------------------------------------------------------

def local_xy(lat, lon):
    lat0, lon0 = np.nanmedian(lat), np.nanmedian(lon)
    x = R_EARTH * np.radians(lon - lon0) * np.cos(np.radians(lat0))
    y = R_EARTH * np.radians(lat - lat0)
    return x, y


def parse_timestamp(df):
    try:
        if "Timestamp" in df.columns:
            ts = pd.to_datetime(df["Timestamp"], errors="coerce")
        elif "Date" in df.columns and "Time" in df.columns:
            ts = pd.to_datetime(df["Date"].astype(str).str.strip() + " " +
                                df["Time"].astype(str).str.strip(), errors="coerce")
        else:
            return None
        return ts if ts.notna().mean() > 0.5 else None
    except Exception:
        return None


def split_lines(df, x, y, gap_s, gap_m) -> List[np.ndarray]:
    n = len(df)
    brk = np.zeros(n, dtype=bool)

    if "Next WP" in df.columns:
        wp = pd.to_numeric(df["Next WP"], errors="coerce").ffill().fillna(-1).to_numpy()
        brk[1:] |= wp[1:] != wp[:-1]

    ts = parse_timestamp(df)
    if ts is not None:
        t = ts.ffill().bfill().astype("int64").to_numpy() / 1e9
        brk[1:] |= np.diff(t) > gap_s

    step = np.hypot(np.diff(x), np.diff(y))
    brk[1:] |= np.nan_to_num(step, nan=0.0) > gap_m

    starts = np.concatenate([[0], np.where(brk)[0]])
    ends = np.concatenate([np.where(brk)[0], [n]])
    return [np.arange(s, e) for s, e in zip(starts, ends) if e - s > 0]


def turn_mask(xl, yl, s, ds, look_m=3.0, max_dev_deg=30.0):
    """True donde el rumbo local se desvia de la direccion principal de la linea."""
    n = len(xl)
    k = max(1, int(round(look_m / max(ds, 1e-6))))
    if n <= 2 * k:
        return np.zeros(n, dtype=bool)
    i0 = np.clip(np.arange(n) - k, 0, n - 1)
    i1 = np.clip(np.arange(n) + k, 0, n - 1)
    ang = np.arctan2(yl[i1] - yl[i0], xl[i1] - xl[i0])
    # direccion principal (circular)
    main = np.arctan2(np.nanmedian(np.sin(ang)), np.nanmedian(np.cos(ang)))
    dev = np.degrees(np.abs(np.angle(np.exp(1j * (ang - main)))))
    return dev > max_dev_deg


# ---------------------------------------------------------------------------
# Procesamiento por linea
# ---------------------------------------------------------------------------

def prepare_line(vals, xl, yl, args):
    n = len(vals)
    if n < 20 or np.isnan(vals).all():
        return None
    s = np.concatenate([[0.0], np.cumsum(np.nan_to_num(np.hypot(np.diff(xl), np.diff(yl))))])
    L = s[-1]
    if L < max(2 * args.edge_m + 1.0, 2.0):
        return None
    ds = L / (n - 1)

    v = pd.Series(vals).interpolate(limit_direction="both").to_numpy()
    w = max(3, int(round(args.window_m / ds)))
    w += (w + 1) % 2  # impar
    bg = pd.Series(v).rolling(w, center=True, min_periods=1).median().to_numpy()
    res = v - bg

    sig = args.smooth_m / ds
    res_s = gaussian_filter1d(res, sig) if sig >= 0.5 else res

    # Senal analitica 1D (amplitud de la senal analitica del gradiente horizontal)
    d = np.gradient(res_s) / ds
    pad = min(n - 1, w)
    a = np.abs(hilbert(np.pad(d, pad, mode="reflect")))[pad:pad + n]

    valid = (s >= args.edge_m) & (s <= L - args.edge_m)
    if args.exclude_turns:
        valid &= ~turn_mask(xl, yl, s, ds)

    return dict(s=s, ds=ds, res=res, res_s=res_s, as_=a, valid=valid, nan=np.isnan(vals))


def peak_to_peak(res_s, i, half):
    lo, hi = max(0, i - half), min(len(res_s), i + half + 1)
    seg = res_s[lo:hi]
    mx, mn = float(np.max(seg)), float(np.min(seg))
    return (mx - mn) * (1.0 if abs(mx) >= abs(mn) else -1.0)


def detect_peaks_method(p, thr, args):
    res_s, a, ds, s = p["res_s"], p["as_"], p["ds"], p["s"]
    min_w = max(1, int(round(args.min_width_m / ds)))
    pos, _ = find_peaks(res_s, height=thr, width=min_w)
    neg, _ = find_peaks(-res_s, height=thr, width=min_w)

    cands = [(int(i), float(res_s[i])) for i in pos] + [(int(i), float(res_s[i])) for i in neg]
    cands.sort(key=lambda c: -abs(c[1]))
    used = set()
    out = []
    for i, amp in cands:
        if i in used:
            continue
        used.add(i)
        # buscar lobulo opuesto cercano (mismo objeto)
        partner = None
        if args.pair_dipoles:
            best = None
            for j, amp_j in cands:
                if j in used or np.sign(amp_j) == np.sign(amp):
                    continue
                dist = abs(s[j] - s[i])
                if dist <= args.pair_m and (best is None or abs(amp_j) > abs(best[1])):
                    best = (j, amp_j)
            partner = best
        if partner is not None:
            j, amp_j = partner
            used.add(j)
            lo, hi = sorted((i, j))
            loc = lo + int(np.argmax(a[lo:hi + 1]))  # sobre la fuente
            amp_out = (amp - amp_j) if abs(amp) >= abs(amp_j) else (amp_j - amp)
            amp_out = abs(amp_out) * np.sign(amp if abs(amp) >= abs(amp_j) else amp_j)
        else:
            # lobulo sin pareja: reubicar en el maximo de senal analitica cercano
            half = max(1, int(round(args.pair_m / 2 / ds)))
            lo, hi = max(0, i - half), min(len(a), i + half + 1)
            loc = lo + int(np.argmax(a[lo:hi]))
            amp_out = peak_to_peak(res_s, loc, half)
        out.append((loc, float(amp_out), abs(float(amp_out)), float(a[loc])))
    return out


def detect_as_method(p, thr_as, args):
    res_s, a, ds = p["res_s"], p["as_"], p["ds"]
    min_w = max(1, int(round(args.min_width_m / ds)))
    pk, _ = find_peaks(a, height=thr_as, width=min_w)
    half = max(1, int(round(args.pair_m / 2 / ds)))
    out = []
    for i in pk:
        amp = peak_to_peak(res_s, int(i), half)
        if abs(amp) < args.min_amplitude:
            continue
        out.append((int(i), amp, float(a[i]), float(a[i])))
    return out


# ---------------------------------------------------------------------------
# Agrupacion espacial (supresion de no-maximos)
# ---------------------------------------------------------------------------

def nms(cands, x, y, radius):
    """cands: lista (idx_global, amp, score, as). Conserva el de mayor score en cada radio."""
    if not cands:
        return []
    cands = sorted(cands, key=lambda c: -c[2])
    pts = np.column_stack([x[[c[0] for c in cands]], y[[c[0] for c in cands]]])
    tree = cKDTree(pts)
    taken = np.zeros(len(cands), dtype=bool)
    keep = []
    for k in range(len(cands)):
        if taken[k]:
            continue
        keep.append(cands[k])
        taken[tree.query_ball_point(pts[k], r=radius)] = True
    return keep


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def str2bool(v):
    return str(v).strip().lower() in ("1", "true", "yes", "y", "si", "t")


def main():
    ap = argparse.ArgumentParser(description="UXO anomaly marker v2")
    ap.add_argument("file_path")
    ap.add_argument("-c", "--column", default="TMI")
    ap.add_argument("-t", "--threshold", type=float, default=5.0,
                    help="Umbral fijo en nT (modo fijo, metodo picos)")
    ap.add_argument("--as-threshold", type=float, default=2.0,
                    help="Umbral fijo en nT/m (modo fijo, metodo senal analitica)")
    ap.add_argument("--auto-threshold", nargs="?", const=True, default=False, type=str2bool,
                    help="Umbral = k * sigma del ruido (MAD)")
    ap.add_argument("--k-sigma", type=float, default=6.0)
    ap.add_argument("--min-amplitude", type=float, default=1.0,
                    help="Amplitud pico-a-pico minima en nT (piso de seguridad)")
    ap.add_argument("--analytic-signal", nargs="?", const=True, default=False, type=str2bool,
                    help="Usar picos de senal analitica en vez de picos de TMI")
    ap.add_argument("--window-m", type=float, default=15.0, help="Ventana de fondo (m)")
    ap.add_argument("--smooth-m", type=float, default=0.2, help="Suavizado gaussiano sigma (m)")
    ap.add_argument("--min-width-m", type=float, default=0.3, help="Ancho minimo de anomalia (m)")
    ap.add_argument("--pair-m", type=float, default=4.0, help="Distancia max entre lobulos de un dipolo (m)")
    ap.add_argument("--pair-dipoles", nargs="?", const=True, default=True, type=str2bool)
    ap.add_argument("-r", "--radius", type=float, default=2.0, help="Distancia minima entre anomalias (m)")
    ap.add_argument("--edge-m", type=float, default=2.0, help="Metros descartados al inicio/fin de linea")
    ap.add_argument("--exclude-turns", nargs="?", const=True, default=True, type=str2bool)
    ap.add_argument("--line-gap-s", type=float, default=5.0)
    ap.add_argument("--line-gap-m", type=float, default=10.0)
    ap.add_argument("--clear-marks", nargs="?", const=True, default=False, type=str2bool)
    ap.add_argument("--latitude-column", "--lat-col", dest="lat_col", default="Latitude",
                    help="Columna de latitud (GeoHammer la entrega segun la plantilla)")
    ap.add_argument("--longitude-column", "--lon-col", dest="lon_col", default="Longitude",
                    help="Columna de longitud (GeoHammer la entrega segun la plantilla)")
    args = ap.parse_args()

    df, separator = read_input_csv(args.file_path)
    df = df.reset_index(drop=True)
    for c in (args.column, args.lat_col, args.lon_col):
        if c not in df.columns:
            raise SystemExit(f"Error: columna '{c}' no encontrada")

    vals = pd.to_numeric(df[args.column], errors="coerce").to_numpy(dtype=float)
    lat = pd.to_numeric(df[args.lat_col], errors="coerce").to_numpy(dtype=float)
    lon = pd.to_numeric(df[args.lon_col], errors="coerce").to_numpy(dtype=float)
    lat_i = pd.Series(lat).interpolate(limit_direction="both").to_numpy()
    lon_i = pd.Series(lon).interpolate(limit_direction="both").to_numpy()
    x, y = local_xy(lat_i, lon_i)

    lines = split_lines(df, x, y, args.line_gap_s, args.line_gap_m)
    print(f"Lineas detectadas: {len(lines)}")

    prepared = []
    for idx in lines:
        p = prepare_line(vals[idx], x[idx], y[idx], args)
        if p is not None:
            prepared.append((idx, p))
    if not prepared:
        raise SystemExit("No hay lineas con datos suficientes")

    # Ruido global robusto
    all_res = np.concatenate([p["res_s"][p["valid"] & ~p["nan"]] for _, p in prepared])
    all_as = np.concatenate([p["as_"][p["valid"] & ~p["nan"]] for _, p in prepared])
    sigma = MAD_K * np.median(np.abs(all_res - np.median(all_res)))
    as_med = np.median(all_as)
    as_sig = MAD_K * np.median(np.abs(all_as - as_med))
    print(f"Ruido estimado (sigma MAD): {sigma:.3f} nT | AS mediana {as_med:.3f} nT/m, sigma {as_sig:.3f} nT/m")

    if args.auto_threshold:
        thr = max(args.k_sigma * sigma, args.min_amplitude)
        thr_as = as_med + args.k_sigma * as_sig
    else:
        thr, thr_as = args.threshold, args.as_threshold
    if args.analytic_signal:
        print(f"Metodo: senal analitica 1D | umbral {thr_as:.3f} nT/m")
    else:
        print(f"Metodo: picos TMI | umbral {thr:.3f} nT")

    cands = []
    for idx, p in prepared:
        det = detect_as_method(p, thr_as, args) if args.analytic_signal else detect_peaks_method(p, thr, args)
        for loc, amp, score, asv in det:
            if p["valid"][loc] and not p["nan"][loc]:
                cands.append((int(idx[loc]), amp, score, asv))
    print(f"Candidatos antes de agrupar: {len(cands)}")

    winners = nms(cands, x, y, args.radius)
    print(f"Anomalias marcadas: {len(winners)}")

    amp_col = np.full(len(df), np.nan)
    as_col = np.full(len(df), np.nan)
    for i, amp, _, asv in winners:
        amp_col[i] = round(amp, 3)
        as_col[i] = round(asv, 3)
    df["Marked_Anomaly_Amplitude"] = amp_col
    df["Marked_Anomaly_AS"] = as_col

    if "Mark" in df.columns:
        current = pd.to_numeric(df["Mark"], errors="coerce").fillna(0).astype(np.int8).to_numpy()
    else:
        current = np.zeros(len(df), dtype=np.int8)
    new = np.zeros(len(df), dtype=np.int8) if args.clear_marks else current.copy()
    for i, *_ in winners:
        new[i] = 1
    if "Auto-Marked" in df.columns:
        auto = pd.to_numeric(df["Auto-Marked"], errors="coerce").fillna(0).astype(np.int8).to_numpy()
    else:
        auto = np.zeros(len(df), dtype=np.int8)
    df["Auto-Marked"] = pd.Series(current ^ new ^ auto, dtype="Int8")
    df["Mark"] = pd.Series(new, dtype="Int8")

    df.to_csv(args.file_path, index=False, sep=separator)
    print(f"Archivo escrito: {args.file_path}")


if __name__ == "__main__":
    main()
