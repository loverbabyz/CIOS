"""Keep the local agent runner alive for the lifetime of a bound CIOS server."""
from django.core.management.commands.runserver import Command as DjangoRunServer

from cios.agent_runner import AgentRunner


class Command(DjangoRunServer):
    def inner_run(self, *args, **options):
        self.agent_runner = None
        try:
            return super().inner_run(*args, **options)
        finally:
            if self.agent_runner:
                self.agent_runner.close()

    def on_bind(self, server_port):
        super().on_bind(server_port)
        self.agent_runner = AgentRunner()
        self.agent_runner.start()
