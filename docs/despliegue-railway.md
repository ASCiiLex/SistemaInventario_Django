# Despliegue de la demo en Railway (plan Free)

El plan Free admite un solo proyecto, así que se reutiliza el existente, **positive-upliftment**, con su servicio web **SistemaInventario_Django**, que se construye con el `Dockerfile` de este repositorio. Solo hay que añadir PostgreSQL y las variables. Sin Redis: la web es un solo proceso de gunicorn con hilos (`gunicorn.conf.py`) y la caché va en memoria.

Cada paso es un solo comando. Se usa la CLI de Railway (`npm i -g @railway/cli`) desde la carpeta del repositorio; la sintaxis es la de su documentación a 24/12/2026.

## 1. Enlazar el proyecto existente

```bash
railway login
```

```bash
railway link --project positive-upliftment --service SistemaInventario_Django
```

## 2. Base de datos nueva

```bash
railway add --database postgres
```

Crea el servicio `Postgres` en el mismo proyecto. Si el panel le da otro nombre, usa ese nombre en la referencia de `DATABASE_URL` del paso siguiente.

## 3. Variables de la web

Revisa primero las que ya tiene el servicio:

```bash
railway variable list -s SistemaInventario_Django
```

Si aparecen `REDIS_URL`, `REDIS_PUBLIC_URL` o `DATABASE_PUBLIC_URL` de un despliegue anterior, bórralas, una por comando (con Redis definido, la caché dejaría de ir en memoria):

```bash
railway variable delete REDIS_URL -s SistemaInventario_Django
```

Genera la clave en local y cópiala en el siguiente comando (no la guardes en el repositorio):

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

```bash
railway variable set "SECRET_KEY=<la clave generada>" -s SistemaInventario_Django
```

```bash
railway variable set 'DATABASE_URL=${{Postgres.DATABASE_URL}}' -s SistemaInventario_Django
```

```bash
railway variable set DEMO_ENABLED=True -s SistemaInventario_Django
```

```bash
railway variable set DEBUG=False -s SistemaInventario_Django
```

Opcionales:

- `ALLOWED_HOSTS`: solo si usas un dominio propio (los `*.railway.app` ya están admitidos).
- `DATABASE_SSL_REQUIRE=False`: solo si la conexión por la red privada de Railway fallara por TLS.
- `GUNICORN_THREADS`: hilos de gunicorn (8 por defecto).
- `DATABASE_CONN_MAX_AGE`: segundos que se reutiliza una conexión (60 por defecto; necesita PostgreSQL 14 o posterior). Con `0`, una conexión por petición.

## 4. Ajustes del servicio web (panel de Railway)

- **Serverless / App Sleeping: activado.** La web y la base de datos se duermen sin tráfico y despiertan con la siguiente petición. La aplicación reutiliza cada conexión un minuto (`DATABASE_CONN_MAX_AGE`), pero PostgreSQL cierra las sesiones inactivas pasado ese tiempo (`idle_session_timeout`), así que sin tráfico no queda ninguna abierta; tampoco hay tareas periódicas que la mantengan despierta.
- **Dominio público:** comprueba en *Settings → Networking* que es `sistemainventario.up.railway.app`, el que enlaza el README; si es otro, actualiza el enlace.
- El healthcheck (`/health/`) y el builder (`Dockerfile`) ya vienen en `railway.toml`.

## 5. Desplegar

El servicio despliega solo al hacer push a la rama conectada (`main`). Al arrancar, el contenedor ejecuta `migrate` y lanza gunicorn; `collectstatic` ya se ejecutó al construir la imagen.

## 6. Comprobaciones

```bash
railway logs -s SistemaInventario_Django
```

Debe verse `Listening at: http://0.0.0.0:<puerto>` y `Using worker: gthread`, sin errores de migración.

```bash
curl -i https://sistemainventario.up.railway.app/health/
```

Debe responder `200` con el texto `ok`.

```bash
curl -s https://sistemainventario.up.railway.app/login/ | grep -c "Entrar en la demo"
```

Debe devolver `1`.

```bash
curl -s -o /dev/null -w "%{http_code}\n" https://sistemainventario.up.railway.app/demo/
```

Debe devolver `405`: la demo solo se crea con POST desde el botón.

Después, en el navegador: entrar en la demo, crear y recibir un pedido, hacer una transferencia, importar un CSV y ver la auditoría.

## Consumo y límites del plan Free

- **Memoria:** en local, la imagen ocupa unos 420 MB en disco y el proceso usa unos 65-75 MB de RAM después de un recorrido completo, lejos de los 0,5 GB del plan.
- **Arranque:** unos 2 s hasta que `/health/` responde (migraciones sin cambios incluidas).
- **Despertar:** si la base de datos aún está arrancando, cada petición reintenta la conexión durante unos 10 s. Si no lo consigue, una página completa recibe un `503` con una página que se recarga sola a los 5 s; las peticiones HTMX y los POST reciben el `503` en texto plano.
- **Limpieza de demos:** no hay cron. Las demos caducadas (24 h) se borran al crear una nueva. Para hacerlo a mano hay que ejecutar el comando dentro del contenedor desplegado, porque la dirección interna de la base de datos no es accesible desde fuera de Railway. `railway run` no sirve: ejecuta el comando en tu máquina con las variables del servicio. La primera vez, la CLI pide registrar tu clave SSH en Railway.

```bash
railway ssh -s SistemaInventario_Django -- python manage.py purge_demos
```

- **Presupuesto:** si se agotan los 5 $ de uso del mes, Railway para los servicios hasta el mes siguiente.
