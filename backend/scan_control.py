class ScanCancelled(Exception):
    pass


def check_cancelled(should_cancel):
    if should_cancel and should_cancel():
        raise ScanCancelled('Scansione interrotta su richiesta.')
