"""Unset text is ``null``, never ``""`` (response standard NUL-1, procurement and expense audit E-15).

For a read-only model serializer: every text field backed by a model field that may be blank is documented as
nullable and answers ``null`` where the stored value is empty. Write serializers keep ``""``, since a client
clears a text field by sending it.
"""

from typing import Any

from django.core.exceptions import FieldDoesNotExist
from django.db import models
from rest_framework import serializers


class BlankAsNullMixin:
    def _blank_text_fields(self) -> list[str]:
        model = getattr(getattr(self, "Meta", None), "model", None)
        names = []
        for name, field in self.fields.items():  # type: ignore[attr-defined]
            if type(field) is not serializers.CharField or not field.read_only or model is None:
                continue
            try:
                model_field = model._meta.get_field(field.source)
            except FieldDoesNotExist:
                continue
            if isinstance(model_field, models.CharField | models.TextField) and model_field.blank:
                names.append(name)
        return names

    @property
    def fields(self) -> dict[str, serializers.Field]:
        """DRF's cached fields, with the blank-text ones marked nullable the first time they are built."""
        fields = super().fields  # type: ignore[misc]
        if not getattr(self, "_blank_as_null_ready", False):
            self._blank_as_null_ready = True
            self._blank_as_null = self._blank_text_fields()
            for name in self._blank_as_null:
                fields[name].allow_null = True
        return fields

    def to_representation(self, instance: Any) -> dict[str, Any]:
        data = super().to_representation(instance)  # type: ignore[misc]
        self.fields  # noqa: B018 - builds the list of blank-text fields
        for name in self._blank_as_null:
            if data.get(name) == "":
                data[name] = None
        return data


__all__ = ["BlankAsNullMixin"]
