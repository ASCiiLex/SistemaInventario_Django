# Despliegue de la demo en Railway (plan Free)

Guía para dejar la demo pública en un proyecto de Railway con dos servicios: la web (este repositorio, construido con el `Dockerfile`) y PostgreSQL. Sin Redis: la web es un solo proceso de gunicorn con hilos (`gunicorn.conf.py`) y la caché va en memoria.

Cada paso es un solo comando. Se usa la CLI de Railway (`npm i -g @railway/cli`) desde la carpeta del repositorio.

## 1. Proyecto y base de datos nueva

```bash
railway login
```

```bash
railway init --name sistemainventario-demo
```

```bash
railway add --database postgres
```

```bash
railway add --service web
```

```bash
railway service web
```

## 2. Variables de la web

Genera la clave en local y cópiala en el siguiente comando (no la guardes en el repositorio):

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

```bash
railway variables --set "SECRET_KEY=<la clave generada>"
```

```bash
railway variables --set 'DATABASE_URL=${{Postgres.DATABASE_URL}}'
```

```bash
railway variables --set "DEMO_ENABLED=True"
```

```bash
railway variables --set "DEBUG=False"
```

Opcionales:

- `ALLOWED_HOSTS`: solo si usas un dominio propio (los `*.railway.app` ya están admitidos).
- `DATABASE_SSL_REQUIRE=False`: solo si la conexión por la red privada de Railway fallara por TLS.
- `GUNICORN_THREADS`: hilos de gunicorn (4 por defecto).

No definas `REDIS_URL`: sin él, la caché queda en memoria, que es lo que espera un solo proceso.

## 3. Ajustes del servicio web (panel de Railway)

- **Serverless / App Sleeping: activado.** La web y la base de datos se duermen sin tráfico y despiertan con la siguiente petición. La aplicación no abre conexiones persistentes (`conn_max_age=0`) ni tiene tareas periódicas que la mantengan despierta.
- **Dominio público:** genera uno en *Settings → Networking*. Si no es `sistemainventario.up.railway.app`, actualiza el enlace del README.
- El healthcheck (`/health/`) y el builder (`Dockerfile`) ya vienen en `railway.toml`.

## 4. Desplegar

Railway despliega solo al hacer push a la rama conectada (`main`). Para un despliegue manual desde la carpeta local:

```bash
railway up --service web
```

Al arrancar, el contenedor ejecuta `migrate` y lanza gunicorn. `collectstatic` ya se ejecutó al construir la imagen.

## 5. Comprobaciones

```bash
railway logs --service web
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
- **Despertar:** si la base de datos aún está arrancando, cada petición reintenta la conexión durante unos 10 s. Si no lo consigue, responde `503` con un mensaje para recargar en vez de un error 500.
- **Limpieza de demos:** no hay cron. Las demos caducadas (24 h) se borran al crear una nueva. Para hacerlo a mano:

```bash
railway run --service web python manage.py purge_demos
```

- **Presupuesto:** si se agotan los 5 $ de uso del mes, Railway para los servicios hasta el mes siguiente.
