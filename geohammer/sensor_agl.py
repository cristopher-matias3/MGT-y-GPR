"""
Altura real del magnetómetro sobre el terreno para GeoHammer.

El MagDrone R1 de TRQI cuelga 1,24 m bajo el radar altímetro, pero los scripts de
distancia/profundidad/peso de GeoHammer usan la columna de altitud AGL como si fuera
la altura del sensor: con el sensor a ~0,3 m del suelo, la profundidad sale negativa
y el script la deja en 0. Este script agrega la columna 'Sensor AGL' = AGL − desfase;
elíjala como "Altitude AGL column" en el script de profundidad/peso.

Validado en el campo de prueba UA (14-12-2026): con 'Sensor AGL', la distancia mínima
de GeoHammer da 0,15 y 0,32 m para objetos enterrados a ≈ 0,3 m (antes 0,00 m).
"""
import argparse

import numpy as np
import pandas as pd

try:  # disponible cuando el script corre dentro de GeoHammer
    from script_utils import read_input_csv
except ImportError:  # ejecución fuera de GeoHammer: detecta el separador
    import csv as _csv

    def read_input_csv(path):
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            head = f.readline()
        try:
            sep = _csv.Sniffer().sniff(head, delimiters=",;\t|").delimiter
        except _csv.Error:
            sep = ","
        return pd.read_csv(path, sep=sep), sep


def main():
    ap = argparse.ArgumentParser(description="Agrega la altura del sensor sobre el terreno (AGL − desfase).")
    ap.add_argument("file_path")
    ap.add_argument("--altitude-agl-column", default="Altitude AGL", help="Columna del radar altímetro")
    ap.add_argument("--sensor-offset", type=float, default=1.24,
                    help="Distancia vertical altímetro–sensor en metros (TRQI MagDrone R1: 1,24)")
    ap.add_argument("--output-column", default="Sensor AGL", help="Nombre de la columna nueva")
    ap.add_argument("--min-height", type=float, default=0.05,
                    help="Altura mínima del sensor (m): valores menores se recortan")
    args = ap.parse_args()

    df, sep = read_input_csv(args.file_path)
    if args.altitude_agl_column not in df.columns:
        raise SystemExit(f"Error: no existe la columna '{args.altitude_agl_column}'")

    agl = pd.to_numeric(df[args.altitude_agl_column], errors="coerce")
    h = (agl - args.sensor_offset).clip(lower=args.min_height)
    df[args.output_column] = h.round(3)

    en_vuelo = agl > args.sensor_offset + 0.1
    if en_vuelo.any():
        print(f"Altura del sensor en vuelo: mediana {np.nanmedian(h[en_vuelo]):.2f} m "
              f"(altímetro {np.nanmedian(agl[en_vuelo]):.2f} m − desfase {args.sensor_offset:.2f} m)")
        if np.nanmedian(h[en_vuelo]) < 0.5:
            print("Aviso: el sensor vuela a menos de 0,5 m del suelo; la gravilla y los fierros chicos "
                  "darán muchas anomalías pequeñas. Recomendado: sensor a ~1 m (altímetro ~2,2–2,4 m).")
    df.to_csv(args.file_path, index=False, sep=sep)
    print(f"Columna '{args.output_column}' agregada. Elíjala como 'Altitude AGL column' en el script de profundidad/peso.")


if __name__ == "__main__":
    main()
