# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Read and write a PostgreSQL marker through an HTTP workload."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path

import psycopg


class Probe(BaseHTTPRequestHandler):
    def handle_request(self, write=False):
        try:
            settings = {key: (Path('/postgres') / key).read_text().strip()
                        for key in ('host', 'port', 'user', 'password')}
            with psycopg.connect(**settings, dbname='probe', sslmode='require', connect_timeout=5) as connection:
                if self.path == '/healthz':
                    connection.execute('SELECT 1')
                    result = {'ready': True}
                elif write:
                    size = int(self.headers.get('Content-Length', '0'))
                    if not 0 < size <= 1024:
                        raise ValueError('Invalid request size')
                    marker = json.loads(self.rfile.read(size))['marker']
                    if not isinstance(marker, str) or not marker:
                        raise ValueError('Invalid marker')
                    connection.execute('CREATE TABLE IF NOT EXISTS datalab_probe (id integer PRIMARY KEY, marker text NOT NULL)')
                    connection.execute('INSERT INTO datalab_probe VALUES (1, %s) ON CONFLICT (id) DO UPDATE SET marker = EXCLUDED.marker',
                                       (marker,))
                    result = {'marker': marker}
                else:
                    result = {'marker': connection.execute('SELECT marker FROM datalab_probe WHERE id = 1').fetchone()[0]}
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())
        except (ValueError, KeyError):
            self.send_error(400)
        except psycopg.Error:
            self.send_error(503)

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request(write=True)

    def log_message(self, *_):
        pass


if __name__ == '__main__':
    HTTPServer(('0.0.0.0', 8080), Probe).serve_forever()
