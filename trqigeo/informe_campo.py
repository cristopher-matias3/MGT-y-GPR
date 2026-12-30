"""Informe de errores de campo (v1.11): configuración del GPR, antenas y operación, con evidencia medida en los datos.
Se genera si el config trae el bloque «campo» (ver references/errores_campo.md)."""
import os, re
import numpy as np
from . import adquisicion as aq, report
from .report import f2

C0 = aq.C0
GLOS = [('TWT', 'Tiempo de ida y vuelta de la señal, en nanosegundos (ns).'),
        ('Tiempo cero', 'Instante en que sale el pulso; desde ahí se miden los tiempos.'),
        ('Saturación', 'Señal tan fuerte que el receptor la recorta en su valor máximo; lo que ocurre en ese intervalo no se puede recuperar.'),
        ('Zona muerta', 'Tiempo desde la salida del pulso durante el cual el receptor sigue saturado.'),
        ('Zona ciega', 'Parte de la zona muerta que cae bajo el terreno; se expresa en metros.'),
        ('Ventana de registro', 'Tiempo total grabado por traza: n° de muestras × rango por muestra.'),
        ('Rango por muestra', 'Tiempo entre muestras; en SkyHub y Prism2 se elige por número (#0 a #14).'),
        ('Pulse delay', 'Ajuste que ubica el tiempo cero al inicio de la ventana.'),
        ('Stacking', 'N° de trazas que el equipo promedia para entregar una.'),
        ('ε (permitividad)', 'Propiedad del suelo que fija la velocidad de la señal y, con ella, la profundidad.')]

def _calc(res):
    cfg = res['cfg']; ca = cfg.get('campo', {}); v = res['v']; zo = ca.get('objetivo_prof', 0.3); zv = ca.get('prof_diseno', 2.0); out = []
    for fd in [f for f in res['FD'] if f['tipo'] == 'gpr']:
        q = fd['adq']; pr = (ca.get('prism2') or {}).get(fd['id'], {}); cl = (ca.get('calculadora') or {}).get(fd['id'], {})
        T = 1000 / fd['mhz']
        d = dict(fd=fd, q=q, pr=pr, cl=cl, lab=f"{fd['hora']} · {fd['mhz']} MHz", h_ter=(q['zm'] - q['r']) * C0 / 2, h_obj=max((q['zm'] - q['r'] - 2 * zo / v) * C0 / 2, 0), T=T)
        d['h_prueba'] = d['h_obj'] + T * C0 / 2; d['reg_real'] = max((q['ventana'] - q['t_terreno']) * v / 2, 0)
        d['w'] = aq.ventana_necesaria(max(q['h'], d['h_prueba']), zv, v, q['t0'], q['r']); d['zo'] = zo; d['zv'] = zv; out.append(d)
    return out

