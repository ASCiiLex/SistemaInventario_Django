# Lo leen igual el Dockerfile y el Procfile.
# Un solo proceso con hilos: la caché en memoria (límites de la demo) es una para todas las peticiones
# y cabe en los 0,5 GB del plan gratuito.
import os

bind = f"0.0.0.0:{os.getenv('PORT', '8000')}"
workers = 1
threads = int(os.getenv("GUNICORN_THREADS", "4"))
timeout = 60
accesslog = "-"
