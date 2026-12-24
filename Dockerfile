FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV DJANGO_SETTINGS_MODULE=sistema_inventario.settings.prod

# psycopg-binary trae libpq: no hacen falta compiladores
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Estáticos en la imagen: el arranque no espera a collectstatic. La clave solo sirve para construir
RUN SECRET_KEY=solo-para-construir python manage.py collectstatic --noinput

# Mismo arranque que el Procfile; gunicorn lee gunicorn.conf.py
CMD ["sh", "-c", "python manage.py migrate --noinput && exec gunicorn sistema_inventario.wsgi:application"]