def errores(res):
    """Lista de errores detectados: (gravedad, título, evidencia, efecto, corrección)."""
    ca = res['cfg'].get('campo', {}); X = _calc(res); E = []; y = lambda L: ' y '.join(L) if len(L) < 3 else ', '.join(L[:-1]) + ' y ' + L[-1]
    oc = [d for d in X if d['q']['oculto']]
    if oc:
        con = [d for d in oc if d['cl'].get('zona_muerta_ns')]
        ig = [d for d in con if abs(d['cl']['zona_muerta_ns'] * 0.15 - d['cl'].get('altura', 99)) < 0.06]
        E.append(('Crítico', 'Altura de vuelo dentro de la zona muerta real',
                  (f"La calculadora supone una zona muerta de {y([f2(d['cl']['zona_muerta_ns'],0) + ' ns (' + str(d['fd']['mhz']) + ' MHz)' for d in con])}. " if con else '') + f"La medida en los datos fue de {y([f2(d['q']['zm'],1) + ' ns' for d in oc])}."
                  + (' La altura elegida es igual a la zona muerta nominal en aire, sin margen.' if ig else ''),
                  f"El terreno llega con el receptor saturado. Quedan ocultos los primeros {y([f2(d['fd']['ciega'],2) + ' m' for d in oc])} de suelo.",
                  'Usar en el cálculo la zona muerta medida en la traza de Prism2, no la nominal.'))
    sat = [d for d in X if d['q']['zm'] > 1.15 * aq.ZM_CALC.get(d['fd']['mhz'], 15)]
    if sat:
        g0 = [d for d in sat if str(d['pr'].get('ganancia', '')).startswith('0')]
        E.append(('Crítico', 'Saturación excesiva, visible en Prism2 antes de volar',
                  f"Entre {y([f2(d['q']['sat_pct'],0) + ' %' for d in sat])} de cada traza está recortada" + ('. En las capturas de Prism2 la traza ya aparece recortada' if ca.get('capturas') else '') + (', con ganancia 0/0 dB.' if len(g0) == len(sat) else '.'),
                  'Lo recortado no se recupera en post-proceso.' + (' Como la ganancia ya estaba en 0 dB, bajarla no es una solución.' if g0 else ''),
                  'Revisar dipolos, conectores y montaje; repetir la traza en el aire; consultar al fabricante si la duración es normal para el equipo.'))
    cor = [d for d in X if d['q']['ventana'] < d['w'][0]]
    if cor:
        cc = [d for d in cor if d['cl'].get('twt')]
        E.append(('Alto', 'Ventana de registro más corta que el TWT requerido',
                  (f"La calculadora pide {y([f2(d['cl']['twt'],0) + ' ns' for d in cc])}; se" if cc else 'Se') + f" configuraron {y([f2(d['q']['ventana'],0) + ' ns (#' + str(int(np.argmin(np.abs(np.array(aq.RPS) - d['q']['dt'])))) + ')' for d in cor])}. Además hay que sumar el tiempo cero y el retardo del equipo (≈ {f2(np.median([d['q']['t0'] + d['q']['r'] for d in cor]),0)} ns).",
                  f"El registro termina a {y([f2(d['reg_real'],2) + ' m' for d in cor])} bajo el terreno y no a los {f2(cor[0]['zv'],1)} m de diseño." + (f" La profundidad que muestra Prism2 ({y([f2(d['pr']['profundidad'],2) + ' m' for d in cor if d['pr'].get('profundidad')])}) no descuenta el aire." if any(d['pr'].get('profundidad') for d in cor) else ''),
                  'Elegir el rango por muestra que dé una ventana ≥ TWT + tiempo cero + retardo + 5 ns, y recalibrar el pulse delay.'))
    des = [d for d in X if d['cl'].get('prof') and d['cl']['prof'] > 2 * d['zo']]
    if des:
        E.append(('Alto', 'Diseño hecho para una profundidad distinta del objetivo',
                  f"Se ingresaron {y(sorted({f2(d['cl']['prof'],1) + ' m' for d in des}))} de profundidad en la calculadora; los objetos de control están a ≈ {f2(des[0]['zo'],1)} m o en superficie.",
                  'El cálculo no alerta de que un objeto somero queda tapado.' + (f" Para esa configuración, la propia calculadora da un tamaño mínimo detectable de {y([f2(d['cl']['tam_min'],2) + ' m (' + str(d['fd']['mhz']) + ' MHz)' for d in des if d['cl'].get('tam_min')])}, a la profundidad ingresada." if any(d['cl'].get('tam_min') for d in des) else ''),
                  'Correr la calculadora dos veces: con el objetivo más somero (zona ciega) y con el más profundo (ventana).'))
    ai = [(d, (ca.get('antena_informada') or {}).get(d['fd']['id'])) for d in X]; ai = [(d, m) for d, m in ai if m and m != d['fd']['mhz']]
    if ai:
        E.append(('Alto', 'Antena mal registrada',
                  ' '.join(f"El vuelo de las {d['fd']['hora']} se informó con {m} MHz, pero Prism2 y la calculadora indican {d['fd']['mhz']} MHz" + (f" y la reflexión del terreno mide ≈ {d['q']['f_med']:.0f} MHz" if d['q'].get('f_med') else '') + '.' for d, m in ai),
                  'Una frecuencia equivocada cambia la zona muerta, la altura, los filtros y la interpretación.', 'Medir el dipolo y anotar la antena por vuelo en la planilla. ' + 'Largo según ficha: ' + '; '.join(f"{k} MHz = {f2(v2,2)} m" for k, v2 in aq.DIPOLO.items()) + '.'))
    alt = [d for d in X if d['q']['h'] > 1.15 * aq.H_MAX.get(d['fd']['mhz'], 99)]
    if alt:
        E.append(('Medio', 'Altura sobre la recomendada por el fabricante', f"Se voló a {y([f2(d['q']['h'],1) + ' m con ' + str(d['fd']['mhz']) + ' MHz' for d in alt])}; SPH Engineering recomienda como máximo {y([f2(aq.H_MAX[d['fd']['mhz']],0) + ' m' for d in alt])}.",
                  'Más huella, menos energía en el suelo y menos resolución.', 'No basta con bajar: con la saturación actual, a esa altura la zona ciega crece (ver sección de antenas). Primero hay que resolver la saturación.'))
    sj = [(f, s) for f in res['FD'] for s in f.get('saltos', [])]
    if sj:
        E.append(('Alto' if ca.get('rtk_confirmado') else 'Medio', 'Pérdida de RTK durante la misión', ' '.join(f"Vuelo de las {f['hora']}: la cota saltó {f2(-s['dH'])} m a las {s['desde'][:8]}." for f, s in sj) + (' El personal confirmó la desconexión.' if ca.get('rtk_confirmado') else '') + ' El log de SkyHub siguió marcando «RTK ON».',
                  ca.get('rtk_efecto', 'Cotas erróneas desde ese instante; se corrigieron en el proceso.'), 'Vigilar el estado RTK en el control remoto, no en SkyHub. Si se pierde, pausar la misión y retomar la línea con RTK fijo.'))
    tr = [d for d in X if d['q']['traza_m'] > 1.15 * d['q']['lam4']]
    if tr:
        E.append(('Medio', 'Trazas demasiado separadas por la velocidad', ' '.join(f"Con {d['fd']['mhz']} MHz: una traza cada {f2(d['q']['traza_m'],2)} m a {f2(d['q']['vel'],1)} m/s ({f2(d['q']['tps'],1)} trazas/s); lo deseable es ≤ {f2(d['q']['lam4'],2)} m (λ/4 en el suelo)." for d in tr),
                  'Un objeto chico queda en muy pocas trazas y su hipérbola se dibuja mal.', f"Volar a ≤ {f2(max(np.floor(min(d['q']['lam4'] * d['q']['tps'] for d in tr) * 10) / 10, 0.1),1)} m/s o reducir el stacking y comprobar el ruido."))
    ob = [(d, d['q']['ev'].get('obstaculos', [])) for d in X]; ob = [(d, o) for d, o in ob if o]
    if ob:
        E.append(('Medio', 'Detenciones por obstáculo', ' '.join(f"{len(o)} detenciones en el vuelo de las {d['fd']['hora']} (a {f2(min(float(a[1]) for a in o),2)}–{f2(max(float(a[1]) for a in o),2)} m; límite {f2(float(d['q']['P'].get('OA/SAFETY_DISTANCE_LIMIT_M', 5)),0)} m)." for d, o in ob) + (' ' + ca['obstaculos_nota'] if ca.get('obstaculos_nota') else ''),
                  'Interrumpe líneas y hace oscilar la antena.', 'Revisar qué detectan los sensores antes de cambiar el límite. No desactivar la protección sin verificar el sector.'))
    for e in ca.get('errores_extra', []): E.append(tuple(e))
    P = X[0]['q']['P'] if X else {}; sinu = []
    if P.get('ROS_PAYLOADS/SENSYSMAGDRONER1') == 'true' and ca.get('mag_vacio'): sinu.append('el magnetómetro Sensys está activo y sus archivos salieron vacíos')
    n = X[0]['q']['alt_datos'] if X else {}; muertos = [k[4:].split('_')[0] for k, c in n.items() if c == 0]
    if muertos: sinu.append(f"el altímetro {muertos[0]} está activo sin entregar datos" + (' y comparte puerto serie con el Ainstein' if P.get('ROS_ALTIMETER_NANORADARNRA24_0/UART_SERIAL_DEVICE') == P.get('ROS_ALTIMETER_AINSTEINUSD1_0/UART_SERIAL_DEVICE') else ''))
    if sinu: E.append(('Bajo', 'Sensores activos sin uso', ('En SkyHub ' + y(sinu) + '.'), 'No afectó a estos datos; puede generar conflictos o errores de conexión.', 'Dejar activos solo los sensores montados.'))
    o = {'Crítico': 0, 'Alto': 1, 'Medio': 2, 'Bajo': 3}; return sorted(E, key=lambda e: o[e[0]]), X

