"""C4. Paquete: un sector es configuración, no código."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .common import (
    Contract,
    HandoffTarget,
    Language,
    NonEmpty,
    Pace,
    Role,
    Scalar,
    SchemaVersion,
    Slug,
    Urgency,
)


class SpecialistConfig(Contract):
    """El nombre es del paquete: así cada personaje conserva una sola voz y ficha."""

    role: Role
    display_name: NonEmpty
    manual: NonEmpty = Field(description="Archivo dentro de manuals/")
    tools: list[Slug] = Field(default_factory=list)


class PackManifest(Contract):
    """pack.yaml"""

    schema_version: SchemaVersion = "1.0"
    id: Slug
    version: Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]
    tier: Literal["deep", "standard", "light"]
    languages: list[Language] = Field(min_length=1)
    timezone: NonEmpty = Field(description="Zona IANA del negocio, como America/New_York")
    number_env: list[Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]*$")]] = Field(
        default_factory=list, description="Variables de entorno con los números marcados"
    )
    identity_field: Slug = Field(
        default="unit",
        description="Dato que, con el PIN, identifica a quien llama desde un número desconocido",
    )
    specialists: list[SpecialistConfig] = Field(min_length=1)


class Leaf(Contract):
    id: Slug
    label: NonEmpty
    urgency: Urgency
    template: Slug
    needs_pin: bool = Field(
        default=True, description="Falso si cualquiera puede pedirlo, como reportar un bache"
    )
    required_actions: list[Slug] = Field(description="Deben quedar verificadas para decir “listo”")


class Category(Contract):
    id: Slug
    label: NonEmpty
    leaves: list[Leaf] = Field(min_length=1)


class TemplateField(Contract):
    name: Slug
    type: Literal["string", "integer", "number", "boolean"]
    required: bool = True
    danger: Slug | None = Field(
        default=None, description="Disparador de seguridad que se activa si el dato es verdadero"
    )


class Template(Contract):
    id: Slug
    fields: list[TemplateField]


class SafetyTrigger(Contract):
    id: Slug
    phrases: dict[Language, list[NonEmpty]] = Field(description="Lo que activa el protocolo")
    say: dict[Language, NonEmpty] = Field(
        description="Respuesta aprobada completa; se dice tal cual, sin pasar por el modelo"
    )


class VoiceRule(Contract):
    role: Role
    language: Language
    situation: Slug = "default"
    voice_id: NonEmpty
    pace: Pace = "medium"
    reason: NonEmpty


class Transition(Contract):
    from_role: Role
    to: HandoffTarget


class Scenario(Contract):
    id: Slug
    level: int = Field(ge=1, le=5)
    language: Language
    persona: NonEmpty
    hidden_goal: NonEmpty
    rules: list[str] = Field(default_factory=list)
    expected_leaf: Slug | None = Field(description="None si no encaja en ninguna hoja")
    expected_outcome: Literal["verified_done", "handed_to_human"]
    expected_fields: dict[str, Scalar] = Field(default_factory=dict)


class Pack(Contract):
    """Todos los archivos de packs/<id>/ ya leídos y validados entre sí."""

    manifest: PackManifest
    tree: list[Category] = Field(min_length=1)
    templates: list[Template]
    safety: list[SafetyTrigger] = Field(min_length=1)
    voices: list[VoiceRule]
    transitions: list[Transition]
    scenarios: list[Scenario] = Field(default_factory=list)

    @model_validator(mode="after")
    def _cross_references(self) -> Self:
        errors: list[str] = []
        leaves = [leaf for category in self.tree for leaf in category.leaves]
        roles: list[str] = [item.role for item in self.manifest.specialists]

        for label, ids in (
            ("especialista", roles),
            ("categoría", [category.id for category in self.tree]),
            ("hoja", [leaf.id for leaf in leaves]),
            ("plantilla", [template.id for template in self.templates]),
            ("escenario", [scenario.id for scenario in self.scenarios]),
        ):
            errors += [
                f"{label} repetida: {i}" for i in sorted({i for i in ids if ids.count(i) > 1})
            ]

        errors += [f"falta el especialista {r}" for r in ("reception", "safety") if r not in roles]

        errors += [
            f"seguridad {trigger.id}: falta qué decir en {language}"
            for trigger in self.safety
            for language in self.manifest.languages
            if language not in trigger.say
        ]

        triggers = {trigger.id for trigger in self.safety}
        for template in self.templates:
            for field in template.fields:
                if field.danger is None:
                    continue
                if field.danger not in triggers:
                    errors.append(f"{template.id}.{field.name}: no existe {field.danger}")
                if field.type != "boolean":
                    errors.append(f"{template.id}.{field.name}: un peligro es verdadero o falso")

        templates = {template.id for template in self.templates}
        tools = {tool for item in self.manifest.specialists for tool in item.tools}
        for leaf in leaves:
            if leaf.template not in templates:
                errors.append(f"{leaf.id}: no existe la plantilla {leaf.template}")
            errors += [
                f"{leaf.id}: ningún especialista puede usar {tool}"
                for tool in leaf.required_actions
                if tool not in tools
            ]

        for move in self.transitions:
            if move.from_role not in roles or (move.to != "human" and move.to not in roles):
                errors.append(f"traspaso con un rol ausente: {move.from_role} a {move.to}")

        leaf_ids = {leaf.id for leaf in leaves}
        for scenario in self.scenarios:
            if scenario.expected_leaf is not None and scenario.expected_leaf not in leaf_ids:
                errors.append(f"{scenario.id}: no existe la hoja {scenario.expected_leaf}")
            if scenario.language not in self.manifest.languages:
                errors.append(f"{scenario.id}: el paquete no atiende {scenario.language}")

        if errors:
            raise ValueError("; ".join(errors))
        return self
