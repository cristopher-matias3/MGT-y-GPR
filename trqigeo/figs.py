import os, numpy as np
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon as MPoly, FancyBboxPatch
from scipy.signal import hilbert
from . import core

GCOL = ['#1f4fd6', '#d62728', '#2ca02c', '#ff7f0e', '#17becf']; MCOL = ['#b100b1', '#8c564b', '#e377c2', '#7f7f7f']
GMK = ['o', 's', '^', 'v', 'P']; MMK = ['D', 'X', 'p', 'h']

def styles(res):
    st = {}; gi = mi = 0
    for fd in res['FD']:
        if fd['tipo'] == 'gpr':
            st[fd['tag']] = dict(color=GCOL[gi % 5], marker=GMK[gi % 5], label=f"GPR {fd['mhz']} MHz – {fd['fecha']}"); gi += 1
        else:
            st[fd['tag']] = dict(color=MCOL[mi % 4], marker=MMK[mi % 4], label=f"Magnetómetro – {fd['fecha']}"); mi += 1
    st['GJ'] = dict(color='#1f4fd6', marker='o', label='Anomalía GPR conjunta'); st['MJ'] = dict(color='#b100b1', marker='D', label='Anomalía magnética conjunta')
    return st

LIN_COLS = ['#2a9d8f', '#8d6cab', '#c44e52', '#4c72b0']
def lin_color(L, res):
    if L.get('electrico'): return '#d00000'
    if L.get('metal') or 'cañería metálica' in L.get('nombre', '').lower() or not L.get('auto'): return '#e07a1f'
    otros = [x['id'] for x in res.get('LIN', []) if x.get('auto') and not x.get('metal') and not x.get('electrico')]
    return LIN_COLS[otros.index(L['id']) % len(LIN_COLS)] if L['id'] in otros else LIN_COLS[0]

def frame(a, res, ticks=True):
    P = res['POLY']; a.add_patch(MPoly(P, closed=True, fill=False, ec='k', lw=1.4))
    for k, (e, n) in enumerate(P, 1): a.text(e, n, f' V{k}', fontsize=8, fontweight='bold')
    for L in res.get('LIN', []):
        c = lin_color(L, res); a.plot(L['P'][:, 0], L['P'][:, 1], color=c, lw=3.2, ls=(0, (6, 3)), alpha=.85, zorder=1)
        par = [x['id'] for x in res.get('LIN', [])].index(L['id']) % 2
        k = int(np.argmin(L['P'][:, 1]) if par else np.argmax(L['P'][:, 1]))
        a.text(L['P'][k, 0], L['P'][k, 1] + (-.4 if par else .4), L['id'], color=c, fontsize=7, fontweight='bold', ha='center', va='top' if par else 'bottom', zorder=6)
    x0, x1, y0, y1 = res['ext']; a.set_xlim(x0, x1); a.set_ylim(y0, y1); a.set_aspect('equal')
    a.ticklabel_format(useOffset=False, style='plain'); a.tick_params(labelsize=6)
    a.set_xlabel('Este (m)', fontsize=7); a.set_ylabel('Norte (m)', fontsize=7)

def save(fig, res, name, dpi=170):
    p = os.path.join(res['out'], 'figuras', name); fig.savefig(p, dpi=dpi, bbox_inches='tight'); plt.close(fig); return p

def fig_lineas(res):
    FD = res['FD']; n = len(FD); c = min(n, 2); r = int(np.ceil(n / c))
    fig, ax = plt.subplots(r, c, figsize=(6.2 * c, 5.6 * r), squeeze=False)
    for a, fd in zip(ax.ravel(), FD):
        frame(a, res); d = fd['g'] if fd['tipo'] == 'gpr' else fd['d']
        a.plot(d.E, d.N, color='0.8', lw=.5)
        for l, g in d[d.line >= 0].groupby('line'):
            a.plot(g.E, g.N, color='#2ca02c', lw=1); a.text(g.E.iloc[0], g.N.iloc[0], f'L{l+1}', fontsize=5.5)
        a.set_title(f"{'GPR '+str(fd['mhz'])+' MHz' if fd['tipo']=='gpr' else 'Magnetómetro'} – {fd['fecha']} {fd['hora']} (altura {fd['agl']:.1f} m)", fontsize=9)
    for a in ax.ravel()[n:]: a.axis('off')
    plt.tight_layout(); return save(fig, res, 'fig_lineas.png')

