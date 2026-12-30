from . import electrico
import os, re, shutil, zipfile, subprocess, json, tempfile, glob
import numpy as np
from .core import fmt_masa
from xml.sax.saxutils import escape
from lxml import etree
from PIL import Image
from .outputs import fmt

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'; NS = {'w': W}
TPL = os.path.join(os.path.dirname(__file__), 'assets', 'plantilla_informe.docx')
NSDECL = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
          'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')

class Doc:
    def __init__(self, work):
        self.work = work; self.rid = 1000; self.dpr = 7000; self.fig = 0; self.tab = 0; self.bm = 900; self.heads = []; self.B = []
        self.rels_p = f'{work}/word/_rels/document.xml.rels'; self.rels = open(self.rels_p, encoding='utf8').read()
    # ---- primitivas
    def run(self, t, b=False, sz=22, i=False, color=None):
        f = 'Cairo ExtraBold' if b else 'Cairo Medium'
        rp = f'<w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:cs="{f}"/>' + ('<w:b/><w:bCs/>' if b else '') + ('<w:i/>' if i else '') + (f'<w:color w:val="{color}"/>' if color else '') + f'<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>'
        return f'<w:r><w:rPr>{rp}</w:rPr><w:t xml:space="preserve">{escape(str(t))}</w:t></w:r>'
    def rich(self, t, sz=22):
        return ''.join(self.run(p[2:-2], b=True, sz=sz) if p.startswith('**') else self.run(p, sz=sz) for p in re.split(r'(\*\*.+?\*\*)', t) if p)
    def P(self, t, jc='both', sz=22, after=160):
        self.B.append(f'<w:p><w:pPr><w:spacing w:after="{after}" w:line="276" w:lineRule="auto"/><w:jc w:val="{jc}"/></w:pPr>{self.rich(t, sz)}</w:p>')
    def BUL(self, t):
        self.B.append(f'<w:p><w:pPr><w:pStyle w:val="Prrafodelista"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="21"/></w:numPr><w:spacing w:after="80" w:line="264" w:lineRule="auto"/><w:jc w:val="both"/></w:pPr>{self.rich(t)}</w:p>')
    def H(self, t, lvl=0):
        self.bm += 1; name = f'_TocGen{self.bm}'; self.heads.append((lvl, t, name)); sz = 24 if lvl == 0 else 22
        rp = f'<w:rFonts w:ascii="Cairo ExtraBold" w:hAnsi="Cairo ExtraBold" w:cs="Cairo ExtraBold"/>' + ('<w:b/>' if lvl == 0 else '') + f'<w:caps/><w:color w:val="000000"/><w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/>'
        self.B.append(f'<w:p><w:pPr><w:pStyle w:val="Ttulo1"/><w:keepNext/><w:numPr><w:ilvl w:val="{lvl}"/><w:numId w:val="1"/></w:numPr></w:pPr><w:bookmarkStart w:id="{self.bm}" w:name="{name}"/><w:r><w:rPr>{rp}</w:rPr><w:t>{escape(t)}</w:t></w:r><w:bookmarkEnd w:id="{self.bm}"/></w:p>')
    def BR(self): self.B.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
    def img(self, path):
        self.rid += 1; rid = f'rIdG{self.rid}'; ext = os.path.splitext(path)[1].lower().replace('.jpeg', '.jpg')
        name = f'gen_{self.rid}{ext}'; os.makedirs(f'{self.work}/word/media', exist_ok=True); shutil.copy(path, f'{self.work}/word/media/{name}')
        self.rels = self.rels.replace('</Relationships>', f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/{name}"/></Relationships>')
        return rid
    def drawing(self, path, wcm, hmax=21.0):
        rid = self.img(path); w, h = Image.open(path).size
        if wcm * h / w > hmax: wcm = hmax * w / h
        cx = int(wcm * 360000); cy = int(cx * h / w); self.dpr += 1; i = self.dpr
        return (f'<w:r><w:rPr><w:noProof/></w:rPr><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/>'
                f'<wp:docPr id="{i}" name="Imagen {i}"/><wp:cNvGraphicFramePr><a:graphicFrameLocks xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" noChangeAspect="1"/></wp:cNvGraphicFramePr>'
                f'<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                f'<pic:nvPicPr><pic:cNvPr id="{i}" name="img{i}"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')
    def cap(self, t):
        self.B.append(f'<w:p><w:pPr><w:pStyle w:val="Descripcin"/><w:spacing w:after="200"/><w:jc w:val="center"/></w:pPr>{self.run(t, i=True, sz=18, color="404040")}</w:p>')
    def FIG(self, path, cap, wcm=17.0):
        if not path or not os.path.exists(path): return
        self.fig += 1
        self.B.append(f'<w:p><w:pPr><w:keepNext/><w:spacing w:before="120" w:after="40"/><w:jc w:val="center"/></w:pPr>{self.drawing(path, wcm)}</w:p>'); self.cap(f'Ilustración {self.fig} – {cap}')
    def FIG2(self, p1, p2, cap, total=16.5):
        self.fig += 1; r1 = Image.open(p1).size; r2 = Image.open(p2).size; a1 = r1[0] / r1[1]; a2 = r2[0] / r2[1]; h = min(total / (a1 + a2), 9.5)
        self.B.append(f'<w:p><w:pPr><w:keepNext/><w:spacing w:before="120" w:after="40"/><w:jc w:val="center"/></w:pPr>{self.drawing(p1, h*a1)}{self.run("  ")}{self.drawing(p2, h*a2)}</w:p>'); self.cap(f'Ilustración {self.fig} – {cap}')
    def cell(self, c, w, fill=None, bold=False, color=None, sz=17):
        shd = f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill else ''
        inner = c if str(c).startswith('<w:r>') else self.run(c, b=bold, sz=sz, color=color)
        return f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/>{shd}<w:vAlign w:val="center"/></w:tcPr><w:p><w:pPr><w:spacing w:before="20" w:after="20" w:line="240" w:lineRule="auto"/><w:jc w:val="center"/></w:pPr>{inner}</w:p></w:tc>'
    def TABLE(self, head, rows, widths, cap, sz=16):
        self.tab += 1; tw = sum(widths)
        x = f'<w:p><w:pPr><w:keepNext/><w:spacing w:before="120" w:after="60"/><w:jc w:val="center"/></w:pPr>{self.run(f"Tabla {self.tab} – {cap}", b=True, sz=19, color="4A5312")}</w:p>'
        x += (f'<w:tbl><w:tblPr><w:tblW w:w="{tw}" w:type="dxa"/><w:jc w:val="center"/><w:tblBorders>' + ''.join(f'<w:{b} w:val="single" w:sz="4" w:space="0" w:color="000000"/>' for b in ['top', 'left', 'bottom', 'right', 'insideH', 'insideV']) +
              '</w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="50" w:type="dxa"/><w:right w:w="50" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>' + ''.join(f'<w:gridCol w:w="{w}"/>' for w in widths) + '</w:tblGrid>')
        x += '<w:tr><w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>' + ''.join(self.cell(h, w, '4A5312', True, 'FFFFFF', min(sz, 14)) for h, w in zip(head, widths)) + '</w:tr>'
        for r in rows: x += '<w:tr><w:trPr><w:cantSplit/></w:trPr>' + ''.join(self.cell(c, w, sz=sz) for c, w in zip(r, widths)) + '</w:tr>'
        self.B.append(x + '</w:tbl><w:p><w:pPr><w:spacing w:after="120"/></w:pPr></w:p>')
    def icon(self, path, cm=0.42):
        if not hasattr(self, '_ic'): self._ic = {}
        if path not in self._ic: self._ic[path] = self.img(path)
        rid = self._ic[path]; cx = int(cm * 360000); self.dpr += 1; i = self.dpr
        return (f'<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="{cx}" cy="{cx}"/><wp:docPr id="{i}" name="Icono {i}"/>'
                f'<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                f'<pic:nvPicPr><pic:cNvPr id="{i}" name="ic{i}"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cx}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')

def f2(v, d=2): return f'{v:.{d}f}'.replace('.', ',')

def spacing(d):
    c = d[d.line >= 0].groupby('line')[['E', 'N']].mean().values
    if len(c) < 2: return np.nan
    return float(np.median(np.hypot(*np.diff(c, axis=0).T)))

def control_auto(res, F):
    """Sección de objetos de control a partir de cfg['control'] = [[nombre, E, N, prof_real|None], ...]."""
    from matplotlib.path import Path as MP
    gpr = [f for f in res['FD'] if f['tipo'] == 'gpr']; Aid = {a['id']: a for a in res['A']}; filas = []; tol = res['cfg'].get('control_tol_m', 1.0)
    for c in res['cfg']['control']:
        n, e, q = c[:3]; z = c[3] if len(c) > 3 else None; fila = [n, f'{q:.1f}', f'{e:.1f}', f2(z, 1) if z is not None else 'Desconocida']
        for f in res['FD']:
            if not MP(res['POLY']).contains_point((e, q)): fila.append('Fuera del área'); continue
            d = sorted([(float(np.hypot(a['E'] - e, a['N'] - q)), a) for a in res['A'] if a['sensor'] == f['tag']], key=lambda x: x[0])
            if d and d[0][0] <= tol:
                j = next((g['id'] for g in res['GJ'] + res['MJ'] if d[0][1]['id'] in g['ids']), d[0][1]['id'])
                fila.append(f"{j}, a {f2(d[0][0])} m" + (f"; prof. aparente {f2(d[0][1]['z'])} m" if np.isfinite(d[0][1]['z']) else ''))
            else: fila.append('No detectado')
        filas.append(fila)
    w = int(3700 / len(res['FD']))
    return dict(texto=[f'Las anomalías se compararon con los objetos de control del sitio. Se considera detectado un objeto con una anomalía a menos de {f2(tol,1)} m en planta.'], tit='Comparación con los objetos de control',
                cab=['OBJETO', 'NORTE', 'ESTE', 'PROF. REAL (m)'] + [(f"{f['mhz']} MHz ({f2(f['agl'],1)} m)" if f['tipo'] == 'gpr' else 'MAG ' + f['fecha'][:5]) for f in res['FD']], filas=filas, W=[2300, 1350, 1250, 1150] + [w] * len(res['FD']),
                figuras=[(F.get('ventana'), 'Traza mediana de cada vuelo: zonas saturadas, posición del terreno y profundidad de los objetos de control.'), (F.get('control'), 'Objetos de control y anomalías sobre la energía registrada bajo la zona ciega en cada vuelo.')])

def content(D, res, F):
    cfg = res['cfg']; pj = cfg['proyecto']; FD = res['FD']; GJ, MJ, A = res['GJ'], res['MJ'], res['A']
    gpr = [f for f in FD if f['tipo'] == 'gpr']; mag = [f for f in FD if f['tipo'] == 'mag']
    fechas = sorted({f['fecha'] for f in FD}, key=lambda s: s[6:] + s[3:5] + s[:2])
    area = 0.5 * abs(np.dot(res['POLY'][:, 0], np.roll(res['POLY'][:, 1], 1)) - np.dot(res['POLY'][:, 1], np.roll(res['POLY'][:, 0], 1)))
    ncoin = sum(1 for g in GJ if g['mag']); utm = f"WGS84 UTM {res['zone']} {'Sur' if res['hemi']=='S' else 'Norte'}"
    modo = res.get('modo', 'mixto'); MX = modo == 'mixto'
    LIN = res.get('LIN', []); ELE = [L for L in LIN if L.get('electrico')]; linnom = {L['id']: L.get('nombre', L['id']) for L in LIN}
    def marca(q): return linnom.get(q.get('lineal', ''), '')
    def pl(n, s1, s2): return f"{n} {s1 if n == 1 else s2}"
    def sens(f): return f"GPR Zond Aero LF – antena {f['mhz']} MHz" if f['tipo'] == 'gpr' else 'Magnetómetro Sensys MagDrone R1'
    D.H('INTRODUCCIÓN')
    D.P(f"En el presente informe se expone la metodología de trabajo y los resultados de la prospección geofísica no invasiva ejecutada en {pj['sector']}, {pj['ciudad']}, con un área prospectada aproximada de {area:.0f} m².")
    camp = '; '.join(f"el **{f['fecha']}** se voló {('el GPR con antena de **' + str(f['mhz']) + ' MHz**') if f['tipo']=='gpr' else 'el **magnetómetro**'} a **{f2(f['agl'],1)} m** de altura" for f in FD)
    D.P(f"El levantamiento se realizó en {len(fechas)} jornada{'s' if len(fechas)>1 else ''} sobre el mismo sector, con sensores montados sobre dron Matrice 350 RTK: {camp}. Los resultados se integran en un conjunto único de anomalías para su replanteo y verificación.")
    D.P('Los resultados obtenidos permiten evidenciar la importancia de no descartar las señales registradas, dado que su análisis resulta fundamental para mantener un enfoque preventivo y reducir el riesgo de daños durante futuras intervenciones.')
    D.H('OBJETIVO')
    metodo = {'mag': 'magnetometría aerotransportada', 'gpr': 'georradar (GPR) aerotransportado'}.get(modo, 'georradar y magnetometría')
    blanco = {'mag': 'objetos ferrosos enterrados (tuberías metálicas, estructuras de acero, chatarra u otros elementos ferromagnéticos)',
              'gpr': 'elementos enterrados (infraestructura, ductos, cavidades u objetos)'}.get(modo, 'elementos enterrados (infraestructura, ductos u objetos ferrosos)')
    D.P(f'Realizar una prospección mediante {metodo} en el área de estudio, con el propósito de detectar, ubicar y estimar la profundidad de posibles {blanco} que pudieran representar un riesgo durante futuras intervenciones del terreno. Específicamente:')
    ident = {'mag': 'Identificar anomalías magnéticas mediante campo residual, señal analítica y modelamiento de dipolos.',
             'gpr': 'Identificar anomalías GPR en los radargramas procesados y en cortes de profundidad.'}.get(modo, 'Identificar anomalías GPR en los radargramas procesados y anomalías magnéticas mediante campo residual, señal analítica y modelamiento de dipolos.')
    corr = 'Correlacionar las anomalías entre sensores y campañas, entregando coordenadas, cotas y profundidades estimadas.' if MX else (
        'Integrar las anomalías de las distintas campañas, entregando coordenadas, cotas y profundidades estimadas.' if len(FD) > 1 else 'Entregar coordenadas, cotas y profundidades estimadas de las anomalías detectadas.')
    for b in ['Documentar el procedimiento de prospección y post-proceso realizado en el área definida.', ident, corr, 'Contribuir a la prevención de riesgos asociados a futuras actividades de intervención en el sector.']: D.BUL(b)
    D.H('SECTOR DE INTERÉS Y EQUIPOS UTILIZADOS', 1)
    if pj.get('descripcion_sector'): D.P(pj['descripcion_sector'])
    eq = [['Plataforma', 'DJI Matrice 350 RTK', 'Transporte de sensores, posicionamiento RTK'], ['Computador de misión', 'UgCS SkyHub', 'Seguimiento de terreno, registro de sensores y posición']]
    if gpr: eq.append(['Georradar', 'Zond Aero LF (Radsys zGPR)', 'Antenas ' + ' y '.join(sorted({f'{f["mhz"]} MHz' for f in gpr}))])
    if mag: eq.append(['Magnetómetro', 'Sensys MagDrone R1', 'Campo total (TMI) y componentes Bx, By, Bz'])
    eq.append(['Software', 'UgCS, Python (motor TRQI-GEO), CAD', 'Planificación, procesamiento y dibujo'])
    D.TABLE(['EQUIPO', 'MODELO', 'FUNCIÓN'], eq, [2400, 3200, 4200], 'Equipos utilizados')
    D.H('METODOLOGÍA DE TRABAJOS REALIZADOS')
    azs = ', '.join(sorted({f"{(f.get('az') if f.get('az') is not None else res['az']) % 180:.0f}°" for f in res['FD']}))
    D.P(f"Se establecieron los vértices del área de estudio en coordenadas {utm}. Sobre este perímetro se ejecutaron vuelos con líneas paralelas de azimut ≈ {azs}, con seguimiento de terreno controlado por el altímetro del SkyHub. La Tabla siguiente presenta los vértices y la posterior, el resumen de vuelos.")
    D.TABLE(['N°', 'NORTE', 'ESTE', 'DESCRIPTOR'], [[i + 1, f'{n:.3f}', f'{e:.3f}', 'PERÍMETRO'] for i, (e, n) in enumerate(res['POLY'])], [800, 2600, 2600, 2400], f'Vértices del perímetro prospectado ({utm})')
    rows = []
    for f in FD:
        d = f['g'] if f['tipo'] == 'gpr' else f['d']; sp = spacing(d)
        rows.append([f['fecha'], f['hora'], sens(f) + (' (antena estimada)' if f.get('antena_estimada') else ''), f"{f2(f['agl'],1)} m", f"{f['nlin']} líneas · {f2(sp,1)} m", (f"{f['ntr']:,} trazas".replace(',', '.') if f['tipo'] == 'gpr' else f"{len(f['d']):,} muestras".replace(',', '.'))])
    D.TABLE(['FECHA', 'HORA', 'SENSOR', 'ALTURA MEDIA', 'LÍNEAS · ESPACIADO', 'REGISTRO'], rows, [1250, 900, 3000, 1100, 1700, 1850], 'Resumen de vuelos ejecutados')
    nofijo = [f for f in FD if not f.get('rtk_fijo', True) or any(f.get('corr', (0, 0, 0)))]
    if nofijo:
        ref = [f for f in FD if f.get('rtk_fijo', True)]
        D.P("**Posicionamiento y corrección de coordenadas.** " + ("Los vuelos del " + ', '.join(sorted({f['fecha'] for f in ref})) + " se ejecutaron con la base RTK estacionada en un punto fijo y se adoptan como referencia de coordenadas y cotas. " if ref else '') +
            ' '.join(f"El vuelo {('GPR ' + str(f['mhz']) + ' MHz') if f['tipo'] == 'gpr' else 'de magnetometría'} del {f['fecha']} ({f['hora']})" + (" se realizó sin la base RTK en un punto fijo" if not f.get('rtk_fijo', True) else '') +
                     (f"; se corrigió su posición en ΔE = {f2(f['corr'][0])} m, ΔN = {f2(f['corr'][1])} m y Δh = {f2(f['corr'][2])} m" if any(f['corr']) else '') + '.' for f in FD if f in nofijo) +
            " Los desplazamientos horizontales se estimaron correlacionando los mapas de cada vuelo con los de la campaña de referencia, y los verticales igualando la cota del terreno (altura elipsoidal menos altímetro). Cuando un vuelo no tiene rasgos comunes suficientes con la referencia, se corrige solo la cota y su posición horizontal se considera aproximada. En las anomalías conjuntas se adopta la posición de los vuelos de referencia cuando están disponibles.")
    if gpr: D.P(f"Para la conversión tiempo–profundidad del georradar se utilizó una permitividad relativa ε = {f2(cfg['epsilon'],1)} (velocidad {f2(res['v'],3)} m/ns). Las cotas corresponden a alturas elipsoidales (altura elipsoidal RTK del dron menos altura del altímetro).")
    for f in gpr:
        for sj in f.get('saltos', []): D.P(f"**Salto de cota RTK.** En el vuelo de las {f['hora']}, a las {sj['desde'][:8]} la altura elipsoidal cambió bruscamente en {f2(-sj['dH'])} m, sin que lo acompañaran el altímetro ni la altura sobre el despegue. Se corrigieron las cotas desde ese instante. Conviene revisar qué ocurrió con la base RTK.")
    for t in cfg.get('notas_posicion', []): D.P(t)
    D.FIG(F['lineas'], 'Líneas de vuelo por campaña sobre el perímetro prospectado.')
    cobs = [f for f in mag if f.get('cob')]
    if cobs:
        D.H('CONTROL DE COBERTURA DEL MAGNETÓMETRO', 1)
        D.P("La señal de un objeto ferroso pequeño decae aproximadamente con el cubo de la distancia, por lo que la detectabilidad depende de cuán cerca pasa una línea de vuelo sobre él. Se considera **cobertura reducida** el área situada a más de la mitad de la altura de vuelo de la línea más cercana (a esa distancia la señal disminuye cerca de un 30 %); como criterio de diseño, el espaciado entre líneas no debiera superar la altura del sensor.")
        D.TABLE(['FECHA', 'ALTURA', 'ESPACIADO MEDIANO', 'ESPACIADO MÍN.–MÁX.', 'DESFASE IDA/VUELTA', 'ÁREA COBERTURA REDUCIDA', 'CUMPLE'],
                [[f['fecha'], f"{f2(f['cob']['agl'],2)} m", f"{f2(f['cob']['sp_med'],2)} m", f"{f2(f['cob']['sp_min'],2)}–{f2(f['cob']['sp_max'],2)} m",
                  f"± {f2(f['cob']['alt'],2)} m", f"{f['cob']['frac']*100:.0f} %", 'Sí' if f['cob']['ok'] else 'No'] for f in cobs],
                [1300, 1000, 1350, 1700, 1450, 1700, 900], 'Control de cobertura de las campañas de magnetometría')
        malos = [f for f in cobs if not f['cob']['ok']]
        if malos:
            D.P(("En la campaña del **" + malos[0]['fecha'] + "**" if len(malos) == 1 else "En las campañas del " + ', '.join(f"**{f['fecha']}**" for f in malos[:-1]) + f" y del **{malos[-1]['fecha']}**") + " el espaciado real máximo entre líneas superó la altura de vuelo. " +
                ("Además, el espaciado alterna entre líneas de ida y de vuelta, lo que indica un desfase lateral sistemático dependiente del sentido de vuelo (posición del sensor respecto de la antena GNSS o seguimiento de ruta), que conviene revisar en la configuración del SkyHub. " if any(f['cob']['alt'] > 0.2 for f in malos) else "") +
                "En consecuencia, objetos pequeños situados entre líneas pueden no detectarse o presentar amplitudes distintas entre campañas.")
        angostas = [f for f in cobs if f.get('ancho_ok') is False]
        if angostas:
            D.P("**Control de ancho de anomalías.** Una fuente puntual situada a una distancia r del sensor produce una señal analítica cuyo ancho a media altura es ≈ 1,29·r, por lo que con el sensor a la altura de vuelo el ancho no debiera ser menor que ≈ 1,3 veces dicha altura. " +
                ' '.join(f"En la campaña del {f['fecha']} el ancho mediano fue de {f2(f['R']['fwhm_med'],2)} m, equivalente a una distancia sensor–fuente de ≈ {f2(f['R']['r_ef'],2)} m, menor que la altura registrada ({f2(f['R']['agl'],2)} m)." for f in angostas) +
                " Esto indica que el sensor se encontraba más cerca de las fuentes que lo registrado por el altímetro (desfase vertical entre altímetro y sensor) o que parte de las fuentes están en superficie; en consecuencia, las profundidades magnéticas deben considerarse aproximadas y se recomienda verificar el desfase vertical del montaje.")
        if F.get('cob'): D.FIG(F['cob'], 'Distancia a la línea de vuelo más cercana por campaña de magnetometría y estado de cada anomalía magnética conjunta.')
    D.H('ANÁLISIS E INTERPRETACIÓN DE ANOMALÍAS')
    t_gpr = 'En los radargramas las anomalías se manifiestan como reflexiones hiperbólicas o de alta amplitud que destacan respecto de su entorno lateral; cuando el reflector es metálico se observa además una reverberación vertical persistente («ringing»).'
    t_mag = 'En magnetometría, los objetos ferrosos generan dipolos cuya intensidad y extensión permiten estimar posición y profundidad mediante modelamiento.'
    D.P({'mag': ('La interpretación se realizó por campaña y luego de forma integrada. ' if len(FD) > 1 else '') + t_mag,
         'gpr': ('La interpretación se realizó por antena y campaña, y luego de forma integrada. ' if len(FD) > 1 else '') + t_gpr}.get(modo, 'La interpretación se realizó por sensor y por campaña, y luego de forma integrada. ' + t_gpr + ' ' + t_mag))
    for f in mag:
        D.H(f"POST-PROCESO DE MAGNETOMETRÍA ({f['fecha']})", 1)
        D.P(f"El post-proceso consistió en: selección de las líneas de prospección; eliminación de picos aislados y suavizado de 0,1 s para atenuar el ruido de rotores; corrección de rumbo entre líneas de ida y vuelta ({f2(abs(f['R']['off']),1)} nT); remoción del campo regional {('mediante mediana móvil por línea (ventana de ' + f2(f['R']['ventana_m'],0) + ' m)') if f['R']['fondo'] == 'mediana' else 'mediante un plano robusto'}; grillado del campo residual a 0,2 m; cálculo de la señal analítica; detección automática de sus máximos, validados con una detección independiente a lo largo de cada línea (señal analítica 1D) o con el ajuste de un dipolo puntual (I = {f['inc']:.0f}°, D = {f['dec']:.0f}°), que además entrega posición, profundidad y una masa equivalente de hierro indicativa. El ruido residual estimado fue de {f2(f['R']['ruido'],2)} nT. Se identificaron **{f['nanom']} anomalías** ({f['tag']}-01 a {f['tag']}-{f['nanom']:02d}).")
        D.FIG(F['mag'][f['tag']], f"Magnetometría {f['fecha']}: campo total residual y señal analítica con anomalías detectadas.")
    for f in gpr:
        D.H(f"POST-PROCESO GPR – ANTENA {f['mhz']} MHz ({f['fecha']})", 1)
        D.P(f"Flujo aplicado a cada línea: (1) lectura del registro y asignación de coordenadas a cada traza mediante el log de posición del SkyHub; (2) dewow y filtro pasabanda; (3) remoción de fondo con media móvil de trazas; (4) corrección por altura de vuelo con el altímetro, conversión a profundidad y ganancia. La detección de anomalías combina la reverberación bajo el objeto y el contraste de energía respecto del entorno lateral. Se identificaron **{f['nanom']} anomalías** en {f['nlin']} líneas.")
        if f.get('ventana_corta'):
            D.P(f"**Limitación de profundidad.** La ventana de registro de este vuelo ({f2(f['D'].shape[1]*f['dt'],0)} ns, con el tiempo cero en {f2(f['t0'],0)} ns) y la altura de vuelo ({f2(f['agl'],1)} m) dejan una profundidad útil de solo **≈ {f2(f['zutil'],2)} m** bajo el terreno (ε = {f2(cfg['epsilon'],1)}). La búsqueda de anomalías se limitó a ese intervalo y se descartaron las señales del borde inferior de la ventana, que corresponden al corte del registro y no a objetos. Elementos más profundos no pueden detectarse con estos datos.")
        if f.get('oculto'):
            D.P(f"**Zona ciega.** La onda directa satura el receptor y oculta la señal hasta **≈ {f2(f['ciega'],2)} m** bajo el terreno. El intervalo realmente interpretable de este vuelo es de {f2(f['ciega'],2)} a {f2(f['zutil'],2)} m. La reflexión del terreno queda dentro de la saturación, por lo que la superficie se fijó con el altímetro más el retardo de la reflexión ({f2(f['adq']['r'],1)} ns)" + (' medido en los tramos de ascenso y descenso, donde sí es visible.' if f['adq'].get('retardo') is not None else ', valor típico del equipo.') + f"")
        p, k = F['etapas'][f['tag']]; D.FIG(p, f"Etapas del post-proceso GPR, antena {f['mhz']} MHz, línea L{k+1}.")
        for pth, sub in F['rad'][f['tag']]: D.FIG(pth, f"Radargramas procesados, antena {f['mhz']} MHz, líneas L{sub[0]+1} a L{sub[-1]+1} (círculos rojos: anomalías).")
        D.FIG(F['slices'][f['tag']], f"Cortes de profundidad GPR, antena {f['mhz']} MHz.")
    D.H('ANÁLISIS DE LA PROSPECCIÓN – UBICACIÓN Y PROFUNDIDAD DE ANOMALÍAS CONJUNTAS', 1)
    union = f"Las anomalías detectadas en distintas campañas se integraron en una anomalía conjunta cuando se encuentran a menos de {f2(cfg['dist_union'],1)} m entre sí. " if len(FD) > 1 else f"Las detecciones a menos de {f2(cfg['dist_union'],1)} m entre sí se integraron en una sola anomalía conjunta. "
    if modo == 'mag':
        D.P(union + f"Resultan **{len(MJ)} anomalías magnéticas conjuntas**. Su posición es el promedio de las detecciones y la profundidad proviene del ajuste de dipolo; cuando el dipolo no ajusta, la profundidad queda como no determinada.")
        D.FIG(F['plano'], 'Planta de anomalías magnéticas conjuntas.')
        D.FIG(F['prof'], 'Profundidad estimada de las anomalías magnéticas conjuntas.')
    elif modo == 'gpr':
        D.P(union + f"Resultan **{len(GJ)} anomalías GPR conjuntas**. Para cada una se adopta la posición y profundidad de la antena de mayor frecuencia que la detectó.")
        D.FIG(F['plano'], 'Planta de anomalías GPR conjuntas.')
        D.FIG(F['prof'], 'Profundidad estimada al techo de las anomalías GPR conjuntas.')
    else:
        D.P(f"Las anomalías de un mismo sensor detectadas en distintas campañas se integraron en una anomalía conjunta cuando se encuentran a menos de {f2(cfg['dist_union'],1)} m entre sí. Resultan **{len(GJ)} anomalías GPR conjuntas** y **{len(MJ)} anomalías magnéticas conjuntas**. En GPR se adopta la posición y profundidad de la antena de mayor frecuencia que la detectó; en magnetometría se promedian las posiciones y la profundidad proviene del dipolo o, si este no ajusta, de la anomalía GPR coincidente. Se identifican **{ncoin} coincidencias GPR–magnetómetro**, que constituyen los objetivos de mayor prioridad de verificación.")
        D.FIG(F['plano'], 'Planta de anomalías conjuntas GPR y magnetómetro y coincidencias.')
        D.FIG(F['prof'], 'Profundidad estimada de las anomalías conjuntas: GPR (izquierda) y magnetometría (derecha).')
    if F.get('zonas'): D.FIG(F['zonas'], 'Imágenes de profundidad (radargrama ±3 m) en las anomalías GPR conjuntas principales, por antena.')
    for L in LIN:
        D.H(f"ELEMENTO LINEAL INTERPRETADO – {L.get('nombre', L['id']).upper()}", 1)
        zz = L['P'][:, 2]; zf = zz[np.isfinite(zz)]
        txt = L.get('descripcion') or ''
        D.P((txt + ' ' if txt else '') + f"Se trazó en planta con un largo de {f2(L['largo'],1)} m dentro del área prospectada" +
            (f", con la profundidad al techo medida en el cruce de cada línea de vuelo: entre {f2(zf.min())} y {f2(zf.max())} m (mediana {f2(float(np.median(zf)))} m)" if len(zf) else '') +
            ('.' if L.get('electrico') else f". Se le {'asocia' if L['n_gpr'] + L['n_mag'] == 1 else 'asocian'} {pl(L['n_gpr'], 'anomalía GPR conjunta', 'anomalías GPR conjuntas')} y {pl(L['n_mag'], 'magnética', 'magnéticas')} (a menos de {f2(L['tol'],1)} m del trazado), que en las tablas se indican como «{L.get('nombre', L['id'])}» y no constituyen objetivos independientes.") +
            (f" Material: {L['material']}." if L.get('material') else '') + " El diámetro no puede determinarse con estos datos.")
        if L.get('electrico'):
            D.P(electrico.aviso(L, cfg)); pq = [q['id'] for q in GJ + MJ if q.get('peligro') == L['id']]
            if pq: D.P('Anomalías dentro de la franja de seguridad: ' + ', '.join(pq) + '. No deben verificarse con excavación hasta cumplir esas condiciones.')
            if F.get('elec') and L is ELE[0]: D.FIG(F['elec'], 'Señal de la red eléctrica (50 Hz) registrada por el magnetómetro. La franja oscura y recta marca el cable.')
        D.TABLE(['PUNTO', 'NORTE', 'ESTE', 'COTA TERRENO', 'PROF. TECHO (m)', 'COTA TECHO'],
                [[f"{L['id']}-P{k:02d}", f"{n:.3f}", f"{e:.3f}", fmt(L['cota_t'][k - 1]), fmt(z) if np.isfinite(z) else '–', fmt(L['cota_techo'][k - 1])] for k, (e, n, z) in enumerate(L['P'], 1)],
                [1500, 1900, 1800, 1500, 1600, 1500], f"Trazado de {L.get('nombre', L['id']).lower()} interpretada ({utm})", sz=15)
    criterios(D, res, F)
    fotos = cfg.get('fotos')
    fl = sorted(glob.glob(os.path.join(fotos, '*.jp*g')) + glob.glob(os.path.join(fotos, '*.png'))) if fotos and os.path.isdir(fotos) else []
    if fl:
        D.H('APOYO FOTOGRÁFICO')
        for i in range(0, len(fl), 2):
            if i + 1 < len(fl): D.FIG2(fl[i], fl[i + 1], 'Registro fotográfico del sector.')
            else: D.FIG(fl[i], 'Registro fotográfico del sector.', 12)
    D.H('TABLA DE ANOMALÍAS Y VÉRTICES DEL PERÍMETRO')
    D.P(f"Las tablas siguientes presentan las anomalías conjuntas en el sistema {utm}, con norte, este, cota del terreno, profundidad estimada al techo y cota de la anomalía. El pictograma corresponde al símbolo de los planos; el detalle por campaña se presenta en el Anexo.")
    err = {'mag': 'magnetometría ±0,30 m', 'gpr': f"GPR de alta frecuencia ±{f2(max(0.10, cfg.get('err_min', 0)))} m; GPR de baja frecuencia ±0,30 m"}.get(modo, 'GPR de alta frecuencia ±0,10 m; GPR de baja frecuencia ±0,30 m; magnetometría ±0,30 m')
    D.P(f'**Cotas:** elipsoidales (WGS84) y relativas al sector; se recomienda su control con GNSS en el replanteo. **Error de profundidad:** {err}.', sz=20)
    st = F['st']; ic = F['icons']
    if gpr:
        D.TABLE(['ID', 'PICT.', 'NORTE', 'ESTE', 'COTA TERR.', 'PROF. (m)', 'COTA ANOM.', 'ERROR (m)', 'MHz'] + (['COINC. MAG'] if MX else []) + ['TIPO PROBABLE', 'CONF.'],
                [[g['id'], D.icon(ic['GJ']), f"{g['N']:.3f}", f"{g['E']:.3f}", fmt(g['cota_t']), fmt(g['z']), fmt(g['cota_a']), f"± {g['err']:.2f}", '+'.join(str(m) for m in g['mhz'])] + ([g['mag'] or '–'] if MX else []) + [g.get('tipo_prob', '–'), g.get('confianza', '–')] for g in GJ],
                [740, 480, 1080, 990, 740, 620, 740, 660, 540] + ([780] if MX else []) + [1350 if MX else 1750, 620], 'Anomalías GPR conjuntas', sz=14)
        D.P('TIPO PROBABLE: interpretación según la firma en el radargrama, la respuesta magnética y los elementos lineales detectados; debe validarse con calicatas. CONF.: nivel de confianza (alta, media o baja) según los criterios de la sección «Criterios de interpretación y limitaciones».', sz=16)
    if mag:
        D.TABLE(['ID', 'PICT.', 'NORTE', 'ESTE', 'COTA TERR.', 'PROF. (m)', 'COTA ANOM.', 'nT p-p', 'MASA EQ. (kg)', 'CAMPAÑAS'] + (['COINCIDE GPR'] if MX else []) + ['CONF.'],
                [[m['id'], D.icon(ic['MJ']), f"{m['N']:.3f}", f"{m['E']:.3f}", fmt(m['cota_t']), ((fmt(m['z']) + (' *' if m['zsrc'] == 'gpr' else '') + (' †' if m.get('z_lim_mag') else '')) if np.isfinite(m['z']) else 'n.d.'), fmt(m['cota_a']), f"{m['pp']:.0f}", fmt_masa(m), m.get('rep', str(len(m['src'])))] + ([(m['gpr'] or '–') + (f" · {marca(m)}" if marca(m) else '')] if MX else []) + [m.get('confianza', '–')] for m in MJ],
                [740, 480, 1080, 990, 740, 640, 740, 600, 720, 980] + ([800] if MX else []) + [620], 'Anomalías magnéticas conjuntas', sz=15)
    if mag: D.P(('(*) profundidad tomada de la anomalía GPR coincidente. ' if MX else '') + 'n.d.: no determinada (el modelo de dipolo no ajusta).' +
        (' (†) profundidad de dipolo en el límite del cálculo: la posición es válida, la profundidad es poco confiable y no se calcula masa equivalente.' if any(m.get('z_lim_mag') for m in MJ) else '') +
        ' MASA EQ.: masa equivalente de hierro calculada con la amplitud del dipolo ajustado y la distancia sensor–fuente (|ΔT|·d³, regla empírica usada por GeoHammer); es solo un orden de magnitud: la respuesta depende de la forma, orientación, remanencia y material del objeto, y crece con el cubo de la distancia, por lo que un error de 20 % en la profundidad cambia la masa en ±50–70 %.' +
        (' CAMPAÑAS: número de campañas de magnetometría que detectan la anomalía; «no repetida»: otra campaña pasó a menos de la mitad de la altura de vuelo y no la detectó; «no cubierta»: ninguna línea de la otra campaña pasó suficientemente cerca.' if len(cobs) > 1 else ''), sz=18)
    if F.get('ventana') and not (cfg.get('seccion_control') or cfg.get('control')): D.FIG(F['ventana'], 'Traza mediana de cada vuelo GPR: zonas saturadas y posición del terreno.')
    ct = cfg.get('seccion_control') or (control_auto(res, F) if cfg.get('control') else None)
    if ct:
        D.H('COMPROBACIÓN CON OBJETOS DE CONTROL', 1)
        for t in ct['texto']: D.P(t)
        D.TABLE(ct['cab'], ct['filas'], ct['W'], ct['tit'])
        for a, pie in ct['figuras']: D.FIG(a, pie)
        for t in ct.get('cierre', []) + cfg.get('control_cierre', []): D.P(t)
    D.H('FLUJOGRAMA DE TRABAJO'); D.FIG(F['flujo'], 'Flujograma de trabajo.')
    D.H('CONCLUSIONES')
    D.P({'mag': f"El levantamiento magnetométrico realizado en el perímetro definido permitió identificar **{len(MJ)} anomalías magnéticas conjuntas**.",
         'gpr': f"El levantamiento con georradar realizado en el perímetro definido permitió identificar **{len(GJ)} anomalías GPR conjuntas**."}.get(modo,
        f"El levantamiento geofísico realizado en el perímetro definido permitió identificar **{len(GJ)} anomalías GPR conjuntas** y **{len(MJ)} anomalías magnéticas conjuntas**, de las cuales {ncoin} coinciden entre ambos sensores."))
    alta = [q for q in GJ + MJ if q.get('confianza') == 'Alta']
    if GJ + MJ:
        nb = sum(1 for q in GJ + MJ if q.get('confianza') == 'Baja')
        D.P(f"Según los criterios de confianza adoptados, **{len(alta)}** anomalías tienen confianza alta" + (f" ({', '.join(q['id'] for q in alta)})" if alta else '') +
            f", {sum(1 for q in GJ + MJ if q.get('confianza') == 'Media')} media y {nb} baja. {'Las de confianza alta son las que se recomienda verificar primero' if alta else 'Las de confianza media son las que se recomienda verificar primero'}; las de confianza baja no deben descartarse, pero requieren evidencia adicional antes de interpretarse como un elemento específico.")
    for L in LIN:
        zf = L['P'][:, 2][np.isfinite(L['P'][:, 2])]; nom = L.get('nombre', L['id'])
        D.P(f"**{L['id']} – {nom}**" + (f" ({L['material']})" if L.get('material') else '') + f": {f2(L['largo'],1)} m dentro del área" +
            (f", techo a {f2(zf.min())}–{f2(zf.max())} m de profundidad (mediana {f2(float(np.median(zf)))} m)" if len(zf) else '') +
            ('.' if L.get('electrico') else f". Explica {pl(L['n_gpr'], 'anomalía GPR', 'anomalías GPR')} y {pl(L['n_mag'], 'anomalía magnética', 'anomalías magnéticas')}."))
        if L.get('electrico'): D.P(electrico.aviso(L, cfg))
    if LIN:
        D.P(('Los trazados se entregan' if len(LIN) > 1 else 'El trazado se entrega') + " en el DXF (capa 2D y polilínea 3D a cota de techo) y en el KML para replanteo. " + ('**No abrir calicatas dentro de la franja de la línea eléctrica.** Fuera de ella, se' if ELE else 'Se') + " recomienda confirmar " +
            ('sus profundidades' if len(LIN) > 1 else 'su profundidad') + " con una calicata antes de excavar en su entorno; la calicata permite además calibrar la permitividad (ε) usada en todas las profundidades GPR.")
    if MX and LIN:
        libres = [m for m in MJ if m['gpr'] and not m.get('lineal')]
        if libres:
            fuera = 'Fuera de los elementos lineales' if len(LIN) > 1 else 'Fuera del elemento lineal'
            D.P((f'{fuera}, la coincidencia GPR–magnetómetro ' if len(libres) == 1 else f'{fuera}, las coincidencias GPR–magnetómetro ') + ', '.join(f"**{m['id']} / {m['gpr']}** ({m['pp']:.0f} nT p-p, " + f"{f2(next(g['z'] for g in GJ if g['id'] == m['gpr']))} m)" for m in libres) +
                (' constituye el objetivo de mayor prioridad de verificación.' if len(libres) == 1 else ' constituyen los objetivos de mayor prioridad de verificación.'))
    if gpr:
        zz = [g['z'] for g in GJ]
        if zz: D.P(f"Las anomalías GPR se ubican entre {f2(min(zz))} y {f2(max(zz))} m de profundidad al techo. Las detectadas por más de una antena o campaña" + (", y las que presentan respuesta magnética," if MX else "") + " son las de mayor confiabilidad.")
    if mag and MJ:
        top = sorted(MJ, key=lambda m: -m['pp'])[:3]
        zm = [m['z'] for m in MJ if np.isfinite(m['z'])]
        if modo == 'mag' and zm: D.P(f"Las profundidades estimadas por ajuste de dipolo van de {f2(min(zm))} a {f2(max(zm))} m" + (f"; {len(MJ) - len(zm)} anomalía{'s' if len(MJ) - len(zm) > 1 else ''} sin profundidad determinada" if len(zm) < len(MJ) else '') + ". Profundidades muy someras pueden indicar objetos en superficie, que conviene descartar en la inspección visual.")
        D.P('Las anomalías magnéticas de mayor amplitud corresponden a ' + ', '.join(f"**{m['id']}** ({m['pp']:.0f} nT p-p)" for m in top) + '. Las ubicadas en el borde del perímetro pueden estar influidas por estructuras metálicas externas y deben verificarse antes de interpretarse como objetivos enterrados.')
    if len(cobs) > 1:
        rep = [m for m in MJ if len(m['src']) > 1]; nc = [m for m in MJ if 'no cubierta' in m.get('rep', '')]; nr = [m for m in MJ if 'no repetida' in m.get('rep', '')]
        D.P(f"En cuanto a repetibilidad, **{len(rep)}** anomalías magnéticas se detectan en más de una campaña" + (f" ({', '.join(m['id'] for m in rep)})" if rep else '') +
            f"; {len(nc)} se detectan en una sola campaña porque la otra no pasó suficientemente cerca, y {len(nr)} no se repiten pese a estar cubiertas. Las repetidas son las de mayor confiabilidad; las no repetidas deben verificarse en terreno antes de descartarse.")
    if cobs and any(not f['cob']['ok'] for f in cobs):
        D.P(f"Para futuras campañas se recomienda un espaciado entre líneas igual o menor que la distancia sensor–terreno (≈ {f2(np.median([min(f['cob']['agl'], f['R']['r_ef']) if np.isfinite(f['R'].get('r_ef', np.nan)) else f['cob']['agl'] for f in cobs]),1)} m) y revisar el desfase lateral entre líneas de ida y vuelta, de modo de asegurar cobertura homogénea y repetibilidad entre campañas.")
    cortas = [f for f in gpr if f.get('ventana_corta')]
    if cortas:
        D.P('En ' + ('el vuelo GPR del ' + cortas[0]['fecha'] if len(cortas) == 1 else 'los vuelos GPR del ' + ', '.join(sorted({f['fecha'] for f in cortas}))) +
            f" la profundidad útil quedó limitada a ≈ {f2(min(f['zutil'] for f in cortas),2)} m por la configuración de la ventana de registro del georradar. Para futuras campañas se recomienda ampliar el rango de tiempo del zGPR en el SkyHub (TIME_RANGE_PER_SAMPLE / SAMPLE_COUNT) o adelantar el tiempo cero (PULSE_DELAY), de modo de registrar al menos 60–80 ns bajo el terreno.")
    for t in pj.get('conclusiones_extra', []) or []: D.P(t)
    rec = {'mag': 'Se recomienda replantear con GNSS las anomalías conjuntas, priorizando las de mayor amplitud y las confirmadas por más de un método de detección, y ejecutar calicatas o excavaciones controladas para su verificación. La magnetometría detecta solo materiales ferromagnéticos: elementos no metálicos (PVC, HDPE, hormigón sin armadura) no generan anomalía y requieren georradar para su detección.',
           'gpr': 'Se recomienda replantear con GNSS las anomalías conjuntas, priorizando las detectadas por más de una antena o campaña, y ejecutar calicatas o excavaciones controladas que permitirán además calibrar la velocidad de propagación.'}.get(modo,
           'Se recomienda replantear con GNSS las anomalías conjuntas, priorizando las coincidencias GPR–magnetómetro, y ejecutar calicatas o excavaciones controladas que permitirán además calibrar la velocidad de propagación.')
    D.P('Estas señales no deben ser descartadas, ya que su análisis resulta fundamental para mantener un enfoque preventivo y minimizar el riesgo de daños durante futuras intervenciones. ' + rec + (' Toda excavación debe quedar fuera de la franja de la línea eléctrica, o hacerse con el circuito desenergizado y verificado.' if ELE else ''))
    if gpr: D.P('Las profundidades GPR consideran una zona ciega bajo el terreno (≈ ' + ' y '.join(f2(f['ciega'],2) for f in gpr) + ' m según antena y altura), por lo que objetos muy superficiales pueden no aparecer en el GPR' + (' y ser detectados solo por el magnetómetro.' if MX else '.'))
    D.H('ANEXO – ANOMALÍAS POR CAMPAÑA' + (' Y SENSOR' if MX else ''))
    D.P('Este anexo presenta el detalle de las anomalías detectadas en cada campaña' + (' y por cada sensor' if MX else '') + ', antes de su integración en anomalías conjuntas.')
    D.FIG(F['plano_campana'], 'Ubicación de las anomalías por sensor y campaña.' if MX else 'Ubicación de las anomalías por campaña.')
    for f in FD:
        q = [a for a in A if a['sensor'] == f['tag']]
        if f['tipo'] == 'gpr':
            D.TABLE(['ID', 'PICT.', 'NORTE', 'ESTE', 'COTA TERRENO', 'PROF. (m)', 'COTA ANOM.', 'ERROR (m)', 'LÍNEA', 'ÍNDICE'],
                    [[a['id'], D.icon(ic[f['tag']]), f"{a['N']:.3f}", f"{a['E']:.3f}", fmt(a['cota_t']), fmt(a['z']), fmt(a['cota_a']), f"± {a['err']:.2f}", f"L{a['line']}", f"{a['ind']:.1f}"] for a in q] or [['–'] * 10],
                    [1000, 500, 1300, 1200, 850, 750, 850, 800, 700, 700], f"Anomalías GPR {f['mhz']} MHz – {f['fecha']}")
        else:
            D.TABLE(['ID', 'PICT.', 'NORTE', 'ESTE', 'COTA TERRENO', 'PROF. (m)', 'COTA ANOM.', 'nT p-p', 'R² DIPOLO'],
                    [[a['id'], D.icon(ic[f['tag']]), f"{a['N']:.3f}", f"{a['E']:.3f}", fmt(a['cota_t']), fmt(a['z']) if np.isfinite(a['z']) else 'n.d.', fmt(a['cota_a']), f"{a['pp']:.0f}", fmt(a['r2'])] for a in q] or [['–'] * 9],
                    [1000, 500, 1350, 1250, 900, 800, 900, 900, 850], f"Anomalías magnetómetro – {f['fecha']}")

    if gpr: anexo_patrones(D, res, F)


def criterios(D, res, F):
    ELE = [L for L in res.get('LIN', []) if L.get('electrico')]
    cfg = res['cfg']; pj = cfg['proyecto']; FD = res['FD']; GJ, MJ = res['GJ'], res['MJ']; modo = res.get('modo', 'mixto'); MX = modo == 'mixto'
    gpr = [f for f in FD if f['tipo'] == 'gpr']; mag = [f for f in FD if f['tipo'] == 'mag']
    from .confianza import DEF as CDEF
    cc = dict(CDEF, **(cfg.get('confianza') or {}))
    D.H('CRITERIOS DE INTERPRETACIÓN Y LIMITACIONES', 1)
    D.P("La interpretación se basó en cuatro criterios: (1) el **patrón** de la respuesta (forma de la reflexión, reverberación y polaridad en GPR; dipolo y señal analítica en magnetometría); (2) la **continuidad y profundidad** de la señal entre líneas, vuelos y campañas; (3) el **contexto** del sector (bordes del área, zonas de giro del dron, antecedentes disponibles); y (4) la **corroboración** con un segundo sensor o una segunda campaña. Ninguna anomalía se interpreta como un elemento específico (tubería, cavidad u objeto) solo por su forma: el tipo probable es una hipótesis que debe validarse en terreno.")
    otro = 'el otro sensor la detecta (coincidencia GPR–magnetómetro) o ' if MX else ''
    filas = [['Alta', f"Corroborada: {otro}se repite en más de un vuelo o campaña del mismo sensor; sin penalizaciones.", 'Verificar primero (replanteo y calicata).'],
             ['Media', 'Corroborada pero con alguna penalización, o con un patrón claro sin penalizaciones (firma metálica en GPR; detección en línea y por dipolo en magnetometría).', 'Verificar después de las de confianza alta.'],
             ['Baja', 'Detección única sin corroboración, o con penalización: en el borde del área o a menos de ' + f2(cc['giro_m'], 1) + ' m del extremo de una línea (zona de giro), profundidad GPR en el fondo de la ventana de registro, hipérbola con la curvatura de un objeto sobre el terreno, detección GPR sin corroborar a la profundidad del eco múltiple antena–terreno, o anomalía magnética que no se repite en otra campaña que la cubrió.', 'No descartar; confirmar con evidencia adicional antes de interpretar.']]
    D.TABLE(['NIVEL', 'CRITERIO', 'USO RECOMENDADO'], filas, [1100, 5700, 3000], 'Criterios del nivel de confianza de las anomalías conjuntas', sz=15)
    cnt = lambda Q: ', '.join(f"{sum(1 for q in Q if q.get('confianza') == n)} {n.lower()}" for n in ('Alta', 'Media', 'Baja'))
    partes = ([f"GPR: {cnt(GJ)}"] if gpr else []) + ([f"magnetometría: {cnt(MJ)}"] if mag else [])
    ra = res.get('rep_azar')
    if ra: D.P(f"**Repetibilidad entre vuelos.** {ra['n']} anomalías se detectan en ambos vuelos a menos de {f2(cfg['dist_union'],1)} m; por azar se esperarían {f2(ra['azar'],1)}. " + ('La repetición supera claramente al azar, por lo que la mayoría corresponde a reflectores reales, aunque alguna puede ser casual.' if ra['p'] < 0.05 else 'La diferencia no es significativa, por lo que las repetidas no se consideran corroboradas.'))
    D.P('Resultado por nivel de confianza — ' + '; '.join(partes) + '. El motivo de cada clasificación se entrega en el CSV (columna MOTIVO_CONFIANZA) y en el KML.')
    DESC = res.get('DESC') or []
    if DESC:
        D.P('**Señales descartadas como posibles artefactos.** ' + ' '.join(
            f"Se descartó una alineación GPR de {d['n_cruces']} cruces (rumbo N{d['az']:.0f}°E" + (f", ≈ {f2(d['z'])} m de profundidad" if np.isfinite(d['z']) else '') + f", vuelos {', '.join(d['vuelos'])}): {d['motivo']}" for d in DESC))
    lim = []
    if gpr:
        e0 = cfg['epsilon']; ealt = 9.0 if e0 > 12 else 4.5; fct = abs(np.sqrt(e0 / ealt) - 1) * 100
        lim.append(f"Las profundidades GPR usan ε = {f2(e0,1)}" + (f" ({cfg['epsilon_nota']})" if cfg.get('epsilon_nota') else '') + f", sin calibración en terreno; con ε = {f2(ealt,1)} serían cerca de un {fct:.0f} % {'mayores' if ealt < e0 else 'menores'}. Una calicata, un objeto de control o una grilla de GPR terrestre sobre una anomalía bien definida permite calibrarla.")
    ec = res.get('eps_curv') or {}
    if gpr and ec.get('n', 0) >= 3:
        lim.append(f"La curvatura de {ec['n']} hipérbolas de objetos enterrados sugiere ε ≈ {f2(ec['med'],1)} (rango intercuartil {f2(ec['p25'],1)}–{f2(ec['p75'],1)}). Con la antena a {f2(np.nanmedian([f['agl'] for f in gpr]),1)} m de altura casi todo el trayecto es aire y esta estimación es solo indicativa; no reemplaza la calibración con calicata.")
    est = [f for f in gpr if f.get('antena_estimada')]
    if est: lim.append('La frecuencia de antena de ' + ', '.join(f"{f['fecha']} {f['hora']} ({f['mhz']} MHz)" for f in est) + ' se estimó a partir de los datos y no fue confirmada.')
    if mag and any(f.get('ancho_ok') is False for f in mag): lim.append('El ancho de las anomalías magnéticas indica un desfase vertical entre altímetro y sensor no corregido; las profundidades magnéticas son aproximadas.')
    nzl = sum(1 for m in MJ if m.get('z_lim_mag'))
    if nzl: lim.append(f"{nzl} anomalías magnéticas tienen la profundidad de dipolo en el límite del cálculo (marcadas con †): su posición es válida, su profundidad no.")
    if any(f.get('ventana_corta') for f in gpr): lim.append('La ventana de registro GPR limita la profundidad útil (ver post-proceso GPR).')
    sinf = [f for f in FD if not f.get('rtk_fijo', True)]
    if sinf: lim.append('Los vuelos del ' + ', '.join(f"{f['fecha']} {f['hora']}" for f in sinf) + ' se hicieron sin base RTK fija; sus coordenadas se corrigieron respecto de la campaña de referencia, y las anomalías detectadas solo en esos vuelos tienen una incertidumbre de posición de ≈ ±1 m.')
    if not cfg.get('perimetro'): lim.append('El perímetro corresponde al rectángulo mínimo que contiene las líneas de vuelo (no se entregó el perímetro de la misión).')
    if not pj.get('descripcion_sector') and not cfg.get('lineales'): lim.append('No se contó con antecedentes del sector (redes existentes, planos, uso histórico); la interpretación se apoya solo en los datos geofísicos.')
    lim.append(electrico.limitacion(res))
    lim.append('Las cotas son elipsoidales (WGS84) y relativas al sector.')
    D.P('**Supuestos y limitaciones.**')
    for t in lim:
        if t: D.BUL(t)
    D.P('**Validación recomendada.** Replantear con GNSS las anomalías de confianza ' + ('alta' if any(q.get('confianza') == 'Alta' for q in GJ + MJ) else 'media') + ' y ejecutar al menos una calicata para confirmar el tipo de elemento y calibrar la velocidad de propagación; revisar los radargramas de las anomalías principales en el software del fabricante (Prism2) y documentar en terreno cualquier estructura superficial cercana que pueda explicar señales en el borde del área.' + (' Toda excavación debe quedar fuera de la franja de la línea eléctrica, o hacerse con el circuito desenergizado y verificado.' if ELE else ''))


PATRONES = [
    ('Tubería metálica', 'Hipérbola nítida y de alta amplitud, seguida de una reverberación vertical persistente bajo el vértice; se repite en el mismo punto de líneas paralelas.', 'Elemento lineal + respuesta magnética; reverberación alta'),
    ('Tubería no metálica (PVC, HDPE, hormigón)', 'Hipérbola más débil, sin reverberación; si contiene aire puede verse un segundo reflector (fondo del tubo) y la fase invertida respecto del terreno. Alineada entre líneas.', 'Elemento lineal sin respuesta magnética'),
    ('Cable, varilla o perno', 'Hipérbola pequeña y angosta, con reverberación (ecos repetidos en profundidad) si es metálico.', 'Reverberación alta + hipérbola angosta'),
    ('Malla o armadura', 'Serie de hipérbolas pequeñas, igualmente espaciadas y a la misma profundidad, normalmente muy someras.', 'Serie regular en una línea'),
    ('Vacío o cavidad', 'Reflexión fuerte con fase invertida respecto del terreno (paso a un medio de menor permitividad), techo plano o abovedado y ecos múltiples bajo él.', 'Fase opuesta, sin reverberación (solo si la polaridad es concluyente)'),
    ('Escombro o relleno heterogéneo', 'Zona caótica: muchas hipérbolas pequeñas a distintas profundidades y reflectores discontinuos; los límites de una excavación cortan las capas en forma de cubeta.', 'Baja coherencia lateral + varias anomalías vecinas'),
    ('Raíces', 'Hipérbolas irregulares y agrupadas cerca de árboles, sin continuidad entre líneas.', 'No se clasifica automáticamente: revisar contexto'),
    ('Ecos múltiples y falsos fondos', 'Repeticiones del mismo reflector bajo un objeto fuerte o bajo el terreno. En GPR aéreo la señal rebota entre la antena y el terreno: todo reflector se repite, más débil, a Δz ≈ h/√ε más abajo (≈ 0,6 m con el dron a 1,8 m y ε = 9). No corresponden a objetos distintos.', 'Se descartan: la profundidad se toma en el primer arribo (techo); la reverberación se mide sin la banda del eco múltiple'),
    ('Objeto sobre el terreno (aéreo o lateral)', 'Poste, muro, cerco, árbol, caseta o tubería aérea dentro del haz: hipérbola cuya curvatura corresponde a toda su distancia recorrida en el aire, más abierta que la de un objeto enterrado que llega al mismo tiempo. Un muro al que el dron se acerca da un reflector recto que sube hacia el muro con pendiente ≈ 1/√ε.', 'Curvatura de aire (q ≈ 1): clase «objeto sobre el terreno»; se penaliza la confianza'),
    ('Cambio de material o de superficie', 'Cambio de amplitud o de carácter de la reflexión sin forma hiperbólica definida (cambio de pavimento a tierra, humedad, compactación).', 'Clase «No determinado»'),
]

def anexo_patrones(D, res, F):
    if res['cfg'].get('sin_tipo'): return
    D.H('ANEXO – PATRONES DE INTERPRETACIÓN GPR')
    D.P('Cada anomalía GPR se clasifica con un tipo probable a partir de su firma en el radargrama: reverberación bajo el vértice, ancho de la hipérbola, polaridad del pulso respecto de la reflexión del terreno, coherencia lateral del entorno, anomalías vecinas y curvatura de la hipérbola respecto de su tiempo de llegada (distingue un objeto enterrado de uno sobre el terreno, porque la refracción en el suelo hace que un objeto enterrado se vea mucho más cerca de la antena). A estos indicadores se suman la respuesta magnética y la pertenencia a una cañería detectada (hipérbolas alineadas en distintas líneas, a la misma profundidad o con pendiente continua). La tabla resume los patrones de referencia y la figura muestra un ejemplo real de este levantamiento para cada tipo encontrado.')
    D.TABLE(['PATRÓN', 'FIRMA EN EL RADARGRAMA', 'CRITERIO DE CLASIFICACIÓN'], [list(p) for p in PATRONES], [2200, 4700, 2400], 'Patrones de interpretación GPR', sz=15)
    if F.get('patrones'): D.FIG(F['patrones'], 'Ejemplos de este levantamiento por tipo probable (radargrama procesado, ±3 m del vértice; triángulo rojo = vértice). En cada panel: reverberación relativa, ancho de la hipérbola y polaridad respecto del terreno.')
    ref = res.get('clasif_ref') or {}
    if ref:
        txt = 'La referencia de metal se calibró con ' + ref['fuente'] + '.' if 'confirmadas' in ref.get('fuente', '') else (
              'En este levantamiento la polaridad del pulso no fue concluyente en las anomalías metálicas confirmadas por el magnetómetro, por lo que no se usó para identificar vacíos ni tuberías no metálicas.' if 'no concluyente' in ref.get('fuente', '') else
              'Sin anomalías metálicas confirmadas por magnetómetro, la polaridad se comparó con la de la reflexión del terreno.')
        D.P(txt + ' En GPR aerotransportado la antena está a 1,5–2 m del suelo y la fase y la reverberación son menos estables que en GPR de superficie; la clasificación es una interpretación probable que debe confirmarse con calicatas.')

# términos del glosario de la plantilla que solo aplican a un sensor (por inicio del texto)
GLOS_GPR = ('Anomalía: Señal detectada en los registros GPR', 'GPR (Ground', 'GPR Aerotransportado', 'Hipérbola', 'PRISM2', 'Radargrama',
            'Zond Aero LF', 'Antena 75', 'Corte de profundidad', 'Zona ciega', 'Zona de coincidencia')
GLOS_MAG = ('Aero-magnetometría', 'Anomalía Magnética', 'Campo Magnético Terrestre', 'Dipolo Magnético', 'Ferromagnetismo', 'GeoHammer',
            'Magnetómetro', 'MagDrone Sensys R1', 'Objetivo Magnético', 'Polo Negativo', 'Polo Positivo', 'Señal analítica', 'Zona de coincidencia')

def filtrar_glosario(body, modo):
    """Quita del glosario los términos del sensor que no se usó. Las entradas son un párrafo 'Término: definición'
    o dos párrafos (término en negrita + definición)."""
    if modo == 'mixto': return
    quitar = GLOS_MAG if modo == 'gpr' else GLOS_GPR
    E = list(body); i0 = next((i for i, el in enumerate(E) if ''.join(el.itertext()).strip() == 'GLOSARIO'), None)
    if i0 is None: return
    i = i0 + 1; fuera = []
    while i < len(E) and E[i].tag == f'{{{W}}}p':
        t = ''.join(E[i].itertext()).strip()
        if not t:
            if i > i0 + 2: break
            i += 1; continue
        dos = ':' not in t[:60] and i + 1 < len(E) and ''.join(E[i + 1].itertext()).strip() != ''
        if t.startswith(quitar): fuera += [E[i]] + ([E[i + 1]] if dos else [])
        i += 2 if dos else 1
    for el in fuera: body.remove(el)
    if modo == 'mag':  # el dron del glosario transporta los sensores, no solo el georradar
        for t in body.iter(f'{{{W}}}t'):
            if t.text and 'transportar el georradar' in t.text: t.text = t.text.replace('transportar el georradar', 'transportar los sensores')
            if t.text and 'registros GPR' in t.text and 'según el procesamiento' in t.text: t.text = t.text.replace('el procesamiento de los registros GPR', 'el método de estimación (ajuste de dipolo)')

def build(res, F, out_path, pages=None, contenido=None, glosario=None):
    cfg = res['cfg']; pj = cfg['proyecto']
    work = tempfile.mkdtemp(prefix='trqi_doc_')
    with zipfile.ZipFile(TPL) as z: z.extractall(work)
    D = Doc(work); (contenido or content)(D, res, F)
    fechas = sorted({f['fecha'] for f in res['FD']}, key=lambda s: s[6:] + s[3:5] + s[:2])
    docp = f'{work}/word/document.xml'; root = etree.fromstring(open(docp, 'rb').read()); body = root.find('w:body', NS); E = list(body)
    q = lambda t: f'{{{W}}}{t}'
    def settexts(el, mp):
        ts = list(el.iter(q('t')))
        for j, v in mp.items():
            if j < len(ts): ts[j].text = v
    settexts(E[11], {0: pj['titulo']})
    settexts(E[12], {0: pj['subtitulo'] if pj.get('subtitulo') else f"{pj['sector']}, {pj['ciudad']} – Campaña{'s' if len(fechas)>1 else ''} {' y '.join(fechas)}"})
    settexts(E[13], {0: f"Personal en terreno: {pj['personal']}" if pj.get('personal') else ''})
    fi = pj.get('fecha_informe') or __import__('datetime').date.today().strftime('%d-%m-%Y')
    settexts(E[18], {7: pj.get('version', '1'), 9: pj.get('elaborado') or '–', 10: pj.get('cargo') or '–', 11: fi, 13: pj.get('revisado') or '–', 14: pj.get('cargo_revisado') or '–', 15: '–',
                     17: pj.get('aprobado') or '–', 18: '', 19: pj.get('cargo_aprobado') or '–', 20: '–', 21: ''})
    settexts(E[20], {4: pj.get('revision', '0'), 5: fi, 6: pj.get('revision_desc') or 'Emisión inicial'})
    sect = body[-1]
    frag = etree.fromstring(f'<root {NSDECL}>{"".join(D.B)}</root>'.encode())
    for el in list(frag): sect.addprevious(el)
    # índice
    sdt = E[22]; sc = sdt.find('w:sdtContent', NS); ps = sc.findall('w:p', NS)
    glos = ps[1]
    for p_ in ps[1:]: sc.remove(p_)
    entries = [(0, 'GLOSARIO', None)] + D.heads; num = [0, 0, 0]; toc = ''
    gl_anchor = None
    for el in E:
        b = el.find('.//w:bookmarkStart', NS)
        if b is not None and 'GLOSARIO' in ''.join(el.itertext()): gl_anchor = b.get(q('name')); break
    for k, (lvl, t, name) in enumerate(entries):
        name = name or gl_anchor or '_Toc0'
        num[lvl] += 1
        for j in range(lvl + 1, 3): num[j] = 0
        label = '.'.join(str(n) for n in num[:lvl + 1]) + ('.' if lvl == 0 else '')
        pg = str((pages or {}).get(t, ''))
        sty = 'TDC1' if lvl == 0 else 'TDC2'; ind = 220 * lvl
        first = '<w:r><w:fldChar w:fldCharType="begin"/><w:instrText xml:space="preserve"> TOC \\o "1-3" \\h \\z \\u </w:instrText><w:fldChar w:fldCharType="separate"/></w:r>' if k == 0 else ''
        last = '<w:r><w:fldChar w:fldCharType="end"/></w:r>' if k == len(entries) - 1 else ''
        toc += (f'<w:p><w:pPr><w:pStyle w:val="{sty}"/><w:tabs><w:tab w:val="left" w:pos="{ind+700}"/><w:tab w:val="right" w:leader="dot" w:pos="9900"/></w:tabs><w:spacing w:after="40"/><w:ind w:left="{ind}"/></w:pPr>{first}'
                f'<w:hyperlink w:anchor="{name}" w:history="1">{D.run(label, sz=20)}<w:r><w:tab/></w:r>{D.run(t, sz=20)}<w:r><w:tab/></w:r>'
                f'<w:r><w:fldChar w:fldCharType="begin"/><w:instrText xml:space="preserve"> PAGEREF {name} \\h </w:instrText><w:fldChar w:fldCharType="separate"/></w:r>{D.run(pg, sz=20)}<w:r><w:fldChar w:fldCharType="end"/></w:r></w:hyperlink>{last}</w:p>')
    for el in list(etree.fromstring(f'<root {NSDECL}>{toc}</root>'.encode())): sc.append(el)
    if glosario:   # glosario propio (informe de cliente): reemplaza los términos de la plantilla, conserva el título y el salto final
        i0 = next(i for i, el in enumerate(E) if ''.join(el.itertext()).strip() == 'GLOSARIO')
        for el in E[i0 + 1:-3]: body.remove(el)
        ant = E[i0]
        for t, d in glosario:
            el = etree.fromstring(f'<root {NSDECL}><w:p><w:pPr><w:pStyle w:val="Prrafodelista"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="21"/></w:numPr><w:spacing w:after="100" w:line="264" w:lineRule="auto"/><w:jc w:val="both"/></w:pPr>{D.run(t + ": ", b=True)}{D.run(d)}</w:p></root>'.encode())[0]
            ant.addnext(el); ant = el
    else: filtrar_glosario(body, res.get('modo', 'mixto'))
    open(docp, 'wb').write(etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True))
    open(D.rels_p, 'w', encoding='utf8').write(D.rels)
    ct = open(f'{work}/[Content_Types].xml', encoding='utf8').read()
    for ext, mt in (('png', 'image/png'), ('jpg', 'image/jpeg'), ('jpeg', 'image/jpeg')):
        if f'Extension="{ext}"' not in ct: ct = ct.replace('<Default ', f'<Default Extension="{ext}" ContentType="{mt}"/><Default ', 1)
    open(f'{work}/[Content_Types].xml', 'w', encoding='utf8').write(ct)
    h = open(f'{work}/word/header1.xml', encoding='utf8').read()
    h = h.replace('>INFORME TÉCNICO GPR Y MAGNETÓMETRO<', f">{escape(pj['encabezado'])}<").replace('>IT-01 V.<', f">{escape(pj['codigo'])}<").replace('>1<', '><').replace('> Rev.0<', '><')
    open(f'{work}/word/header1.xml', 'w', encoding='utf8').write(h)
    if os.path.exists(out_path): os.remove(out_path)
    with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as z:
        for dp, dn, fn in os.walk(work):
            for f in fn:
                full = os.path.join(dp, f); z.write(full, os.path.relpath(full, work))
    shutil.rmtree(work, ignore_errors=True)
    return out_path, [(l, t) for l, t, _ in entries]

def soffice():
    for c in ['soffice', 'libreoffice', r'C:\Program Files\LibreOffice\program\soffice.exe', '/Applications/LibreOffice.app/Contents/MacOS/soffice']:
        p = shutil.which(c) or (c if os.path.exists(c) else None)
        if p: return p
    return None

def toc_pages(docx, entries):
    exe = soffice()
    if not exe: return None
    d = tempfile.mkdtemp()
    try:
        subprocess.run([exe, '--headless', '--convert-to', 'pdf', '--outdir', d, docx], capture_output=True, timeout=600)
        pdf = glob.glob(os.path.join(d, '*.pdf'))[0]
        n = int(re.search(r'Pages:\s+(\d+)', subprocess.run(['pdfinfo', pdf], capture_output=True, text=True).stdout).group(1))
        txt = [subprocess.run(['pdftotext', '-f', str(i), '-l', str(i), pdf, '-'], capture_output=True, text=True).stdout for i in range(1, n + 1)]
    except Exception:
        return None
    pages = {}; num = [0, 0, 0]
    for lvl, t in entries:
        num[lvl] += 1
        for j in range(lvl + 1, 3): num[j] = 0
        lab = '.'.join(str(x) for x in num[:lvl + 1])
        pat = re.compile(r'^\s*' + re.escape(lab) + r'\.?\s*' + re.escape(t[:15]), re.M | re.I)
        for i, tx in enumerate(txt[2:], 3):
            if pat.search(tx): pages[t] = i; break
        else:  # número y título separados al extraer el texto
            for i, tx in enumerate(txt[2:], 3):
                if any(' '.join(l.split()).upper() == ' '.join(t.split()).upper() for l in tx.split('\n')): pages[t] = i; break
    shutil.rmtree(d, ignore_errors=True); return pages

def make(res, F, out_path):
    p, entries = build(res, F, out_path)
    pages = toc_pages(p, entries)
    if pages: build(res, F, out_path, pages)
    return out_path
