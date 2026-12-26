"""Convert Natural Earth 1:50m countries to a compact, offline SVG map asset.

Usage: python build_world_map.py /tmp/ne_50m_admin_0_countries.geojson
No runtime dependency or geocoding service is required by Odoo.
"""
import hashlib
import json
import math
from pathlib import Path
import sys


def simplify(points, tolerance=0.12):
    if len(points) <= 4:
        return points
    keep, stack = {0, len(points) - 1}, [(0, len(points) - 1)]
    while stack:
        start, end = stack.pop()
        ax, ay = points[start][:2]
        bx, by = points[end][:2]
        dx, dy = bx - ax, by - ay
        denominator = dx * dx + dy * dy
        distance, furthest = 0, start
        for index in range(start + 1, end):
            px, py = points[index][:2]
            t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / denominator)) if denominator else 0
            squared = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            if squared > distance:
                distance, furthest = squared, index
        if distance > tolerance * tolerance:
            keep.add(furthest)
            stack.extend([(start, furthest), (furthest, end)])
    result = [points[index] for index in sorted(keep)]
    return result if len(result) >= 4 else points


def project(lon, lat):
    return round((lon + 180) * 960 / 360, 2), round((90 - lat) * 480 / 180, 2)


def build(path):
    raw = path.read_bytes()
    features, countries = json.loads(raw)['features'], {}
    for feature in features:
        properties = feature['properties']
        code = properties['ISO_A2_EH']
        if len(code) != 2:
            code = '_' + properties['ADM0_A3']
        item = countries.setdefault(code, {'code': code, 'path': ''})
        if 'name' not in item or properties['ISO_A2'] == code:
            item.update({
                'name': properties.get('NAME_ES') or properties['NAME'],
                'cx': project(properties['LABEL_X'], properties['LABEL_Y'])[0],
                'cy': project(properties['LABEL_X'], properties['LABEL_Y'])[1],
            })
        polygons = feature['geometry']['coordinates']
        if feature['geometry']['type'] == 'Polygon':
            polygons = [polygons]
        for polygon in polygons:
            for ring in polygon:
                points = [project(*point[:2]) for point in simplify(ring)]
                if not all(math.isfinite(v) for point in points for v in point):
                    raise ValueError('Non-finite coordinates')
                item['path'] += 'M' + 'L'.join(f'{x:g},{y:g}' for x, y in points) + 'Z'
    output = {
        'source': 'Natural Earth 1:50m Admin 0 Countries', 'license': 'Public domain',
        'source_url': 'https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_50m_admin_0_countries.geojson',
        'source_sha256': hashlib.sha256(raw).hexdigest(),
        'width': 960, 'height': 480, 'countries': list(countries.values()),
    }
    destination = Path(__file__).resolve().parents[1] / 'static/src/data/world_map.json'
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(output, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(len(countries), 'areas;', destination.stat().st_size, 'bytes')


if __name__ == '__main__':
    build(Path(sys.argv[1]))
