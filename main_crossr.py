"""
main_crossr.py
==============
NBI bridges/culverts -> HEC-RAS SA/2D connections.

Run with F5; launch.json passes one command:
    select     NBI waterway structures in the AOI            -> nbi_sel
    crossings  road x flowline crossings, NBI matched to them -> roads_merged, crossings, nbi_unmatched
    lines      connection lines, opening width + 200 ft      -> conn_lines

Each stage reads the previous stage's layers from the review GeoPackage, so a stage can be
re-run on its own while tuning its settings.
"""
import os
import sys
from types import SimpleNamespace

# PostgreSQL's PROJ_LIB (machine-level) points at an older proj.db that breaks pyproj
if 'postgres' in os.environ.get('PROJ_LIB', '').lower():
    os.environ.pop('PROJ_LIB')

from src import stages
from src.cfg import CrossrCfg

# ========================================================================================
# SETTINGS
# ========================================================================================
# ---- project paths, relative to cfg.path_gis (blank = not used) ----
REL_PATHS = {
    'aoi':  r'\03 VECTOR\UTIL\AOI.shp',                 # blank -> cfg.gdf_proj (ZRD.shp)
    'dem':  r'\99 WKNG\04 RASTER\DEM_USGS_10FT.tif',
    'gpkg': r'\99 WKNG\crossr_review.gpkg',
}

# ---- source tables (db, schema, table, geometry column) ----
# connections use libpq env vars (PGHOST, PGPORT, PGUSER, PGPASSWORD)
SRC_NBI   = ('zrdgis', 'USA', 'NTAD_NBI', 'SHAPE')
SRC_ROADS = ('zrdgis', 'TX', 'TxDOT_Roadways', 'geom')
SRC_FLOW  = [('zrdhnh', 'NHDPLUS_H_1114', 'NHDFlowline', 'geom')]   # list: AOI may span VPUs

# ---- select ----
SERVICE_UNDER = {'5', '6', '7', '8', '9'}      # Item 42B: waterway crossings
RECORD_TYPE = '1'                              # Item 5A: route carried ON the structure

# ---- crossings / matching ----
FTYPES_KEEP = {460, 558, 336}                  # StreamRiver, ArtificialPath, CanalDitch
RDBD_EXCLUDE = ('Ramp', 'Connector', 'Grade Separated Connector', 'Turnaround', 'Other')
SNAP_DIST_FT = 500.0                           # route / name matches: NBI point -> crossing
SNAP_DIST_ONLY_FT = 200.0                      # distance-only matches (no route/name agreement)
SKEW_FALLBACK = True                           # no road match -> straight line from skew
AOI_PAD_FT = 3000.0                            # roads/flowlines pulled this far past the AOI

# ---- lines ----
CONN_EXTRA_FT = 200.0                          # connection = opening width + this, centered
                                               #   bridges: structure length (Item 49)
                                               #   culverts: barrels (45+46) x barrel span (48)
MIN_OPEN_FT = 20.0                             # opening when NBI has neither
CULVERT_LEN_RANGE_FT = (20.0, 100.0)           # flag culvert openings outside this width
STEP_FT = 10.0                                 # DEM sample spacing along lines (cell size)
DEM_ELEV_RANGE_FT = None                       # e.g. (300, 700): stop if DEM median is outside

# ========================================================================================
S = SimpleNamespace(**{k: v for k, v in globals().items() if k.isupper()})

COMMANDS = {
    'select': stages.run_select,
    'crossings': stages.run_crossings,
    'lines': stages.run_lines,
}

if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'select'
    if cmd not in COMMANDS:
        sys.exit(f'Unknown command {cmd!r}; use one of {list(COMMANDS)}')
    cfg = CrossrCfg(REL_PATHS)
    COMMANDS[cmd](cfg, S)
