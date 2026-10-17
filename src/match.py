"""Road x flowline crossings and NBI -> crossing matching."""
import numpy as np
import pandas as pd
import geopandas as gpd
import shapely
from shapely.geometry import Point

from .nbi import norm_label, norm_nbr, route_prefixes

RDBD_MAIN = {'Single Roadbed', 'Left Roadbed', 'Right Roadbed',
             'Left Supplemental Main Lane', 'Right Supplemental Main Lane',
             'Left Managed Lane', 'Right Managed Lane',
             'Left Supplemental Managed Lane', 'Right Supplemental Managed Lane'}
RDBD_FRONTAGE = {'Left Frontage', 'Right Frontage',
                 'Left Supplemental Frontage', 'Right Supplemental Frontage'}
ROAD_COLS = ['RTE_NM', 'RTE_PRFX', 'RTE_NBR', 'RTE_SFX', 'RDBD_TYPE', 'MAP_LBL']


# ---- geometry helpers --------------------------------------------------------------------
def tangent(line, s, d=5.0):
    """Unit tangent (dx, dy) of line at station s."""
    a = line.interpolate(max(s - d, 0.0))
    b = line.interpolate(min(s + d, line.length))
    v = np.array([b.x - a.x, b.y - a.y])
    n = np.hypot(*v)
    return v / n if n > 0 else np.array([1.0, 0.0])


def bearing_deg(v):
    """Azimuth (deg clockwise from north) of a direction vector."""
    return float(np.degrees(np.arctan2(v[0], v[1])) % 360.0)


def _col(df, name):
    """Case-insensitive column lookup."""
    for c in df.columns:
        if c.lower() == name.lower():
            return c
    return None


# ---- roads ---------------------------------------------------------------------------------
def rdbd_class(rdbd):
    if rdbd in RDBD_MAIN:
        return 'main'
    if rdbd in RDBD_FRONTAGE:
        return 'frontage'
    return 'other'


def merge_roads(roads, S):
    """Drop excluded roadbeds; merge TxDOT segments into continuous lines per route+roadbed."""
    rd = roads['RDBD_TYPE'].astype('string').fillna('')
    excl = rd.str.startswith(tuple(S.RDBD_EXCLUDE))
    roads = roads[~excl].copy()
    print(f'  roads: {len(roads)} segments after dropping {int(excl.sum())} ramp/connector/etc')

    for c in ROAD_COLS:
        roads[c] = roads[c].astype('string').fillna('')
    rows = []
    for (nm, rdbd), grp in roads.groupby(['RTE_NM', 'RDBD_TYPE'], sort=False):
        merged = shapely.line_merge(shapely.union_all(grp.geometry.values))
        parts = shapely.get_parts(merged)
        first = grp.iloc[0]
        for p in parts:
            if p.geom_type == 'LineString' and p.length > 0:
                rows.append({**{c: first[c] for c in ROAD_COLS}, 'geom': p})
    out = gpd.GeoDataFrame(rows, geometry='geom', crs=roads.crs)
    out.insert(0, 'road_id', np.arange(len(out)))
    out['rdbd_class'] = out['RDBD_TYPE'].map(rdbd_class)
    out['rte_nbr_n'] = out['RTE_NBR'].map(norm_nbr)
    out['lbl_n'] = out['MAP_LBL'].map(norm_label)
    out['nm_n'] = out['RTE_NM'].map(norm_label)
    out['length_ft'] = out.geometry.length.round(1)
    print(f'  merged roads: {len(out)} lines')
    return out


# ---- flowlines -----------------------------------------------------------------------------
def prep_flowlines(flow, S):
    fcol = _col(flow, 'ftype')
    if fcol is not None:
        ft = pd.to_numeric(flow[fcol], errors='coerce')
        flow = flow[ft.isin(S.FTYPES_KEEP)].copy()
    nm = _col(flow, 'gnis_name')
    idc = _col(flow, 'nhdplusid') or _col(flow, 'permanent_identifier') or _col(flow, 'gid')
    out = gpd.GeoDataFrame({
        'fl_id': flow[idc].astype('string') if idc else pd.Series(np.arange(len(flow))).astype('string'),
        'gnis_name': flow[nm].astype('string').fillna('') if nm else '',
        'ftype': pd.to_numeric(flow[fcol], errors='coerce') if fcol else np.nan,
    }, geometry=flow.geometry.values, crs=flow.crs)
    out = out.explode(index_parts=False).reset_index(drop=True)
    out = out[out.geometry.geom_type == 'LineString']
    out.insert(0, 'fl_idx', np.arange(len(out)))
    print(f'  flowlines kept: {len(out)} parts')
    return out


