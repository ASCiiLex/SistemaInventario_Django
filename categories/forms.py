from django import forms
from .models import Category
from core.forms import validate_unique_in_organization


class CategoryForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        self.organization = kwargs.pop("organization", None)
        super().__init__(*args, **kwargs)

        parents = Category.objects.filter(organization=self.organization)
        if self.instance.pk:
            parents = parents.exclude(pk=self.instance.pk)
        self.fields["parent"].queryset = parents

    class Meta:
        model = Category
        fields = ["name", "description", "parent"]

    def clean_name(self):
        return validate_unique_in_organization(
            self, "name", self.cleaned_data["name"], "Ya existe una categoría con este nombre."
        )

    def save(self, commit=True):
        instance = super().save(commit=False)
        if self.organization:
            instance.organization = self.organization
        if commit:
            instance.save()
        return instance