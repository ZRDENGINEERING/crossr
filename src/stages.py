"""Pipeline stages: each reads its inputs, writes its layers to the review GeoPackage."""
import os

import geopandas as gpd

from . import db, lines, match, nbi


# ---- helpers -------------------------------------------------------------------------------
def aoi(cfg):
    if cfg.path_aoi:
        g = gpd.read_file(cfg.path_aoi)
        if g.crs is None:
            raise SystemExit(f'AOI has no .prj: {cfg.path_aoi}')
        g = g.to_crs(cfg.proj_crs)
        src = cfg.path_aoi
    else:
        g = cfg.gdf_proj
        src = 'ZRD.shp project polygon'
    geom = g.geometry.union_all()
    print(f'  AOI: {src}  ({geom.area / 27878400:.1f} sq mi, EPSG:{cfg.proj_crs})')
    return geom


def write(gdf, cfg, layer):
    os.makedirs(os.path.dirname(cfg.path_gpkg), exist_ok=True)
    gdf.to_file(cfg.path_gpkg, layer=layer, driver='GPKG')
    print(f'  -> {layer}: {len(gdf)} features')


def read(cfg, layer):
    try:
        return gpd.read_file(cfg.path_gpkg, layer=layer)
    except Exception as e:
        raise SystemExit(f'Missing layer {layer!r} in {cfg.path_gpkg} - run the earlier stage '
                         f'first ({e})')


def _geom(gdf):
    return gdf.rename_geometry('geom') if gdf.geometry.name != 'geom' else gdf


# ---- stages --------------------------------------------------------------------------------
def run_select(cfg, S):
    print('\n[select] NBI waterway structures')
    a = aoi(cfg)
    raw = db.read_in_aoi(S.SRC_NBI, a, cfg.proj_crs, cfg.proj_crs)
    write(nbi.prep(raw, S), cfg, 'nbi_sel')


def run_crossings(cfg, S):
    print('\n[crossings] road x flowline, NBI matching')
    a = aoi(cfg)
    a_pad = a.buffer(S.AOI_PAD_FT)
    sel = _geom(read(cfg, 'nbi_sel'))
    roads = db.read_in_aoi(S.SRC_ROADS, a_pad, cfg.proj_crs, cfg.proj_crs,
                           columns=['id'] + match.ROAD_COLS)
    flow = gpd.pd.concat([db.read_in_aoi(src, a_pad, cfg.proj_crs, cfg.proj_crs)
                          for src in S.SRC_FLOW], ignore_index=True)
    flow = gpd.GeoDataFrame(flow, geometry='geom', crs=cfg.proj_crs)
    roads_m = match.merge_roads(roads, S)
    fl = match.prep_flowlines(flow, S)
    x = match.find_crossings(roads_m, fl)
    x, unmatched = match.match(sel, x, fl, S)
    write(roads_m, cfg, 'roads_merged')
    write(fl.rename_geometry('geom'), cfg, 'flowlines')
    write(x, cfg, 'crossings')
    write(unmatched, cfg, 'nbi_unmatched')


def run_lines(cfg, S):
    print('\n[lines] draft connection lines')
    x = _geom(read(cfg, 'crossings'))
    roads_m = _geom(read(cfg, 'roads_merged'))
    dem = lines.Dem(cfg.path_dem, cfg.proj_crs, S.DEM_ELEV_RANGE_FT)
    write(lines.run(x, roads_m, dem, S), cfg, 'conn_lines')
