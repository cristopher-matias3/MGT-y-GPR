"""Nivel de confianza de cada anomalía conjunta y filtro de artefactos de giro.

Criterios (ver SKILL.md, sección «Confianza»):
- corroboración: el otro sensor la detecta (coincidencia GPR–MAG) o se repite en más de un vuelo del mismo sensor;
- patrón claro: GPR con firma reconocible (metálico, malla, vacío o elemento lineal); MAG validada en línea y por dipolo;
- penalizaciones: cerca del borde del perímetro o de los extremos de línea (zona de giro del dron), GPR en el fondo de la
  ventana de registro, GPR con curvatura de objeto sobre el terreno (clase «aereo»), GPR sin corroborar a la profundidad
  del eco múltiple antena–terreno, MAG no repetida en otra campaña que la cubrió (salvo que coincida con GPR). El dipolo en sus cotas
  se informa como profundidad poco confiable, sin bajar el nivel. Un par GPR–MAG coincidente recibe el mejor nivel de los dos.
Alta = corroborada sin penalización · Media = corroborada con penalización, o patrón claro sin penalización · Baja = resto."""
import numpy as np

DEF = dict(giro_m=2.0, borde_m=1.0, frac_giro=0.6)
NIVELES = ('Alta', 'Media', 'Baja')


def extremos(FD):
    """Extremos (inicio y fin) de todas las líneas de vuelo de todos los vuelos: allí gira el dron."""
    P = []
    for fd in FD:
        if fd['tipo'] == 'gpr' and fd.get('L'):
            for x in fd['L'].values():
                if len(x['E']): P += [(x['E'][0], x['N'][0]), (x['E'][-1], x['N'][-1])]
        elif fd['tipo'] == 'mag' and 'line' in fd.get('d', {}):
            d = fd['d'][fd['d'].line >= 0]
            for _, g in d.groupby('line'):
                P += [(g.E.values[0], g.N.values[0]), (g.E.values[-1], g.N.values[-1])]
    return np.array(P, float).reshape(-1, 2)


def d_extremo(E, N, X):
    return float(np.min(np.hypot(X[:, 0] - E, X[:, 1] - N))) if len(X) else np.inf


def d_borde(E, N, POLY):
    best = np.inf
    for (x0, y0), (x1, y1) in zip(POLY, np.roll(POLY, -1, axis=0)):
        dx, dy = x1 - x0, y1 - y0; t = np.clip(((E - x0) * dx + (N - y0) * dy) / ((dx * dx + dy * dy) or 1), 0, 1)
        best = min(best, np.hypot(E - x0 - t * dx, N - y0 - t * dy))
    return float(best)


def es_giro(puntos, X, cfg=None):
    """True si la mayoría de los puntos medidos de un trazado quedan en la zona de giro (extremos de línea)."""
    c = dict(DEF, **(cfg or {}))
    med = [p for p in puntos if p[2] is not None and np.isfinite(p[2])]
    if not med or not len(X): return False, 0.0
    f = np.mean([d_extremo(p[0], p[1], X) <= c['giro_m'] for p in med])
    return bool(f >= c['frac_giro']), float(f)


def evaluar(GJ, MJ, A, FD, POLY, cfg=None):
    c = dict(DEF, **(cfg or {}))
    X = extremos(FD); zutil = {fd['tag']: fd.get('zutil', np.inf) for fd in FD if fd['tipo'] == 'gpr'}
    A_by_id = {a['id']: a for a in A}
    n_gpr = sum(1 for fd in FD if fd['tipo'] == 'gpr' and fd.get('L')); n_mag = sum(1 for fd in FD if fd['tipo'] == 'mag')
    for q in GJ + MJ:
        es_gpr = q in GJ
        mot_p, mot_n = [], []  # a favor / en contra
        norep = False; extra = False
        if es_gpr:
            if q.get('mag'): mot_p.append('coincide con magnetómetro')
            if len(q['src']) > 1: mot_p.append(f"se repite en {len(q['src'])} vuelos GPR")
            corrob = bool(q.get('mag')) or len(q['src']) > 1
            patron = q.get('clase') in ('met_tub', 'met_peq', 'malla', 'vacio', 'lineal')
            if patron: mot_p.append('firma clara en el radargrama')
            ref = A_by_id.get(q.get('ref'), {})
            zu = zutil.get(ref.get('sensor'), np.inf)
            zlim = np.isfinite(zu) and q['z'] >= zu - 0.15
            if zlim: mot_n.append('profundidad en el fondo de la ventana de registro')
            if n_gpr > 1 and len(q['src']) == 1: mot_n.append('detectada por un solo vuelo GPR')
            aereo = q.get('clase') == 'aereo'
            if aereo: mot_n.append('la curvatura de la hipérbola corresponde a un objeto sobre el terreno (poste, muro, cerco, árbol o tubería aérea), no enterrado')
            mult = bool(q.get('mult')) and not corrob
            if mult: mot_n.append('su profundidad coincide con la del eco múltiple antena–terreno (h·v/c)')
            extra = aereo or mult
        else:
            if q.get('gpr'): mot_p.append('coincide con GPR')
            if len(q['src']) > 1: mot_p.append(f"se repite en {len(q['src'])} campañas")
            corrob = bool(q.get('gpr')) or len(q['src']) > 1
            confs = [A_by_id[i].get('conf', '') for i in q['ids'] if i in A_by_id]
            patron = any(s == 'línea+dipolo' for s in confs)
            if patron: mot_p.append('validada en línea y por dipolo')
            zlim = q.get('zsrc') == 'dipolo' and np.isfinite(q['z']) and (q['z'] <= 0.12 or q['z'] >= 3.9)
            if zlim: mot_n.append('profundidad de dipolo en el límite del cálculo: posición válida, profundidad poco confiable')
            q['z_lim_mag'] = bool(zlim); zlim = False  # en MAG afecta solo a la profundidad, no a la existencia de la anomalía
            norep = 'no repetida' in q.get('rep', '')
            if norep: mot_n.append('no se repite en otra campaña que la cubrió')
            norep = norep and not q.get('gpr')  # la coincidencia con GPR pesa más que la falta de repetición
        if not q.get('pos_fija', True): mot_n.append('posición solo de un vuelo sin base RTK fija (incertidumbre ≈ ±1 m)')
        q['d_borde'] = d_borde(q['E'], q['N'], POLY); q['d_giro'] = d_extremo(q['E'], q['N'], X)
        borde = q['d_borde'] <= c['borde_m'] or q['d_giro'] <= c['giro_m']
        if borde: mot_n.append('en el borde o en la zona de giro del dron')
        q['z_lim'] = bool(zlim)
        pen = borde or zlim or norep or extra
        q['confianza'] = 'Alta' if corrob and not pen else ('Media' if corrob or (patron and not pen) else 'Baja')
        q['conf_motivo'] = '; '.join(mot_p + mot_n) or 'detección única sin corroboración'
    for q in MJ:  # una coincidencia GPR–MAG tiene un solo nivel: el del par
        g = next((g for g in GJ if g['id'] == q.get('gpr')), None)
        if g:
            best = min(q['confianza'], g['confianza'], key=NIVELES.index); q['confianza'] = g['confianza'] = best
    return dict(n=len(X))
