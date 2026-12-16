// Vuelca un DWG a JSON con libredwg-web. Uso: node volcar_dwg.mjs archivo.dwg salida.json  (lo llama leer_stream.py)
// Agrega "cogo": bits crudos de los puntos COGO de Civil 3D (AECC_COGO_POINT), que la libreria no decodifica.
import fs from 'fs'; import path from 'path'; import { createRequire } from 'module'; import { pathToFileURL } from 'url';
const base = process.env.TRQI_NODE; const pk = path.join(base, 'node_modules/@mlightcad/libredwg-web');
const { LibreDwg, Dwg_File_Type } = await import(pathToFileURL(path.join(pk, 'dist/libredwg-web.js')));
const b = fs.readFileSync(process.argv[2]); const L = await LibreDwg.create(path.join(pk, 'wasm'));
const d = L.dwg_read_data(b.buffer.slice(b.byteOffset, b.byteOffset + b.length), Dwg_File_Type.DWG); const db = L.convert(d);
const w = L.wasmInstance || L, arr = r => r.data || r, cogo = [], n = L.dwg_get_num_objects(d); let crs = null;
for (let i = 0; i < n; i++) {
  const o = L.dwg_get_object(d, i), nm = L.dwg_object_get_dxfname(o);
  if (nm === 'AECC_COGO_POINT') { const h = arr(w.dwg_ptr_to_uint32_t_array(o, 34)); cogo.push(Buffer.from(arr(w.dwg_ptr_to_unsigned_char_array(h[28], h[0]))).toString('hex')); }
  if (nm === 'GEODATA') try { crs = L.dwg_dynapi_entity_value(L.dwg_object_to_object_tio(o), 'coord_system_def').data } catch (e) {}
}
fs.writeFileSync(process.argv[3], JSON.stringify({ entities: db.entities, layers: db.tables.LAYER.entries, insunits: db.header.INSUNITS, crs, cogo }, (k, v) => typeof v === 'bigint' ? v.toString() : v));
