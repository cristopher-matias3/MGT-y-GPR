"""Guía de reconocimiento de suelos para GPR (v1.12). Uso: python -m trqigeo.guia_suelos <salida.docx> [config.json]
config opcional: {"proyecto": {...}, "aplicacion": ["párrafos sobre un sitio"]}"""
import os, sys, json, tempfile
import numpy as np
from . import report
from .report import f2
from .informe_campo import sin_cortes, PK, a_pdf

VERDE, OLIVA, AMBAR, ROJO, GRIS = '#e3ead0', '#4A5312', '#fbe7b2', '#f3c9c2', '#eeeeee'
GLOS = [('ε (permitividad)', 'Propiedad que fija la velocidad de la señal en el suelo. Depende sobre todo del agua.'), ('Conductividad', 'Facilidad con que el suelo conduce electricidad. Si es alta, apaga la señal del GPR.'), ('Atenuación', 'Pérdida de señal con la profundidad.'),
        ('Textura', 'Proporción de arena, limo y arcilla.'), ('Costra salina', 'Capa dura cementada por sales, frecuente en el norte de Chile.'), ('Caliche', 'Material natural cementado por sales; en el norte de Chile, asociado a nitratos, sulfatos y cloruros.'), ('Maicillo', 'Arena gruesa angulosa, producto de la alteración de roca granítica.'), ('Humedad volumétrica (θ)', 'Volumen de agua por volumen de suelo.')]

def fig_arbol(p):
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch
    fig, a = plt.subplots(figsize=(11, 9.4)); a.set_xlim(0, 110); a.set_ylim(0, 94); a.axis('off')
    def C(x, y, w, h, t, c, b=False, col='black', fs=10.5):
        a.add_patch(FancyBboxPatch((x, y), w, h, boxstyle='round,pad=0.3,rounding_size=1.2', fc=c, ec=OLIVA, lw=1.2)); a.text(x + w/2, y + h/2, t, ha='center', va='center', fontsize=fs, weight='bold' if b else 'normal', color=col)
    def F(x0, y0, x1, y1, t='', dx=0, dy=0):
        a.annotate('', (x1, y1), (x0, y0), arrowprops=dict(arrowstyle='-|>', color='#444', lw=1.4)); 
        if t: a.text((x0+x1)/2 + dx, (y0+y1)/2 + dy, t, fontsize=10, weight='bold', color=OLIVA, ha='center', va='center', bbox=dict(fc='white', ec='none', pad=1))
    Q = [(82, '1. ¿Hay costra blanca, cristales\\no capa dura cementada?', 'POSIBLE SUELO SALINO\\nSeco puede funcionar; húmedo apaga la señal.\\nMedir conductividad.', ROJO), (66, '2. Humedecer y amasar:\\n¿forma cinta de más de 2,5 cm?', 'SUELO CON ARCILLA\\nPoca penetración. Probar DS2000\\no magnetómetro si se busca metal.', ROJO),
         (50, '3. A 20–30 cm, ¿humedece la mano\\no se ve más oscuro que arriba?', 'SUELO HÚMEDO\\nε entre 9 y 25. Medir ε y ampliar la ventana.', AMBAR), (34, '4. ¿Más de un tercio son piedras\\nmayores que 5 cm, o hay escombro?', 'RELLENO HETEROGÉNEO\\nMuchos reflejos falsos. Exigir que la anomalía\\nse repita en líneas vecinas.', AMBAR)]
    q = lambda s: s.replace('\\\\n', '\\n').replace('\\n', '\n')
    for i, (y, t, r, c) in enumerate(Q):
        C(3, y, 42, 10, q(t), GRIS, True); C(62, y - .8, 46, 11.6, q(r), c); F(45.6, y + 5, 61.4, y + 5, 'SÍ', dy=0)
        F(24, y - .4, 24, y - 5.4, 'NO')
    C(3, 18, 42, 10, 'ARENA SECA SIN SALES\nε entre 3 y 6. Es el mejor caso para GPR.', VERDE, True); 
    C(3, 2, 105, 9, 'EN TODOS LOS CASOS: medir ε con un objeto a profundidad conocida\ny pasar una línea de prueba antes de la misión', OLIVA, True, 'white', 11.5); F(24, 17.6, 24, 11.6)
    fig.savefig(p, dpi=170, bbox_inches='tight'); plt.close(fig); return p

