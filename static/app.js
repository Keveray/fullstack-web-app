const $ = id => document.getElementById(id);
async function api(url, method = 'GET', data) {
  const options = { method };
  if (data !== undefined) { options.headers = {'Content-Type': 'application/json'}; options.body = JSON.stringify(data); }
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'Ошибка запроса');
  return result;
}
function showError(error) { $('error').textContent = error.message; $('error').hidden = false; }
async function safely(action) {
  $('error').hidden = true;
  try { await action(); } catch (error) { showError(error); }
}
function renderTasks(items) {
  $('tasks').replaceChildren(); $('empty').hidden = items.length !== 0;
  for (const task of items) {
    const li = document.createElement('li'); li.classList.toggle('done', task.completed);
    const check = document.createElement('input'); check.type = 'checkbox'; check.checked = task.completed;
    check.setAttribute('aria-label', 'Выполнена: ' + task.title);
    check.addEventListener('change', () => safely(async () => {
      try { await api(`/api/tasks/${task.id}`, 'PATCH', {completed: check.checked}); }
      catch (error) { check.checked = task.completed; throw error; }
      await refreshAfterMutation();
    }));
    const completion = document.createElement('label');
    completion.className = 'completion';
    completion.append(check, 'Выполнено');
    const title = document.createElement('span'); title.textContent = task.title;
    const edit = document.createElement('button'); edit.textContent = 'Изменить';
    edit.onclick = () => safely(async () => {
      const value = prompt('Название задачи', task.title);
      if (value === null) return;
      await api(`/api/tasks/${task.id}`, 'PATCH', {title: value}); await refreshAfterMutation();
    });
    const remove = document.createElement('button'); remove.textContent = 'Удалить';
    remove.onclick = () => safely(async () => { await api(`/api/tasks/${task.id}`, 'DELETE'); await refreshAfterMutation(); });
    li.append(completion, title, edit, remove); $('tasks').append(li);
  }
}
const state = {q: '', status: 'all', page: 1, limit: 10};
let requestId = 0;
async function loadTasks(recover = false) {
  const id = ++requestId;
  $('prev').disabled = $('next').disabled = true;
  let result = await api('/api/tasks?' + new URLSearchParams(state));
  if (id !== requestId) return;
  if (recover && state.page > Math.max(1, result.total_pages)) {
    state.page = Math.max(1, result.total_pages);
    result = await api('/api/tasks?' + new URLSearchParams(state));
    if (id !== requestId) return;
  }
  renderTasks(result.items);
  $('pageInfo').textContent = `Страница ${result.page} из ${Math.max(1, result.total_pages)} · Всего: ${result.total}`;
  $('prev').disabled = result.page <= 1;
  $('next').disabled = result.page >= result.total_pages;
}
function applyFilters() {
  state.q = $('q').value.trim(); state.status = $('status').value; state.page = 1;
  return loadTasks();
}
$('filters').addEventListener('submit', event => { event.preventDefault(); safely(applyFilters); });
$('status').addEventListener('change', () => safely(applyFilters));
$('limit').addEventListener('change', () => safely(async () => { state.limit = Number($('limit').value); state.page = 1; await loadTasks(); }));
$('prev').addEventListener('click', () => safely(async () => { if (state.page > 1) { state.page--; await loadTasks(); } }));
$('next').addEventListener('click', () => safely(async () => { state.page++; await loadTasks(); }));
$('create').addEventListener('submit', event => {
  event.preventDefault(); safely(async () => {
    await api('/api/tasks', 'POST', {title: $('title').value}); $('title').value = ''; await refreshAfterMutation();
  });
});
let statsRequestId = 0;
async function loadStats() {
  const id = ++statsRequestId;
  const stats = await api('/api/tasks/stats');
  if (id !== statsRequestId) return;
  $('statTotal').textContent = stats.total;
  $('statCompleted').textContent = stats.completed;
  $('statActive').textContent = stats.active;
  $('statPercent').textContent = `${stats.completion_percent}%`;
  $('statProgress').value = stats.completion_percent;
}
async function refreshAfterMutation() {
  await Promise.all([loadTasks(true), loadStats()]);
}
safely(() => Promise.all([loadTasks(), loadStats()]));
