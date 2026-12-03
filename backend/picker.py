import json
import subprocess
import sys
import threading
from pathlib import Path

_picker_lock = threading.Lock()


def choose_path(kind):
    if not _picker_lock.acquire(blocking=False):
        raise RuntimeError('Una finestra di selezione e gia aperta.')
    try:
        # Nell'app per utenti non c'e un interprete Python: l'eseguibile apre la finestra da solo.
        command = [sys.executable, '--picker', kind] if getattr(sys, 'frozen', False) else [sys.executable, '-m', 'backend.picker', kind]
        result = subprocess.run(command,
                                capture_output=True, text=True, encoding='utf-8', timeout=180,
                                cwd=Path(__file__).resolve().parent.parent,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            raise RuntimeError('Selezione non disponibile. Puoi incollare il percorso completo.')
        return json.loads(result.stdout)['path']
    finally:
        _picker_lock.release()


def main():
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    try:
        if sys.argv[1] == 'FOLDER':
            path = filedialog.askdirectory(parent=root, title='Seleziona la cartella da proteggere', mustexist=True)
        else:
            path = filedialog.askopenfilename(parent=root, title='Seleziona il file da proteggere')
        print(json.dumps({'path': path or None}))
    finally:
        root.destroy()


if __name__ == '__main__':
    main()