def fig_eps(p):
    import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.8)); w = np.linspace(0, .42, 200); e = 3.03 + 9.3*w + 146*w**2 - 76.7*w**3
    A = ax[0]; A.plot(w*100, e, color=OLIVA, lw=2.5); A.set_xlabel('Humedad volumétrica (%)'); A.set_ylabel('ε'); A.set_title('El agua manda sobre ε (ecuación de Topp)', fontsize=11)
    for x, n in ((3, 'seco'), (15, 'algo húmedo'), (32, 'muy húmedo')): y = 3.03 + 9.3*x/100 + 146*(x/100)**2 - 76.7*(x/100)**3; A.plot(x, y, 'o', color='#c00000'); A.annotate(f'{n}\nε ≈ {y:.0f}', (x, y), xytext=(-8, 12), textcoords='offset points', fontsize=9.5, ha='right' if x > 5 else 'left')
    B = ax[1]; E = np.linspace(3, 25, 200); B.plot(E, np.sqrt(5/E), color=OLIVA, lw=2.5); B.axhline(1, color='#888', ls='--', lw=1); B.set_xlabel('ε real del suelo'); B.set_ylabel('Profundidad real (m)'); B.set_ylim(0, 1.4); B.set_title('Profundidad real de algo que el equipo muestra a 1 m con ε = 5', fontsize=11)
    for x in (5, 9, 16, 25): B.plot(x, (5/x)**.5, 'o', color='#c00000'); B.annotate(f'{(5/x)**.5:.2f} m'.replace('.', ','), (x, (5/x)**.5), xytext=(4, 9), textcoords='offset points', fontsize=9.5, ha='left' if x < 25 else 'right')
    for A in ax: A.grid(alpha=.25); A.spines[['top', 'right']].set_visible(False)
    fig.tight_layout(); fig.savefig(p, dpi=170); plt.close(fig); return p

