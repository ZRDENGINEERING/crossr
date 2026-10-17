"""
update_crossr.py
================
Update Z:\\10 DEV\\crossr from a downloaded crossr.zip.

- Uses the newest crossr*.zip in DOWNLOADS (or ZIP_PATH if set)
- Copies only files that changed; every file it overwrites is backed up first to
  _backup\\<timestamp>\\ (so settings edited in main_crossr.py are never lost)
- Never deletes anything: files in the repo but not in the zip are just listed
- Skips .git, __pycache__, _backup and anything matching SKIP
"""
import filecmp
import fnmatch
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

# ========================================================================================
# SETTINGS
# ========================================================================================
TARGET = Path(r'Z:\10 DEV\crossr')
DOWNLOADS = Path.home() / 'Downloads'
ZIP_PATH = None                     # e.g. r'C:\Users\me\Downloads\crossr (3).zip'; None = newest
SKIP = ['.git', '__pycache__', '_backup', '*.pyc', '*.gpkg']
DRY_RUN = False                     # True: report what would change, copy nothing
# ========================================================================================


def find_zip():
    if ZIP_PATH:
        return Path(ZIP_PATH)
    zips = sorted(DOWNLOADS.glob('crossr*.zip'), key=lambda p: p.stat().st_mtime)
    if not zips:
        raise SystemExit(f'No crossr*.zip in {DOWNLOADS}')
    return zips[-1]


def skipped(rel):
    return any(fnmatch.fnmatch(part, pat) for part in rel.parts for pat in SKIP)


def source_root(tmp):
    """Zip may hold crossr\\... or the files directly."""
    kids = [p for p in tmp.iterdir() if not p.name.startswith('__MACOSX')]
    if len(kids) == 1 and kids[0].is_dir() and (kids[0] / 'main_crossr.py').exists():
        return kids[0]
    if (tmp / 'main_crossr.py').exists():
        return tmp
    raise SystemExit('Zip does not look like crossr (no main_crossr.py found)')


def main():
    zp = find_zip()
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup = TARGET / '_backup' / stamp
    print(f'zip:    {zp}  ({datetime.fromtimestamp(zp.stat().st_mtime):%Y-%m-%d %H:%M})')
    print(f'target: {TARGET}' + ('   [DRY RUN]' if DRY_RUN else ''))

    new, changed, same = [], [], 0
    with tempfile.TemporaryDirectory() as td:
        with zipfile.ZipFile(zp) as z:
            z.extractall(td)
        src = source_root(Path(td))
        files = [p for p in src.rglob('*') if p.is_file() and not skipped(p.relative_to(src))]
        for f in files:
            rel = f.relative_to(src)
            dst = TARGET / rel
            if dst.exists():
                if filecmp.cmp(f, dst, shallow=False):
                    same += 1
                    continue
                changed.append(rel)
                if not DRY_RUN:
                    (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(dst, backup / rel)
            else:
                new.append(rel)
            if not DRY_RUN:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)
        in_zip = {f.relative_to(src) for f in files}

    extra = [p.relative_to(TARGET) for p in TARGET.rglob('*')
             if p.is_file() and not skipped(p.relative_to(TARGET))
             and p.relative_to(TARGET) not in in_zip]

    for label, items in (('new', new), ('updated', changed), ('not in zip (left alone)', extra)):
        if items:
            print(f'\n{label}:')
            for r in sorted(items):
                print(f'  {r}')
    print(f'\nunchanged: {same}')
    if changed and not DRY_RUN:
        print(f'backup of overwritten files: {backup}')
    if Path('main_crossr.py') in changed:
        print('\n!! main_crossr.py was replaced - re-apply any settings you changed '
              f'(old copy: {backup / "main_crossr.py"})')


if __name__ == '__main__':
    main()
