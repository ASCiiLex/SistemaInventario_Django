from django.shortcuts import render, redirect
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.http import HttpResponse
from django.views.decorators.http import require_POST

import csv

from accounts.decorators import permission_required_custom
from accounts.permissions import can_edit_inventory

from ..forms.imports import StockImportForm
from ..utils.csv_importer import read_csv
from ..services.csv_import import CSVImportValidator, CSVImportExecutor

from inventory.services.audit import log_action
from inventory.models.imports import ImportJob


@permission_required_custom(can_edit_inventory)
def download_template_view(request):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="stock_import_template.csv"'

    writer = csv.writer(response)
    writer.writerow(["sku", "name", "location", "stock_min", "stock_current"])

    return response


@permission_required_custom(can_edit_inventory)
def import_stock_view(request):
    if request.method == "POST":
        form = StockImportForm(request.POST, request.FILES)

        if form.is_valid():
            file = form.cleaned_data["csv_file"]
            try:
                rows = read_csv(file)
            except ValueError as e:
                messages.error(request, str(e))
                return redirect("import_stock")

            validator = CSVImportValidator(request.organization)
            validated, errors = validator.validate(rows)

            # Las filas válidas se guardan en el job: la confirmación trabaja sobre él
            job = ImportJob.objects.create(
                organization=request.organization,
                user=request.user,
                file_name=file.name,
                status="preview",
                total_rows=len(rows),
                valid_rows=len(validated),
                error_rows=len(errors),
                meta={"rows": [r.to_dict() for r in validated]},
            )

            return render(
                request,
                "inventory/imports/preview.html",
                {
                    "job": job,
                    "rows": [row for _, row in rows],
                    "errors": errors,
                    "valid_count": len(validated),
                    "error_count": len(errors),
                },
            )
    else:
        form = StockImportForm()

    return render(request, "inventory/imports/import.html", {"form": form})


@require_POST
@permission_required_custom(can_edit_inventory)
def import_stock_confirm_view(request):
    job_id = request.POST.get("job_id", "")
    if not job_id.isdigit():
        messages.error(request, "Importación no encontrada.")
        return redirect("import_stock")
    executor = CSVImportExecutor(request.organization, request.user)

    try:
        with transaction.atomic():
            # Bloqueado: dos confirmaciones a la vez no pueden ejecutar el mismo import
            job = (
                ImportJob.objects.select_for_update()
                .filter(id=job_id, organization=request.organization)
                .first()
            )

            if not job:
                messages.error(request, "Importación no encontrada.")
                return redirect("import_stock")

            if job.status == "completed":
                messages.info(request, "Esta importación ya se había ejecutado.")
                return redirect("import_jobs_list")

            if job.status != "preview" or job.error_rows:
                messages.error(request, "Esta importación no se puede confirmar: revisa los errores y vuelve a subir el archivo.")
                return redirect("import_stock")

            rows = executor.load_rows(job)
            processed, report = executor.execute(job, rows)

            job.status = "completed"
            job.executed_at = timezone.now()
            job.meta = {
                "summary": report["summary"],
                "source": {
                    "filename": job.file_name,
                    "user_agent": request.META.get("HTTP_USER_AGENT"),
                },
            }
            job.save(update_fields=["status", "executed_at", "meta"])

            log_action(
                request.user,
                "IMPORT",
                None,
                {
                    "rows_processed": processed,
                    "rows_total": job.total_rows,
                    "job_id": job.id,
                },
                organization=request.organization,
            )

    except ValidationError as e:
        # La transacción ya se ha deshecho entera; solo queda marcar el job como fallido
        message = " ".join(e.messages)
        ImportJob.objects.filter(id=job_id, organization=request.organization).update(
            status="failed", meta={"error": message}
        )
        messages.error(request, message)
        return redirect("import_stock")

    messages.success(request, f"{processed} filas importadas.")

    return render(
        request,
        "inventory/imports/preview.html",
        {
            "rows": report["rows"],
            "errors": [],
            "valid_count": report["summary"]["processed"],
            "error_count": 0,
            "result_mode": True,
            "summary": report["summary"],
        }
    )


@permission_required_custom(can_edit_inventory)
def import_jobs_list_view(request):
    jobs = ImportJob.objects.filter(
        organization=request.organization
    ).select_related("user").order_by("-created_at")[:50]

    return render(
        request,
        "inventory/imports/list.html",
        {
            "jobs": jobs,
        },
    )