def contenido(D, res, F):
    sin_cortes(D); cfg = res['cfg']
    D.H('RESUMEN')
    D.P('El suelo influye de dos formas: fija la **velocidad** de la señal, que define la profundidad calculada, y fija cuánto se **atenúa**, que define hasta dónde se ve. Esta guía permite reconocerlo en terreno en unos 15 minutos y decidir si el GPR sirve, qué ε usar y qué precaución tomar.')
    D.TABLE(['PASO', 'QUÉ HACER', 'TIEMPO'], [['1', 'Hacer un hoyo de 30 a 40 cm y mirar: color, costra, piedras y capas', '5 min'], ['2', 'Probar humedad y textura con la mano', '3 min'], ['3', 'Probar sales y carbonatos', '5 min (sales: 30 min de reposo)'], ['4', 'Elegir el tipo de suelo con el diagrama y la tabla', '2 min'], ['5', 'Medir ε con un objeto a profundidad conocida', 'Junto con la línea de prueba']], [900, 6400, 2500], 'Los cinco pasos')
    if cfg.get('aplicacion'):
        D.H('CASO DEL CAMPO DE PRUEBA' if not cfg.get('aplicacion_titulo') else cfg['aplicacion_titulo'])
        for t in cfg['aplicacion']: D.P(t)
    D.H('RECONOCER EL SUELO EN TERRENO')
    D.H('MIRAR', 1)
    PK(D, 'La superficie engaña: suele estar más seca que el resto. Hay que mirar la pared del hoyo recién abierto.')
    D.TABLE(['LO QUE SE VE', 'LO QUE SUELE INDICAR'], [['Costra o polvo blanco, cristales, terreno que «cruje»', 'Sales (cloruros, sulfatos o yeso)'], ['Capa muy dura que hay que picar, con granos pegados', 'Cementación por sales, caliche o carbonatos'], ['Grietas en forma de polígonos al secarse', 'Arcilla o barro salino'], ['Más oscuro abajo que arriba', 'Humedad en profundidad'], ['Capas de colores o tamaños distintos', 'Estratos: darán reflectores continuos'], ['Mezcla sin orden, ladrillo, hormigón, plástico', 'Relleno o escombro'], ['Granos gruesos, angulosos, con cuarzo y mica', 'Maicillo'], ['Mancha oscura con olor a combustible o aceite', 'Contaminación: anotar y no manipular sin guantes']], [5200, 4600], 'Señales a la vista')
    D.H('PROBAR LA HUMEDAD', 1)
    PK(D, 'Tomar un puñado a 20 o 30 cm de profundidad y apretarlo.')
    D.TABLE(['AL APRETAR', 'ESTADO', 'ε ORIENTATIVO EN ARENA'], [['Polvoriento, no forma bola', 'Muy seco', '3 a 4'], ['No forma bola, se siente apenas fresco', 'Seco', '4 a 6'], ['Forma bola que se deshace; la mano queda algo húmeda', 'Levemente húmedo', '6 a 10'], ['Forma bola firme; el dedo se moja y enfría', 'Húmedo', '10 a 20'], ['Escurre o gotea', 'Saturado', '20 a 30']], [4800, 2300, 2700], 'Humedad al tacto')
    D.P('La arena limpia no forma bola aunque tenga algo de humedad. En ese caso hay que guiarse por el color y la temperatura al tacto.', sz=20)
    D.H('PROBAR LA TEXTURA (MÉTODO DE LA CINTA)', 1)
    PK(D, 'Humedecer unos 25 g de suelo sin piedras y amasar hasta que sea moldeable. Formar una bola de 3 cm y luego apretarla entre el pulgar y el índice para sacar una cinta, hasta que se corte por su peso.')
    D.TABLE(['RESULTADO', 'TEXTURA', 'PARA EL GPR'], [['No se puede formar la bola', 'Arenosa', 'Favorable'], ['Forma bola, pero no cinta', 'Areno franca', 'Favorable'], ['Cinta de hasta 2,5 cm', 'Franca', 'Intermedio: depende de la humedad'], ['Cinta de 2,5 a 5 cm', 'Franco arcillosa', 'Desfavorable'], ['Cinta de más de 5 cm', 'Arcillosa', 'Muy desfavorable si está húmeda']], [3800, 2600, 3400], 'Textura según la cinta')
    D.H('PROBAR LAS SALES', 1)
    D.P('Es la prueba más importante en el norte de Chile. Las sales casi no afectan mientras el suelo está muy seco, pero con humedad (camanchaca, riego o fugas) vuelven conductor el terreno y apagan la señal.')
    for t in ['Mezclar unos 10 g de suelo con 25 ml de **agua destilada** en un vaso plástico.', 'Revolver y dejar reposar 30 minutos.', 'Medir la conductividad (CE) con un conductímetro portátil.', 'Estimar: **sal (%) ≈ CE (mS/cm) × 0,067 × 2,5**. Por ejemplo, 4 mS/cm ≈ 0,7 %.']: D.BUL(t)
    D.P('Conviene medir también una muestra de un sitio donde el GPR haya funcionado bien: la comparación dice más que el número aislado. Si no hay conductímetro, enviar una muestra al laboratorio y pedir **sales solubles totales** y humedad. El Minvu recomienda tratar un suelo como salino sobre 5 % de sales; ese límite es para construcción, y el GPR húmedo puede fallar bastante antes.')
    D.H('PROBAR LOS CARBONATOS', 1)
    D.P('Poner unas gotas de ácido clorhídrico al 10 % sobre el suelo. Si burbujea, hay carbonato de calcio. Ayuda a distinguir una cementación por carbonatos de una por sales o yeso, que no burbujean. **Usar guantes y lentes, y no mezclar con cloro.** El vinagre sirve como prueba casera, pero reacciona mucho más débil.')
    D.H('ELEGIR EL TIPO DE SUELO')
    D.FIG(F['arbol'], 'Diagrama de decisión. Empezar arriba y seguir la primera respuesta «sí».', 15.5)
    PK(D, 'Un suelo puede cumplir más de una condición, por ejemplo relleno arenoso con sales. En ese caso manda la más desfavorable.')
    D.TABLE(['SUELO', 'CÓMO RECONOCERLO', 'ε', 'VELOCIDAD (m/ns)', 'GPR', 'QUÉ HACER'], [
        ['Arena seca', 'Suelta, no forma bola', '3–6', '0,17–0,12', 'Bueno', 'Usar ε = 5 y verificar'], ['Arena húmeda', 'Oscura, fresca, forma bola débil', '10–30', '0,09–0,05', 'Medio', 'Medir ε; ampliar la ventana'], ['Maicillo seco *', 'Grano grueso anguloso, cuarzo y mica', '4–7', '0,15–0,11', 'Bueno', 'Usar ε = 5 y verificar'],
        ['Relleno con gravilla seco *', 'Mezclado, con piedras y restos', '4–8', '0,15–0,11', 'Medio', 'Exigir repetición entre líneas'], ['Suelo franco o limoso *', 'Cinta corta, suave', '5–15', '0,13–0,08', 'Medio', 'Medir ε'], ['Costra salina o caliche seco *', 'Blanca, dura, cementada', '4–8', '0,15–0,11', 'Variable', 'Medir CE y hacer línea de prueba'],
        ['Suelo salino húmedo *', 'Costra blanca y suelo oscuro abajo', '10–30', '0,09–0,05', 'Malo', 'Cambiar de método'], ['Arcilla seca', 'Terrones duros, grietas', '4–10', '0,15–0,09', 'Medio a malo', 'Línea de prueba'], ['Arcilla húmeda', 'Pegajosa, cinta larga', '5–40', '0,13–0,05', 'Malo', 'Cambiar de método']],
        [1700, 2300, 800, 1350, 1100, 2550], 'Tipos de suelo y comportamiento del GPR')
    D.P('Rangos orientativos según Daniels (2004). (*) Rango estimado por similitud con otros suelos de la tabla; debe confirmarse en terreno.', sz=18)
    D.P('**En Prism2** hay que elegir el medio cuyo ε se acerque al medido, aunque el nombre no sea igual al del suelo. El programa solo usa el número.')
    D.H('MEDIR LA PERMITIVIDAD')
    D.FIG(F['eps'], 'Izquierda: ε según la humedad. Derecha: error de profundidad por usar ε = 5 en un suelo distinto.', 16.5)
    D.H('CON UN OBJETO A PROFUNDIDAD CONOCIDA (RECOMENDADO)', 1)
    for t in ['Enterrar un fierro horizontal o usar un objeto de control, y medir la profundidad **d** a su cara superior.', 'Pasar el GPR cruzándolo y leer en Prism2 el tiempo de la superficie y el del vértice de la hipérbola. La diferencia es **Δt**.', 'Calcular **ε = (0,15 × Δt / d)²**, con Δt en ns y d en metros.', 'Ejemplo: d = 0,50 m y Δt = 7,5 ns dan ε = (0,15 × 7,5 / 0,50)² ≈ 5.']: D.BUL(t)
    D.P('Solo sirve si la superficie se ve sin recorte. Con el DS2000 es más fácil, porque trabaja apoyado en el suelo. Dejar pasar unos días o compactar bien: el suelo removido se comporta distinto.')
    D.H('PESANDO UNA MUESTRA', 1)
    for t in ['Pesar una muestra húmeda en un recipiente cerrado, secarla a 105 °C por 24 horas y volver a pesarla.', 'Humedad en peso = (peso húmedo − peso seco) / peso seco.', 'Humedad volumétrica θ ≈ humedad en peso × densidad seca (≈ 1,6 en arena).', 'Buscar θ en el gráfico o usar **ε = 3,03 + 9,3·θ + 146·θ² − 76,7·θ³**.']: D.BUL(t)
    D.P('Si se sospecha yeso, avisar al laboratorio: a 105 °C pierde agua propia y la humedad sale sobreestimada. La ecuación es menos confiable en suelos arcillosos o salinos.')
    D.H('DECIDIR SI EL GPR SIRVE')
    D.TABLE(['SITUACIÓN', 'DECISIÓN'], [['Seco, arenoso y sin sales', 'Usar GPR. Confirmar con la línea de prueba'], ['Seco con costra salina o caliche', 'Línea de prueba obligatoria. No volar después de lluvia, riego o camanchaca intensa'], ['Húmedo sin sales', 'Usar GPR con ε medido, ventana mayor y menos profundidad esperada'], ['Húmedo con sales o arcilloso', 'No depender del GPR. Si se buscan metales, usar magnetómetro'], ['Relleno con mucha piedra o escombro', 'Usar líneas más juntas y aceptar solo anomalías que se repitan'], ['Dudas entre suelo y equipo', 'Pasar el DS2000 sobre el mismo objeto. Si lo ve, el problema está en el equipo aéreo; si tampoco lo ve, sospechar del suelo o del tamaño del objeto']], [3800, 6000], 'Decisión según el suelo')
    D.P('**Señales en el radargrama.** Una señal que se apaga de golpe a la misma profundidad en todo el sector apunta a sales, arcilla o agua. Una señal plana y recortada al inicio de la traza apunta al equipo, no al suelo.')
    D.H('MATERIALES')
    D.P('Pala o barreta, huincha, balanza de 0,1 g, vasos plásticos, agua destilada, conductímetro portátil, gotario con ácido clorhídrico al 10 %, guantes y lentes, bolsas herméticas, un fierro de control y cámara.')
    D.H('FUENTES')
    for t in ['Daniels, D. J. (2004). Ground Penetrating Radar, 2.ª ed. (rangos de ε y atenuación).', 'FAO. Ejercicio P01b (cinta) y Guía para la descripción de suelos, 4.ª ed., 2009.', 'Minvu (2025). Manual de Edificaciones en Suelos Salinos. USDA NRCS. Ground-Penetrating Radar.', 'Topp y otros (1980). Relación entre ε y humedad volumétrica.']: D.BUL(t)
    D.BR(); D.H('FICHA DE SUELO')
    PK(D, 'Completar una por sitio, y otra si cambia el terreno dentro del área.')
    D.TABLE(['DATO', 'REGISTRO'], [['Sitio, fecha y coordenadas del hoyo', ''], ['Lluvia, riego o camanchaca en los últimos días', ''], ['Color y capas (0 a 40 cm)', ''], ['Costra o cristales blancos', 'Sí / No'], ['Humedad a 20–30 cm', 'Muy seco / Seco / Leve / Húmedo / Saturado'], ['Bola y largo de cinta (cm)', ''], ['Piedras mayores que 5 cm (%)', ''], ['Reacción al ácido', 'Nada / Leve / Fuerte'], ['CE 1:2,5 (mS/cm) y sal estimada (%)', ''], ['Tipo de suelo elegido', ''], ['ε medido y método', ''], ['ε y medio usados en Prism2', ''], ['¿Se vio el objeto de control?', 'Sí / No'], ['Fotos del hoyo con escala', 'Sí / No']], [5000, 4800], 'Ficha de suelo', sz=17)

def make(out, cfg=None):
    cfg = cfg or {}; pj = dict(sector='', ciudad='', personal='', cargo='Innovación y Desarrollo', elaborado='', codigo='GR-SUE-01 V.1 Rev.0', revision='0')
    pj.update(cfg.get('proyecto') or {}); pj.update(titulo='GUÍA DE RECONOCIMIENTO DE SUELOS PARA GEORRADAR (GPR)', encabezado='GUÍA DE SUELOS PARA GPR', subtitulo=pj.get('subtitulo') or 'Procedimiento de terreno – Innovación y Desarrollo')
    res = dict(cfg=dict(cfg, proyecto=pj), FD=[], modo='gpr'); d = tempfile.mkdtemp(); F = dict(arbol=fig_arbol(os.path.join(d, 'arbol.png')), eps=fig_eps(os.path.join(d, 'eps.png')))
    p, ent = report.build(res, F, out, contenido=contenido, glosario=GLOS); pg = report.toc_pages(p, ent)
    if pg: report.build(res, F, out, pg, contenido=contenido, glosario=GLOS)
    a_pdf(out); return out

if __name__ == '__main__':
    print(make(sys.argv[1], json.load(open(sys.argv[2], encoding='utf8')) if len(sys.argv) > 2 else {}))