def sin_cortes(D, maxfilas=18):
    """Las tablas cortas no se parten entre páginas (la fila se mantiene con la siguiente)."""
    orig = D.TABLE
    def T(head, rows, widths, cap, sz=16):
        orig(head, rows, widths, cap, sz)
        if len(rows) <= maxfilas:
            x = D.B[-1]; i = x.rfind('<w:tr>'); D.B[-1] = x[:i].replace('<w:pPr><w:spacing w:before="20"', '<w:pPr><w:keepNext/><w:spacing w:before="20"') + x[i:]
    D.TABLE = T

def PK(D, t):
    """Párrafo que se mantiene junto a lo que sigue."""
    D.P(t); D.B[-1] = D.B[-1].replace('<w:pPr>', '<w:pPr><w:keepNext/>', 1)

def seccion_suelo(D, res, X):
    cfg = res['cfg']; e0 = cfg['epsilon']; zo = X[0]['zo']; Y = [d for d in X if d['q'].get('zm_aire') is not None]
    D.H('¿INFLUYÓ EL TIPO DE SUELO?')
    if Y:
        igual = all(abs(d['q']['zm'] - d['q']['zm_aire']) < 0.1 * d['q']['zm'] for d in Y)
        D.P(('**El suelo no causó la saturación.** ' if igual else '**El suelo o la cercanía al terreno influyen en la saturación.** ') + 'Se comparó la zona muerta durante la misión con la registrada cuando el dron estaba a más de 7 m, donde el suelo ya no llega dentro del registro.' + (' Es prácticamente la misma, por lo que el recorte viene del equipo o del montaje.' if igual else ''))
        w = int(6600 / len(Y)); D.TABLE(['ZONA MUERTA'] + [d['lab'] for d in Y], [['Dron a más de 7 m (sin suelo)'] + [f"{f2(d['q']['zm_aire'],1)} ns ({d['q']['n_aire']} trazas)" for d in Y], ['En la misión'] + [f"{f2(d['q']['zm'],1)} ns" for d in Y]], [3200] + [w] * len(Y), 'Zona muerta en el aire y sobre el suelo')
    D.P(f"**Lo que sí depende del suelo** es la velocidad de la señal, y con ella la profundidad calculada y la ventana necesaria. En Prism2 se eligió el medio por apreciación (ε = {f2(e0,0)}) y no se midió. La tabla muestra qué cambiaría con otro suelo.")
    fil = []
    for e, n in ((3, 'Arena muy seca'), (5, 'Arena seca'), (9, 'Suelo con algo de humedad'), (16, 'Suelo húmedo'), (25, 'Suelo muy húmedo')):
        v = C0 / np.sqrt(e); r = []
        for d in X:
            m = d['q']['t_terreno'] + 2 * zo / v - d['q']['t_sat']; r.append('Oculto' if m < 0.3 else ('En el límite' if m < 1000 / d['fd']['mhz'] / 2 else 'Fuera del recorte'))
        fil.append([f'{n} (ε = {e})', f"{f2(1.0*np.sqrt(e0/e),2)} m"] + r + [f"{f2(2*X[0]['zv']/v,0)} ns"])
    w = int(3600 / len(X)); D.TABLE(['SUELO', f'PROF. REAL DE ALGO LEÍDO A 1,00 m CON ε = {f2(e0,0)}'] + [f"OBJETO A {f2(zo,1)} m, {d['fd']['mhz']} MHz" for d in X] + [f"TIEMPO PARA {f2(X[0]['zv'],1)} m"], fil, [2700, 2100] + [w] * len(X) + [1400], 'Efecto del tipo de suelo en esta configuración')
    D.P('Con más humedad la señal viaja más lento y el objeto aparece más tarde, pero también se atenúa más, por lo que «fuera del recorte» no significa que se vea. Un suelo salino o arcilloso puede apagar la señal aunque el equipo esté bien configurado. Por eso conviene identificar el suelo y medir ε antes de cada trabajo: ver la **Guía de reconocimiento de suelos para GPR**.')

