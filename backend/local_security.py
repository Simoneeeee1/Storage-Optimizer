"""Controlli comuni per un servizio pensato per il solo computer locale."""

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.datastructures import MutableHeaders

from backend.config import cfg


class LocalRequestGuard:
    """Blocca le pagine esterne prima che possano raggiungere le API.

    Il CORS protegge la lettura delle risposte, non l'esecuzione dei POST.
    I client da terminale senza Origin restano ammessi: il servizio non e
    un sistema multiutente e deve comunque ascoltare soltanto su loopback.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def secured_send(message):
            if message['type'] == 'http.response.start':
                headers = MutableHeaders(scope=message)
                # Le risposte contengono percorsi personali: niente copie nella cache HTTP.
                headers['Cache-Control'] = 'no-store'
                headers['X-Content-Type-Options'] = 'nosniff'
                headers['Referrer-Policy'] = 'no-referrer'
            await send(message)

        if scope['type'] == 'http':
            headers = Headers(scope=scope)
            origin = headers.get('origin')
            unsafe = scope['method'] not in ('GET', 'HEAD', 'OPTIONS')
            foreign_origin = origin is not None and origin not in cfg.ALLOWED_ORIGINS
            # Una pagina puo inviare un form anche senza leggere la risposta.
            foreign_form = unsafe and origin is None and headers.get('sec-fetch-site') in ('cross-site', 'same-site')
            if foreign_origin or foreign_form:
                response = JSONResponse({'detail': "Richiesta esterna bloccata. Usa l'interfaccia locale."}, status_code=403)
                await response(scope, receive, secured_send)
                return
        await self.app(scope, receive, secured_send)
