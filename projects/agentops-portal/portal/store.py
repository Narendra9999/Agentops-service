"""Owner-scoped immutable revisions. Production uses dedicated Lakebase storage."""
from copy import deepcopy
import json
import os
from threading import Lock
import uuid


class MemoryStore:
    """Explicit local/test mode only; restart discards all records."""
    def __init__(self):
        self.rows = {}
        self.lock = Lock()

    def create(self, owner, archive):
        key = str(uuid.uuid4())
        with self.lock:
            self.rows[key] = {'owner': owner, 'archive': archive, 'revisions': []}
        return key

    def get(self, owner, key):
        with self.lock:
            row = self.rows.get(key)
            if not row or row['owner'] != owner:
                raise KeyError(key)
            return deepcopy(row)

    def save(self, owner, key, definition, expected):
        with self.lock:
            row = self.rows.get(key)
            if not row or row['owner'] != owner:
                raise KeyError(key)
            if len(row['revisions']) != expected:
                raise ValueError('Revision conflict; reload before saving')
            row['revisions'].append(deepcopy(definition))
            return len(row['revisions'])


class LakebaseStore:
    def __init__(self):
        import psycopg
        from psycopg_pool import ConnectionPool
        from databricks.sdk import WorkspaceClient
        workspace = WorkspaceClient()
        # Refresh OAuth on every new pooled connection; no persistent password.
        class OAuthConnection(psycopg.Connection):
            @classmethod
            def connect(cls, conninfo='', **kwargs):
                kwargs['password'] = workspace.postgres.generate_database_credential(
                    endpoint=os.environ['LAKEBASE_ENDPOINT']).token
                return super().connect(conninfo, **kwargs)
        self.pool = ConnectionPool(connection_class=OAuthConnection, conninfo='',
            kwargs={'host': os.environ['PGHOST'], 'user': os.environ['PGUSER'],
                    'dbname': os.environ['PGDATABASE'], 'sslmode': 'require', 'connect_timeout': 15},
            min_size=1, max_size=5, max_lifetime=2400, open=True)
        self.pool.wait(timeout=45)
        with self.pool.connection() as conn:
            conn.execute('CREATE SCHEMA IF NOT EXISTS agentops_portal')
            conn.execute('''CREATE TABLE IF NOT EXISTS agentops_portal.drafts (
                id uuid PRIMARY KEY, owner text NOT NULL, archive bytea NOT NULL,
                version integer NOT NULL DEFAULT 0, created_at timestamptz NOT NULL DEFAULT now())''')
            conn.execute('''CREATE TABLE IF NOT EXISTS agentops_portal.revisions (
                draft_id uuid REFERENCES agentops_portal.drafts(id), version integer NOT NULL,
                definition jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY(draft_id, version))''')

    def create(self, owner, archive):
        key = str(uuid.uuid4())
        with self.pool.connection() as conn:
            conn.execute('INSERT INTO agentops_portal.drafts(id, owner, archive) VALUES (%s,%s,%s)', (key, owner, archive))
        return key

    def get(self, owner, key):
        with self.pool.connection() as conn:
            row = conn.execute('SELECT archive FROM agentops_portal.drafts WHERE id=%s AND owner=%s', (key, owner)).fetchone()
            if row is None:
                raise KeyError(key)
            revisions = conn.execute('SELECT definition FROM agentops_portal.revisions WHERE draft_id=%s ORDER BY version', (key,)).fetchall()
            return {'archive': bytes(row[0]), 'revisions': [r[0] for r in revisions]}

    def save(self, owner, key, definition, expected):
        with self.pool.connection() as conn:
            row = conn.execute('SELECT version FROM agentops_portal.drafts WHERE id=%s AND owner=%s FOR UPDATE', (key, owner)).fetchone()
            if row is None:
                raise KeyError(key)
            if row[0] != expected:
                raise ValueError('Revision conflict; reload before saving')
            version = expected + 1
            conn.execute('INSERT INTO agentops_portal.revisions VALUES (%s,%s,%s,now())', (key, version, json.dumps(definition)))
            conn.execute('UPDATE agentops_portal.drafts SET version=%s WHERE id=%s', (version, key))
            return version
