# Costruzione dell'app per utenti: pyinstaller packaging/StorageOptimizer.spec
# Richiede l'interfaccia gia costruita in frontend/dist (npm run build).
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

root = os.path.abspath(os.path.join(SPECPATH, '..'))
dist = os.path.join(root, 'frontend', 'dist')
if not os.path.isfile(os.path.join(dist, 'index.html')):
    raise SystemExit('Manca frontend/dist: esegui prima "npm --prefix frontend run build".')

hidden = (collect_submodules('uvicorn') + collect_submodules('send2trash') + collect_submodules('backend')
          + ['tkinter', 'tkinter.filedialog'])
datas = [(dist, os.path.join('frontend', 'dist'))] + copy_metadata('apscheduler')
if sys.platform == 'win32':
    # Fusi orari IANA e ripristino dal cestino su Windows.
    hidden += ['winshell', 'win32com', 'win32com.client', 'pythoncom', 'pywintypes']
    datas += collect_data_files('tzdata')

a = Analysis(
    [os.path.join(SPECPATH, 'launcher.py')],
    pathex=[root],
    hiddenimports=hidden,
    datas=datas,
    excludes=['pytest', 'unittest.mock'],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name='StorageOptimizer',
    console=True,
    icon=os.path.join(root, 'frontend', 'public', 'storage-optimizer.ico'),
)
coll = COLLECT(exe, a.binaries, a.datas, name='StorageOptimizer')
