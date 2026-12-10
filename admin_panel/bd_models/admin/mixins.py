from typing import TYPE_CHECKING, Any

from django import forms
from django.contrib import admin

from ballsdex.core.image_generator.image_gen import RENDERERS

if TYPE_CHECKING:
    from django.db.models import Model
    from django.http import HttpRequest


def renderer_choices(current: str | None = None) -> list[tuple[str, str]]:
    """
    List the registered renderers as select choices, the default one first.

    If `current` is set but not registered in this process (its package is disabled or not
    installed in the admin panel), it is kept as a choice so that saving the form doesn't
    silently replace it.
    """
    choices = [("", "Default")]
    choices.extend((name, name) for name in sorted(RENDERERS) if name)
    if current and current not in RENDERERS:
        choices.append((current, f"{current} (not loaded)"))
    return choices


class RendererDropdownAdminMixin(admin.ModelAdmin):
    """
    Display the `renderer` field as a dropdown of the registered renderers.
    """

    def get_form(
        self, request: "HttpRequest", obj: "Model | None" = None, change: bool = False, **kwargs: Any
    ) -> type[forms.ModelForm]:
        form = super().get_form(request, obj, change, **kwargs)
        fields: dict[str, forms.Field] = form.base_fields  # pyright: ignore[reportAttributeAccessIssue]
        if field := fields.get("renderer"):
            field.widget = forms.Select(choices=renderer_choices(getattr(obj, "renderer", None)))
        return form
