"""Clasificación de anomalías GPR por su firma en el radargrama (tipo probable).

Indicadores medidos en la línea procesada (S: amplitud a profundidad, sin fondo):
- ring   : reverberación bajo el vértice (energía 0,25–0,9 m por debajo / la misma ventana en el entorno lateral). Metal: alta.
- ancho  : ancho (m) de la hipérbola a la profundidad del vértice donde la envolvente supera el 50 % del pico.
           Cables, varillas y pernos: angosta; tuberías, placas, tambores: más ancha.
- pol    : polaridad del pulso en el vértice respecto de la reflexión del terreno. Igual: material de mayor
           permitividad o metal. Opuesta: menor permitividad (aire en una cavidad o en un tubo de PVC).
- coh    : coherencia lateral (correlación entre trazas vecinas) en el entorno / la de toda la línea.
           Relleno, escombro y suelo removido: baja.
- vecinos: anomalías de la misma línea a < 2 m. Serie regular a igual profundidad → malla o armadura.
- q_aire : curvatura de la hipérbola respecto de su tiempo de llegada (prueba de reflector aéreo). Un objeto sobre el
           terreno (poste, muro, cerco, árbol, tubería aérea) da una hipérbola cuya curvatura corresponde a toda su
           distancia en el aire (q ≈ 1); un objeto enterrado, por la refracción en el terreno, se ve mucho más cerca
           (q ≈ 1/ε ≈ 0,05–0,3). Daniels 2004, §7.10 (ajuste de hipérbolas con la velocidad del aire).
- mult   : el vértice cae a la profundidad del eco múltiple antena–terreno (Δz = h·v/c ≈ h/√ε), donde quedan
           restos del terreno repetido cuando el dron cambia de altura.
La reverberación se mide excluyendo la banda del eco múltiple del propio objeto (zv + h·v/c), que en GPR aéreo
cae dentro de la ventana de 0,25–0,9 m y la inflaba en objetos no metálicos.
Más la respuesta magnética (anomalía MAG coincidente) y la pertenencia a una cañería detectada.
La clase es una interpretación probable: se valida con calicatas."""
import numpy as np
from scipy.signal import hilbert

CLASES = {
    'met_tub': 'Metálico: tubería, placa u objeto',
    'met_peq': 'Metálico pequeño: cable, varilla o perno',
    'malla': 'Malla o armadura (serie regular)',
    'vacio': 'No metálico o vacío (PVC con aire, cavidad)',
    'relleno': 'Escombro o relleno heterogéneo',
    'aereo': 'Reflexión de un objeto sobre el terreno (aéreo o lateral)',
    'nd': 'No determinado (cambio de material)',
}
DEF = dict(ring_met=1.8, ring_nomet=1.3, ancho_peq=0.9, coh_rell=0.6, vec_rell=2, q_aire=0.6, aire_rms=0.06, aire_cob=0.5)
C0 = 0.2998  # m/ns


