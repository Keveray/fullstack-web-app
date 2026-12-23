
Учебный проект на Python , SQLite и HTML/CSS/JavaScript. Дополнительные пакеты не нужны.

из папки проекта:

```powershell
python app.py
```

Откройте http://127.0.0.1:8000. База `tasks.sqlite3` создаётся автоматически. Остановка: Ctrl+C.

## Проверка

```powershell
python -m unittest discover -s tests -v
```

API:
- `GET /api/tasks?q=отчёт&status=active&page=1&limit=10` — поиск, фильтр, пагинация; ответ `{items,page,limit,total,total_pages}`.
- `GET /api/tasks/stats` — статистика по всей базе.
- `POST /api/tasks` с JSON `{"title":"Отчёт"}` — создание.
- `PATCH /api/tasks/1` с JSON `{"completed":true}` — изменение.
- `DELETE /api/tasks/1` — удаление.
- Ошибки: JSON `{"error":"..."}`.

Название задачи после удаления пробелов по краям должно содержать от 1 до 200 символов. Поле `completed` принимает только `true` или `false`. Ошибки входных данных возвращаются с кодом 400, отсутствующая задача — с кодом 404.

Ручная проверка в браузере
