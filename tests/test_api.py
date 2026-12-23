import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer
from contextlib import closing
import app


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old_db = app.DB
        app.DB = str(Path(cls.tmp.name) / 'test.sqlite3')
        app.init_db()
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        cls.base = f'http://127.0.0.1:{cls.server.server_port}'
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()
        app.DB = cls.old_db; cls.tmp.cleanup()

    def setUp(self):
        with closing(app.connect()) as db, db:
            db.execute('DELETE FROM tasks')

    def request(self, path, method='GET', data=None):
        req = Request(self.base + path, method=method, data=None if data is None else json.dumps(data).encode(), headers={'Content-Type': 'application/json'})
        try:
            res = urlopen(req, timeout=5)
        except HTTPError as exc:
            res = exc
        with res:
            return res.status, json.load(res)

    def add(self, title, completed=False):
        code, data = self.request('/api/tasks', 'POST', {'title': title, 'completed': completed})
        self.assertEqual(code, 201)
        return data

    def tasks(self, **params):
        return self.request('/api/tasks?' + urlencode(params))

    def items(self, **params):
        code, data = self.tasks(**params)
        self.assertEqual(code, 200)
        return data['items']

    def assert_api_error(self, result, expected_status):
        code, data = result
        self.assertEqual(code, expected_status)
        self.assertEqual(set(data), {'error'})
        self.assertIsInstance(data['error'], str)
        self.assertTrue(data['error'])

    def test_crud_persistence_and_missing_task(self):
        task = self.add('  Новая задача  ')
        self.assertEqual(task['title'], 'Новая задача')
        self.assertIs(task['completed'], False)
        path = f"/api/tasks/{task['id']}"
        code, updated = self.request(path, 'PATCH', {'title': '  Новое название  ', 'completed': True})
        self.assertEqual(code, 200)
        self.assertEqual(updated, {**task, 'title': 'Новое название', 'completed': True})
        with closing(app.connect()) as db:
            row = db.execute('SELECT * FROM tasks WHERE id = ?', (task['id'],)).fetchone()
            self.assertEqual(app.task_json(row), updated)
        self.assertEqual(self.items(), [updated])
        self.assertEqual(self.request(path, 'DELETE'), (200, {'deleted': True}))
        self.assertEqual(self.items(), [])
        for method in ('GET', 'PATCH', 'DELETE'):
            self.assert_api_error(self.request(path, method, {'completed': False} if method == 'PATCH' else None), 404)

    def test_task_validation(self):
        task = self.add('  ' + 'Я' * 200 + '  ')
        self.assertEqual(len(task['title']), 200)
        path = f"/api/tasks/{task['id']}"
        invalid_payloads = [
            {'title': ''}, {'title': ' \t\n '}, {'title': 'Я' * 201},
            {'title': None}, {'title': 42},
            {'title': 'Задача', 'completed': 0}, {'title': 'Задача', 'completed': 1},
            {'title': 'Задача', 'completed': 'true'}, {'title': 'Задача', 'completed': None},
            [],
        ]
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                self.assert_api_error(self.request('/api/tasks', 'POST', payload), 400)
                self.assert_api_error(self.request(path, 'PATCH', payload), 400)
        self.assert_api_error(self.request('/api/tasks', 'POST', {}), 400)
        self.assertEqual(self.items(), [task])
        code, updated = self.request(path, 'PATCH', {'title': '  Я  '})
        self.assertEqual(code, 200)
        self.assertEqual(updated['title'], 'Я')
        self.assertIs(updated['completed'], False)
        self.assertEqual(self.request(path, 'PATCH', {'completed': True})[1]['title'], 'Я')

    def test_search_filter_and_reset(self):
        a = self.add('Подготовить отчёт')
        b = self.add('Проверить ОТЧЁТ', True)
        c = self.add('Купить хлеб')
        self.assertEqual([x['id'] for x in self.items(q='  ОТЧЁТ ', status='active')], [a['id']])
        self.assertEqual([x['id'] for x in self.items(q='отчёт')], [b['id'], a['id']])
        self.assertEqual([x['id'] for x in self.items(q='  ', status='all')], [c['id'], b['id'], a['id']])
        self.assertEqual(self.items(q="%' OR 1=1 --"), [])
        self.assertEqual(self.tasks(status='bad')[0], 400)
        self.assertEqual(self.tasks(status='')[0], 400)

    def test_sort_ties(self):
        a = self.add('A'); b = self.add('B'); c = self.add('C')
        with closing(app.connect()) as db, db:
            db.execute('UPDATE tasks SET created_at = ?', ('2026-01-01',))
            db.execute('UPDATE tasks SET created_at = ? WHERE id = ?', ('2026-02-01', a['id']))
        self.assertEqual([x['id'] for x in self.items()], [a['id'], c['id'], b['id']])


    def test_pagination(self):
        for i in range(23): self.add(f'Задача {i}', i % 2 == 0)
        for page, size in [(1, 10), (2, 10), (3, 3), (4, 0)]:
            code, result = self.tasks(page=page)
            self.assertEqual(code, 200)
            self.assertEqual((len(result['items']), result['page'], result['limit'], result['total'], result['total_pages']), (size, page, 10, 23, 3))
        code, result = self.tasks(q='ЗАДАЧА', status='active', page=2, limit=5)
        self.assertEqual((code, len(result['items']), result['total'], result['total_pages']), (200, 5, 11, 3))
        self.assertTrue(all(not t['completed'] for t in result['items']))
        self.assertEqual([x['title'] for x in result['items']], ['Задача 11', 'Задача 9', 'Задача 7', 'Задача 5', 'Задача 3'])
        for params in [dict(page=0), dict(page=-1), dict(page='1.5'), dict(page=''), dict(limit=0), dict(limit=51), dict(limit='x')]:
            self.assertEqual(self.tasks(**params)[0], 400)
        self.assertEqual(self.tasks(page=10**30)[1]['items'], [])

    def test_empty_and_delete_last_page(self):
        self.assertEqual(self.tasks()[1], {'items': [], 'page': 1, 'limit': 10, 'total': 0, 'total_pages': 0})
        a = self.add('A'); self.add('B')
        self.assertEqual(self.tasks(page=2, limit=1)[1]['items'][0]['id'], a['id'])
        self.assertEqual(self.request(f"/api/tasks/{a['id']}", 'DELETE')[0], 200)
        self.assertEqual(self.tasks(page=2, limit=1)[1], {'items': [], 'page': 2, 'limit': 1, 'total': 1, 'total_pages': 1})


    def test_stats(self):
        path = '/api/tasks/stats'
        self.assertEqual(self.request(path), (200, {'total': 0, 'completed': 0, 'active': 0, 'completion_percent': 0}))
        a = self.add('Отчёт'); self.add('B', True); self.add('C', True); self.add('D'); self.add('E')
        self.assertEqual(self.request(path + '?q=missing&status=active&page=99')[1], {'total': 5, 'completed': 2, 'active': 3, 'completion_percent': 40})
        self.assertEqual(self.request(f"/api/tasks/{a['id']}", 'PATCH', {'completed': True})[0], 200)
        self.assertEqual(self.request(path)[1], {'total': 5, 'completed': 3, 'active': 2, 'completion_percent': 60})
        self.request(f"/api/tasks/{a['id']}", 'DELETE')
        self.assertEqual(self.request(path)[1], {'total': 4, 'completed': 2, 'active': 2, 'completion_percent': 50})

    def test_stats_rounding(self):
        for i in range(8): self.add(str(i), i == 0)
        self.assertEqual(self.request('/api/tasks/stats')[1]['completion_percent'], 13)


if __name__ == '__main__': unittest.main()