MEJORAS = [
    ('Alta', 'Medir la zona muerta real de cada antena y usarla en la calculadora', 'Valor anotado por antena, con captura de Prism2'),
    ('Alta', 'Hacer las pruebas de saturación y consultar al fabricante', 'Causa identificada o respuesta escrita del fabricante'),
    ('Alta', 'Definir una regla de avance: sin objeto de control visible, no se vuela la misión', 'Línea de prueba aprobada y anotada en la planilla'),
    ('Alta', 'Pasar un georradar terrestre (DS2000) sobre los objetos de control', 'Objetos vistos o no vistos con equipo acoplado: separa el efecto del suelo del efecto del dron'),
    ('Alta', 'Configurar la ventana con el balance completo de tiempos', 'Ventana ≥ total requerido, en ambas antenas'),
    ('Media', 'Medir con GNSS los objetos de control y registrar profundidad, tamaño y material', 'Tabla de objetos de control completa'),
    ('Media', 'Identificar el suelo y medir ε en cada sitio', 'Ficha de suelo completa'),
    ('Media', 'Medir y etiquetar los dipolos', 'Cada juego con su frecuencia marcada'),
    ('Media', 'Asignar a una persona la vigilancia del RTK y de las detenciones', 'Incidentes anotados con hora'),
    ('Media', 'Volar a 1 m/s y con líneas a 0,5 m sobre los objetos de control', 'Separación entre trazas ≤ λ/4 o la menor posible'),
    ('Baja', 'Guardar un perfil de SkyHub por equipo, sin sensores activos que no se usan', 'Perfil revisado antes del vuelo')]

