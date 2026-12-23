"""Turns a 3MF model's build items into placed meshes, after checking that they stay bounded."""

from dataclasses import dataclass, field

import numpy as np

from filamentry.imports.parsing.model3mf import Model, ModelObject, ObjectKey, Reference
from filamentry.imports.parsing.scene import Instance, Matrix, TooComplex
from filamentry.imports.parsing.types import ParseLimits, ParseRefused


@dataclass(frozen=True)
class ObjectNames:
    """What the slicer's settings say about the objects, keyed by the root object id."""

    objects: dict[str, str] = field(default_factory=dict)
    parts: dict[tuple[str, str], str] = field(default_factory=dict)  # (object id, part id)
    # Modifiers, negative volumes and support blockers are settings, not part of the shape.
    hidden_parts: frozenset[tuple[str, str]] = frozenset()


@dataclass(frozen=True)
class Assembly:
    instances: list[Instance]
    # The object id of each build item; ``Instance.group`` indexes this list.
    item_ids: list[str]


@dataclass(frozen=True)
class _Size:
    triangles: int
    nodes: int  # this object and every component below it
    height: int  # levels of components below and including this object


class _Measure:
    """Counts what an object expands to without expanding it, and finds loops."""

    def __init__(self, model: Model, limits: ParseLimits) -> None:
        self.model = model
        self.limits = limits
        self.known: dict[ObjectKey, _Size] = {}
        self.open: set[ObjectKey] = set()

    def of(self, key: ObjectKey) -> _Size:
        if key in self.known:
            return self.known[key]

        if key in self.open:
            raise ParseRefused(
                "component_loop", "The model is damaged: an object contains itself in a loop."
            )

        if len(self.open) >= self.limits.max_component_depth:
            raise _too_deep()

        item = self._object(key)
        self.open.add(key)
        children = [self.of(component.target) for component in item.components]
        self.open.remove(key)

        size = _Size(
            triangles=(len(item.mesh.triangles) if item.mesh else 0)
            + sum(child.triangles for child in children),
            nodes=1 + sum(child.nodes for child in children),
            height=1 + max((child.height for child in children), default=0),
        )

        if size.height > self.limits.max_component_depth:
            raise _too_deep()

        self.known[key] = size

        return size

    def _object(self, key: ObjectKey) -> ModelObject:
        if key not in self.model.objects:
            raise ParseRefused("missing_part", "The model is damaged: an object is missing.")

        return self.model.objects[key]


def _too_deep() -> ParseRefused:
    return ParseRefused("components_too_deep", "The model nests parts inside parts too deeply.")


def _placements(model: Model) -> list[Reference]:
    """The build items; a file without a build section shows each object that has no parent."""
    if model.items:
        return model.items

    children = {part.target for item in model.objects.values() for part in item.components}

    return [Reference(key, np.eye(4)) for key in model.objects if key not in children]


def assemble(model: Model, names: ObjectNames, limits: ParseLimits) -> Assembly:
    measure = _Measure(model, limits)
    placements = _placements(model)
    sizes = [measure.of(item.target) for item in placements]

    too_many_triangles = sum(size.triangles for size in sizes) > limits.max_placed_triangles
    too_many_nodes = sum(size.nodes for size in sizes) > limits.max_placed_components

    if too_many_triangles or too_many_nodes:
        raise TooComplex

    instances: list[Instance] = []
    used_names: dict[str, int] = {}

    for group, item in enumerate(placements):
        root_id = item.target[1]
        pending: list[tuple[Reference, Matrix]] = [(item, item.transform)]

        while pending:
            reference, transform = pending.pop()
            part_id = reference.target[1]
            target = model.objects[reference.target]

            if (root_id, part_id) in names.hidden_parts:
                continue

            # An object of one mesh is described by the object name alone.
            if target.mesh is not None and len(target.mesh.triangles):
                object_name = names.objects.get(root_id) or model.objects[item.target].name
                part_name = names.parts.get((root_id, part_id)) or target.name
                name = _node_name(object_name, part_name, reference is item)

                used_names[name] = used_names.get(name, 0) + 1

                if used_names[name] > 1:
                    name = f"{name} ({used_names[name]})"

                instances.append(Instance(target.mesh, transform, group, name))

            pending.extend(
                (component, component.transform @ transform)
                for component in reversed(target.components)
            )

    return Assembly(instances, [item.target[1] for item in placements])


def _node_name(object_name: str | None, part_name: str | None, is_whole_object: bool) -> str:
    base = object_name or "Object"

    if is_whole_object or part_name is None or part_name == object_name:
        return base

    return f"{base} / {part_name}"
