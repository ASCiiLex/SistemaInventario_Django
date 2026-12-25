# Lo leen igual el Dockerfile y el Procfile.
# Un solo proceso con hilos: la caché en memoria (límites de la demo) es una para todas las peticiones
# y cabe en los 0,5 GB del plan gratuito. 8 hilos: casi todo el tiempo es espera a la base de datos;
# con 16 peticiones a la vez la memoria sigue en unos 90 MB y la mediana por petición baja a la mitad que con 4.
import os

bind = f"0.0.0.0:{os.getenv('PORT', '8000')}"
workers = 1
threads = int(os.getenv("GUNICORN_THREADS", "8"))
timeout = 60
accesslog = "-"