PLANILLA = [('Fecha, hora y sitio', ''), ('Piloto / operador GPR', ''), ('Antena montada (MHz) y largo de dipolo medido (m)', ''), ('Antena elegida en Prism2 (MHz)', ''), ('Rango por muestra (#), muestras y ventana (ns)', ''), ('Pulse delay', ''), ('Zona muerta medida en Prism2 (ns)', ''), ('Profundidad mínima y máxima del objetivo (m)', ''),
            ('TWT total de la calculadora + 10 ns (ns)', ''), ('¿Ventana ≥ TWT + 10 ns?', 'Sí / No'), ('Tipo de suelo, humedad y ε (ver ficha de suelo)', ''), ('Altura (m) y velocidad (m/s)', ''), ('¿El terreno se ve fuera del recorte en el ascenso de prueba?', 'Sí / No'), ('¿Se ve el objeto de control?', 'Sí / No'), ('RTK fijo al iniciar / hora de cualquier pérdida', ''), ('Detenciones u otros incidentes (hora)', ''), ('**Decisión: ejecutar la misión**', 'Sí / No')]

def contenido(D, res, F):
    sin_cortes(D)
    cfg = res['cfg']; ca = cfg.get('campo', {}); E, X = errores(res); v = res['v']; cnt = lambda g: sum(e[0] == g for e in E)
    D.H('RESUMEN')
    for t in ca.get('resumen', []): D.P(t)
    D.P(f"Se identificaron **{len(E)} errores**: " + ', '.join(f"{cnt(g)} de gravedad {n}" for g, n in (('Crítico', 'crítica'), ('Alto', 'alta'), ('Medio', 'media'), ('Bajo', 'baja')) if cnt(g)) + '.')
    D.TABLE(['N°', 'ERROR', 'GRAVEDAD', 'CORRECCIÓN'], [[f'E{i}', e[1], e[0], e[4]] for i, e in enumerate(E, 1)], [600, 3000, 1100, 5100], 'Errores detectados y corrección')
    D.H('CONFIGURACIÓN REGISTRADA DEL GPR')
    pr = lambda d, k, s='–': d['pr'].get(k, s); idx = lambda d: int(np.argmin(np.abs(np.array(aq.RPS) - d['q']['dt'])))
    fil = [['Antena en Prism2'] + [pr(d, 'antena') for d in X], ['Medio en Prism2'] + [pr(d, 'medio') for d in X], ['Muestras / stacking'] + [f"{d['q']['n']} / {d['q']['P'].get('ROS_GPR_ZGPR_0/STACKING', '–')}" for d in X],
           ['Rango por muestra'] + [f"{f2(d['q']['dt'],3)} ns (#{idx(d)})" for d in X], ['Ventana de registro'] + [f"{f2(d['q']['ventana'],1)} ns" for d in X], ['Pulse delay'] + [d['q']['P'].get('ROS_GPR_ZGPR_0/PULSE_DELAY', '–') for d in X],
           ['Ganancia / filtro pasa altos'] + [f"{pr(d,'ganancia')} / {pr(d,'pasa_altos')}" for d in X], ['Altura real (altímetro)'] + [f"{f2(d['q']['h'],1)} m" for d in X], ['Velocidad'] + [f"{f2(d['q']['vel'],1)} m/s" for d in X],
           ['Trazas por segundo'] + [f"{f2(d['q']['tps'],1)}" for d in X], ['Separación entre trazas'] + [f"{f2(d['q']['traza_m'],2)} m" for d in X]]
    w = int(6600 / len(X)); D.TABLE(['PARÁMETRO'] + [d['lab'] for d in X], fil, [3200] + [w] * len(X), 'Configuración usada (SkyHub, Prism2 y datos)')
    for t in ca.get('config_nota', []): D.P(t)
    for a, pie in ca.get('capturas', []): D.FIG(a, pie, 15.0)
    D.H('ERRORES EN LA CONFIGURACIÓN DEL GPR')
    D.H('ZONA MUERTA Y SATURACIÓN', 1)
    D.P('La figura muestra la traza real de cada vuelo. El gris es el tiempo en que el receptor está saturado; la línea café es el terreno. En una configuración correcta el terreno debe quedar bajo el gris.')
    D.FIG(F.get('ventana'), 'Traza mediana de cada vuelo, saturación y posición del terreno.', 14.5)
    D.TABLE(['VUELO', 'ZONA MUERTA CALCULADORA', 'ZONA MUERTA MEDIDA', 'LLEGADA DEL TERRENO*', 'ZONA CIEGA EN EL SUELO'], [[d['lab'], f"{f2(d['cl']['zona_muerta_ns'],0)} ns" if d['cl'].get('zona_muerta_ns') else '–', f"{f2(d['q']['zm'],1)} ns", f"{f2(d['q']['t_terreno'] - d['q']['t0'],1)} ns", f"{f2(d['fd']['ciega'],2)} m"] for d in X], [2100, 2000, 1900, 1900, 1900], 'Zona muerta supuesta y medida')
    D.P(f"* Desde el tiempo cero; incluye el retardo del equipo ({' y '.join(f2(d['q']['r'],1) + ' ns' for d in X)}), que la calculadora no considera.", sz=18)
    D.H('VENTANA DE REGISTRO', 1)
    zv = X[0]['zv']
    D.TABLE(['COMPONENTE DEL TIEMPO'] + [d['lab'] for d in X], [['Tiempo cero'] + [f"{f2(d['q']['t0'],1)} ns" for d in X], ['Aire (ida y vuelta)'] + [f"{f2(2*d['q']['h']/C0,1)} ns" for d in X], ['Retardo del equipo'] + [f"{f2(d['q']['r'],1)} ns" for d in X], [f'Suelo hasta {f2(zv,1)} m (ε = {f2(cfg["epsilon"],0)})'] + [f"{f2(2*zv/v,1)} ns" for d in X],
            ['Total requerido'] + [f"{f2(d['q']['t0']+2*d['q']['h']/C0+d['q']['r']+2*zv/v,1)} ns" for d in X], ['Ventana configurada'] + [f"{f2(d['q']['ventana'],1)} ns" for d in X], ['Fin del registro bajo el terreno'] + [f"{f2(d['reg_real'],2)} m" for d in X]], [3200] + [w] * len(X), 'Balance de tiempo por vuelo')
    D.H('ERRORES EN LAS ANTENAS')
    PK(D, 'La tabla compara la antena declarada con lo medido en los datos y con la ficha del equipo.')
    D.TABLE(['CONTROL'] + [d['lab'] for d in X], [['Frecuencia medida en la reflexión del terreno (†)'] + [f"≈ {d['q']['f_med']:.0f} MHz" if d['q'].get('f_med') else '–' for d in X], ['Banda de la ficha (−12 dB)'] + ['{}–{} MHz'.format(*aq.BANDA[d['fd']['mhz']]) if d['fd']['mhz'] in aq.BANDA else '–' for d in X],
            ['Largo de dipolo según ficha'] + [f"{f2(aq.DIPOLO[d['fd']['mhz']],2)} m" if d['fd']['mhz'] in aq.DIPOLO else '–' for d in X], ['Altura máxima recomendada'] + [f"{f2(aq.H_MAX[d['fd']['mhz']],0)} m" if d['fd']['mhz'] in aq.H_MAX else '–' for d in X], ['Altura usada'] + [f"{f2(d['q']['h'],1)} m" for d in X]], [3200] + [w] * len(X), 'Control de antenas')
    D.P('† Valor indicativo (± 20 %): se mide en la parte no saturada de la señal, durante el ascenso y el descenso.', sz=18)
    for t in ca.get('antenas_nota', []): D.P(t)
    D.P(f"**El problema no se resuelve solo con la altura.** Con la zona muerta medida, estas serían las alturas necesarias:")
    D.TABLE(['ANTENA', f'ZONA CIEGA A LA ALTURA MÁXIMA DEL FABRICANTE', f'ALTURA PARA VER A {f2(X[0]["zo"],1)} m (límite / con margen)', 'ALTURA PARA VER LA SUPERFICIE'],
            [[f"{d['fd']['mhz']} MHz", (f"{f2(max((d['q']['zm'] - d['q']['r'] - 2*aq.H_MAX[d['fd']['mhz']]/C0) * v / 2, 0),2)} m, volando a {f2(aq.H_MAX[d['fd']['mhz']],0)} m" if d['fd']['mhz'] in aq.H_MAX else '–'), f"{f2(d['h_obj'],1)} m / {f2(d['h_prueba'],1)} m", f"{f2(d['h_ter'],1)} m"] for d in X], [1200, 3200, 3000, 2400], 'Alturas según la zona muerta medida')
    D.P('Volar más alto saca el objeto de la zona ciega, pero supera la altura recomendada y pierde resolución. Volar a la altura recomendada tapa los objetos someros. Por eso la prioridad es **reducir la saturación**; la altura mayor sirve solo como prueba sobre los objetos de control.')
    seccion_suelo(D, res, X)
    D.H('DETALLE DE CADA ERROR'); gps = [(i, e) for i, e in enumerate(E, 1)]
    PK(D, 'La tabla reúne la evidencia y el efecto de cada error, incluidos los de operación.')
    D.TABLE(['N°', 'EVIDENCIA', 'EFECTO EN LOS DATOS'], [[f'E{i}', e[2], e[3]] for i, e in gps], [600, 5000, 4200], 'Evidencia y efecto de cada error')
    if ca.get('bien'):
        D.H('LO QUE FUNCIONÓ BIEN')
        for t in ca['bien']: D.BUL(t)
    D.H('PLAN DE MEJORAS')
    PK(D, 'Las mejoras están ordenadas por prioridad. Las de prioridad alta debieran estar cerradas antes del próximo vuelo de prueba.')
    mj = [tuple(m) for m in ca.get('mejoras', MEJORAS)]
    D.TABLE(['N°', 'MEJORA', 'PRIORIDAD', 'SE CIERRA CUANDO', 'RESPONSABLE', 'FECHA'], [[f'M{i}', m[1], m[0], m[2], '', ''] for i, m in enumerate(mj, 1)], [550, 3300, 950, 2900, 1300, 900], 'Plan de mejoras')
    D.H('CONFIGURACIÓN PROPUESTA PARA LA PRÓXIMA PRUEBA')
    PK(D, 'Es un punto de partida para probar sobre los objetos de control, no una configuración definitiva.')
    fila = []
    for d in X:
        k = min(d['w'][1] + 1, 14) if d['w'][0] > 0.85 * d['w'][3] or d['w'][1] < 5 else d['w'][1]; d['k'] = k
    D.TABLE(['PARÁMETRO'] + [f"{d['fd']['mhz']} MHz" for d in X], [['Muestras / rango por muestra'] + [f"512 / #{d['k']} ({f2(aq.RPS[d['k']],3)} ns)" for d in X], ['Ventana resultante'] + [f"{f2(512*aq.RPS[d['k']],0)} ns (usada: {f2(d['q']['ventana'],0)})" for d in X], ['Pulse delay'] + ['Recalibrar en Prism2' for d in X], ['Stacking'] + ['512' for d in X], ['Ganancia'] + ['0/0 dB (sin cambio)' for d in X],
            ['Velocidad'] + ['1 m/s' for d in X], ['Alturas de prueba'] + [f"{f2(aq.H_MAX.get(d['fd']['mhz'], d['q']['h']),0)} m, {f2(d['q']['h'],1)} m y {f2(d['h_prueba'],1)} m" for d in X], ['Antena preferente'] + [('Sí' if d['fd']['mhz'] == max(x['fd']['mhz'] for x in X) else 'No, para objetivos someros') for d in X]], [3200] + [w] * len(X), 'Configuración de partida')
    D.H('PROCEDIMIENTO ANTES DE VOLAR')
    for t in ['**Antena:** medir los dipolos, revisar conectores y montaje, y anotar la frecuencia por vuelo.', '**Prism2:** seleccionar esa antena, ajustar el pulse delay y guardar una captura de la traza.', '**Zona muerta:** leer en la captura el tiempo desde la salida del pulso hasta que la traza deja de estar recortada. Usar ese valor en la calculadora.',
              '**Calculadora:** correrla con el objetivo más somero y con el más profundo. Sumar ≈ 5 ns de tiempo cero y retardo, más 5 ns de margen.', '**SkyHub:** copiar rango, muestras, stacking y pulse delay, y activar solo los sensores montados.', '**Ascenso de prueba:** subir de 1 a 5 m sobre el terreno grabando. La reflexión del suelo debe verse moverse y quedar fuera del recorte a la altura de misión.',
              '**Objeto de control:** pasar una línea sobre un objeto conocido. **Si no se ve, no ejecutar la misión completa.**', '**Durante el vuelo:** vigilar el RTK en el control remoto y anotar cualquier detención o pérdida con su hora.']: D.BUL(t)
    D.H('PRUEBAS PARA ENCONTRAR EL ORIGEN DE LA SATURACIÓN', 1)
    D.P('Cambiar una sola cosa por vez y anotar la zona muerta en cada caso.')
    D.TABLE(['PRUEBA', 'QUÉ CAMBIAR', 'QUÉ INDICA', 'ZONA MUERTA (ns)'], [['1', 'GPR fuera del dron, sobre un soporte no metálico y lejos de metales', 'Si baja, la causa es el montaje o el dron', ''], ['2', 'Cambiar de juego de dipolos', 'Si baja, la causa es un dipolo o su conexión', ''], ['3', 'Filtro pasa altos activado, resto igual', 'Si baja, hay una componente de baja frecuencia', ''], ['4', 'Montaje normal, dron a más de 7 m', 'Da la referencia sin terreno', '']], [900, 3700, 3500, 1700], 'Pruebas de saturación (completar en terreno)')
    D.P('Si en la prueba 1 la zona muerta sigue muy por sobre la nominal, enviar las capturas al fabricante' + (f" con el número de serie {ca['serie']}" if ca.get('serie') else '') + ' y preguntar qué duración es normal.')
    if ca.get('fuentes'):
        D.H('FUENTES')
        for t in ca['fuentes']: D.BUL(t)
    D.BR(); D.H('PLANILLA DE VUELO')
    PK(D, 'Completar una por vuelo, antes de despegar, y guardar junto con los archivos de SkyHub.')
    D.TABLE(['DATO', 'REGISTRO'], [[(D.run(a[2:-2], b=True, sz=16) if a.startswith('**') else a), b] for a, b in PLANILLA], [5600, 4200], 'Planilla de vuelo GPR', sz=17)

def a_pdf(docx):
    import subprocess
    exe = report.soffice()
    if exe: subprocess.run([exe, '--headless', '--convert-to', 'pdf', '--outdir', os.path.dirname(os.path.abspath(docx)), docx], capture_output=True, timeout=600)

def make(res, F, out):
    pj0 = dict(res['cfg']['proyecto']); ca = res['cfg'].get('campo', {})
    res['cfg']['proyecto'].update(titulo='INFORME DE ERRORES DE CAMPO – CONFIGURACIÓN DEL GPR Y ANTENAS', encabezado='INFORME ERRORES DE CAMPO', codigo=ca.get('codigo', 'IER-01 V.1 Rev.0'), revision=ca.get('revision', '0'), revision_desc=ca.get('revision_desc', 'Emisión inicial'))
    try:
        p, ent = report.build(res, F, out, contenido=contenido, glosario=GLOS); pg = report.toc_pages(p, ent)
        if pg: report.build(res, F, out, pg, contenido=contenido, glosario=GLOS)
        a_pdf(out)
    finally: res['cfg']['proyecto'].clear(); res['cfg']['proyecto'].update(pj0)
    return out
