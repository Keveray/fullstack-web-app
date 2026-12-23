import json
import os
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent
DB = os.environ.get('TASKS_DB', str(ROOT / 'tasks.sqlite3'))


def connect():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.create_function("casefold", 1, str.casefold, deterministic=True)
    return db


def init_db():
    with closing(connect()) as db, db:
        db.execute('''CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0 CHECK(completed IN (0,1)),
            created_at TEXT NOT NULL)''')


def task_json(row):
    return {**dict(row), 'completed': bool(row['completed'])}


def validate_title(value):
    if not isinstance(value, str):
        raise ValueError('Название задачи должно быть строкой')
    title = value.strip()
    if not 1 <= len(title) <= 200:
        raise ValueError('Название задачи должно содержать от 1 до 200 символов')
    return title


def validate_completed(value):
    if not isinstance(value, bool):
        raise ValueError('completed должен быть логическим значением')
    return value


def filters(params):
    q = params.get('q', [''])[0].strip()
    status = params.get('status', ['all'])[0]
    if status not in ('all', 'active', 'completed'):
        raise ValueError('status должен быть all, active или completed')
    clauses, values = [], []
    if q:
        clauses.append('instr(casefold(title), casefold(?)) > 0')
        values.append(q)
    if status != 'all':
        clauses.append('completed = ?')
        values.append(int(status == 'completed'))
    return (' WHERE ' + ' AND '.join(clauses) if clauses else ''), values


def positive_int(params, name, default, maximum=None):
    raw = params.get(name, [str(default)])[0]
    if not raw.isascii() or not raw.isdigit():
        raise ValueError(f'{name} должен быть положительным целым числом')
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f'{name} слишком большой') from None
    if value < 1 or (maximum is not None and value > maximum):
        raise ValueError(f'Некорректное значение {name}')
    return value


def list_tasks(db, params):
    where, values = filters(params)
    page = positive_int(params, 'page', 1)
    limit = positive_int(params, 'limit', 10, 50)
    db.execute('BEGIN')
    total = db.execute('SELECT COUNT(*) FROM tasks' + where, values).fetchone()[0]
    total_pages = (total + limit - 1) // limit
    rows = []
    if page <= total_pages:
        rows = db.execute('SELECT * FROM tasks' + where + ' ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?',
                          [*values, limit, (page - 1) * limit]).fetchall()
    return {'items': [task_json(row) for row in rows], 'page': page, 'limit': limit,
            'total': total, 'total_pages': total_pages}


def task_stats(db):
    row = db.execute('SELECT COUNT(*) AS total, COALESCE(SUM(completed), 0) AS completed FROM tasks').fetchone()
    total, completed = row['total'], row['completed']
    percent = (200 * completed + total) // (2 * total) if total else 0
    return {'total': total, 'completed': completed, 'active': total - completed, 'completion_percent': percent}


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, data):
        payload = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def body(self):
        try:
            length = int(self.headers.get('Content-Length', 0))
            if length < 0:
                raise ValueError('Некорректная длина запроса')
            data = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError):
            raise ValueError('Некорректный JSON') from None
        if not isinstance(data, dict):
            raise ValueError('Ожидается объект JSON')
        return data

    def serve_static(self, path):
        files = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}
        if path not in files:
            return self.respond(404, {'error': 'Не найдено'})
        name, content_type = files[path]
        content = (ROOT / 'static' / name).read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', content_type + '; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def handle_api(self, method):
        url = urlsplit(self.path)
        path = url.path
        if method == 'GET' and not path.startswith('/api/'):
            return self.serve_static(path)
        try:
            with closing(connect()) as db, db:
                if path == '/api/tasks/stats' and method == 'GET':
                    return self.respond(200, task_stats(db))
                if path == '/api/tasks':
                    if method == 'GET':
                        return self.respond(200, list_tasks(db, parse_qs(url.query, keep_blank_values=True)))
                    if method == 'POST':
                        data = self.body()
                        title = validate_title(data.get('title'))
                        completed = validate_completed(data.get('completed', False))
                        cur = db.execute('INSERT INTO tasks(title, completed, created_at) VALUES (?, ?, ?)',
                                         (title, completed, datetime.now(timezone.utc).isoformat()))
                        row = db.execute('SELECT * FROM tasks WHERE id = ?', (cur.lastrowid,)).fetchone()
                        db.commit()
                        return self.respond(201, task_json(row))
                parts = path.split('/')
                if len(parts) == 4 and parts[1:3] == ['api', 'tasks'] and parts[3].isascii() and parts[3].isdigit():
                    task_id = int(parts[3])
                    if task_id > 2**63 - 1:
                        return self.respond(404, {'error': 'Задача не найдена'})
                    if method in ('PUT', 'PATCH', 'DELETE'):
                        db.execute('BEGIN IMMEDIATE')
                    row = db.execute('SELECT * FROM tasks WHERE id = ?', (task_id,)).fetchone()
                    if row is None:
                        return self.respond(404, {'error': 'Задача не найдена'})
                    if method == 'GET':
                        return self.respond(200, task_json(row))
                    if method in ('PUT', 'PATCH'):
                        data = self.body()
                        title = validate_title(data['title']) if 'title' in data else row['title']
                        completed = validate_completed(data['completed']) if 'completed' in data else bool(row['completed'])
                        db.execute('UPDATE tasks SET title = ?, completed = ? WHERE id = ?', (title, completed, task_id))
                        row = db.execute('SELECT * FROM tasks WHERE id = ?', (task_id,)).fetchone()
                        db.commit()
                        return self.respond(200, task_json(row))
                    if method == 'DELETE':
                        db.execute('DELETE FROM tasks WHERE id = ?', (task_id,))
                        db.commit()
                        return self.respond(200, {'deleted': True})
                return self.respond(404, {'error': 'Не найдено'})
        except ValueError as exc:
            return self.respond(400, {'error': str(exc)})
        except sqlite3.Error as exc:
            self.log_error('Ошибка базы данных: %s', exc)
            return self.respond(500, {'error': 'Ошибка базы данных'})

    def do_GET(self): self.handle_api('GET')
    def do_POST(self): self.handle_api('POST')
    def do_PUT(self): self.handle_api('PUT')
    def do_PATCH(self): self.handle_api('PATCH')
    def do_DELETE(self): self.handle_api('DELETE')


if __name__ == '__main__':
    init_db()
    port = int(os.environ.get('PORT', '8000'))
    print(f'http://127.0.0.1:{port}', flush=True)
    ThreadingHTTPServer(('127.0.0.1', port), Handler).serve_forever()
