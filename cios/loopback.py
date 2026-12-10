"""A short-lived loopback server for local demonstrations using Django's HTTP handling."""
from contextlib import contextmanager
from threading import Thread

from django.core.servers.basehttp import ThreadedWSGIServer, WSGIRequestHandler
from django.core.wsgi import get_wsgi_application


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def demo_server(*, background=False, application=None):
    app = application if application is not None else get_wsgi_application()
    with ThreadedWSGIServer(("127.0.0.1", 0), QuietHandler) as server:
        server.set_app(app)
        serving = Thread(target=server.serve_forever, daemon=True)
        serving.start()
        runner = None
        if background:
            from .agent_runner import AgentRunner
            runner = AgentRunner()
            runner.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            serving.join()
            if runner:
                runner.close()
