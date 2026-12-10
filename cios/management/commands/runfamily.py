"""Serve the loopback family app and deliver consented private inbox reminders."""
from threading import Event, Thread

from django.conf import settings
from django.core.management.base import CommandError
from .runserver import Command as RunServer
from django.db import OperationalError, close_old_connections, connections

from cios_app.family.reminders import deliver_due


class Command(RunServer):
    help = "Run the local family web app with its five-second inbox dispatcher."

    def inner_run(self, *args, **options):
        if settings.ENTERPRISE or self.addr != "127.0.0.1":
            raise CommandError("家庭服务仅支持个人域的 127.0.0.1 地址。")
        self.stop_dispatch = Event()
        self.dispatcher = None
        try:
            super().inner_run(*args, **options)
        finally:
            self.stop_dispatch.set()
            if self.dispatcher:
                self.dispatcher.join()

    def on_bind(self, server_port):
        super().on_bind(server_port)
        self.dispatcher = Thread(target=self.dispatch, daemon=True, name="private-inbox")
        self.dispatcher.start()

    def dispatch(self):
        try:
            while not self.stop_dispatch.is_set():
                try:
                    close_old_connections()
                    deliver_due()
                except OperationalError:
                    self.stderr.write("私人提醒数据库暂不可用，五秒后重试。")
                if self.stop_dispatch.wait(5):
                    break
        finally:
            connections.close_all()
