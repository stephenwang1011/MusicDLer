from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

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

a = Analysis(
    [str(root / 'app.py')], pathex=[str(root)],
    binaries=binaries, datas=datas, hiddenimports=hiddenimports,
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    # Node.js and PyAV serve upstream YouTube/TIDAL features outside our five sources.
    excludes=['nodejs_wheel', 'av', 'matplotlib', 'numpy', 'pandas', 'scipy', 'IPython', 'pytest', 'notebook', 'jupyter'],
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
