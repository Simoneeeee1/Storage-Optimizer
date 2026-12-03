"""Avvio dell'app per utenti: un solo eseguibile, senza Python ne Node installati.

Avvia il backend solo su questo computer (127.0.0.1), apre l'interfaccia nel
browser e resta attivo finche la sua finestra rimane aperta.
"""
import functools
import multiprocessing
import sys
import threading
import time
import urllib.request
import webbrowser

URL = 'http://127.0.0.1:8000/'
# I messaggi devono comparire subito nella finestra, non a fine programma.
print = functools.partial(print, flush=True)


def already_running():
    try:
        with urllib.request.urlopen(URL + 'api/status', timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


def open_when_ready():
    for _ in range(120):
        if already_running():
            webbrowser.open(URL)
            return
        time.sleep(0.5)


def wait_before_closing():
    try:
        input('\nPremi Invio per chiudere questa finestra.')
    except EOFError:
        pass


def main():
    # La finestra "Scegli cartella" gira in un processo separato: e lo stesso eseguibile.
    if len(sys.argv) > 2 and sys.argv[1] == '--picker':
        sys.argv = [sys.argv[0], sys.argv[2]]
        from backend.picker import main as picker_main
        picker_main()
        return

    if already_running():
        print('Storage Optimizer e gia attivo: apro l\'interfaccia nel browser.')
        webbrowser.open(URL)
        return

    print('Storage Optimizer si sta avviando...')
    try:
        import uvicorn
        from backend.config import cfg
        from backend.main import app
    except Exception as exc:
        print(f'Errore durante l\'avvio: {exc}')
        wait_before_closing()
        sys.exit(1)

    print(f'Interfaccia: {URL}')
    print(f'Dati, log e backup: {cfg.DB_PATH.parent.parent}')
    print('Lascia aperta questa finestra mentre usi il programma: chiudendola, Storage Optimizer si arresta.\n')
    threading.Thread(target=open_when_ready, daemon=True).start()
    try:
        uvicorn.run(app, host='127.0.0.1', port=8000, log_level='warning')
    except SystemExit:
        # uvicorn esce cosi anche quando la porta 8000 e occupata.
        print('\nImpossibile avviare il programma: la porta 8000 potrebbe essere usata da un altro programma.')
        wait_before_closing()
        raise


if __name__ == '__main__':
    multiprocessing.freeze_support()
    main()