# ---- crossings -----------------------------------------------------------------------------
def find_crossings(roads_m, flow):
    """Every road x flowline intersection point, with bearings and crossing angle."""
    pairs = gpd.sjoin(roads_m[['road_id', 'geom']], flow[['fl_idx', 'geometry']].rename_geometry('geom'),
                      predicate='intersects', how='inner')
    rows = []
    for road_id, fl_idx in zip(pairs['road_id'].values, pairs['fl_idx'].values):
        r = roads_m.geometry.iloc[road_id]
        f = flow.geometry.iloc[fl_idx]
        inter = r.intersection(f)
        pts = [g if g.geom_type == 'Point' else g.representative_point()
               for g in shapely.get_parts(inter) if not g.is_empty]
        for p in pts:
            s_r = r.project(p)
            s_f = f.project(p)
            t_r = tangent(r, s_r)
            t_f = tangent(f, s_f)
            ang = float(np.degrees(np.arccos(min(1.0, abs(float(t_r @ t_f))))))
            rows.append({'road_id': int(road_id), 'fl_idx': int(fl_idx),
                         's_road': round(s_r, 2), 'road_brg': round(bearing_deg(t_r), 1),
                         'stream_brg': round(bearing_deg(t_f), 1),
                         'xing_angle': round(ang, 1), 'skew_est': round(90.0 - ang, 1),
                         'geom': p})
    x = gpd.GeoDataFrame(rows, geometry='geom', crs=roads_m.crs)
    x = x.drop_duplicates(subset=['road_id', 'fl_idx', 's_road']).reset_index(drop=True)
    x.insert(0, 'xing_id', np.arange(len(x)))
    x = x.merge(roads_m[['road_id', 'RTE_NM', 'RTE_PRFX', 'RTE_NBR', 'RDBD_TYPE', 'MAP_LBL',
                         'rdbd_class', 'rte_nbr_n', 'lbl_n', 'nm_n']], on='road_id', how='left')
    x = x.merge(flow[['fl_idx', 'fl_id', 'gnis_name', 'ftype']], on='fl_idx', how='left')
    print(f'  road x flowline crossings: {len(x)}')
    return x


# ---- matching ------------------------------------------------------------------------------
def _tier(n, x):
    """1 = route match, 2 = facility text match, 3 = distance only (None = not eligible)."""
    want = 'frontage' if n.svc_lvl_5c == '8' else 'main'
    rd_ok = x.rdbd_class == want
    if rd_ok:
        if n.fac_prfx and n.fac_prfx == x.RTE_PRFX and n.fac_nbr == x.rte_nbr_n:
            return 1
        if (x.RTE_PRFX in route_prefixes(n.rte_prfx_5b, n.svc_lvl_5c)
                and n.rte_nbr and n.rte_nbr == x.rte_nbr_n):
            return 1
        fac = norm_label(n.facility)
        if fac and (fac in (x.lbl_n, x.nm_n) or (len(fac) > 3 and (fac in x.lbl_n or x.lbl_n in fac)
                                                  and x.lbl_n)):
            return 2
    return 3


def _name_hit(feature, gnis):
    f = str(feature or '').upper()
    g = str(gnis or '').upper().split()
    return bool(g) and g[0] in f


