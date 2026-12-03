from functools import wraps
import logging
from logging.handlers import RotatingFileHandler
from threading import RLock
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import HTTPException

file_operation_lock = RLock()


class ReadableFormatter(logging.Formatter):
    """Stesso messaggio nel terminale e nel file, con orario e livello leggibili."""
    LEVELS = {'WARNING': 'ATTENZIONE', 'ERROR': 'ERRORE', 'CRITICAL': 'CRITICO', 'DEBUG': 'DETTAGLIO'}

    def __init__(self, timezone):
        super().__init__()
        self.timezone = ZoneInfo(timezone)

    def format(self, record):
        stamp = datetime.fromtimestamp(record.created, self.timezone).strftime('%d/%m/%Y %H:%M:%S')
        level = self.LEVELS.get(record.levelname, record.levelname)
        text = record.getMessage().replace('\r', '\\r').replace('\n', '\\n')
        message = f'{stamp} | {level} | {text}'
        # Il messaggio resta comprensibile; la traccia aiuta a diagnosticare errori reali.
        if record.exc_info:
            message += '\n' + self.formatException(record.exc_info)
        return message


def configure_logging():
    from backend.config import cfg

    application = logging.getLogger('backend')
    if any(getattr(handler, '_storage_optimizer', False) for handler in application.handlers):
        return
    formatter = ReadableFormatter(cfg.SCAN_TIMEZONE)
    file_handler = RotatingFileHandler(cfg.LOG_DIR / 'backend.log', maxBytes=5 * 1024 ** 2,
                                      backupCount=3, encoding='utf-8')
    for handler in (logging.StreamHandler(), file_handler):
        handler.setFormatter(formatter)
        handler._storage_optimizer = True
        application.addHandler(handler)
    application.setLevel(logging.INFO)
    application.propagate = False
    # I controlli periodici del frontend non sono operazioni dell'utente.
    logging.getLogger('uvicorn.access').setLevel(logging.WARNING)
    logging.getLogger('apscheduler').setLevel(logging.WARNING)


def serialized_file_operation(function):
    """Una richiesta occupata riceve subito 409, senza attendere tutta la scansione."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        if not file_operation_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail='Operazione in corso. Attendi il termine prima di riprovare.')
        try:
            return function(*args, **kwargs)
        finally:
            file_operation_lock.release()
    return wrapped


def serialized_background_operation(function):
    """I job interni possono aspettare, senza sovrapporsi alle operazioni utente."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        with file_operation_lock:
            return function(*args, **kwargs)
    return wrapped
