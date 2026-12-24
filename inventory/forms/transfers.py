from django import forms

from products.models import Product
from ..models import StockTransfer, Location, StockItem


class StockTransferCreateForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        self.organization = kwargs.pop("organization", None)
        super().__init__(*args, **kwargs)

        for name, field in self.fields.items():
            is_select = isinstance(field, forms.ModelChoiceField)

            field.widget.attrs.update({
                "class": "form-control select2" if is_select else "form-control",
            })

            # ✅ Placeholders reales (Select2 usa data-placeholder)
            if name == "product":
                field.widget.attrs["data-placeholder"] = "Producto"
            elif name == "origin":
                field.widget.attrs["data-placeholder"] = "Origen"
            elif name == "destination":
                field.widget.attrs["data-placeholder"] = "Destino"

        if self.organization:
            self.fields["product"].queryset = Product.objects.filter(organization=self.organization)
            self.fields["origin"].queryset = Location.objects.filter(organization=self.organization)
            self.fields["destination"].queryset = Location.objects.filter(organization=self.organization)

    class Meta:
        model = StockTransfer
        fields = ["product", "origin", "destination", "quantity", "note"]

    def clean(self):
        cleaned = super().clean()
        origin = cleaned.get("origin")
        destination = cleaned.get("destination")

        if origin and destination and origin == destination:
            raise forms.ValidationError("El origen y destino no pueden ser iguales.")

        product = cleaned.get("product")
        quantity = cleaned.get("quantity")
        if product and origin and quantity:
            item = StockItem.objects.filter(product=product, location=origin).first()
            available = item.quantity if item else 0
            # Aviso temprano; al confirmar se vuelve a comprobar con el stock bloqueado
            if quantity > available:
                raise forms.ValidationError(
                    f"Stock insuficiente en {origin}: hay {available} y quieres mover {quantity}."
                )

        return cleaned

    def clean_quantity(self):
        qty = self.cleaned_data["quantity"]
        if qty <= 0:
            raise forms.ValidationError("La cantidad debe ser mayor que cero.")
        return qty

    def save(self, commit=True):
        instance = super().save(commit=False)
        if self.organization:
            instance.organization = self.organization
        if commit:
            instance.save()
        return instance


class StockTransferConfirmForm(forms.Form):
    confirmar = forms.BooleanField(
        required=True,
        initial=True,
        widget=forms.HiddenInput()
    )


class StockTransferFilterForm(forms.Form):
    product = forms.ModelChoiceField(
        queryset=Product.objects.none(),
        required=False
    )
    origin = forms.ModelChoiceField(
        queryset=Location.objects.none(),
        required=False
    )
    destination = forms.ModelChoiceField(
        queryset=Location.objects.none(),
        required=False
    )
    status = forms.ChoiceField(
        required=False,
        choices=[("", "Estado")] + list(StockTransfer.STATUS_CHOICES),
    )

    def __init__(self, *args, **kwargs):
        organization = kwargs.pop("organization", None)
        super().__init__(*args, **kwargs)

        for name, field in self.fields.items():
            is_select = isinstance(field, forms.ModelChoiceField)

            field.widget.attrs.update({
                "class": "form-control select2" if is_select else "form-control",
            })

            if name == "product":
                field.widget.attrs["data-placeholder"] = "Producto"
            elif name == "origin":
                field.widget.attrs["data-placeholder"] = "Origen"
            elif name == "destination":
                field.widget.attrs["data-placeholder"] = "Destino"

        if organization:
            self.fields["product"].queryset = Product.objects.filter(organization=organization)
            self.fields["origin"].queryset = Location.objects.filter(organization=organization)
            self.fields["destination"].queryset = Location.objects.filter(organization=organization)