"""Build the local municipality reference asset from DANE's open DIVIPOLA data.

python build_colombia_cities.py /tmp/co_geo_municipalities.json
Dataset: https://www.datos.gov.co/d/gdxc-w37w (CC BY-SA 4.0).
Only the generated data file is subject to that license, separately from the code.
"""
import hashlib
import json
from pathlib import Path
import sys


def build(path):
    raw = path.read_bytes()
    cities = [{
        'code': row['cod_mpio'], 'name': row['nom_mpio'],
        'department_code': row['cod_dpto'], 'department': row['dpto'],
        'latitude': float(row['latitud'].replace(',', '.')),
        'longitude': float(row['longitud'].replace(',', '.')),
    } for row in json.loads(raw)]
    output = {
        'source': 'DANE · DIVIPOLA, corte 30 diciembre 2024',
        'source_url': 'https://www.datos.gov.co/d/gdxc-w37w',
        'license': 'CC BY-SA 4.0', 'license_url': 'https://creativecommons.org/licenses/by-sa/4.0/',
        'source_sha256': hashlib.sha256(raw).hexdigest(),
        'adaptations': 'Campos seleccionados; coordenadas convertidas a números decimales.',
        'country': 'CO', 'view_box': [233, 198, 100, 60], 'cities': cities,
    }
    destination = Path(__file__).resolve().parents[1] / 'static/src/data/colombia_cities.json'
    destination.write_text(json.dumps(output, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(len(cities), 'municipalities', destination.stat().st_size, 'bytes')


if __name__ == '__main__':
    build(Path(sys.argv[1]))
