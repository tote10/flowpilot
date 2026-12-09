import re
from collections import defaultdict
from collections.abc import Iterator
from graphlib import CycleError, TopologicalSorter

from pydantic import JsonValue

from backend.schemas.workflows import Definition, Edge, Node

REFERENCE = re.compile(r"\{\{([A-Za-z0-9_-]+(?:\.[^{}.]+)*)\}\}")


def plan_graph(definition: Definition) -> tuple[list[Node], dict[str, list[Edge]]]:
    nodes = {node.id: node for node in definition.nodes}
    if len(nodes) != len(definition.nodes) or "input" in nodes:
        raise ValueError("Node IDs must be unique and cannot be named input")
    if {"item", "index"}.intersection(nodes) and any(
        node.type == "for_each" for node in nodes.values()
    ):
        raise ValueError(
            "Workflows with a for-each node reserve the IDs item and index"
        )
    triggers = [node.id for node in definition.nodes if node.type == "trigger"]
    if len(triggers) != 1:
        raise ValueError("A workflow requires exactly one trigger node")

    incoming: dict[str, list[Edge]] = defaultdict(list)
    seen: set[tuple[str, str, str | None]] = set()
    for edge in definition.edges:
        if edge.source not in nodes or edge.target not in nodes:
            raise ValueError("Edges must connect existing nodes")
        if (nodes[edge.source].type == "condition") != (edge.branch is not None):
            raise ValueError("Condition edges require a true or false branch")
        key = (edge.source, edge.target, edge.branch)
        if key in seen:
            raise ValueError("Edges must be unique")
        seen.add(key)
        incoming[edge.target].append(edge)

    if [node_id for node_id in nodes if not incoming[node_id]] != triggers:
        raise ValueError("The trigger must be the only node without incoming edges")
    sorter = TopologicalSorter(
        {node_id: [edge.source for edge in incoming[node_id]] for node_id in nodes}
    )
    try:
        ordered = [nodes[node_id] for node_id in sorter.static_order()]
    except CycleError:
        raise ValueError("Workflow connections contain a cycle") from None

    if definition.parallelism > 1:
        validate_parallel_references(ordered, incoming)
    return ordered, dict(incoming)


def reference_roots(value: JsonValue) -> Iterator[str]:
    if isinstance(value, str):
        if match := REFERENCE.fullmatch(value):
            yield match[1].split(".", 1)[0]
    elif isinstance(value, dict):
        for child in value.values():
            yield from reference_roots(child)
    elif isinstance(value, list):
        for child in value:
            yield from reference_roots(child)


def validate_parallel_references(
    nodes: list[Node], incoming: dict[str, list[Edge]]
) -> None:
    ancestors: dict[str, set[str]] = {}
    for node in nodes:
        upstream: set[str] = set()
        for edge in incoming[node.id]:
            upstream.add(edge.source)
            upstream.update(ancestors[edge.source])
        ancestors[node.id] = upstream
        allowed = upstream | {"input"}
        if node.type == "for_each":
            allowed.update(("item", "index"))
        roots = set(reference_roots(node.config.model_dump(mode="json")))
        if not roots.issubset(allowed):
            raise ValueError(
                f"Parallel node {node.id} references a value outside its upstream graph"
            )


def node_groups(
    nodes: list[Node], incoming: dict[str, list[Edge]], parallelism: int
) -> Iterator[list[Node]]:
    if parallelism == 1:
        for node in nodes:
            yield [node]
        return
    depths: dict[str, int] = {}
    layers: dict[int, list[Node]] = defaultdict(list)
    for node in nodes:
        depth = max((depths[edge.source] + 1 for edge in incoming[node.id]), default=0)
        depths[node.id] = depth
        layers[depth].append(node)
    for depth in sorted(layers):
        group: list[Node] = []
        for node in layers[depth]:
            if node.type in {"integration", "subworkflow"}:
                if group:
                    yield group
                    group = []
                yield [node]
            else:
                group.append(node)
                if len(group) == parallelism:
                    yield group
                    group = []
        if group:
            yield group
