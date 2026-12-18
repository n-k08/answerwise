"""Small document store with identical MongoDB and SQLite behavior.

Each worker has its own connection; mutations use a process lock in the MVP.
Deploy with one application worker. No student files are served publicly.
"""
import json
import sqlite3
import threading
from datetime import datetime, timezone
from uuid import uuid4
from .config import settings


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self):
        self.lock = threading.RLock()
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.mongo = None
        self.supabase = None
        if settings.database_backend == 'supabase':
            if not settings.supabase_url or not settings.supabase_service_key.get_secret_value():
                raise ValueError('SUPABASE_URL and SUPABASE_SERVICE_KEY are required when DATABASE_BACKEND=supabase')
            from supabase import create_client
            self.supabase = create_client(settings.supabase_url, settings.supabase_service_key.get_secret_value())
        if settings.database_backend == 'mongodb':
            from pymongo import MongoClient
            self.mongo = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=5000)[settings.mongodb_database]
            self.mongo.command('ping')
            self.mongo.users.create_index('email', unique=True)
            self.mongo.sessions.create_index('token_hash', unique=True)
            for name in ('exams', 'sheets', 'corrections', 'logs', 'assets'):
                self.mongo[name].create_index('owner_id')
        elif settings.database_backend == 'sqlite':
            with self.connection() as db:
                db.execute('CREATE TABLE IF NOT EXISTS documents (collection TEXT, id TEXT, body TEXT, PRIMARY KEY(collection,id))')
        elif settings.database_backend != 'supabase':
            raise ValueError('DATABASE_BACKEND must be supabase, sqlite or mongodb')

    def connection(self):
        return sqlite3.connect(settings.data_dir / 'answerwise.sqlite3', timeout=30)

    def list(self, collection, **filters):
        if self.supabase is not None:
            response = self.supabase.table('documents').select('id,collection,body,created_at,updated_at').eq('collection', collection).execute()
            records = response.data or []
            documents = []
            for record in records:
                body = record.get('body') or {}
                if isinstance(body, str):
                    body = json.loads(body)
                documents.append({**body, 'id': record['id'], 'created_at': record.get('created_at', body.get('created_at')), 'updated_at': record.get('updated_at', body.get('updated_at'))})
            return [doc for doc in documents if all(doc.get(k) == v for k, v in filters.items())]
        if self.mongo is not None:
            return list(self.mongo[collection].find(filters, {'_id': 0}))
        with self.connection() as db:
            rows = [json.loads(row[0]) for row in db.execute('SELECT body FROM documents WHERE collection=?', (collection,))]
        return [r for r in rows if all(r.get(k) == v for k, v in filters.items())]

    def get(self, collection, id):
        return next(iter(self.list(collection, id=id)), None)

    def save(self, collection, document):
        with self.lock:
            doc = {**document}
            doc.setdefault('id', uuid4().hex)
            doc.setdefault('created_at', now())
            doc['updated_at'] = now()
            if self.supabase is not None:
                self.supabase.table('documents').upsert({'id': doc['id'], 'collection': collection, 'body': doc, 'created_at': doc['created_at'], 'updated_at': doc['updated_at']}, on_conflict='id').execute()
            elif self.mongo is not None:
                self.mongo[collection].replace_one({'id': doc['id']}, doc, upsert=True)
            else:
                with self.connection() as db:
                    db.execute('INSERT OR REPLACE INTO documents VALUES (?,?,?)', (collection, doc['id'], json.dumps(doc, allow_nan=False)))
            return doc

    def delete(self, collection, id):
        if self.supabase is not None:
            self.supabase.table('documents').delete().eq('collection', collection).eq('id', id).execute()
        elif self.mongo is not None:
            self.mongo[collection].delete_one({'id': id})
        else:
            with self.connection() as db:
                db.execute('DELETE FROM documents WHERE collection=? AND id=?', (collection, id))


store = Store()
