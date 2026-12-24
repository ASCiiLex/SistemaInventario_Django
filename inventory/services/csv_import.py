from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from django.core.exceptions import ValidationError
from django.db import transaction

from products.models import Product
from inventory.models import Location, StockItem, StockMovement
from inventory.models.imports import ImportJob
from inventory.services.stock_domain import StockDomainService


SKU_MAX = Product._meta.get_field("sku").max_length
NAME_MAX = Product._meta.get_field("name").max_length


@dataclass
class NormalizedRow:
    sku: str
    name: str
    location: Location
    stock_min: Optional[int]  # None: no se toca el mínimo que ya tuviera el producto
    stock_current: int

    def to_dict(self):
        return {
            "sku": self.sku,
            "name": self.name,
            "location_id": self.location.id,
            "stock_min": self.stock_min,
            "stock_current": self.stock_current,
        }


def _parse_non_negative_int(value):
    number = int(value)
    if number < 0:
        raise ValueError
    return number


class CSVImportValidator:

    REQUIRED_FIELDS = ["sku", "name", "location", "stock_current"]

    def __init__(self, organization):
        self.organization = organization
        self._location_cache = {}

    def _get_location(self, name: str):
        if name not in self._location_cache:
            self._location_cache[name] = Location.objects.filter(
                name=name,
                organization=self.organization
            ).first()
        return self._location_cache[name]

    def validate_row(self, row: Dict[str, Any]):
        errors = [f"Falta campo: {field}" for field in self.REQUIRED_FIELDS if not row.get(field)]
        if errors:
            return None, errors

        sku = row["sku"].upper()
        name = row["name"]

        if len(sku) > SKU_MAX:
            errors.append(f"El SKU supera {SKU_MAX} caracteres")

        if len(name) > NAME_MAX:
            errors.append(f"El nombre supera {NAME_MAX} caracteres")

        stock_current = None
        try:
            stock_current = _parse_non_negative_int(row["stock_current"])
        except ValueError:
            errors.append("stock_current debe ser un entero mayor o igual que cero")

        stock_min = None
        if row.get("stock_min"):
            try:
                stock_min = _parse_non_negative_int(row["stock_min"])
            except ValueError:
                errors.append("stock_min debe ser un entero mayor o igual que cero")

        location = self._get_location(row["location"])
        if not location:
            errors.append(f"Ubicación no existe: {row['location']}")

        if errors:
            return None, errors

        return NormalizedRow(
            sku=sku,
            name=name,
            location=location,
            stock_min=stock_min,
            stock_current=stock_current,
        ), []

    def validate(self, rows: List[Tuple[int, Dict[str, Any]]]):
        validated = []
        errors = []
        seen = set()

        for line, row in rows:
            normalized, row_errors = self.validate_row(row)

            if not row_errors:
                key = (normalized.sku, normalized.location.id)
                if key in seen:
                    row_errors = ["Duplicado en CSV (mismo SKU y almacén)"]
                seen.add(key)

            if row_errors:
                errors.append({"row": line, "errors": row_errors, "data": row})
            else:
                validated.append(normalized)

        return validated, errors


class CSVImportExecutor:
    """Aplica un ImportJob en una sola transacción: o entra todo o no entra nada."""

    def __init__(self, organization, user):
        self.organization = organization
        self.user = user

    def load_rows(self, job: ImportJob) -> List[NormalizedRow]:
        rows = job.meta.get("rows", [])
        locations = Location.objects.in_bulk(
            {r["location_id"] for r in rows}
        )

        normalized = []
        for r in rows:
            location = locations.get(r["location_id"])
            if not location or location.organization_id != self.organization.id:
                raise ValidationError(
                    f"El almacén de la fila con SKU {r['sku']} ya no existe. No se ha importado nada."
                )
            normalized.append(NormalizedRow(
                sku=r["sku"],
                name=r["name"],
                location=location,
                stock_min=r["stock_min"],
                stock_current=r["stock_current"],
            ))
        return normalized

    def _upsert_product(self, row: NormalizedRow):
        defaults = {"name": row.name}
        if row.stock_min is not None:
            defaults["min_stock"] = row.stock_min

        return Product.objects.update_or_create(
            sku=row.sku,
            organization=self.organization,
            defaults=defaults,
        )

    def _apply_stock(self, job, product, row: NormalizedRow):
        # El producto ya está bloqueado: nadie puede cambiar este stock hasta el final
        stock = StockItem.objects.filter(
            product=product,
            location=row.location,
            organization=self.organization
        ).first()

        current = stock.quantity if stock else 0
        delta = row.stock_current - current

        if delta == 0:
            return {"action": "noop", "delta": 0}

        movement = StockMovement(
            organization=self.organization,
            product=product,
            movement_type="IN" if delta > 0 else "OUT",
            source_type="manual",
            destination=row.location if delta > 0 else None,
            origin=row.location if delta < 0 else None,
            quantity=abs(delta),
            note=f"Importación CSV #{job.id}",
            # Una clave por importación, producto y almacén: reimportar el mismo archivo vuelve a ajustar
            idempotency_key=f"csv:{job.id}:{product.id}:{row.location.id}",
        )
        movement.save()

        return {"action": "adjust", "delta": delta}

    def execute(self, job: ImportJob, rows: List[NormalizedRow]):
        report = {
            "summary": {"processed": 0, "created_products": 0, "adjusted": 0, "noops": 0},
            "rows": [],
        }

        with transaction.atomic():
            rows = sorted(rows, key=lambda r: (r.sku, r.location.id))
            products = {}
            for row in rows:
                if row.sku not in products:
                    products[row.sku] = self._upsert_product(row)

            StockDomainService.lock_products(
                self.organization.id, [product.id for product, _ in products.values()]
            )

            summary = report["summary"]
            summary["created_products"] = sum(1 for _, created in products.values() if created)

            for row in rows:
                product, created = products[row.sku]
                result = self._apply_stock(job, product, row)

                summary["processed"] += 1
                summary["adjusted" if result["action"] == "adjust" else "noops"] += 1

                report["rows"].append({
                    "sku": row.sku,
                    "location": row.location.name,
                    "action": result["action"],
                    "delta": result["delta"],
                    "product_created": created,
                })

        return report["summary"]["processed"], report