def curvatura(x, i, zv, e, P=None):
    """Prueba de reflector aéreo por la curvatura de la hipérbola (sección referida al terreno traza a traza).
    Se sigue el evento desde la detección hacia ambos lados y se ajusta z(x) = z0 + (v/c)(√(Rc²+(x−x0)²) − Rc)
    (modelo de propagación en aire), con el vértice x0 libre. Con el vértice (x0, z0):
    D  = distancia equivalente en aire del vértice = h + z0·c/v (h: altura medida con la llegada del terreno);
    q  = (Rc − h)/(D − h): ≈ 1 objeto en el aire (sobre el terreno o a un costado); ≈ 1/ε objeto enterrado.
    Devuelve (q, eps_curv, calidad) o NaN si los datos no permiten separar ambas hipótesis o no hay hipérbola."""
    P = dict(DEF, **(P or {})); nan = (np.nan, np.nan, 0.0)
    a = x['along']; z = x['z']; n = len(a); v = float(x.get('v', 0.1)); r = v / C0
    hh = x['hair'] if 'hair' in x else x['agl']
    dz = float(np.median(np.diff(z))) if len(z) > 1 else 0.01
    W = max(2.0, 0.6 * float(hh[i]))
    ks = np.where(np.abs(a - a[i]) <= W + 1.0)[0]
    if len(ks) < 15: return nan
    # seguimiento del evento: en cada traza, máximo de la envolvente a ±6 cm del anterior
    jv = int(np.argmin(np.abs(z - zv))); w = max(int(0.06 / dz), 2)
    pk = e[i, max(jv - 3, 0):jv + 4].max()
    if pk <= 0: return nan
    pts = {i: (jv, pk)}
    for paso in (1, -1):
        j = jv; k = i + paso
        while 0 <= k < n and abs(a[k] - a[i]) <= W + 1.0:
            lo, hi = max(j - w, 0), min(j + w + 1, len(z))
            jj = lo + int(np.argmax(e[k, lo:hi])); val = e[k, jj]
            if val < 0.25 * pk: break
            pts[k] = (jj, val); j = jj; k += paso
    ks = np.array(sorted(pts)); xs = a[ks] - a[i]; zs = z[[pts[k][0] for k in ks]]; ws = np.array([pts[k][1] for k in ks])
    if len(ks) < 12 or xs.max() < 0.8 or xs.min() > -0.8: return (np.nan, np.nan, 0.0)
    best = (np.inf, None, None)
    jt = int(np.argmin(zs)); x0s = np.linspace(xs[jt] - 0.5, xs[jt] + 0.5, 21)
    Rlist = None
    for x0 in x0s:
        k0 = ks[int(np.argmin(np.abs(xs - x0)))]; h = float(hh[k0])
        z0g = float(zs.min()); D = h + z0g / r; Rmax = 1.3 * D
        for R in np.linspace(0.9 * h, Rmax, 120):
            f = r * (np.sqrt(R * R + (xs - x0) ** 2) - R); z0 = np.average(zs - f, weights=ws)
            sse = np.average((zs - z0 - f) ** 2, weights=ws)
            if sse < best[0]: best = (sse, R, x0, z0, h, Rmax)
    sse, R, x0, z0, h, Rmax = best
    D = h + z0 / r
    if D - h < 0.05: return nan
    # el vértice debe quedar dentro del tramo seguido, con flancos a ambos lados
    lados = (xs - x0)
    if lados.max() < 0.8 or lados.min() > -0.8: return nan
    dxmax = min(lados.max(), -lados.min(), W)
    sep = r * ((np.sqrt(h * h + dxmax ** 2) - h) - (np.sqrt(D * D + dxmax ** 2) - D))
    if sep < 0.05: return nan  # la geometría no separa aire de enterrado (p. ej. 75 MHz a gran altura)
    sse_plano = np.average((zs - np.average(zs, weights=ws)) ** 2, weights=ws)
    if R >= 0.97 * Rmax or sse > 0.5 * sse_plano: return nan  # sin hipérbola real (reflector plano o capa)
    rms = float(np.sqrt(sse)); q = float((R - h) / (D - h))
    cob = float(np.clip(min(lados.max(), -lados.min()) / W, 0, 1))
    if rms > P['aire_rms'] or q < -0.05: return (np.nan, np.nan, 0.0)
    eps = float(1 / q) if 0.02 < q < 0.5 else np.nan
    return (round(q, 2), round(eps, 1) if np.isfinite(eps) else np.nan, round(cob, 2))


def _cache(x):
    if '_e' not in x:
        x['_e'] = np.abs(hilbert(x['S'], axis=1))
        S = x['S']; a = S[:-1]; b = S[1:]
        num = (a * b).sum(1); den = np.sqrt((a * a).sum(1) * (b * b).sum(1)) + 1e-12
        x['_coh'] = np.r_[num / den, num[-1:] / den[-1:]]
        x['_cohmed'] = float(np.median(x['_coh']))
    return x['_e'], x['_coh'], x['_cohmed']


def medir(x, i, zv):
    """Indicadores de la anomalía con vértice en la traza i y profundidad zv de la línea procesada x."""
    e, coh, cohmed = _cache(x); z = x['z']; a = x['along']; n = len(a)
    dtr = float(np.median(np.diff(a))) or 0.08
    w1 = max(int(0.25 / dtr), 2); wl = max(int(4.0 / dtr), 10); wx = max(int(1.0 / dtr), 4)
    sl = slice(max(i - w1, 0), min(i + w1 + 1, n))
    # reverberación
    dzm = float(x['dzm'][i]) if 'dzm' in x else np.nan
    mb = (z >= zv + 0.25) & (z <= zv + 0.9)
    if np.isfinite(dzm): mb &= np.abs(z - (zv + dzm)) > 0.10  # sin el eco múltiple antena–objeto
    lat = np.r_[np.arange(max(i - wl, 0), max(i - wx, 0)), np.arange(min(i + wx, n), min(i + wl, n))]
    if mb.any() and len(lat) > 3:
        ring = float(e[sl][:, mb].mean() / (np.median(e[lat][:, mb].mean(1)) + 1e-12))
    else: ring = np.nan
    # ancho a la profundidad del vértice
    mz = np.abs(z - zv) <= 0.06
    prof = e[:, mz].mean(1) if mz.any() else e[:, np.argmin(np.abs(z - zv))]
    pk = prof[i]; k0 = i; k1 = i
    while k0 > 0 and prof[k0 - 1] >= 0.5 * pk: k0 -= 1
    while k1 < n - 1 and prof[k1 + 1] >= 0.5 * pk: k1 += 1
    ancho = float(a[k1] - a[k0])
    # polaridad del pulso en el vértice
    mv = (z >= zv - 0.12) & (z <= zv + 0.15)
    tr = x['S'][sl][:, mv].mean(0) if mv.any() else np.array([0.0])
    s = np.sign(tr[int(np.argmax(np.abs(tr) >= 0.5 * np.abs(tr).max()))]) if len(tr) and np.abs(tr).max() > 0 else 0  # primer lóbulo
    pol = 'igual' if s == x.get('gpol', 1) else ('opuesta' if s else 'nd')
    # coherencia lateral del entorno (±2 m, 0,1–1,2 m)
    we = slice(max(i - int(2 / dtr), 0), min(i + int(2 / dtr) + 1, n))
    cohr = float(np.median(coh[we]) / (cohmed + 1e-12))
    q, eps_c, cal = curvatura(x, i, zv, e)
    mult = bool(np.isfinite(dzm) and abs(zv - dzm) <= 0.08)
    return dict(ring=round(ring, 2), ancho=round(ancho, 2), pol=pol, coh=round(cohr, 2), q_aire=q, eps_curv=eps_c, cal_aire=cal,
                mult=mult, dzm=round(dzm, 2) if np.isfinite(dzm) else np.nan)


