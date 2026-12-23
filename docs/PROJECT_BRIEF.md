# Project Brief

## Customer Job

The client's own entries, quoted verbatim and in the client's own language. This file is
maintained by the factory from the wishlist and must not be edited by hand or translated -
it is the referent every later artifact is checked against.

1. Создать компактный веб-сервис учёта замеров датчиков на чистом Python 3.12 (только стандартная библиотека, без внешних pip-зависимостей):
   1. Модуль app/server.py (и app/__init__.py) на http.server + sqlite3 (порт 8000, путь к БД из env DB_PATH или /tmp/measurements.db):
      - GET /health -> 200 JSON {"status": "ok"}
      - POST /measurements -> принимает JSON {"sensor": "temp-1", "value": 23.5}, валидирует поля (при ошибке 400), сохраняет в SQLite и возвращает 201 JSON с id, sensor, value
      - GET /measurements -> 200 JSON {"items": [...]} со всеми сохранёнными замерами
   2. Модульные и интеграционные тесты tests/test_server.py на стандартном unittest, проверяющие GET /health, POST /measurements, GET /measurements и валидацию 400.
   3. Dockerfile на базе python:3.12-slim с EXPOSE 8000 и CMD ["python3", "-m", "app.server"].
   Никаких дополнительных метрик, GQM, аналитики, дашбордов или UI не добавлять.

2. [CONSOLIDATED WISHLIST — 1 source item(s)]
   1. Создать компактный веб-сервис учёта замеров датчиков на чистом Python 3.12 (только стандартная библиотека, без внешних pip-зависимостей):
   1. Модуль app/server.py (и app/__init__.py) на http.server + sqlite3 (порт 8000, путь к БД из env DB_PATH или /tmp/measurements.db):
      - GET /health -> 200 JSON {"status": "ok"}
      - POST /measurements -> принимает JSON {"sensor": "temp-1", "value": 23.5}, валидирует поля (при ошибке 400), сохраняет в SQLite и возвращает 201 JSON с id, sensor, value
      - GET /measurements -> 200 JSON {"items": [...]} со всеми сохранёнными замерами
   2. Модульные и интеграционные тесты tests/test_server.py на стандартном unittest, проверяющие GET /health, POST /measurements, GET /measurements и валидацию 400.
   3. Dockerfile на базе python:3.12-slim с EXPOSE 8000 и CMD ["python3", "-m", "app.server"].
   Никаких дополнительных метрик, GQM, аналитики, дашбордов или UI не добавлять.
   
   Lineage / Source Wishlists:
   - [id=9a1afc64-09e4-4c90-a7d0-ec4156ab240b, source=client, createdAt=2026-12-23T08:53:35.354111Z]

---

Entries: 2. Anything this product claims - a page
heading, a filter, a capability - must trace to one of them or to a declared route.