def match(nbi, xings, flow, S):
    """Greedy one-to-one NBI -> crossing assignment, by (tier, stream-name hit, distance)."""
    buf = nbi[['nbi_id', 'geom']].copy()          # all crossings within the snap radius
    buf['geom'] = buf.geometry.buffer(S.SNAP_DIST_FT)
    cand = gpd.sjoin(buf, xings[['xing_id', 'geom']], predicate='intersects', how='inner')
    nb = nbi.set_index('nbi_id', drop=False)
    xi = xings.set_index('xing_id', drop=False)
    recs = []
    for nid, xid in zip(cand['nbi_id'].values, cand['xing_id'].values):
        n, x = nb.loc[nid], xi.loc[xid]
        if isinstance(n, pd.DataFrame):          # duplicate structure numbers
            n = n.iloc[0]
        d = n.geom.distance(x.geom)
        t = _tier(n, x)
        if t == 3 and d > S.SNAP_DIST_ONLY_FT:
            continue
        recs.append((t, not _name_hit(n.feature, x.gnis_name), d, nid, xid))
    recs.sort()

    by = {1: 'route', 2: 'text', 3: 'distance'}
    taken_n, taken_x, assign = set(), set(), []
    for t, no_name, d, nid, xid in recs:
        if nid in taken_n or xid in taken_x:
            continue
        taken_n.add(nid)
        taken_x.add(xid)
        assign.append({'xing_id': xid, 'nbi_id': nid, 'match_by': by[t],
                       'stream_name_hit': not no_name, 'snap_dist_ft': round(d, 1)})
    a = pd.DataFrame(assign, columns=['xing_id', 'nbi_id', 'match_by', 'stream_name_hit',
                                      'snap_dist_ft'])
    xings = xings.merge(a, on='xing_id', how='left')
    xings['source'] = np.where(xings['nbi_id'].notna(), 'road', '')

    # fallback: straight line from skew, placed on the nearest flowline
    unmatched = nbi[~nbi['nbi_id'].isin(taken_n)].copy()
    unmatched['reason'] = ('no road crossing or flowline within snap distance' if S.SKEW_FALLBACK
                           else 'no road crossing within snap distance')
    if S.SKEW_FALLBACK and len(unmatched):
        near = gpd.sjoin_nearest(unmatched[['nbi_id', 'geom']], flow[['fl_idx', 'geometry']]
                                 .rename_geometry('geom'), how='inner',
                                 max_distance=S.SNAP_DIST_FT, distance_col='dist')
        near = near.sort_values('dist').drop_duplicates('nbi_id')
        rows = []
        for nid, fl_idx, d in zip(near['nbi_id'], near['fl_idx'], near['dist']):
            n = nb.loc[nid]
            if isinstance(n, pd.DataFrame):
                n = n.iloc[0]
            f = flow.geometry.iloc[int(fl_idx)]
            s_f = f.project(n.geom)
            p = f.interpolate(s_f)
            sb = bearing_deg(tangent(f, s_f))
            skew = n.skew_deg if pd.notna(n.skew_deg) else 0.0
            frow = flow.iloc[int(fl_idx)]
            rows.append({'nbi_id': nid, 'fl_idx': int(fl_idx), 'fl_id': frow.fl_id,
                         'gnis_name': frow.gnis_name, 'ftype': frow.ftype,
                         'stream_brg': round(sb, 1),
                         'road_brg': round((sb + 90.0 - skew) % 360.0, 1),
                         'skew_est': skew, 'source': 'skew', 'match_by': 'skew',
                         'stream_name_hit': _name_hit(n.feature, frow.gnis_name),
                         'snap_dist_ft': round(d, 1), 'geom': p})
        if rows:
            sk = gpd.GeoDataFrame(rows, geometry='geom', crs=xings.crs)
            sk.insert(0, 'xing_id', np.arange(len(sk)) + int(xings['xing_id'].max() + 1
                                                             if len(xings) else 0))
            xings = pd.concat([xings, sk], ignore_index=True)
            unmatched = unmatched[~unmatched['nbi_id'].isin(sk['nbi_id'])]

    # NBI attributes onto matched crossings
    attrs = ['nbi_id', 'struct_class', 'facility', 'feature', 'length_ft', 'skew_deg',
             'n_main_spans', 'n_appr_spans', 'max_span_ft', 'deck_width_ft', 'parallel_101']
    xings = xings.merge(nbi[attrs].drop_duplicates('nbi_id'), on='nbi_id', how='left')
    xings['flags'] = _flags(xings)
    xings = gpd.GeoDataFrame(xings, geometry='geom', crs=nbi.crs)
    xings['has_nbi'] = xings['nbi_id'].notna()

    nm = xings['has_nbi']
    print(f'  NBI matched: {nm.sum()} of {len(nbi)} '
          f'({", ".join(f"{k}={v}" for k, v in xings.loc[nm, "match_by"].value_counts().items())}); '
          f'unmatched: {len(unmatched)}')
    print(f'  crossings without NBI (possible small culverts): {(~nm).sum()}')
    return xings, unmatched


def _flags(x):
    f = pd.Series('', index=x.index, dtype=object)
    m = x['nbi_id'].notna()
    f[m & (x['match_by'] == 'distance')] += 'DIST_ONLY;'
    f[m & (x['match_by'] == 'skew')] += 'SKEW_LINE;SKEW_SIGN_UNKNOWN;'
    f[m & ~x['stream_name_hit'].fillna(False).astype(bool)] += 'STREAM_NAME_MISS;'
    sk = pd.to_numeric(x['skew_deg'], errors='coerce')
    ok = m & (x['source'] == 'road') & sk.notna()
    f[ok & ((sk - x['skew_est']).abs() > 20)] += 'SKEW_DIFF>20;'

    # divided roadbeds: one side matched, the other side's crossing of the same stream not
    side = {'Left Roadbed': 'Right Roadbed', 'Right Roadbed': 'Left Roadbed'}
    for i in x.index[m & x['RDBD_TYPE'].isin(side)]:
        r = x.loc[i]
        twin = x[(x['RDBD_TYPE'] == side[r.RDBD_TYPE]) & (x['fl_idx'] == r.fl_idx)
                 & (x['RTE_PRFX'] == r.RTE_PRFX) & (x['rte_nbr_n'] == r.rte_nbr_n)]
        twin = twin[twin.geometry.distance(r.geom) < 300]
        if len(twin) and twin['nbi_id'].isna().all():
            f[i] += 'PAIR_UNMATCHED;'
    return f.str.rstrip(';')
