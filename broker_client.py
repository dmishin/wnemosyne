"""Optional helper for apps that run under the hub. Copy this file next to your app.

    idle = IdleExit(600)                                    # exit after 10 idle minutes
    web.Application(middlewares=[idle.aiohttp_middleware])  # aiohttp
    app.wsgi_app = idle.wsgi(app.wsgi_app)                  # Flask and other WSGI apps
    with idle: ...                                          # long job: do not exit meanwhile
"""
import os
import threading
import time


def bind_address(default_port=8080):
    """(host, port) where the hub expects the app. default_port is for running without the hub."""
    return "127.0.0.1", int(os.environ.get("PORT", default_port))


class IdleExit:
    """Ends the process after timeout_s seconds without activity.

    It uses os._exit: no cleanup code runs, so save your data as you go.
    """

    def __init__(self, timeout_s):
        self.timeout_s = timeout_s
        self._lock = threading.Lock()
        self._last = time.monotonic()
        self._holds = 0
        threading.Thread(target=self._run, daemon=True).start()

    def touch(self):
        """Report activity."""
        self._last = time.monotonic()

    def hold(self):
        """Forbid exit until release() is called. Holds are counted."""
        with self._lock:
            self._holds += 1

    def release(self):
        with self._lock:
            self._holds -= 1
            self.touch()

    def __enter__(self):
        self.hold()
        return self

    def __exit__(self, *exc):
        self.release()

    def _run(self):
        while True:
            with self._lock:
                left = self._last + self.timeout_s - time.monotonic()
                if self._holds == 0 and left <= 0:
                    print(f"idle for {self.timeout_s} s, exiting", flush=True)
                    os._exit(0)
            time.sleep(min(max(left, 0.1), 1))

    # The app is held while a request is in progress, including SSE and WebSocket connections.

    @property
    def aiohttp_middleware(self):
        from aiohttp import web

        @web.middleware
        async def middleware(request, handler):
            with self:
                return await handler(request)
        return middleware

    def wsgi(self, app):
        def wrapped(environ, start_response):
            with self:
                body = app(environ, start_response)
                try:
                    yield from body
                finally:
                    if hasattr(body, "close"):
                        body.close()
        return wrapped
