"""Draft SA/2D connection lines: structure length + CONN_EXTRA_FT along the road (or a skew
line), centered on the crossing; DEM sampled along each line for review elevations."""
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
from pyproj import CRS
from shapely.geometry import LineString
from shapely.ops import substring


class Dem:
    def __init__(self, path, proj_crs, elev_range=None):
        self.src = rasterio.open(path)
        dcrs = CRS.from_user_input(self.src.crs)
        if not dcrs.equals(CRS.from_epsg(int(proj_crs))):
            raise SystemExit(f'DEM CRS {dcrs.to_epsg() or dcrs.name} != project CRS {proj_crs}: '
                             f'{path}')
        self.nodata = self.src.nodata
        if elev_range:
            ov = self.src.overviews(1)
            f = ov[-1] if ov else max(1, int(max(self.src.shape) / 1000))
            a = self.src.read(1, out_shape=(max(1, self.src.height // f),
                                            max(1, self.src.width // f)), masked=True)
            med = float(np.ma.median(a))
            lo, hi = elev_range
            if not lo <= med <= hi:
                raise SystemExit(f'DEM median elevation {med:.1f} outside {elev_range} - '
                                 f'check vertical units (meters vs ft): {path}')
            print(f'  DEM median elevation {med:.1f} ft')

    def sample(self, xy):
        """Elevations at (x, y) points; nodata / off-raster -> nan."""
        out = np.full(len(xy), np.nan)
        for i, v in enumerate(self.src.sample(xy, masked=True)):
            if not np.ma.is_masked(v[0]):
                out[i] = float(v[0])
        return out


def build_line(dem, along, s0, s_lo, s_hi, open_len, S):
    """Connection = structure length + CONN_EXTRA_FT, centered on the crossing.

    along(s) -> (x, y) for station s; valid stations [s_lo, s_hi] (road ends).
    Returns end stations/reasons plus DEM elevations for review."""
    half = open_len / 2.0
    want = half + S.CONN_EXTRA_FT / 2.0
    s_a, s_b = max(s_lo, s0 - want), min(s_hi, s0 + want)
    r_a = 'road_end' if s0 - want < s_lo else 'fixed'
    r_b = 'road_end' if s0 + want > s_hi else 'fixed'

    st = np.arange(s_a, s_b, S.STEP_FT)
    st = np.unique(np.clip(np.concatenate([st, [s_a, s_b, s0 - half, s0 + half]]), s_a, s_b))
    z = dem.sample([along(s) for s in st])

    def win(lo, hi, fn):
        m = (st >= lo) & (st <= hi) & np.isfinite(z)
        return float(fn(z[m])) if m.any() else np.nan

    z_l = win(s_a, s0 - half, np.max)            # approach crest, each side of the opening
    z_r = win(s0 + half, s_b, np.max)
    z_open = win(s0 - half, s0 + half, np.min)
    return {'s_a': float(s_a), 's_b': float(s_b), 'end_a': r_a, 'end_b': r_b,
            'z_end_a': float(z[0]), 'z_end_b': float(z[-1]),
            'z_abut_a': z_l, 'z_abut_b': z_r, 'z_open_min': z_open,
            'open_len_ft': round(2 * half, 1)}


def opening(x, S):
    """Opening width along the road: culverts = barrels x barrel span (Items 45+46 x 48),
    bridges = structure length (Item 49). Falls back to Item 49, then MIN_OPEN_FT."""
    def pos(v):
        return pd.notna(v) and v > 0
    if x['struct_class'] == 'culvert':
        n = sum(v for v in (x['n_main_spans'], x['n_appr_spans']) if pos(v))
        if n > 0 and pos(x['max_span_ft']):
            return round(n * x['max_span_ft'], 1), 'barrels'
    if pos(x['length_ft']):
        return float(x['length_ft']), 'item_049'
    return S.MIN_OPEN_FT, 'default'


def run(xings, roads_m, dem, S):
    m = xings[xings['nbi_id'].notna()]
    roads = roads_m.set_index('road_id')
    rows = []
    for _, x in m.iterrows():
        open_len, open_src = opening(x, S)
        if x['source'] == 'road':
            r = roads.geometry.loc[int(x['road_id'])]
            along = lambda s, r=r: (lambda p: (p.x, p.y))(r.interpolate(s))
            res = build_line(dem, along, float(x['s_road']), 0.0, r.length, open_len, S)
            geom = substring(r, res['s_a'], res['s_b'])
            s_center = float(x['s_road'])
        else:
            th = np.radians(x['road_brg'])
            u = np.array([np.sin(th), np.cos(th)])
            p0 = np.array([x['geom'].x, x['geom'].y])
            along = lambda s, p0=p0, u=u: tuple(p0 + s * u)
            res = build_line(dem, along, 0.0, -1e9, 1e9, open_len, S)
            geom = LineString([along(res['s_a']), along(res['s_b'])])
            s_center = 0.0
        rows.append({'nbi_id': x['nbi_id'], 'xing_id': int(x['xing_id']), 'struct_class': x['struct_class'],
                     'facility': x['facility'], 'feature': x['feature'], 'gnis_name': x['gnis_name'],
                     'RTE_NM': x.get('RTE_NM'), 'RDBD_TYPE': x.get('RDBD_TYPE'),
                     'source': x['source'], 'match_by': x['match_by'], 'snap_dist_ft': x['snap_dist_ft'],
                     'road_id': x.get('road_id'), 's_center': s_center,
                     'open_src': open_src, 'length_ft': round(geom.length, 1), **{k: (round(v, 2) if isinstance(v, float)
                                                               else v) for k, v in res.items()},
                     'xing_flags': x['flags'], 'geom': geom})
    cl = gpd.GeoDataFrame(rows, geometry='geom', crs=xings.crs)
    cl.insert(0, 'conn_id', np.arange(len(cl)))
    cl['flags'] = _flags(cl, xings, S)
    print(f'  connection lines: {len(cl)}  ends: '
          f'{pd.concat([cl.end_a, cl.end_b]).value_counts().to_dict()}')
    return cl


def _flags(cl, xings, S):
    f = pd.Series('', index=cl.index, dtype=object)
    f[(cl.end_a == 'road_end') | (cl.end_b == 'road_end')] += 'END_ROAD;'
    f[cl[['z_abut_a', 'z_abut_b', 'z_open_min']].isna().any(axis=1)] += 'NO_DEM;'
    lo, hi = S.CULVERT_LEN_RANGE_FT
    culv = cl.struct_class == 'culvert'
    f[culv & ((cl.open_len_ft < lo) | (cl.open_len_ft > hi))] += f'CULV_LEN_OUTSIDE_{lo:g}-{hi:g};'

    # other stream crossings on the same road inside this line's extent
    road_x = xings[xings['source'] != 'skew']
    n_other = []
    for _, c in cl.iterrows():
        if c['source'] != 'road':
            n_other.append(0)
            continue
        o = road_x[(road_x.road_id == c.road_id) & (road_x.xing_id != c.xing_id)
                   & (road_x.s_road > c.s_a) & (road_x.s_road < c.s_b)]
        n_other.append(len(o))
    cl['n_other_xings'] = n_other
    f[cl['n_other_xings'] > 0] += 'SPANS_OTHER_XING;'

    # connection lines crossing each other
    hits = gpd.sjoin(cl[['conn_id', 'geom']], cl[['conn_id', 'geom']], predicate='crosses')
    hits = hits[hits.conn_id_left != hits.conn_id_right]
    f[cl.conn_id.isin(hits.conn_id_left)] += 'CROSSES_CONN;'
    out = (f + cl['xing_flags'].fillna('').map(lambda s: s + ';' if s else '')).str.rstrip(';')
    cl.drop(columns='xing_flags', inplace=True)
    return out
