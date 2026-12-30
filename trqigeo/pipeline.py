import os, json, pickle, string
import numpy as np
from . import core, qc, lineal, clasif, confianza, adquisicion
from . import electrico

DEFAULT = dict(
    proyecto=dict(titulo='INFORME TÉCNICO DE PROSPECCIÓN GEOFÍSICA CON MAGNETÓMETRO Y GPR AEROTRANSPORTADO',
                  encabezado='INFORME TÉCNICO GPR Y MAGNETÓMETRO', sector='Sector de estudio', ciudad='Antofagasta',
                  codigo='IT-01 V.1 Rev.0', personal='', elaborado='', cargo='Innovación y Desarrollo',
                  revisado='', cargo_revisado='', aprobado='', cargo_aprobado='', fecha_informe='', descripcion_sector=''),
    epsilon=9.0, perimetro=None, vuelos={}, fotos=None, dist_union=1.6, max_lineas_radargrama=None, min_lineas=2, lineales=[], superficie='auto', auto_lineales=True, lineal={}, electrico={}, replanteo={},
    mag=dict(fondo='mediana', ventana_m=15.0, umbral_sigma=3.0, min_pp_nT=2.0, k_linea=6.0, confirmar=True, sep_m=2.0, offset_sensor_m=0.0))

def load_config(path_or_dict):
    cfg = json.loads(json.dumps(DEFAULT))
    user = path_or_dict if isinstance(path_or_dict, dict) else json.load(open(path_or_dict, encoding='utf8'))
    for k, v in user.items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict): cfg[k].update(v)
        else: cfg[k] = v
    cfg['_proyecto_usuario'] = sorted((user.get('proyecto') or {}).keys())
    return cfg

TITULOS = {'mixto': ('INFORME TÉCNICO DE PROSPECCIÓN GEOFÍSICA CON MAGNETÓMETRO Y GPR AEROTRANSPORTADO', 'INFORME TÉCNICO GPR Y MAGNETÓMETRO'),
           'mag': ('INFORME TÉCNICO DE PROSPECCIÓN GEOFÍSICA CON MAGNETÓMETRO AEROTRANSPORTADO', 'INFORME TÉCNICO MAGNETÓMETRO'),
           'gpr': ('INFORME TÉCNICO DE PROSPECCIÓN GEOFÍSICA CON GPR AEROTRANSPORTADO', 'INFORME TÉCNICO GPR')}

def modo_de(FD):
    """'mag' (solo magnetómetro), 'gpr' (solo GPR) o 'mixto', según los vuelos procesados."""
    t = {fd['tipo'] for fd in FD}
    return 'mixto' if len(t) > 1 else t.pop()

