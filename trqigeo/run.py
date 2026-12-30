"""Uso: python -m trqigeo.run <carpeta_datos> <carpeta_salida> [config.json]
Genera: informe .docx, DXF con anomalías y perfiles, PDF de anomalías, PDF de perfiles, CSV, CSV de replanteo GNSS, KML y figuras."""
import sys, os, json, pickle, zipfile, time
from . import pipeline, figs, outputs, report, qc, informe_campo

def safe(s): return ''.join(c if c.isalnum() or c in ' ._-' else '_' for c in s).strip().replace(' ', '_')

def main(entrada, salida, cfg=None, log=print, informe=True):
    t0 = time.time(); cfg = pipeline.load_config(cfg or {})
    try:
        res = pipeline.run(cfg, entrada, salida, log)
    except qc.SoloPruebas as e:
        # ningún vuelo de prospección: se entrega solo el control de calidad de los vuelos de prueba
        log('Sin líneas de prospección en ningún vuelo: no se genera informe; se entrega control de calidad.')
        P = qc.write(e.qcs, salida, log)
        z = os.path.join(salida, 'QC_vuelos_prueba.zip')
        with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as zf:
            for p in P: zf.write(p, os.path.relpath(p, salida))
        log(f'Listo en {time.time()-t0:.0f} s.')
        return dict(qc_txt=P[0], qc_json=P[1], qc_figs=P[2:], zip=z), dict(pruebas=e.qcs, FD=[])
    res['out'] = salida
    log('Generando figuras...'); F = figs.all_figs(res)
    pj = cfg['proyecto']; base = safe(pj.get('nombre_archivos') or pj['sector'])
    pie = f"Torque Ingeniería SpA – Innovación y Desarrollo · {pj['sector']} · WGS84 UTM {res['zone']}{res['hemi']} · cotas elipsoidales (m)"
    out = {}
    log('Escribiendo CSV, KML, DXF y PDF...')
    out['csv'] = outputs.csv(res, os.path.join(salida, f'Anomalias_{base}.csv'))
    out['replanteo'] = outputs.replanteo(res, os.path.join(salida, f'Replanteo_{base}.csv'), cfg.get('replanteo'))
    out['kml'] = outputs.kml(res, os.path.join(salida, f'Anomalias_{base}.kml'), f"Anomalías {dict(mag='magnetómetro', gpr='GPR', mixto='GPR / magnetómetro')[res['modo']]} – {pj['sector']}")
    out['dxf'] = outputs.dxf(res, os.path.join(salida, f"Anomalias{'_Perfiles' if res['modo'] != 'mag' else ''}_{base}.dxf"))
    out['pdf_anom'] = outputs.pdf_anomalias(res, os.path.join(salida, f'Anomalias_{base}.pdf'), F, pie)
    if any(f['tipo'] == 'gpr' for f in res['FD']): out['pdf_perf'] = outputs.pdf_perfiles(res, os.path.join(salida, f'Perfiles_GPR_{base}.pdf'), pie)
    if informe:
        log('Generando informe Word...'); out['docx'] = report.make(res, F, os.path.join(salida, f'Informe_Tecnico_{base}.docx'))
    if informe and cfg.get('campo') and any(f['tipo'] == 'gpr' for f in res['FD']):
        log('Generando informe de errores de campo...'); out['campo'] = informe_campo.make(res, F, os.path.join(salida, f'Informe_Errores_Campo_{base}.docx'))
    if out.get('campo') and os.path.exists(out['campo'][:-5] + '.pdf'): out['campo_pdf'] = out['campo'][:-5] + '.pdf'
    if informe and cfg.get('informe_cliente', True):
        log('Generando Informe Entrega Cliente...')
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cliente')); import informe_cliente as IC; IC.LOG.set(log)
        cfg.setdefault('_raiz', os.getcwd())
        LC = IC.generar_dron(res, F, os.path.join(salida, f'Informe_Entrega_Cliente_{base}.docx'), dict(out))
        out['cliente'] = LC[0]
        if len(LC) > 1: out['lamina'] = LC[1]
    # resumen liviano (JSON) para revisar o continuar el análisis
    import numpy as np
    def clean(d): return {k: (None if isinstance(v, float) and not np.isfinite(v) else v) for k, v in d.items()}
    json.dump(dict(vuelos=[dict(id=f['id'], tipo=f['tipo'], fecha=f['fecha'], hora=f['hora'], tag=f['tag'], mhz=f.get('mhz'), antena_estimada=f.get('antena_estimada', False), altura=f['agl'], lineas=f['nlin'], anomalias=f['nanom']) for f in res['FD']],
                   perimetro=res['POLY'].tolist(), epsg=res['epsg'], azimut=res['az'], gpr_conjuntas=[clean(g) for g in res['GJ']], mag_conjuntas=[clean(m) for m in res['MJ']], por_campana=[clean(x) for x in res['A']]),
              open(os.path.join(salida, 'resultado.json'), 'w', encoding='utf8'), ensure_ascii=False, indent=1, default=float)
    if res.get('pruebas'):
        log(f"{len(res['pruebas'])} vuelo(s) de prueba excluidos del informe:")
        P = qc.write(res['pruebas'], salida, log); out['qc_txt'], out['qc_json'] = P[0], P[1]
    z = os.path.join(salida, f'Entregables_{base}.zip')
    with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as zf:
        for p in out.values(): zf.write(p, os.path.basename(p))
        for f in os.listdir(os.path.join(salida, 'figuras')):
            if f.endswith('.png'): zf.write(os.path.join(salida, 'figuras', f), 'figuras/' + f)
    out['zip'] = z
    log(f'Listo en {time.time()-t0:.0f} s.'); return out, res

if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2: print(__doc__); sys.exit(1)
    cfg = json.load(open(a[2], encoding='utf8')) if len(a) > 2 else {}
    o, _ = main(a[0], a[1], cfg)
    for k, v in o.items(): print(k, v)

