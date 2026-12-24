# SistemaInventario

Django 6 + PostgreSQL 16, multi-organización (todo se filtra por `request.organization`) y frontend con HTMX.

## Forma de trabajar
- Nada de parches: archivos completos y coherentes, comentarios breves en español.
- Commits pequeños por apartado, en español, de una línea, con prefijo (feat:, fix:, chore:, docs:, test:) y sin atribución.
- Primero un test que falle y después el arreglo. Toda la suite en verde antes de dar algo por hecho.
- Solo migraciones nuevas: nunca se cambia una ya aplicada.
- Nada de push a `main` ni de tocar Railway (despliega desde `main`).
- Nunca leer ni usar `.env` ni `.env.railway`. Variables nuevas, a `.env.example`.

## Entorno
- Local: `manage.py` usa `settings.dev` (lee `.env`, base de datos de `docker compose up db`).
- Producción: WSGI, ASGI y Docker usan `settings.prod` (exige `SECRET_KEY`).
- Tests: `python manage.py test` (necesita PostgreSQL; los de concurrencia usan hilos y bloqueos reales).

## Reglas del dominio
- El stock solo cambia con `StockMovement` (pasa por `StockDomainService`, con bloqueo por producto).
- Permisos en `accounts/permissions/`; en vistas, `permission_required_custom`; en plantillas, `perm.*`.
- Ningún cambio de estado por GET: POST con CSRF.
