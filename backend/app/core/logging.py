import json
import logging
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, Request, Response

logger = logging.getLogger('baotuo.http')


def install_request_log(app: FastAPI) -> None:
    if not logger.handlers:
        logger.addHandler(logging.StreamHandler())
    logger.setLevel(logging.INFO)
    logger.propagate = False

    @app.middleware('http')
    async def log_request(request: Request, call_next) -> Response:
        request_id = uuid4().hex
        start = monotonic()
        status = 500
        try:
            response = await call_next(request)
            response.headers['X-Request-ID'] = request_id
            if request.url.path.startswith(('/api/v1/auth/', '/api/v1/system/')):
                response.headers['Cache-Control'] = 'no-store'
            status = response.status_code
            return response
        finally:
            # Log the route template, never the URL, request body, credentials or query string.
            logger.info(json.dumps({'event': 'http_request', 'request_id': request_id,
                                    'method': request.method, 'status': status,
                                    'route': getattr(request.scope.get('route'), 'path', None),
                                    'duration_ms': round((monotonic() - start) * 1000, 2)}))