def fig_mag(res, fd):
    R = fd['R']; fig, ax = plt.subplots(1, 2, figsize=(13, 5.6))
    v = np.nanpercentile(np.abs(R['G']), 98)
    for a, M, cm, t, vm in [(ax[0], R['G'], 'RdBu_r', 'Campo total residual (nT)', (-v, v)), (ax[1], R['AS'], 'magma', 'Señal analítica (nT/m)', (0, np.nanpercentile(R['AS'], 99)))]:
        im = a.pcolormesh(R['gx'], R['gy'], M, cmap=cm, vmin=vm[0], vmax=vm[1], shading='auto'); frame(a, res)
        plt.colorbar(im, ax=a, shrink=.8).set_label(t, fontsize=7)
        for q in res['A']:
            if q['sensor'] == fd['tag']:
                a.plot(q['E'], q['N'], 'D', mfc='none', mec='k', ms=7); a.text(q['E'] + .3, q['N'] + .3, q['id'].split('-')[1], fontsize=6)
        a.set_title(t, fontsize=9)
    fig.suptitle(f"Magnetometría {fd['fecha']} – residual y señal analítica con anomalías detectadas", fontsize=10)
    plt.tight_layout(); return save(fig, res, f"fig_mag_{fd['tag']}.png")

def _rad(a, x, res, fd, picks=True, vm=None):
    S = x['S']; vm = vm or np.percentile(np.abs(S), 99)
    a.imshow(S.T, aspect='auto', cmap='gray', vmin=-vm, vmax=vm, extent=[x['along'][0], x['along'][-1], x['z'][-1], 0])
    a.plot(x['along'], x['blind'], 'y-', lw=.6)
    if picks:
        for q in res['A']:
            if q['sensor'] == fd['tag'] and q['line'] - 1 == x['_l']:
                a.plot(q['along'], q['z'], 'o', mfc='none', mec='r', ms=9, mew=1.3); a.text(q['along'] + .2, q['z'] - .05, q['id'], color='r', fontsize=6)
    a.set_ylabel('Prof. (m)', fontsize=6); a.tick_params(labelsize=5.5)

def fig_gpr_radargramas(res, fd, per=9):
    L = fd['L']; ks = sorted(L); out = []
    vm = np.percentile(np.abs(np.concatenate([L[k]['S'].ravel()[::50] for k in ks])), 99)
    for s in range(0, len(ks), per):
        sub = ks[s:s + per]; r = int(np.ceil(len(sub) / 3))
        fig, ax = plt.subplots(r, 3, figsize=(14, 3.0 * r), squeeze=False)
        for a, k in zip(ax.ravel(), sub):
            L[k]['_l'] = k; _rad(a, L[k], res, fd, vm=vm); a.set_title(f"L{k+1}", fontsize=8)
        for a in ax.ravel()[len(sub):]: a.axis('off')
        plt.tight_layout(); out.append((save(fig, res, f"fig_rad_{fd['tag']}_{s//per+1}.png"), sub))
    return out