def calibrar(A_met, A_all, P=None):
    """Referencia del proyecto: polaridad y reverberación de las detecciones GPR confirmadas metálicas por el
    magnetómetro. Sin ellas, polaridad del terreno y umbral fijo."""
    P = dict(DEF, **(P or {}))
    ref = dict(pol_met='igual', ring_met=P['ring_met'], fuente='terreno')
    pols = [a['pol'] for a in A_met if a.get('pol') in ('igual', 'opuesta')]
    if len(pols) >= 3:
        mayor = max(set(pols), key=pols.count)
        if pols.count(mayor) / len(pols) >= 0.65: ref.update(pol_met=mayor, fuente=f'{len(pols)} detecciones metálicas confirmadas por magnetómetro')
        else: ref.update(pol_met=None, fuente='polaridad no concluyente en las anomalías metálicas')
    rings = [a['ring'] for a in A_met if np.isfinite(a.get('ring', np.nan))]
    allr = [a['ring'] for a in A_all if np.isfinite(a.get('ring', np.nan))]
    if len(rings) >= 3 and allr: ref['ring_met'] = max(P['ring_met'], float(np.percentile(allr, 85)))
    return ref

def es_aereo(q, P=None):
    P = dict(DEF, **(P or {}))
    return bool(np.isfinite(q.get('q_aire', np.nan)) and q['q_aire'] >= P['q_aire'] and q.get('cal_aire', 0) >= P['aire_cob'])


def clase_pick(q, vecinos, P=None, ref=None):
    P = dict(DEF, **(P or {})); ref = ref or dict(pol_met='igual', ring_met=P['ring_met'])
    if es_aereo(q, P): return 'aereo'
    if q.get('ring', np.nan) >= ref['ring_met']:
        return 'met_peq' if q['ancho'] < P['ancho_peq'] else 'met_tub'
    if vecinos.get('serie'): return 'malla'
    if q.get('coh', 1) < P['coh_rell'] and vecinos.get('n', 0) >= P['vec_rell']: return 'relleno'
    opuesta = {'igual': 'opuesta', 'opuesta': 'igual'}.get(ref.get('pol_met'))
    if opuesta and q.get('pol') == opuesta and q.get('ring', 0) < P['ring_nomet']: return 'vacio'
    return 'nd'


def vecindad(rows):
    """Para cada pick (misma línea): n de vecinos a < 2 m y si forma una serie regular a igual profundidad."""
    out = {}
    by = {}
    for k, q in enumerate(rows): by.setdefault((q['sensor'], q['line']), []).append(k)
    for ks in by.values():
        for k in ks:
            q = rows[k]
            nb = [rows[j] for j in ks if j != k and abs(rows[j]['along'] - q['along']) < 2.0]
            same = sorted([q['along']] + [r['along'] for r in nb if abs(r['z'] - q['z']) <= 0.06])
            d = np.diff(same)
            serie = len(same) >= 4 and len(d) and d.max() <= 0.8 and d.std() <= 0.35 * d.mean()
            out[k] = dict(n=len(nb), serie=bool(serie))
    return out


def clase_conjunta(g, A_by_id, mag=False, lineal=''):
    """Clase de una anomalía conjunta: cañería > magnetómetro > votación de sus detecciones por campaña."""
    if lineal: return 'lineal'
    votos = [A_by_id[i]['clase'] for i in g['ids'] if i in A_by_id and A_by_id[i].get('clase')]
    # reflector sobre el terreno: todas sus detecciones (si coincide con magnetómetro) o la mayoría (si no)
    if votos and votos.count('aereo') == len(votos): return 'aereo'
    if not mag and votos and votos.count('aereo') > len(votos) / 2: return 'aereo'
    votos = [v for v in votos if v != 'aereo'] or ['nd']
    if mag:
        if any(v == 'met_peq' for v in votos) and not any(v == 'met_tub' for v in votos): return 'met_peq'
        return 'met_tub'
    if not votos: return 'nd'
    prio = ['met_tub', 'met_peq', 'malla', 'vacio', 'relleno', 'nd']
    cnt = {c: votos.count(c) for c in prio}
    best = max(prio, key=lambda c: (cnt[c], -prio.index(c)))
    if best == 'vacio':  # la fase debe repetirse en todas las detecciones de la anomalía
        pols = {A_by_id[i].get('pol') for i in g['ids'] if i in A_by_id}
        if len(pols) > 1: return 'nd'
    return best if cnt[best] > 0 else 'nd'
