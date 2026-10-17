"""NBI (NTAD) record prep: waterway filter, metric -> US ft, route/facility decode."""
import re

import numpy as np
import pandas as pd

M2FT = 3937.0 / 1200.0   # meters -> US survey feet

# Item 5B route signing prefix -> TxDOT RTE_PRFX candidates (5C = 6 business route in BIZ)
PRFX_MAIN = {
    '1': {'IH'},
    '2': {'US'},
    '3': {'SH', 'FM', 'RM', 'SL', 'SS', 'PR', 'RE', 'TL'},
    '4': {'CR'},
    '5': {'CS'},
}
PRFX_BIZ = {'1': {'BI'}, '2': {'BU'}, '3': {'BS'}}

# facility-carried text (Item 7) prefixes -> TxDOT RTE_PRFX
FAC_PRFX = {
    'IH': 'IH', 'I': 'IH', 'US': 'US', 'SH': 'SH', 'FM': 'FM', 'RM': 'RM', 'SL': 'SL',
    'LP': 'SL', 'LOOP': 'SL', 'SS': 'SS', 'SPUR': 'SS', 'SP': 'SS', 'PR': 'PR', 'RE': 'RE',
    'BI': 'BI', 'BU': 'BU', 'BS': 'BS', 'CR': 'CR', 'TL': 'TL',
}
_FAC_RE = re.compile(r'\b(' + '|'.join(sorted(FAC_PRFX, key=len, reverse=True))
                     + r')\s*-?\s*0*(\d+[A-Z]?)\b')


def norm_label(s):
    """'IH0035' / 'IH 35' / 'ih-35' -> 'IH35' for loose text comparison."""
    if s is None or (isinstance(s, float) and np.isnan(s)):
        return ''
    s = re.sub(r'[^A-Z0-9]', '', str(s).upper())
    return re.sub(r'(?<=[A-Z])0+(?=\d)', '', s)


def norm_nbr(s):
    """Route number without leading zeros: '00010' -> '10'."""
    if s is None or (isinstance(s, float) and np.isnan(s)):
        return ''
    return str(s).strip().upper().lstrip('0')


def parse_facility(fac):
    m = _FAC_RE.search(str(fac or '').upper())
    if not m:
        return '', ''
    return FAC_PRFX[m.group(1)], m.group(2).lstrip('0')


def _s(col):
    return col.astype('string').str.strip().fillna('')


def _ft(col):
    v = pd.to_numeric(col, errors='coerce') * M2FT
    return v.round(1)


def prep(nbi, S):
    """Filter to waterway structures carrying a route; return lean, ft-based frame."""
    n0 = len(nbi)
    svc = _s(nbi['SERVICE_UND_042B'])
    rec = _s(nbi['RECORD_TYPE_005A'])
    keep = svc.isin(S.SERVICE_UNDER) & (rec == S.RECORD_TYPE)
    nbi = nbi[keep].copy()
    print(f'  NBI in AOI: {n0}; waterway + on-route: {len(nbi)}')

    out = nbi[['geom']].copy()
    out['nbi_id'] = _s(nbi['STRUCTURE_NUMBER_008'])
    t43b = _s(nbi['STRUCTURE_TYPE_043B']).str.zfill(2)
    out['struct_class'] = np.where(t43b == '19', 'culvert', 'bridge')
    out['kind_043a'] = _s(nbi['STRUCTURE_KIND_043A'])
    out['type_043b'] = t43b
    out['facility'] = _s(nbi['FACILITY_CARRIED_007'])
    out['feature'] = _s(nbi['FEATURES_DESC_006A'])
    out['location'] = _s(nbi['LOCATION_009'])
    out['rte_prfx_5b'] = _s(nbi['ROUTE_PREFIX_005B'])
    out['svc_lvl_5c'] = _s(nbi['SERVICE_LEVEL_005C'])
    out['rte_nbr'] = nbi['ROUTE_NUMBER_005D'].map(norm_nbr)
    fac = out['facility'].map(parse_facility)
    out['fac_prfx'] = fac.str[0]
    out['fac_nbr'] = fac.str[1]
    out['service_042b'] = svc[keep]
    out['skew_deg'] = pd.to_numeric(nbi['DEGREES_SKEW_034'], errors='coerce')
    out['n_main_spans'] = pd.to_numeric(nbi['MAIN_UNIT_SPANS_045'], errors='coerce')
    out['n_appr_spans'] = pd.to_numeric(nbi['APPR_SPANS_046'], errors='coerce')
    out['max_span_ft'] = _ft(nbi['MAX_SPAN_LEN_MT_048'])
    out['length_ft'] = _ft(nbi['STRUCTURE_LEN_MT_049'])
    out['deck_width_ft'] = _ft(nbi['DECK_WIDTH_MT_052'])
    out['roadway_width_ft'] = _ft(nbi['ROADWAY_WIDTH_MT_051'])
    out['appr_width_ft'] = _ft(nbi['APPR_WIDTH_MT_032'])
    out['year_built'] = pd.to_numeric(nbi['YEAR_BUILT_027'], errors='coerce')
    out['year_recon'] = pd.to_numeric(nbi['YEAR_RECONSTRUCTED_106'], errors='coerce')
    out['parallel_101'] = _s(nbi['PARALLEL_STRUCTURE_101'])
    out['traffic_dir_102'] = _s(nbi['TRAFFIC_DIRECTION_102'])

    flags = pd.Series('', index=out.index)
    flags[out['length_ft'].isna() | (out['length_ft'] <= 0)] += 'NO_LENGTH;'
    flags[out['skew_deg'].isna()] += 'NO_SKEW;'
    out['flags'] = flags.str.rstrip(';')
    cols = [c for c in out.columns if c != 'geom'] + ['geom']
    out = out[cols].set_geometry('geom')
    print(f'  bridges: {(out.struct_class == "bridge").sum()}, '
          f'culverts: {(out.struct_class == "culvert").sum()}')
    return out


def route_prefixes(rte_prfx_5b, svc_lvl_5c):
    if svc_lvl_5c == '6':
        return PRFX_BIZ.get(rte_prfx_5b, set())
    return PRFX_MAIN.get(rte_prfx_5b, set())