def fig_gpr_etapas(res, fd):
    L = fd['L']; cnt = {k: sum(1 for q in res['A'] if q['sensor'] == fd['tag'] and q['line'] - 1 == k) for k in L}
    k = max(cnt, key=cnt.get) if cnt else sorted(L)[len(L) // 2]
    gl = fd['g'][fd['g'].line == k]
    B0, B1, B2 = core.process_gpr_stages(fd['D'], gl, fd['dt'], fd['t0'], fd['prm'])
    fig, ax = plt.subplots(1, 4, figsize=(15, 4.2)); t = np.arange(B0.shape[1]) * fd['dt']
    for a, B, tt in [(ax[0], B0, '1. Registro bruto'), (ax[1], B1, '2. Dewow + pasabanda'), (ax[2], B2, '3. Remoción de fondo')]:
        vm = np.percentile(np.abs(B), 98); a.imshow(B.T, aspect='auto', cmap='gray', vmin=-vm, vmax=vm, extent=[0, len(B), t[-1], 0])
        a.set_title(tt, fontsize=9); a.set_xlabel('Traza', fontsize=7); a.set_ylabel('Tiempo (ns)', fontsize=7); a.tick_params(labelsize=6)
    L[k]['_l'] = k; _rad(ax[3], L[k], res, fd); ax[3].set_title('4. Altura, profundidad, ganancia y anomalías', fontsize=9); ax[3].set_xlabel('Distancia (m)', fontsize=7)
    fig.suptitle(f"Etapas del post-proceso GPR {fd['mhz']} MHz – {fd['fecha']} – línea L{k+1}", fontsize=10)
    plt.tight_layout(); return save(fig, res, f"fig_etapas_{fd['tag']}.png"), k

def fig_slices(res, fd):
    gx, gy, S = fd['slices']; b = list(S); fig, ax = plt.subplots(1, len(b), figsize=(4 * len(b), 4.2))
    for a, bb in zip(np.atleast_1d(ax), b):
        im = a.pcolormesh(gx, gy, S[bb], cmap='jet', shading='auto', vmin=0, vmax=np.nanpercentile(S[bb], 99)); frame(a, res)
        for q in res['A']:
            if q['sensor'] == fd['tag'] and bb[0] - 0.15 <= q['z'] < bb[1] + 0.15: a.plot(q['E'], q['N'], 'wo', mec='k', ms=4)
        a.set_title(f'{bb[0]:.1f}–{bb[1]:.1f} m', fontsize=9)
    fig.suptitle(f"Cortes de profundidad GPR {fd['mhz']} MHz – {fd['fecha']} (energía de reflexión respecto del entorno)", fontsize=10)
    plt.tight_layout(); return save(fig, res, f"fig_slices_{fd['tag']}.png")

def fig_plano(res, st, joint=True, name='fig_plano_conjunto.png', title=None):
    fig, a = plt.subplots(figsize=(11, 8.5)); frame(a, res)
    if joint:
        for g in res['GJ']:
            a.plot(g['E'], g['N'], marker='o', mfc='#1f4fd6', mec='k', ms=8, ls='none'); a.text(g['E'] + .3, g['N'] + .25, g['id'], fontsize=6.5, color='#1f4fd6', fontweight='bold')
        for m in res['MJ']:
            a.plot(m['E'], m['N'], marker='D', mfc='#b100b1', mec='k', ms=8, ls='none'); a.text(m['E'] + .3, m['N'] - .55, m['id'], fontsize=6.5, color='#b100b1', fontweight='bold')
            if m['gpr']: a.add_patch(plt.Circle((m['E'], m['N']), 1.0, fc='#ffd27f', ec='#e08a00', alpha=.4, zorder=0))
        from matplotlib.lines import Line2D
        modo = res.get('modo', 'mixto'); h = []
        if modo != 'mag': h.append(Line2D([], [], marker='o', mfc='#1f4fd6', mec='k', ls='none', label='Anomalía GPR conjunta'))
        if modo != 'gpr': h.append(Line2D([], [], marker='D', mfc='#b100b1', mec='k', ls='none', label='Anomalía magnética conjunta'))
        if modo == 'mixto': h.append(Line2D([], [], marker='o', ms=14, mfc='#ffd27f', mec='#e08a00', ls='none', label='Coincidencia GPR–MAG'))
        for L in res.get('LIN', []): h.append(Line2D([], [], color=lin_color(L, res), lw=3, ls=(0, (6, 3)), label=f"{L['id']}: {L.get('nombre', L['id'])}"))
        if res.get('LIN'): a.legend(handles=h, loc='upper center', bbox_to_anchor=(0.5, -0.07), ncol=2, fontsize=8, frameon=False)
        else: a.legend(handles=h, loc='lower right', fontsize=8)
    else:
        for fd in res['FD']:
            d = fd['g'] if fd['tipo'] == 'gpr' else fd['d']
        for q in res['A']:
            s = st[q['sensor']]; a.plot(q['E'], q['N'], marker=s['marker'], color=s['color'], mec='k', ms=7, ls='none')
            a.text(q['E'] + .25, q['N'] + .2, q['id'], fontsize=5, color=s['color'])
        from matplotlib.lines import Line2D
        a.legend(handles=[Line2D([], [], marker=st[t]['marker'], color=st[t]['color'], mec='k', ls='none', label=st[t]['label']) for t in [fd['tag'] for fd in res['FD']]], loc='lower right', fontsize=8)
    a.set_title(title or dict(mag='Anomalías magnéticas conjuntas', gpr='Anomalías GPR conjuntas', mixto='Anomalías conjuntas GPR y magnetómetro')[res.get('modo', 'mixto')], fontsize=10)
    plt.tight_layout(); return save(fig, res, name)

def fig_prof(res):
    paneles = [(res['GJ'], 'o', 'GPR – profundidad al techo (m)'), (res['MJ'], 'D', 'Magnetometría – profundidad estimada (m)')]
    paneles = {'gpr': paneles[:1], 'mag': paneles[1:]}.get(res.get('modo', 'mixto'), paneles)
    fig, ax = plt.subplots(1, len(paneles), figsize=(13 if len(paneles) > 1 else 8.5, 5.6 if len(paneles) > 1 else 7), squeeze=False)
    for a, (L_, mk, t) in zip(ax[0], paneles):
        frame(a, res); sc = None
        for q in L_:
            if not np.isfinite(q['z']): a.plot(q['E'], q['N'], marker=mk, mfc='w', mec='k', ms=8, ls='none'); a.text(q['E'] + .3, q['N'] + .25, f"{q['id']} n.d.", fontsize=6); continue
            sc = a.scatter(q['E'], q['N'], c=[q['z']], cmap='viridis_r', vmin=0, vmax=1.6, marker=mk, s=80, edgecolors='k')
            a.text(q['E'] + .3, q['N'] + .25, f"{q['id']} {q['z']:.2f}".replace('.', ','), fontsize=6)
        if sc is not None: plt.colorbar(sc, ax=a, shrink=.8).set_label('Profundidad (m)', fontsize=7)
        a.set_title(t, fontsize=9)
    plt.tight_layout(); return save(fig, res, 'fig_profundidades.png')

def fig_zonas(res, maxn=8):
    """Imágenes de profundidad: recorte de radargrama en cada anomalía GPR conjunta, una columna por vuelo GPR."""
    G = [fd for fd in res['FD'] if fd['tipo'] == 'gpr']
    sel = sorted(res['GJ'], key=lambda g: (-len(g['src']), -bool(g['mag']), g['z']))[:maxn]
    if not sel or not G: return None
    fig, ax = plt.subplots(len(sel), len(G), figsize=(4.3 * len(G), 2.3 * len(sel)), squeeze=False)
    for i, g in enumerate(sel):
        for j, fd in enumerate(G):
            a = ax[i, j]; best = None
            for k, x in fd['L'].items():
                d = np.hypot(x['E'] - g['E'], x['N'] - g['N']); ii = np.argmin(d)
                if best is None or d[ii] < best[0]: best = (d[ii], k, ii)
            dist, k, ii = best; x = fd['L'][k]; s0 = x['along'][ii]
            m = (x['along'] > s0 - 3) & (x['along'] < s0 + 3)
            if dist > 1.5 or m.sum() < 5: a.text(.5, .5, 'sin línea cercana', ha='center', transform=a.transAxes, fontsize=7); a.set_xticks([]); a.set_yticks([])
            else:
                S = x['S'][m]; vm = np.percentile(np.abs(S), 99)
                a.imshow(S.T, aspect='auto', cmap='gray', vmin=-vm, vmax=vm, extent=[-3, 3, x['z'][-1], 0]); a.set_ylim(min(x['z'][-1], 2.0), 0)
                a.axvline(0, color='r', lw=.6, ls='--'); a.axhline(g['z'], color='r', lw=.6, ls=':')
                a.tick_params(labelsize=5.5)
            a.set_title(f"{g['id']} · {fd['mhz']} MHz · L{k+1} (a {dist:.1f} m)", fontsize=7)
    plt.tight_layout(); return save(fig, res, 'fig_zonas_radar.png')

def fig_flujo(res):
    fig, a = plt.subplots(figsize=(12, 3.2)); a.axis('off'); a.set_xlim(0, 12); a.set_ylim(0, 3)
    modo = res.get('modo', 'mixto')
    vuelo = {'mag': 'Vuelos con\nmagnetómetro\n(SkyHub, RTK)', 'gpr': 'Vuelos con\nGPR\n(SkyHub, RTK)'}.get(modo, 'Vuelos GPR y\nmagnetómetro\n(SkyHub, RTK)')
    steps = ['Planificación\n(UgCS, perímetro\ny grilla)', vuelo]
    if modo != 'mag': steps.append('Post-proceso GPR\n(dewow, pasabanda,\nfondo, profundidad)')
    if modo != 'gpr': steps.append('Post-proceso MAG\n(rumbo, regional,\nseñal analítica, dipolo)')
    steps += ['Integración y\nanomalías\nconjuntas', 'Entregables\n(informe, DXF,\nPDF, CSV, KML)']
    dx = 11.8 / len(steps)
    for i, s in enumerate(steps):
        x = 0.2 + i * dx
        a.add_patch(FancyBboxPatch((x, 0.8), 1.7, 1.4, boxstyle='round,pad=0.05', fc='#4A5312', ec='k'))
        a.text(x + .85, 1.5, s, ha='center', va='center', color='w', fontsize=8.5, fontweight='bold')
        if i < len(steps) - 1: a.annotate('', (x + dx, 1.5), (x + 1.75, 1.5), arrowprops=dict(arrowstyle='->', lw=1.5))
    return save(fig, res, 'fig_flujograma.png')

def icons(res, st):
    d = os.path.join(res['out'], 'figuras', 'iconos'); os.makedirs(d, exist_ok=True); out = {}
    for k, s in st.items():
        f = plt.figure(figsize=(.4, .4)); a = f.add_axes([0, 0, 1, 1]); a.axis('off'); a.set_xlim(-1, 1); a.set_ylim(-1, 1)
        a.plot(0, 0, marker=s['marker'], ms=17, mfc=s['color'], mec='k', mew=1.2); p = os.path.join(d, f'{k}.png'); f.savefig(p, dpi=150, transparent=True); plt.close(f); out[k] = p
    return out

def fig_cobertura(res):
    FD = [fd for fd in res['FD'] if fd['tipo'] == 'mag' and fd.get('cob')]
    if not FD: return None
    n = len(FD); fig, ax = plt.subplots(1, n, figsize=(6.2 * n, 5.8), squeeze=False)
    for a, fd in zip(ax.ravel(), FD):
        c = fd['cob']; frame(a, res)
        im = a.pcolormesh(c['gx'], c['gy'], c['dist'], cmap='YlOrRd', vmin=0, vmax=max(c['agl'], 1.0), shading='auto')
        a.contour(c['gx'], c['gy'], np.nan_to_num(c['dist'], nan=0), levels=[c['lim']], colors='k', linewidths=.8, linestyles='--')
        q = fd['d'][fd['d'].line >= 0]; a.plot(q.E.values[::20], q.N.values[::20], ',', color='#1f4fd6', alpha=.6)
        for m in res['MJ']:
            col = '#2ca02c' if fd['tag'] in m['src'] else ('#d62728' if m['cob'].get(fd['tag'], 0) <= c['lim'] else '0.5')
            a.plot(m['E'], m['N'], 'D', ms=7, mfc=col, mec='k'); a.text(m['E'] + .3, m['N'] + .3, m['id'][-2:], fontsize=6.5)
        plt.colorbar(im, ax=a, fraction=.04, pad=.02).set_label('Distancia a la línea más cercana (m)', fontsize=7)
        a.set_title(f"Cobertura magnetómetro {fd['fecha']} – espaciado {c['sp_min']:.1f}–{c['sp_max']:.1f} m, altura {c['agl']:.1f} m\n"
                    f"{100*c['frac']:.0f}% del área a más de {c['lim']:.2f} m de una línea (contorno segmentado)", fontsize=8.5)
    from matplotlib.lines import Line2D
    h = [Line2D([], [], marker='D', mfc=cl, mec='k', ls='none', label=lb) for cl, lb in
         [('#2ca02c', 'detectada en esta campaña'), ('#d62728', 'cubierta, no detectada'), ('0.5', 'fuera de cobertura')]]
    fig.legend(handles=h, loc='lower center', ncol=3, fontsize=8, frameon=False)
    plt.tight_layout(rect=(0, .05, 1, 1)); return save(fig, res, 'fig_cobertura_mag.png')

def ejemplos_patrones(res, maxn=6):
    """Un ejemplo (la detección más fuerte) por tipo probable presente en las anomalías GPR conjuntas."""
    A = {a['id']: a for a in res['A']}; FDt = {fd['tag']: fd for fd in res['FD'] if fd['tipo'] == 'gpr'}
    orden = {}
    for g in res['GJ']:
        mem = [A[i] for i in g['ids'] if i in A and A[i]['sensor'] in FDt and FDt[A[i]['sensor']].get('L')]
        if not mem: continue
        def score(m):  # detección fuerte, de un vuelo con ventana completa y lejos de los extremos de la línea
            x = FDt[m['sensor']]['L'][m['line'] - 1]; al = x['along']
            borde = min(m['along'] - al[0], al[-1] - m['along'])
            return m.get('ind', 0) * (0.3 if FDt[m['sensor']].get('ventana_corta') else 1) * min(1, max(borde, 0.2) / 3)
        best = max(mem, key=score); sc = score(best)
        t = g.get('tipo_prob', '')
        if t not in orden or sc > orden[t][2]: orden[t] = (g, best, sc)
    prio = ['metálica', 'Metálico:', 'Metálico pequeño', 'Malla', 'material no identificado', 'No metálico', 'Escombro', 'sobre el terreno', 'No determinado']
    key = lambda t: next((k for k, p in enumerate(prio) if p.lower() in t.lower()), len(prio))
    return [(t, orden[t][0], orden[t][1]) for t in sorted(orden, key=key)][:maxn]

def fig_patrones(res):
    ej = ejemplos_patrones(res)
    if not ej: return None
    FDt = {fd['tag']: fd for fd in res['FD'] if fd['tipo'] == 'gpr'}
    n = len(ej); c = min(n, 3); r = int(np.ceil(n / c))
    fig, ax = plt.subplots(r, c, figsize=(4.6 * c, 3.9 * r), squeeze=False)
    for k, (t, g, m) in enumerate(ej):
        a = ax[k // c][k % c]; x = FDt[m['sensor']]['L'][m['line'] - 1]; z = x['z']; al = x['along']
        i = m['i']; w = (al >= al[i] - 3) & (al <= al[i] + 3); mz = z <= min(1.6, z[-1])
        S = x['S'][w][:, mz]; v = np.percentile(np.abs(S), 98) or 1
        a.imshow(S.T, cmap='gray', vmin=-v, vmax=v, aspect='auto', extent=[al[w][0] - al[i], al[w][-1] - al[i], z[mz][-1], z[mz][0]])
        a.plot(0, m['z'], marker='v', color='#d62728', ms=9, mec='w')
        ind = f"rev. {m.get('ring', float('nan')):.1f} · ancho {m.get('ancho', float('nan')):.1f} m · pol. {m.get('pol', 'nd')}"
        a.set_title(f"{g['id']} ({m['sensor']}, L{m['line']}) – vértice a {m['z']:.2f} m".replace('.', ','), fontsize=8.5)
        a.text(0.02, 0.98, t, transform=a.transAxes, fontsize=8, va='top', color='w', fontweight='bold', bbox=dict(fc='k', alpha=.55, lw=0))
        a.text(0.02, 0.02, ind.replace('.', ','), transform=a.transAxes, fontsize=7, va='bottom', color='w', bbox=dict(fc='k', alpha=.45, lw=0))
        a.set_xlabel('Distancia al vértice (m)', fontsize=7); a.set_ylabel('Profundidad (m)', fontsize=7); a.tick_params(labelsize=6)
    for k in range(n, r * c): ax[k // c][k % c].axis('off')
    fig.tight_layout(); return save(fig, res, 'fig_patrones_gpr.png')

def fig_ventana(res):
    """Traza mediana por vuelo GPR con la saturación, el terreno y los objetos de control."""
    G = [fd for fd in res['FD'] if fd['tipo'] == 'gpr' and fd.get('adq')]
    if not G: return None
    f2 = lambda x, d=1: f'{x:.{d}f}'.replace('.', ','); fig, ax = plt.subplots(1, len(G), figsize=(5.5 * len(G), 6.2), squeeze=False); v = res['v']
    zc = sorted({c[3] for c in res['cfg'].get('control', []) if len(c) > 3 and c[3]})
    for A, fd in zip(ax[0], G):
        q = fd['adq']; X = fd['D'][fd['g'][fd['g'].line >= 0].tr.values]; t = np.arange(X.shape[1]) * fd['dt']; sat = (np.abs(X) >= 2.1e9).mean(0) > .05
        A.fill_betweenx(t, -1.1, 1.1, where=sat, color='#d9d9d9', label='Receptor saturado'); A.plot(np.median(X, 0) / 2.147e9, t, color='#1f4e9c', lw=1.4, label='Traza mediana'); A.axhline(q['t_terreno'], color='#8a5a00', lw=2, label='Superficie del terreno')
        for z, c in [(z, '#c00000') for z in zc] + [(1.0, '#555555')]:
            y = q['t_terreno'] + 2 * z / v
            if y < t[-1]: A.axhline(y, color=c, ls='--', lw=1.6, label=(f'Objetos de control ({f2(z)} m)' if c == '#c00000' else '1,0 m de profundidad'))
        A.set_ylim(t[-1], 0); A.set_xlim(-1.1, 1.1); A.set_title(f"{fd['hora']} · {fd['mhz']} MHz · {f2(q['h'])} m"); A.set_xlabel('Amplitud (fracción del máximo)'); A.set_ylabel('Tiempo (ns)')
    h, l = ax[0][0].get_legend_handles_labels(); fig.legend(h, l, loc='lower center', ncol=3, frameon=False, fontsize=9); fig.tight_layout(rect=(0, .08, 1, 1)); return save(fig, res, 'fig_ventana_gpr.png')

def fig_control(res):
    """Energía bajo la zona ciega por vuelo GPR, anomalías y objetos de control."""
    from scipy.signal import hilbert
    from scipy.ndimage import median_filter, uniform_filter1d
    from scipy.interpolate import griddata
    from scipy.spatial import cKDTree
    G = [fd for fd in res['FD'] if fd['tipo'] == 'gpr' and fd.get('L')]; CT = res['cfg'].get('control', [])
    if not G or not CT: return None
    P = np.vstack([res['POLY'], res['POLY'][:1]]); fig, ax = plt.subplots(1, len(G), figsize=(7 * len(G), 6.6), sharey=True, squeeze=False)
    for A, fd in zip(ax[0], G):
        z0, z1 = max(f['ciega'] for f in G) + .03, min(f['zutil'] for f in G); pts = []
        for x in fd['L'].values():
            e = np.abs(hilbert(x['S'], axis=1)); dd = np.median(np.diff(x['along'])); m = (x['z'] >= z0) & (x['z'] < z1)
            s = uniform_filter1d(e[:, m].mean(1), max(int(.6 / dd), 1)); pts.append(np.c_[x['E'], x['N'], np.log2((s + 1e-9) / (median_filter(s, max(int(8 / dd) | 1, 5), mode='nearest') + 1e-9))])
        pts = np.vstack(pts); gx, gy = np.meshgrid(np.arange(P[:, 0].min(), P[:, 0].max(), .25), np.arange(P[:, 1].min(), P[:, 1].max(), .25))
        d, _ = cKDTree(pts[:, :2]).query(np.c_[gx.ravel(), gy.ravel()]); Z = griddata(pts[:, :2], pts[:, 2], (gx, gy)); Z[(d > 1.3).reshape(Z.shape)] = np.nan
        A.pcolormesh(gx, gy, Z, cmap='Greys', vmin=0, vmax=2, shading='auto'); A.plot(P[:, 0], P[:, 1], 'k', lw=1.5)
        for g in res['GJ']:
            if len(g['src']) > 1: A.plot(g['E'], g['N'], 's', ms=9, mfc='none', mec='#1f4e9c', mew=2); A.annotate(g['id'][4:], (g['E'], g['N']), xytext=(7, -11), textcoords='offset points', color='#1f4e9c', fontsize=9, weight='bold')
            elif fd['tag'] in g['src']: A.plot(g['E'], g['N'], 'o', ms=5, mfc='none', mec='#1f4e9c', mew=.9)
        for c in CT: A.plot(c[1], c[2], '^', ms=11, mfc='none', mec='#c00000', mew=2); A.annotate(c[0].split(' ')[0], (c[1], c[2]), xytext=(8, 6), textcoords='offset points', color='#c00000', weight='bold')
        A.set_aspect('equal'); A.set_title(f"{fd['hora']} · {fd['mhz']} MHz · energía entre {z0:.2f} y {z1:.2f} m".replace('.', ',')); A.set_xlabel('Este (m)'); A.ticklabel_format(useOffset=False, style='plain')
    ax[0][0].set_ylabel('Norte (m)'); fig.text(.5, .02, '△ objeto de control   □ anomalía repetida en ambos vuelos   ○ detectada solo en ese vuelo   (más oscuro = más energía que el entorno)', ha='center', fontsize=10)
    fig.tight_layout(rect=(0, .05, 1, 1)); return save(fig, res, 'fig_control.png', dpi=150)

def all_figs(res):
    st = styles(res); F = dict(st=st, icons=icons(res, st))
    F['lineas'] = fig_lineas(res); F['mag'] = {}; F['etapas'] = {}; F['rad'] = {}; F['slices'] = {}
    for fd in res['FD']:
        if fd['tipo'] == 'mag': F['mag'][fd['tag']] = fig_mag(res, fd)
        else:
            F['etapas'][fd['tag']] = fig_gpr_etapas(res, fd); F['rad'][fd['tag']] = fig_gpr_radargramas(res, fd); F['slices'][fd['tag']] = fig_slices(res, fd)
    F['plano_campana'] = fig_plano(res, st, joint=False, name='fig_plano_campanas.png', title='Anomalías por sensor y campaña' if res.get('modo', 'mixto') == 'mixto' else 'Anomalías por campaña')
    F['ventana'] = fig_ventana(res) if any(fd.get('oculto') for fd in res['FD']) or res['cfg'].get('control') or 'campo' in res['cfg'] else None; F['control'] = fig_control(res)
    F['patrones'] = fig_patrones(res) if not res['cfg'].get('sin_tipo') and any(fd['tipo'] == 'gpr' for fd in res['FD']) else None
    from . import electrico
    F['elec'] = electrico.figura(res, os.path.join(res['out'], 'figuras', 'fig_50hz.png')) if any(L.get('electrico') for L in res.get('LIN', [])) and (res.get('ELEC') or {}).get('evaluado') else None
    F['cob'] = fig_cobertura(res); F['plano'] = fig_plano(res, st); F['prof'] = fig_prof(res); F['zonas'] = fig_zonas(res); F['flujo'] = fig_flujo(res)
    return F
