# Sistema de Inventario multi-organización

Gestión de inventario para pequeñas empresas con varios almacenes: productos, stock por almacén, pedidos a proveedores, transferencias entre almacenes, importación por CSV, notificaciones de stock bajo y auditoría de cada cambio. Cada organización ve solo sus datos.

**Demo:** https://sistemainventario.up.railway.app → botón **«Entrar en la demo»**. Sin registro ni contraseñas: cada visita recibe su propia empresa de prueba con datos ficticios, que se borra a las 24 horas. Lo que hagas no afecta a nadie más.

> La demo está en un plan gratuito que se duerme sin tráfico: la primera carga puede tardar unos segundos.

![Dashboard de la demo](docs/capturas/dashboard.png)

| Auditoría | Móvil (390 px) |
| --- | --- |
| ![Auditoría](docs/capturas/auditoria.png) | ![Dashboard en móvil](docs/capturas/movil.png) |

## Qué probar en la demo

1. **Dashboard**: indicadores, stock por categoría o proveedor y productos bajo mínimo.
2. **Pedidos**: crea uno, márcalo como enviado y recíbelo entero o en parte; el stock del almacén sube con cada recepción.
3. **Transferencias**: crea una, confírmala (sale del origen) y recíbela (entra en el destino).
4. **Importar stock (CSV)**: descarga la plantilla, súbela con tus filas, revisa la vista previa y confírmala.
5. **Auditoría**: cada alta, cambio, cambio de estado e importación queda registrada con usuario y diferencias.

Entras como propietario de la empresa, que tiene además una responsable de almacén y un empleado ficticios. En la demo no se pueden invitar ni gestionar miembros ni subir imágenes.

## Decisiones técnicas

- **Multi-organización en una sola base de datos.** Un middleware fija `request.organization` a partir de la membresía activa y todas las consultas filtran por ella; los permisos dependen del rol en esa organización (propietario, admin, manager, staff). Hay tests que intentan leer y modificar objetos de otra organización por URL y esperan un 404, incluido uno con dos demos a la vez.
- **El stock solo cambia con movimientos.** Entradas, salidas, recepciones de pedidos y transferencias crean un `StockMovement` que pasa por un único servicio de dominio. Ese servicio valida, aplica el cambio en el almacén y comprueba que el stock no quede negativo, todo en una transacción.
- **Bloqueos.** Cada movimiento toma un bloqueo de PostgreSQL por organización y producto (`pg_advisory_xact_lock`), siempre en el mismo orden para que dos operaciones con varios productos no se crucen. Pedidos y transferencias bloquean además su fila antes de cambiar de estado. Los tests de concurrencia lanzan hilos reales contra PostgreSQL: salidas en paralelo que no pueden dejar stock negativo y una prueba de carga con muchas operaciones simultáneas.
- **Idempotencia.** Cada recepción y cada confirmación lleva una clave determinista, y una restricción única por organización impide aplicarla dos veces. Un doble clic o un reintento no duplican stock; hay tests de doble confirmación y de clave repetida.
- **Auditoría.** Las señales de Django registran altas, cambios y bajas de los modelos de inventario con el usuario de la petición; los cambios de estado de pedidos y transferencias se registran desde el dominio.
- **Pruebas con fallos provocados.** Hay tests que fuerzan errores a mitad de una operación (al actualizar el stock o después de crear el movimiento) y comprueban que se deshace todo. Otros mezclan fallos y concurrencia y comprueban que el inventario sigue cuadrando.
- **Demo pública.** El botón envía un POST (los buscadores no crean demos) que crea una organización temporal con un propietario sin contraseña utilizable y abre la sesión. Límites: 5 demos por hora e IP y 50 activas (al llegar al tope se borra la más antigua). Las caducadas se borran al crear una nueva o con `python manage.py purge_demos`; solo se borran usuarios de demo. Los datos de ejemplo no pasan por el servicio de dominio: se simulan en memoria 30 días de historia y se guardan en bloque (unas 50 consultas en vez de miles), ya con la auditoría y las claves de idempotencia que dejaría el dominio. Los tests comprueban que el stock es la suma de los movimientos y nunca queda negativo, que pedidos y transferencias cuadran con sus movimientos, y que sobre esos datos se pueden seguir recibiendo pedidos y transferencias de verdad.

## Instalación local

Requisitos: Python 3.12 y Docker (para PostgreSQL 16).

```bash
git clone https://github.com/ASCiiLex/SistemaInventario_Django.git
cd SistemaInventario_Django

python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env              # valores locales, coinciden con docker-compose.yml
docker compose up -d db           # PostgreSQL 16

python manage.py migrate
python manage.py seed             # superusuario «admin» y una empresa con datos de ejemplo
python manage.py runserver
```

`seed` imprime una sola vez la contraseña aleatoria de `admin`; si el usuario ya existe, no la cambia. Solo funciona con `DEBUG=True`, y si la empresa local ya existe no hace nada. Para probar el botón de la demo en local, añade `DEMO_ENABLED=True` al `.env`.

`manage.py` usa `settings.dev`; WSGI, ASGI y Docker usan `settings.prod`, que exige `SECRET_KEY`. El despliegue está en [docs/despliegue-railway.md](docs/despliegue-railway.md).

## Tests

```bash
python manage.py test
```

Necesitan la base de datos de `docker compose` porque los de concurrencia usan hilos y bloqueos reales de PostgreSQL. GitHub Actions los ejecuta con PostgreSQL 16 en cada push, junto con la comprobación de migraciones pendientes.

## Stack

Django 6 y Python 3.12, PostgreSQL 16, HTMX y Alpine.js con Bootstrap 5, Chart.js, WhiteNoise y gunicorn.

## Límites conocidos

- **Actualización de la interfaz:** usa HTMX dentro de la misma página (una acción refresca los contadores y el gráfico). No hay WebSockets en el despliegue: el código de Channels existe, pero la aplicación se sirve por WSGI y otro usuario no ve tus cambios hasta que recarga.
- **Un solo proceso:** la caché y los límites de la demo están en memoria y se reinician con cada despliegue. Para varios procesos haría falta Redis (`REDIS_URL`, ya soportado).
- **Métricas de observabilidad:** son de todo el proceso, no por organización.
- **Productos:** no se pueden borrar si tienen movimientos, pedidos o transferencias, y aún no se pueden archivar.
- **Imágenes de producto:** fuera de la demo se guardan en el disco del servidor; en Railway se pierden al redesplegar si no hay un volumen.
- **Demo:** al cerrar la sesión se pierde el acceso a esa empresa; con un nuevo clic se crea otra.

## Autor

ASCiiLex · https://github.com/ASCiiLex
