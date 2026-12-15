"""Private PostgreSQL transport through the existing Compose API container."""
from contextlib import contextmanager
import socketserver
import subprocess
import tempfile
from threading import Thread

from offline.player_identity_development import PROJECT, compose_container, verify_compose

# This runs in the existing API container. The connection is raw PostgreSQL
# traffic only. No credentials or private evidence are passed as exec arguments.
RELAY = """
import os
import selectors
import socket
import sys

with socket.create_connection((sys.argv[1], 5432), timeout=5) as database:
    database.settimeout(None)
    with selectors.DefaultSelector() as events:
        events.register(0, selectors.EVENT_READ)
        events.register(database, selectors.EVENT_READ)
        while True:
            for event, _ in events.select():
                if event.fileobj == 0:
                    data = os.read(0, 65536)
                    if data:
                        database.sendall(data)
                    else:
                        events.unregister(0)
                        database.shutdown(socket.SHUT_WR)
                else:
                    data = database.recv(65536)
                    if not data:
                        sys.exit(0)
                    sys.stdout.buffer.write(data)
                    sys.stdout.buffer.flush()
"""


@contextmanager
def compose_transport(target):
    """Expose only a private, temporary Unix socket to the operator process."""
    verify_compose(target)
    project = target.get('compose_project', PROJECT)
    api = compose_container('api', project=project) if project != PROJECT else compose_container('api')

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            subprocess.run(
                ['docker', 'exec', '-i', api['Id'], 'python', '-c', RELAY, target['host']],
                stdin=self.request, stdout=self.request, stderr=subprocess.DEVNULL, check=False,
            )

    with tempfile.TemporaryDirectory(prefix='nfl-identity-') as directory:
        with socketserver.ThreadingUnixStreamServer(f'{directory}/.s.PGSQL.5432', Handler) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                yield {'host': directory, 'hostaddr': '', 'connect_timeout': 5}
            finally:
                server.shutdown()
                thread.join()
