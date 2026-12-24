import csv
import io


REQUIRED_HEADERS = {"sku", "name", "location", "stock_current"}
MAX_ROWS = 2000

# Excel en español guarda en cp1252 y separa con ';'
ENCODINGS = ("utf-8-sig", "cp1252")


def _decode(raw: bytes) -> str:
    for encoding in ENCODINGS:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("No se reconoce la codificación del archivo (usa UTF-8).")


def read_csv(file):
    """
    Devuelve [(número de línea del archivo, fila)] con las cabeceras en minúscula.
    Lanza ValueError con un mensaje para el usuario si el archivo no sirve.
    """
    text = _decode(file.read())
    # PostgreSQL no admite NUL en un texto: un archivo así no es un CSV de texto
    if "\x00" in text:
        raise ValueError("El archivo contiene caracteres nulos (NUL): no es un CSV de texto.")

    try:
        return _parse(text)
    except csv.Error:
        raise ValueError(
            "El archivo no es un CSV válido: revisa las comillas y que ningún campo "
            f"supere {csv.field_size_limit()} caracteres."
        )


def _parse(text):
    first_line = text.splitlines()[0] if text else ""
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","

    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    reader.fieldnames = [(h or "").strip().lower() for h in (reader.fieldnames or [])]

    missing = REQUIRED_HEADERS - set(reader.fieldnames)
    if missing:
        raise ValueError(f"Faltan columnas requeridas: {', '.join(sorted(missing))}")

    rows = []
    for row in reader:
        if len(rows) == MAX_ROWS:
            raise ValueError(f"El archivo supera el máximo de {MAX_ROWS} filas.")
        # line_num es la última línea leída: correcta también con campos de varias líneas
        rows.append((reader.line_num, {k: (v or "").strip() for k, v in row.items() if k}))

    return rows
