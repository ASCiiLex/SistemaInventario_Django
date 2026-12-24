from django import forms


def validate_unique_in_organization(form, field, value, message):
    """
    Los modelos son únicos por (organización, campo), pero la organización no es campo del
    formulario y Django no lo comprueba: sin esto el duplicado acaba en IntegrityError (500).
    """
    qs = form._meta.model.objects.filter(organization=form.organization, **{field: value})
    if form.instance.pk:
        qs = qs.exclude(pk=form.instance.pk)
    if qs.exists():
        raise forms.ValidationError(message)
    return value
