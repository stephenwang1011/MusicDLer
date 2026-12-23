from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

root = Path(SPECPATH)
datas = [(str(root / 'assets' / 'musicdl.ico'), 'assets')]
datas += [(str(root / 'assets' / 'musicdl.png'), 'assets')]
datas += [(str(path), 'assets/ui') for path in (root / 'assets' / 'ui').glob('*.png')]
ssl_policy = Path(sys.base_prefix) / 'Lib' / 'codex-rejected-cas.pem'
if ssl_policy.is_file():
    datas.append((str(ssl_policy), '.'))
hiddenimports = collect_submodules('musicdl')
for package in ['musicdl', 'fake_useragent', 'pywidevine', 'curl_cffi']:
    datas += collect_data_files(package)
for distribution in ['musicdl', 'pywidevine']:
    datas += copy_metadata(distribution)
binaries = []
hiddenimports += ['Crypto', 'Cryptodome', 'orjson', 'brotli']
try:
    import av
    hiddenimports += collect_submodules('av')
    datas += collect_data_files('av')
    binaries += collect_dynamic_libs('av')
    av_root = Path(av.__file__).resolve().parent
    av_libs = av_root.parent / 'av.libs'
    if av_libs.is_dir():
        binaries += [(str(path), '.') for path in av_libs.iterdir() if path.is_file()]
except ImportError:
    pass

a = Analysis(
    [str(root / 'app.py')], pathex=[str(root)],
    binaries=binaries, datas=datas, hiddenimports=hiddenimports,
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    # Node.js serves upstream YouTube/TIDAL features outside our five sources.
    excludes=['nodejs_wheel', 'matplotlib', 'numpy', 'pandas', 'scipy', 'IPython', 'pytest', 'notebook', 'jupyter'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name='MusicDLer',
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=False, disable_windowed_traceback=False,
    icon=str(root / 'assets' / 'musicdl.ico'),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='MusicDLer-Portable-1.5.0')