def run(cfg, entrada, salida, log=print):
    os.makedirs(salida, exist_ok=True); FIG = os.path.join(salida, 'figuras'); os.makedirs(FIG, exist_ok=True)
    fl = core.discover(entrada)
    if not fl: raise RuntimeError('No se encontraron vuelos SkyHub (archivos *-position.csv + *.sgy o *-sensys.csv).')
    log(f'Vuelos detectados: {len(fl)} → ' + ', '.join(f"{f['tipo'].upper()} {f['fecha']} {f['hora']}" for f in fl))
    v = 0.2998 / np.sqrt(cfg['epsilon'])
    epsg = az = None; FD = []; QC = []
    for f in fl:
        ov = cfg['vuelos'].get(f['id'], {})
        if ov.get('omitir'): continue
        dE, dN, dH = float(ov.get('dE', 0) or 0), float(ov.get('dN', 0) or 0), float(ov.get('dH', 0) or 0)
        def corr(df):  # corrección de posición del vuelo (base RTK no fija u otro desfase conocido)
            if df is None: return df
            if 'E' in df: df['E'] = df['E'] + dE; df['N'] = df['N'] + dN
            if 'Ellipsoidal Height' in df: df['Ellipsoidal Height'] = df['Ellipsoidal Height'] + dH
            return df
        f['corr'] = (dE, dN, dH); f['rtk_fijo'] = bool(ov.get('rtk_fijo', True))
        if f['tipo'] == 'gpr':
            D, g, dt, t0, epsg, az_f, p = core.load_gpr(f, epsg, ov.get('azimut')); g = corr(g); p = corr(p)  # rumbo propio de cada vuelo
            if ov.get('t0_muestra') is not None: t0 = float(ov['t0_muestra']) * dt
            sal = ov['saltos_dH'] if 'saltos_dH' in ov else (adquisicion.saltos_rtk(p) if cfg.get('corregir_saltos', True) else [])
            for sj in sal: log(f"  ⚠ GPR {f['fecha']} {f['hora']}: salto de cota RTK a las {sj['desde'][:8]} ({-sj['dH']:+.2f} m); se corrige desde ese instante. Revisar la base RTK.")
            f['saltos'] = sal
            def salto(df):  # salto de cota RTK a mitad de vuelo
                for sj in sal:
                    k = df['Time'].astype(str) >= sj['desde']; df.loc[k, 'Ellipsoidal Height'] = df.loc[k, 'Ellipsoidal Height'] + sj['dH']
                return df
            g = salto(g); p = salto(p)
            az = az if az is not None else az_f
            if int(g.line.max()) + 1 < cfg.get('min_lineas', 2):
                QC.append(qc.flight_qc(f, int(g.line.max()) + 1, epsg)); log(f"  GPR {f['fecha']} {f['hora']}: {int(g.line.max()) + 1} líneas → vuelo de prueba, se excluye (ver QC)"); continue
            mhz = ov.get('antena_mhz') or core.guess_antenna(D, dt, float(np.nanmedian(g['ALT:Altitude'])) if 'ALT:Altitude' in g else None)
            f['antena_estimada'] = not ov.get('antena_mhz')
            FD.append(dict(f, D=D, g=g, dt=dt, t0=t0, pos=p, az=az_f, mhz=int(mhz), prm=dict(core.gpr_params(mhz), superficie='reflexion' if cfg.get('superficie', 'auto') == 'auto' else cfg['superficie'], **{k: ov[k] for k in ('retardo_ns', 'zmax_vis') if k in ov}), ntr=len(D)))
            if any(f['corr']) or not f['rtk_fijo']: log(f"  GPR {f['fecha']} {f['hora']}: posición corregida dE={dE:+.2f} dN={dN:+.2f} dH={dH:+.2f} m" + ('' if f['rtk_fijo'] else ' (vuelo sin base RTK fija)'))
            log(f"  GPR {f['fecha']} {f['hora']}: {len(D)} trazas, antena {mhz} MHz{'' if ov.get('antena_mhz') else ' (estimada)'}, {g.line.max()+1} líneas")
        else:
            d, epsg, az_f = core.load_mag(f, epsg, ov.get('azimut')); d = corr(d)  # cada vuelo puede tener otro rumbo de líneas
            az = az if az is not None else az_f
            pos = None
            if f.get('position'):
                pos, _ = core.load_xy(f['position'], epsg); pos, _ = core.segment_lines(pos, az=az_f); pos = corr(pos)
            if int(d.line.max()) + 1 < cfg.get('min_lineas', 2):
                QC.append(qc.flight_qc(f, int(d.line.max()) + 1, epsg)); log(f"  MAG {f['fecha']} {f['hora']}: {len(d)} muestras, {int(d.line.max()) + 1} líneas → vuelo de prueba, se excluye (ver QC)"); continue
            FD.append(dict(f, d=d, pos=pos, az=az_f))
            if any(f['corr']) or not f['rtk_fijo']: log(f"  MAG {f['fecha']} {f['hora']}: posición corregida dE={dE:+.2f} dN={dN:+.2f} dH={dH:+.2f} m" + ('' if f['rtk_fijo'] else ' (vuelo sin base RTK fija)'))
            log(f"  MAG {f['fecha']} {f['hora']}: {len(d)} muestras, {d.line.max()+1} líneas")
    if not FD:
        if QC: raise qc.SoloPruebas(QC)
        raise RuntimeError('Todos los vuelos fueron omitidos.')
    # el informe se adapta a los sensores presentes (título y encabezado, si el usuario no los fijó)
    modo = modo_de(FD); pj = cfg['proyecto']; dadas = set(cfg.get('_proyecto_usuario', []))
    if 'titulo' not in dadas: pj['titulo'] = TITULOS[modo][0]
    if 'encabezado' not in dadas: pj['encabezado'] = TITULOS[modo][1]
    log(f"Modo del informe: {dict(mag='solo magnetómetro', gpr='solo GPR', mixto='GPR + magnetómetro')[modo]}")
    zone = epsg - 32700 if epsg > 32700 else epsg - 32600; hemi = 'S' if epsg > 32700 else 'N'
    # etiquetas (G<MHz> / M<ddmm>, con sufijo a, b... si se repiten)
    bases = [f"G{fd['mhz']}" if fd['tipo'] == 'gpr' else 'M' + fd['fecha'][:2] + fd['fecha'][3:5] for fd in FD]
    seen = {}
    for fd, base in zip(FD, bases):
        n = seen.get(base, 0); seen[base] = n + 1
        fd['tag'] = base + (string.ascii_lowercase[n] if bases.count(base) > 1 else '')
    # perímetro
    per = cfg.get('perimetro')
    if isinstance(per, str) and os.path.exists(per): POLY = core.read_kml_polygon(per, epsg)
    elif isinstance(per, list) and len(per) >= 3: POLY = np.array(per, float)
    else:
        P = np.vstack([(fd['g'] if fd['tipo'] == 'gpr' else fd['d']).query('line>=0')[['E', 'N']].values for fd in FD])
        POLY = core.min_rect(P)
    ext = (POLY[:, 0].min() - 2, POLY[:, 0].max() + 2, POLY[:, 1].min() - 2, POLY[:, 1].max() + 2)
    from matplotlib.path import Path as MPath
    inpoly = lambda E, N: MPath(POLY).contains_point((E, N), radius=0.3) or MPath(POLY).contains_point((E, N), radius=-0.3)
    # procesamiento
    A = []
    for fd in FD:
        if fd['tipo'] == 'gpr':
            prm = fd['prm']; L = {}
            q = fd['adq'] = adquisicion.medir(fd, fd['D'], fd['g'], fd['pos'], fd['dt'], fd['t0'], fd['mhz'], v)
            if 'retardo_ns' in prm: q['r'] = prm['retardo_ns']; q['t_terreno'] = q['t0'] + 2 * q['h'] / core.C0 + q['r']; q['oculto'] = q['t_terreno'] < q['t_sat']
            fd['oculto'] = q['oculto']
            if q['oculto']:
                log(f"  {fd['tag']}: ⚠ terreno oculto por la saturación: llega a {q['t_terreno']:.1f} ns y el receptor satura hasta {q['t_sat']:.1f} ns (zona muerta {q['zm']:.1f} ns)."
                    + (' Superficie = altímetro + retardo ' + (f"{q['r']:.1f} ns medido en {q['n_ret']} trazas de ascenso/descenso" if q['retardo'] is not None and 'retardo_ns' not in prm else f"{q['r']:.1f} ns") if cfg.get('superficie', 'auto') == 'auto' else ''))
                if cfg.get('superficie', 'auto') == 'auto': prm['superficie'] = 'altimetro'; prm.setdefault('retardo_ns', q['r'])
            if q['f_med']:
                b0, b1 = adquisicion.BANDA.get(fd['mhz'], (0.5 * fd['mhz'], 2 * fd['mhz']))
                q['banda_ok'] = b0 <= q['f_med'] <= b1
                log(f"  {fd['tag']}: frecuencia medida ≈ {q['f_med']:.0f} MHz" + ('' if q['banda_ok'] else f"  ⚠ fuera de la banda de una antena de {fd['mhz']} MHz ({b0:.0f}–{b1:.0f}): confirmar qué dipolos se montaron"))
            for l, gl in fd['g'][fd['g'].line >= 0].groupby('line'):
                if len(gl) < 30: continue
                L[int(l)] = core.process_line(fd['D'], gl, fd['dt'], fd['t0'], prm, v=v)
            fd['L'] = L
            fd['agl'] = float(np.nanmedian(np.concatenate([x['agl'] for x in L.values()])))
            dts = np.concatenate([x['dts'] for x in L.values()]); fd['dts'] = float(np.median(dts))
            if prm['superficie'] == 'reflexion':
                log(f"  {fd['tag']}: superficie por reflexión del terreno: llega {fd['dts']:+.1f} ns respecto de lo predicho por altímetro + tiempo cero"
                    + (" (diferencia grande: se corrige el sesgo de profundidad que daría el altímetro)" if abs(fd['dts']) > 2 else ''))
            fd['zutil'] = core.depth_window(L)
            fd['ventana_corta'] = fd['zutil'] < 1.5
            fd['ciega'] = float(np.median(np.concatenate([x['blind'] for x in L.values()])))
            log(f"  {fd['tag']}: zona ciega por saturación hasta {fd['ciega']:.2f} m; fin útil {fd['zutil']:.2f} m")
            if fd['ventana_corta']:
                log(f"  {fd['tag']}: ⚠ ventana de registro corta: profundidad útil ≈ {fd['zutil']:.2f} m bajo el terreno (registro de {fd['D'].shape[1]*fd['dt']:.0f} ns con tiempo cero en {fd['t0']:.0f} ns; aire ≈ {2*fd['agl']/0.2998:.0f} ns). "
                    "Se limita la búsqueda a esa profundidad; revisar TIME_RANGE_PER_SAMPLE / SAMPLE_COUNT / PULSE_DELAY del zGPR en el SkyHub.")
            P = [q for q in core.gpr_picks(L, prm, zutil=fd['zutil']) if inpoly(q['E'], q['N'])]
            for k, q in enumerate(P, 1):
                A.append(dict(id=f"{fd['tag']}-{k:02d}", sensor=fd['tag'], tipo='gpr', fecha=fd['fecha'], mhz=fd['mhz'], fijo=fd.get('rtk_fijo', True), E=q['E'], N=q['N'], z=q['z'],
                              line=q['line'] + 1, along=q['along'], ind=q['ind'], err=prm['err'], i=q['i'], **clasif.medir(L[q['line']], q['i'], q['z'])))
            fd['slices'] = core.depth_slices(L, [b for b in prm['bands'] if b[0] < fd['zutil'] - 0.1] or prm['bands'][:1], ext)
            fd['nlin'] = len(L); fd['nanom'] = len(P)
            log(f"  {fd['tag']}: {len(P)} anomalías GPR")
        else:
            lat = fd['d'].Latitude.median(); lon = fd['d'].Longitude.median()
            inc, dec = cfg.get('inclinacion'), cfg.get('declinacion')
            if inc is None or dec is None: inc, dec = core.igrf_angles(lat, lon)
            fd['inc'], fd['dec'] = float(inc), float(dec)
            mc = cfg['mag']
            R = core.process_mag(fd['d'], POLY, ext, fondo=mc['fondo'], ventana_m=mc['ventana_m'], k_linea=mc['k_linea'], offset_sensor_m=mc.get('offset_sensor_m', 0.0)); fd['R'] = R; fd['agl'] = R['agl']
            P = sorted(core.mag_picks(R, inc, dec, thr_sigma=mc['umbral_sigma'], sep=mc['sep_m'], min_pp=mc['min_pp_nT'], confirmar=mc['confirmar']), key=lambda q: -q['AS'])
            for k, q in enumerate(P, 1):
                A.append(dict(id=f"{fd['tag']}-{k:02d}", sensor=fd['tag'], tipo='mag', fecha=fd['fecha'], fijo=fd.get('rtk_fijo', True), E=q['E'], N=q['N'], z=q['z'], pp=q['pp'], AS=q['AS'], r2=q['r2'], masa=q.get('masa', np.nan), conf=q.get('conf', ''), err=0.30))
            fd['nlin'] = int(fd['d'].line.max() + 1); fd['nanom'] = len(P)
            fd['cob'] = core.coverage(fd['d'], fd.get('az', az), R['agl'], POLY, ext)
            if np.isfinite(R['r_ef']):
                fd['ancho_ok'] = R['r_ef'] >= 0.7 * R['agl']
                log(f"  {fd['tag']}: ancho mediano de anomalías {R['fwhm_med']:.2f} m → distancia sensor–fuente efectiva ≈ {R['r_ef']:.2f} m (altura sensor {R['agl']:.2f} m)"
                    + ('' if fd['ancho_ok'] else '  ⚠ anomalías más angostas que lo esperable: revisar offset vertical altímetro–sensor (mag.offset_sensor_m) o fuentes sobre el terreno'))
            if fd['cob']:
                c = fd['cob']
                log(f"  {fd['tag']}: espaciado real {c['sp_min']:.1f}–{c['sp_max']:.1f} m (mediana {c['sp_med']:.1f}), desfase ida/vuelta ±{c['alt']:.2f} m, "
                    f"{100*c['frac']:.0f}% del área a > {c['lim']:.2f} m de una línea" + ('' if c['ok'] else f"  ⚠ espaciado máximo > altura ({c['agl']:.1f} m)"))
            log(f"  {fd['tag']}: {len(P)} anomalías magnéticas (I={inc:.0f}°, D={dec:.0f}°; fondo {mc['fondo']}, ruido {R['ruido']:.2f} nT, {len(R['lc'])} detecciones en línea)")
    # datos con el terreno oculto y ventana estrecha: no sostienen tipo de objeto ni confianza alta
    Gf = [fd for fd in FD if fd['tipo'] == 'gpr']; estrecha = [fd for fd in Gf if fd.get('oculto') and fd['zutil'] - fd['ciega'] < 0.9]
    if Gf and len(estrecha) == len(Gf):
        for k, val in (('sin_tipo', True), ('conf_max', 'Media'), ('err_min', 0.3)): cfg.setdefault(k, val)
        log('  ⚠ Terreno oculto y ventana estrecha en todos los vuelos GPR: sin clasificación de tipo y confianza limitada a Media')
    cota, csrc = core.ground_model(FD)
    for a in A:
        a['cota_t'] = cota(a['E'], a['N']); a['cota_a'] = a['cota_t'] - a['z'] if np.isfinite(a['z']) else np.nan
    # conjunto
    du = cfg['dist_union']
    GJ = []
    for k, grp in enumerate(sorted(core.cluster([a for a in A if a['tipo'] == 'gpr'], du), key=lambda g: (-np.mean([a['N'] for a in g]), np.mean([a['E'] for a in g]))), 1):
        best = max(grp, key=lambda a: (a.get('fijo', True), a['mhz'], a['ind']))  # posición: vuelos con base fija primero
        GJ.append(dict(id=f'GPR-{k:02d}', E=best['E'], N=best['N'], z=best['z'], err=best['err'], pos_fija=best.get('fijo', True), src=sorted({a['sensor'] for a in grp}),
                       ids=[a['id'] for a in grp], mhz=sorted({a['mhz'] for a in grp}, reverse=True), ref=best['id']))
    MJ = []
    for k, grp in enumerate(sorted(core.cluster([a for a in A if a['tipo'] == 'mag'], du), key=lambda g: (-np.mean([a['N'] for a in g]), np.mean([a['E'] for a in g]))), 1):
        zz = [a['z'] for a in grp if np.isfinite(a['z'])]
        mm = [a['masa'] for a in grp if np.isfinite(a.get('masa', np.nan))]
        gpos = [a for a in grp if a.get('fijo', True)] or grp  # posición: promedio de campañas con base fija si las hay
        MJ.append(dict(id=f'MAG-{k:02d}', E=float(np.mean([a['E'] for a in gpos])), N=float(np.mean([a['N'] for a in gpos])), pos_fija=any(a.get('fijo', True) for a in grp),
                       z=float(np.mean(zz)) if zz else np.nan, zsrc='dipolo' if zz else '', pp=float(np.max([a['pp'] for a in grp])),
                       masa=float(np.median(mm)) if mm else np.nan,
                       src=sorted({a['sensor'] for a in grp}), ids=[a['id'] for a in grp]))
    # repetibilidad entre campañas magnéticas
    magfd = [fd for fd in FD if fd['tipo'] == 'mag' and fd.get('cob')]
    for m in MJ:
        m['cob'] = {fd['tag']: core.dist_to_track(fd['cob'], m['E'], m['N']) for fd in magfd}
        otras = [fd for fd in magfd if fd['tag'] not in m['src']]
        if len(magfd) <= 1: m['rep'] = '1 campaña'
        elif not otras: m['rep'] = f"{len(m['src'])} de {len(magfd)}"
        else:
            nocub = [fd['tag'] for fd in otras if m['cob'][fd['tag']] > fd['cob']['lim']]
            m['rep'] = f"{len(m['src'])} de {len(magfd)}" + (' (no cubierta)' if nocub else ' (no repetida)')
            m['nocub'] = nocub
    for g in GJ: g['mag'] = ''
    for m in MJ:
        m['gpr'] = ''
        d = [(np.hypot(g['E'] - m['E'], g['N'] - m['N']), g) for g in GJ]
        if d:
            dm, g = min(d, key=lambda x: x[0])
            if dm < du:
                m['gpr'] = g['id']; g['mag'] = (g['mag'] + ', ' if g['mag'] else '') + m['id']
                if not np.isfinite(m['z']): m['z'] = g['z']; m['zsrc'] = 'gpr'
    for q in GJ + MJ:
        q['cota_t'] = cota(q['E'], q['N']); q['cota_a'] = q['cota_t'] - q['z'] if np.isfinite(q['z']) else np.nan
    # detección automática de cañerías: hipérbolas alineadas en distintas líneas, misma profundidad o pendiente pareja
    manual = list(cfg.get('lineales') or []); auto = []; DESC = []
    XG = confianza.extremos(FD)
    if cfg.get('auto_lineales', True):
        T = []
        for fd in FD:
            if fd['tipo'] != 'gpr' or not fd.get('L'): continue
            zmax = min(fd['prm']['zmax'], fd.get('zutil', np.inf))
            C = [c for c in lineal.candidatos(fd['L'], zmax=zmax, max_cand=(cfg.get('lineal') or {}).get('max_cand', 6)) if inpoly(c['E'], c['N'])]
            for t in lineal.detectar(C, fd.get('az', az), cfg.get('lineal')): t['vuelo'] = fd['tag']; T.append(t)
        n_gpr = len({t['vuelo'] for t in T}) and sum(1 for fd in FD if fd['tipo'] == 'gpr' and fd.get('L'))
        min_v = min((cfg.get('lineal') or {}).get('min_vuelos', 2), n_gpr)
        U = lineal.unir(T, ext_m=(cfg.get('lineal') or {}).get('ext_m', 1.5))
        # artefacto de giro: alineación en los extremos de línea que se repite, paralela y a igual profundidad, en el extremo opuesto
        ul = np.array([np.sin(np.radians(az)), np.cos(np.radians(az))]); s_c = float(np.median(XG @ ul)) if len(XG) else 0.0
        for t in U:
            med = [p for p in t['puntos'] if p[2] is not None]
            t['_giro'], t['_fg'] = confianza.es_giro(t['puntos'], XG, cfg.get('confianza'))
            t['_lado'] = np.sign(np.median([np.array(p[:2]) @ ul for p in med]) - s_c) if med else 0
            t['_z'] = float(np.median([p[2] for p in med])) if med else np.nan
        for t in U:
            t['_par'] = [o for o in U if o is not t and o['_giro'] and o['_lado'] == -t['_lado'] and abs((o['az'] - t['az'] + 90) % 180 - 90) < 15 and abs(o['_z'] - t['_z']) < 0.4]
        for k, t in enumerate(U, 1):
            pts = np.array([[np.nan if v is None else v for v in p] for p in t['puntos']], float)
            if len(t['vuelos']) < min_v:
                log(f"  Alineación descartada: {t['n_cruces']} cruces solo en {', '.join(t['vuelos'])} (se exige repetir en {min_v} vuelos)"); continue
            zs1 = [p[2] for p in t['puntos'] if p[2] is not None]; oc = [fd for fd in FD if fd.get('tag') in t['vuelos'] and fd.get('oculto')]
            if oc and zs1 and np.median(zs1) < max(fd['ciega'] for fd in oc) + 0.10:
                log(f"  Alineación descartada: {t['n_cruces']} cruces a {np.median(zs1):.2f} m, en el borde de la zona ciega (artefacto de la saturación)"); continue
            lc0 = cfg.get('lineal') or {}
            giro, fg = t['_giro'], t['_fg']
            if giro and lc0.get('filtro_giro', True):
                zs0 = [p[2] for p in t['puntos'] if p[2] is not None]
                if t['_par']:
                    mot = (f"{fg*100:.0f} % de sus cruces está en el extremo de las líneas de vuelo y se repite, paralela y a igual profundidad, en el extremo opuesto: "
                           "patrón propio de los giros y cambios de altura del dron.")
                    corto = 'artefacto de giro (ambos extremos)'
                else:
                    mot = (f"{fg*100:.0f} % de sus cruces está en el extremo de las líneas de vuelo, junto a un solo borde del área. Una estructura vertical en ese borde "
                           "(muro, cerco, tubería aérea o desnivel) refleja la señal del GPR aéreo cuando el dron se acerca y aparece como un reflector «profundo» alineado con el borde; "
                           "también puede deberse a los giros. No se interpreta como tubería sin confirmación en terreno.")
                    corto = 'posible reflexión lateral de una estructura en el borde'
                DESC.append(dict(tipo='Alineación GPR', E=float(np.mean([p[0] for p in t['puntos']])), N=float(np.mean([p[1] for p in t['puntos']])),
                                 z=float(np.median(zs0)) if zs0 else np.nan, n_cruces=t['n_cruces'], vuelos=t['vuelos'], az=t['az'], frac=fg,
                                 motivo=mot + " Si se confirma una tubería en ese lugar, se agrega como elemento lineal manual en el config."))
                log(f"  Alineación descartada ({corto}): {t['n_cruces']} cruces, rumbo {t['az']:.0f}°, {fg*100:.0f} % en extremos de línea (lineal.filtro_giro=false para conservarla)"); continue
            # reflector sobre el terreno: si la mayoría de las detecciones GPR sobre el trazado tiene curvatura de
            # objeto en el aire (poste, muro, cerco, tubería aérea), la alineación no es una cañería enterrada
            med_pts = np.array([p_[:2] for p_ in t['puntos'] if p_[2] is not None], float)
            if len(med_pts) >= 2:
                FDt = {fd['tag']: fd for fd in FD if fd['tipo'] == 'gpr' and fd.get('L')}
                cerca = []
                for c_ in t.get('cands', []):  # prueba de curvatura en cada cruce del trazado
                    x_ = FDt.get(c_['vuelo'], {}).get('L', {}).get(c_['line'])
                    if x_ is None or 'i' not in c_: continue
                    e_ = clasif._cache(x_)[0]; qa = clasif.curvatura(x_, c_['i'], c_['z'], e_, cfg.get('clasificacion'))
                    if np.isfinite(qa[0]): cerca.append(dict(q_aire=qa[0], cal_aire=qa[2]))
                n_aer = sum(1 for a in cerca if clasif.es_aereo(a, cfg.get('clasificacion')))
                if n_aer >= 2 and n_aer >= 0.5 * len(cerca):
                    zs0 = [p_[2] for p_ in t['puntos'] if p_[2] is not None]
                    DESC.append(dict(tipo='Alineación GPR', E=float(med_pts[:, 0].mean()), N=float(med_pts[:, 1].mean()), z=float(np.median(zs0)) if zs0 else np.nan,
                                     n_cruces=t['n_cruces'], vuelos=t['vuelos'], az=t['az'], frac=n_aer / len(cerca),
                                     motivo=(f"{n_aer} de {len(cerca)} cruces evaluables del trazado tienen la curvatura de un objeto sobre el terreno (la hipérbola "
                                             "corresponde a toda la distancia recorrida en el aire, no a un objeto enterrado). Es la reflexión de una estructura cercana "
                                             "(poste, muro, cerco, árbol o tubería aérea) que el GPR aéreo registra como un reflector «profundo». "
                                             "Si se confirma una tubería enterrada en ese lugar, se agrega como elemento lineal manual en el config.")))
                    log(f"  Alineación descartada (reflector sobre el terreno): {t['n_cruces']} cruces, rumbo {t['az']:.0f}°, {n_aer}/{len(cerca)} cruces con curvatura de aire"); continue
            ya = False
            for el in manual:  # no duplicar un trazado ya entregado por el usuario
                q = np.array([[np.nan if v is None else v for v in r] for r in el['puntos']], float)[:, :2]
                dmin = np.median([np.min(np.hypot(q[:, 0] - e, q[:, 1] - n)) for e, n, _ in pts])
                if dmin < 1.0: ya = True; break
            if ya: log(f"  Cañería automática A{k} coincide con un elemento lineal del config: se usa el del config"); continue
            if (cfg.get('lineal') or {}).get('hasta_perimetro', True):
                # prolonga el eje hasta el perímetro (tramos sin profundidad medida)
                q0 = np.array(t['puntos'][1][:2] if len(t['puntos']) > 2 else t['puntos'][0][:2]); u = np.array(t['puntos'][-1][:2]) - np.array(t['puntos'][0][:2]); u = u / np.hypot(*u)
                cut = []
                for (x0, y0), (x1, y1) in zip(POLY, np.roll(POLY, -1, axis=0)):
                    e = np.array([x1 - x0, y1 - y0]); M = np.array([[u[0], -e[0]], [u[1], -e[1]]])
                    if abs(np.linalg.det(M)) < 1e-9: continue
                    tt, ss = np.linalg.solve(M, np.array([x0, y0]) - q0)
                    if -1e-6 <= ss <= 1 + 1e-6: cut.append(tt)
                if len(cut) >= 2:
                    tmin, tmax = min(cut), max(cut); proj = [(np.array(p_[:2]) - q0) @ u for p_ in t['puntos']]
                    medidos = [p_ for p_ in t['puntos'] if p_[2] is not None]
                    a0, a1 = min((np.array(p_[:2]) - q0) @ u for p_ in medidos), max((np.array(p_[:2]) - q0) @ u for p_ in medidos)
                    ini = [[float(q0[0] + u[0] * tmin), float(q0[1] + u[1] * tmin), None]] if tmin < a0 - 0.2 else []
                    fin = [[float(q0[0] + u[0] * tmax), float(q0[1] + u[1] * tmax), None]] if tmax > a1 + 0.2 else []
                    t['puntos'] = ini + medidos + fin
            auto.append(dict(nombre='Cañería' if len(auto) == 0 else f'Cañería {len(auto) + 1}', auto=True, tol_m=1.0, puntos=t['puntos'],
                             descripcion=(f"Detectada automáticamente: hipérbolas alineadas en {t['n_cruces']} cruces de líneas de vuelo "
                                          f"({'vuelo ' + t['vuelos'][0] if len(t['vuelos']) == 1 else str(len(t['vuelos'])) + ' vuelos: ' + ', '.join(t['vuelos'])}), "
                                          f"rumbo N{t['az']:.0f}°E, con profundidad al techo consistente (dispersión {t['rms']:.2f} m".replace('.', ',')
                                          + f", pendiente {abs(100 * t['pend']):.0f} %)."),
                             _info=t))
            zs = np.array([p[2] for p in t['puntos'] if p[2] is not None], float)
            log(f"  Elemento lineal automático: {t['n_cruces']} cruces, rumbo {t['az']:.0f}°, vuelos {', '.join(t['vuelos'])}, techo {np.median(zs):.2f} m (rms {t['rms']:.2f} m)")
    # cables con corriente: señal de red (50 Hz) en el magnetómetro
    ELEC, elec_res = electrico.detectar(FD, cfg.get('electrico'), log) if any(fd['tipo'] == 'mag' for fd in FD) else ([], dict(evaluado=False, motivo='sin vuelo de magnetómetro', cables=0))
    man_el = [el for el in manual if el.get('electrico')]
    for q in ELEC: q['P'] = electrico.extender(q, POLY, cfg.get('electrico'))
    ELEC = [q for q in ELEC if not any(electrico.mismo(q, el['puntos']) for el in man_el)]
    auto += [electrico.lineal(q, k, len(ELEC), cfg.get('electrico')) for k, q in enumerate(ELEC, 1)]
    LIN = []
    for k, el in enumerate(manual + auto, 1):
        pts = np.array([[np.nan if v is None else v for v in q] for q in el['puntos']], float)  # z = None: profundidad no medida
        if pts.ndim != 2 or len(pts) < 2: continue
        if pts.shape[1] < 3: pts = np.c_[pts, np.full(len(pts), np.nan)]
        ct = np.array([cota(e, n) for e, n, _ in pts])
        L = dict(el, id=el.get('id') or f'LIN-{k:02d}', P=pts, cota_t=ct, cota_techo=ct - pts[:, 2], tol=float(el.get('tol_m', 1.0)))
        L['largo'] = float(np.sum(np.hypot(*np.diff(pts[:, :2], axis=0).T))); LIN.append(L)
    def dseg(E, N, P):
        best = np.inf
        for (x0, y0), (x1, y1) in zip(P[:-1, :2], P[1:, :2]):
            dx, dy = x1 - x0, y1 - y0; t = np.clip(((E - x0) * dx + (N - y0) * dy) / ((dx * dx + dy * dy) or 1), 0, 1)
            best = min(best, np.hypot(E - x0 - t * dx, N - y0 - t * dy))
        return best
    def asociar():  # cada anomalía se asocia al elemento lineal más cercano dentro de su tolerancia
        for q in GJ + MJ + A:
            q['lineal'] = ''
            dd = [(dseg(q['E'], q['N'], L['P']), L) for L in LIN if not L.get('electrico')]  # un cable no explica por sí solo una anomalía
            q['peligro'] = next((L['id'] for L in LIN if L.get('electrico') and dseg(q['E'], q['N'], L['P']) <= electrico.franja(cfg)), '')
            dd = [(d, L) for d, L in dd if d <= L['tol']]
            if dd: q['lineal'] = min(dd, key=lambda x: x[0])[1]['id']
        for L in LIN:
            L['n_gpr'] = sum(1 for g in GJ if g['lineal'] == L['id']); L['n_mag'] = sum(1 for m in MJ if m['lineal'] == L['id'])
    asociar()
    hay_mag = any(fd['tipo'] == 'mag' for fd in FD)
    lc = cfg.get('lineal') or {}
    for L in LIN:
        if L.get('auto') and hay_mag and not L.get('electrico'):
            L['metal'] = L['n_mag'] >= lc.get('min_mag', 2)
            if L['metal'] and not L.get('material'): L['material'] = 'acero u otro metal ferroso, según la respuesta magnética'
    # solo cañerías con respuesta metálica: con magnetómetro, se descartan las alineaciones GPR sin respuesta magnética
    if hay_mag and lc.get('solo_metalicas', False):
        fuera = [L for L in LIN if L.get('auto') and not L.get('metal') and not L.get('electrico')]
        for L in fuera:
            log(f"  {L['id']} descartado: alineación GPR sin respuesta magnética ({L['n_mag']} anomalías MAG asociadas)")
        if fuera:
            LIN = [L for L in LIN if L not in fuera]
            for k, L in enumerate(LIN, 1): L['id'] = f'LIN-{k:02d}'
            asociar()
    # nombres: con magnetómetro, «Cañería metálica» (con respuesta magnética) o «Alineación (material no identificado)»; solo GPR, «Cañería»
    auto = [L for L in LIN if L.get('auto') and not L.get('electrico')]
    grupos = {'met': [L for L in auto if hay_mag and L.get('metal')], 'nid': [L for L in auto if hay_mag and not L.get('metal')], 'gpr': [L for L in auto if not hay_mag]}
    base = {'met': 'Cañería metálica', 'nid': 'Alineación {k}(material no identificado)', 'gpr': 'Cañería'}
    for g, Ls in grupos.items():
        for k, L in enumerate(Ls, 1):
            num = f'{k} ' if len(Ls) > 1 else ''
            L['nombre'] = base[g].format(k=num) if g == 'nid' else base[g] + (f' {k}' if len(Ls) > 1 else '')
            if g == 'nid': L['descripcion'] += ' Sin respuesta magnética asociada: material no identificado (posiblemente no metálico, como PVC, HDPE u hormigón).'
            if g == 'gpr': L['descripcion'] += ' No hubo vuelo de magnetómetro: no se puede determinar si es metálica.'
    nman = sum(1 for L in LIN if not L.get('auto') and not L.get('electrico'))
    if nman:  # con elementos manuales, la numeración de los automáticos continúa la de los manuales
        for k, L in enumerate([L for L in LIN if L.get('auto') and not L.get('electrico')], nman + 1):
            L['nombre'] = (f'Cañería {k} (metálica)' if hay_mag and L.get('metal') else f'Alineación {k} (material no identificado)' if hay_mag else f'Cañería {k}')
    # tipo probable de cada anomalía GPR (firma en el radargrama + magnetómetro + cañerías)
    AG = [a for a in A if a['tipo'] == 'gpr']
    vec = clasif.vecindad(AG)
    A_by_id = {a['id']: a for a in A}; linnom = {L['id']: L.get('nombre', L['id']) for L in LIN}
    A_met = [A_by_id[i] for g in GJ if g.get('mag') for i in g['ids'] if i in A_by_id]
    ref = clasif.calibrar(A_met, AG, cfg.get('clasificacion')); res_ref = ref
    if AG: log(f"  Clasificación GPR: referencia de metal = {ref['fuente']} (polaridad {ref['pol_met']}, reverberación ≥ {ref['ring_met']:.2f})")
    for k, a in enumerate(AG): a['clase'] = clasif.clase_pick(a, vec[k], cfg.get('clasificacion'), ref); a['vecinos'] = vec[k]['n']
    for g in GJ:
        g['clase'] = clasif.clase_conjunta(g, A_by_id, mag=bool(g.get('mag')), lineal=g.get('lineal', ''))
        if cfg.get('sin_tipo') and g['clase'] not in ('lineal', 'aereo'): g['clase'] = 'nd'
        g['tipo_prob'] = linnom[g['lineal']] if g['clase'] == 'lineal' else ('No determinado' if cfg.get('sin_tipo') and g['clase'] == 'nd' else clasif.CLASES[g['clase']])
        mem = [A_by_id[i] for i in g['ids'] if i in A_by_id]
        for key in ('ring', 'ancho', 'coh', 'q_aire', 'eps_curv'):
            vals = [m[key] for m in mem if m.get(key) is not None and np.isfinite(m[key])]; g[key] = float(np.median(vals)) if vals else np.nan
        pols = [m['pol'] for m in mem]; g['pol'] = max(set(pols), key=pols.count) if pols else 'nd'
        g['mult'] = bool(mem) and all(m.get('mult') for m in mem)
    # ε sugerido por la curvatura de las hipérbolas de objetos enterrados (indicativo: no se aplica automáticamente)
    ec = [a['eps_curv'] for a in AG if np.isfinite(a.get('eps_curv', np.nan)) and a.get('cal_aire', 0) >= 0.5 and a.get('clase') != 'aereo']
    res_eps = dict(n=len(ec), med=float(np.median(ec)) if ec else np.nan, p25=float(np.percentile(ec, 25)) if ec else np.nan, p75=float(np.percentile(ec, 75)) if ec else np.nan)
    if len(ec) >= 3:
        log(f"  ε sugerido por la curvatura de {len(ec)} hipérbolas: {res_eps['med']:.1f} (P25–P75 {res_eps['p25']:.1f}–{res_eps['p75']:.1f}); config usa ε = {cfg['epsilon']}"
            + (" → revisar ε o calibrar con calicata" if abs(np.sqrt(res_eps['med'] / cfg['epsilon']) - 1) > 0.25 else ''))
    n_aer = sum(1 for a in AG if a.get('clase') == 'aereo')
    if n_aer: log(f"  {n_aer} detecciones GPR con curvatura de objeto sobre el terreno (aéreo/lateral): revisar estructuras cercanas (postes, muros, cercos, árboles)")
    if GJ:
        from collections import Counter
        log('  Tipo probable GPR: ' + ', '.join(f"{n}× {t}" for t, n in Counter(g['tipo_prob'] for g in GJ).most_common()))
    rc = confianza.evaluar(GJ, MJ, A, FD, POLY, cfg.get('confianza'))
    for x in A: x['err'] = max(x['err'], cfg.get('err_min', 0))
    rep_azar = None
    if len(Gf) == 2 and all(f['nanom'] for f in Gf):
        P0, P1 = ([a for a in A if a['sensor'] == f['tag']] for f in Gf); A0 = np.array([(a['E'], a['N']) for a in P0]); du = cfg['dist_union']
        nn = lambda B: int((np.hypot(A0[:, None, 0] - B[None, :, 0], A0[:, None, 1] - B[None, :, 1]) <= du).any(1).sum())
        rng = np.random.default_rng(0); sim = []
        for _ in range(300):
            B = []
            for a in P1:
                x = Gf[1]['L'][a['line'] - 1]; j = rng.integers(len(x['E'])); B.append((x['E'][j], x['N'][j]))
            sim.append(nn(np.array(B)))
        rep_azar = dict(n=nn(np.array([(a['E'], a['N']) for a in P1])), azar=float(np.mean(sim)), p=float(np.mean(np.array(sim) >= nn(np.array([(a['E'], a['N']) for a in P1])))))
        log(f"  Repetibilidad entre vuelos GPR: {rep_azar['n']} coincidencias a ≤ {du:.1f} m; por azar se esperan {rep_azar['azar']:.1f} (p = {rep_azar['p']:.3f})" + ('' if rep_azar['p'] < 0.05 else '  ⚠ no supera al azar: no presentar las repetidas como corroboradas'))
        if rep_azar['p'] >= 0.05: cfg['conf_max'] = 'Media'
    for g in GJ:
        if cfg.get('conf_max') == 'Media' and g['confianza'] == 'Alta': g['confianza'] = 'Media'; g['conf_motivo'] += '; nivel limitado a Media por la saturación del registro'
        for (n, e, q) in [c[:3] for c in cfg.get('control', [])]:
            d = float(np.hypot(g['E'] - e, g['N'] - q))
            if d <= 1.0: g['confianza'] = 'Media'; g['conf_motivo'] = f'a {d:.2f} m del objeto de control {n}; '.replace('.', ',') + g['conf_motivo']
        if cfg.get('err_min'): g['err'] = max(g['err'], cfg['err_min'])
    if GJ or MJ:
        from collections import Counter
        cnt = lambda Q: ', '.join(f"{sum(1 for q in Q if q['confianza'] == n)} {n.lower()}" for n in confianza.NIVELES)
        log('  Confianza: ' + ' · '.join(f"{lab}: {cnt(Q)}" for lab, Q in (('GPR', GJ), ('MAG', MJ)) if Q))
    for L in LIN:
        log(f"  {L['id']} ({L.get('nombre', '')}): {L['largo']:.1f} m, techo {'%.2f–%.2f m' % (np.nanmin(L['P'][:, 2]), np.nanmax(L['P'][:, 2])) if np.isfinite(L['P'][:, 2]).any() else 'no determinado'}; asociadas {L['n_gpr']} anomalías GPR y {L['n_mag']} MAG")
    res = dict(cfg=cfg, FD=FD, A=A, GJ=GJ, MJ=MJ, LIN=LIN, ELEC=elec_res, DESC=DESC, POLY=POLY, ext=ext, epsg=epsg, zone=zone, hemi=hemi, az=az, v=v, cota_src=csrc, pruebas=QC, modo=modo, clasif_ref=res_ref if 'res_ref' in dir() else None,
               eps_curv=res_eps if 'res_eps' in dir() else None)
    res['cota'] = cota; res['rep_azar'] = rep_azar
    log(f'Anomalías conjuntas: {len(GJ)} GPR, {len(MJ)} MAG' + (f', {sum(1 for g in GJ if g["mag"])} coincidencias' if modo == 'mixto' else ''))
    return res
