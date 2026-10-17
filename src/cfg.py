"""CrossrCfg: project config for crossr on top of zrdbase.ProjectCfg."""
from zrdbase.cfg import ProjectCfg


class CrossrCfg(ProjectCfg):
    def __init__(self, rel_paths, **kw):
        self._rel_paths = dict(rel_paths)
        super().__init__(**kw)

    def build_paths(self):
        """path_<name> = path_gis + relative path (blank stays blank)."""
        for name, rel in self._rel_paths.items():
            setattr(self, f'path_{name}', self.path_gis + rel if rel else '')
