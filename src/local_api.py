"""Same-origin loopback boundary for both native clients and the local web UI."""
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        origin = request.headers.get('origin')
        if (request.url.hostname not in ('localhost', '127.0.0.1', '::1')
                or request.url.scheme != 'http'
                or (origin is not None and origin != f'{request.url.scheme}://{request.url.netloc}')
                or request.headers.get('sec-fetch-site') == 'cross-site'):
            return JSONResponse({'ok': False, 'message': 'Only the local app may access this endpoint.'}, status_code=403)
        response = await call_next(request)
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        if request.url.path.startswith(('/api/', '/identify', '/load-show')):
            response.headers['Cache-Control'] = 'no-store'
        return response
