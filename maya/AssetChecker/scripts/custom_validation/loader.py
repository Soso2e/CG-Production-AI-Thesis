# -*- coding: utf-8 -*-
"""Load user definitions as ValidationBase instances without hiding errors."""

from __future__ import annotations

from framework.validators import ValidationBase, ValidatorLoadError

from .scene_query import SceneQuery
from .schema_validator import SchemaValidator
from .store import CustomValidatorStore


def load_custom_validators(
    store: CustomValidatorStore,
    scene_query: SceneQuery,
    *,
    include_disabled: bool = False,
) -> list[ValidationBase]:
    validators: list[ValidationBase] = []
    for record in store.scan():
        if record.error is not None:
            validators.append(ValidatorLoadError(f"custom:{record.path.name}", record.error))
            continue
        definition = record.definition or {}
        if not include_disabled and not definition.get("enabled", True):
            continue
        try:
            validators.append(SchemaValidator(definition, scene_query))
        except Exception as error:
            validators.append(ValidatorLoadError(f"custom:{record.path.name}", error))
    validators.sort(key=lambda item: (getattr(item, "order", 100), item.name.casefold()))
    return validators
