from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from operator import ge, gt, le, lt
from time import monotonic, sleep

from pydantic import JsonValue

from backend.engine.graph import REFERENCE, node_groups, plan_graph
from backend.engine.json_data import json_size
from backend.schemas.workflows import (
    Definition,
    Edge,
    HttpConfig,
    IntegrationConfig,
    Node,
    Step,
    SubworkflowConfig,
)

MAX_EXECUTION_OUTPUT_BYTES = 1024 * 1024
ORDER_COMPARISONS = {"gt": gt, "ge": ge, "lt": lt, "le": le}


class NodeError(Exception):
    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


def resolve(value: JsonValue, outputs: dict[str, JsonValue]) -> JsonValue:
    if isinstance(value, list):
        return [resolve(item, outputs) for item in value]
    if isinstance(value, dict):
        return {key: resolve(item, outputs) for key, item in value.items()}
    if isinstance(value, str) and (match := REFERENCE.fullmatch(value)):
        current: JsonValue = outputs
        for key in match[1].split("."):
            if isinstance(current, dict) and key in current:
                current = current[key]
            elif (
                isinstance(current, list)
                and key.isascii()
                and key.isdecimal()
                and len(key) <= 9
                and int(key) < len(current)
            ):
                current = current[int(key)]
            else:
                raise NodeError(f"Missing reference: {match[0]}")
        return current
    return value


def json_equal(left: JsonValue, right: JsonValue) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            json_equal(value, right[key]) for key, value in left.items()
        )
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            json_equal(first, second) for first, second in zip(left, right)
        )
    return left == right


def execute_node(
    node: Node,
    outputs: dict[str, JsonValue],
    http: Callable[[HttpConfig, JsonValue, str], JsonValue],
    integration: Callable[[IntegrationConfig, dict[str, JsonValue]], JsonValue] | None,
    subworkflow: Callable[[SubworkflowConfig, JsonValue], JsonValue] | None,
    deadline: float,
) -> JsonValue:
    if node.type == "trigger":
        return outputs["input"]
    if node.type == "transform":
        return resolve(node.config.value, outputs)
    if node.type == "condition":
        left = resolve(node.config.left, outputs)
        right = resolve(node.config.right, outputs)
        operator = node.config.operator
        if operator in {"eq", "ne"}:
            equal = json_equal(left, right)
            return equal if operator == "eq" else not equal
        if type(left) not in {int, float} or type(right) not in {int, float}:
            raise NodeError("Ordered comparisons require two numbers")
        return ORDER_COMPARISONS[operator](left, right)

    if node.type == "for_each":
        items = resolve(node.config.items, outputs)
        if not isinstance(items, list):
            raise NodeError("For each requires an array")
        if len(items) > node.config.limit:
            raise NodeError("For each exceeds its item limit")
        result = []
        remaining = 256 * 1024
        for index, item in enumerate(items):
            if monotonic() >= deadline:
                raise NodeError("Execution time limit exceeded")
            value = resolve(
                node.config.value, {**outputs, "item": item, "index": index}
            )
            try:
                remaining -= json_size(value)
            except ValueError as exc:
                raise NodeError(str(exc)) from None
            if remaining < 0:
                raise NodeError("For each output exceeds 256 KiB")
            result.append(value)
        return result

    if node.type == "subworkflow":
        if subworkflow is None:
            raise NodeError("Subworkflow runner unavailable")
        return subworkflow(node.config, resolve(node.config.input, outputs))

    if node.type == "integration":
        if integration is None:
            raise NodeError("Integration runner unavailable")
        params = resolve(node.config.params, outputs)
        assert isinstance(params, dict)
        return integration(node.config, params)

    url = resolve(node.config.url, outputs)
    if not isinstance(url, str) or len(url) > 2048:
        raise NodeError("HTTP URL must resolve to a string of at most 2048 characters")
    body = resolve(node.config.body, outputs)
    try:
        json_size(body)
    except ValueError as exc:
        raise NodeError(str(exc)) from None
    return http(node.config, body, url)


def edge_active(edge: Edge, outputs: dict[str, JsonValue]) -> bool:
    if edge.source not in outputs:
        return False
    if edge.branch is None:
        return True
    return outputs[edge.source] is (edge.branch == "true")


def execute(
    definition: Definition,
    payload: JsonValue,
    http: Callable[[HttpConfig, JsonValue, str], JsonValue],
    record: Callable[[Step], None],
    deadline: float,
    *,
    is_cancelled: Callable[[], bool] | None = None,
    integration: Callable[[IntegrationConfig, dict[str, JsonValue]], JsonValue]
    | None = None,
    subworkflow: Callable[[SubworkflowConfig, JsonValue], JsonValue] | None = None,
    consume_step: Callable[[], None] | None = None,
) -> str | None:
    nodes, incoming = plan_graph(definition)
    outputs = {"input": payload}
    remaining_bytes = MAX_EXECUTION_OUTPUT_BYTES

    def run_node(node: Node) -> Step:
        if incoming[node.id] and not any(
            edge_active(edge, outputs) for edge in incoming[node.id]
        ):
            return Step(node_id=node.id, status="skipped", attempts=0)
        recoverable = node.type in {"http", "integration"}
        retries = node.config.retries if recoverable else 0
        capture_error = recoverable and node.config.on_error == "output"
        for attempt in range(1, retries + 2):
            if attempt > 1 and is_cancelled is not None and is_cancelled():
                return Step(node_id=node.id, status="skipped", attempts=attempt - 1)
            if monotonic() >= deadline:
                return Step(
                    node_id=node.id,
                    status="failed",
                    attempts=attempt - 1,
                    error="Execution time limit exceeded",
                )
            try:
                output = execute_node(
                    node, outputs, http, integration, subworkflow, deadline
                )
                if monotonic() >= deadline:
                    raise NodeError("Execution time limit exceeded")
                if capture_error:
                    output = {"ok": True, "value": output, "error": None}
                return Step(
                    node_id=node.id, status="succeeded", attempts=attempt, output=output
                )
            except NodeError as exc:
                if exc.retryable and attempt <= retries:
                    sleep(min(2 ** (attempt - 1), max(0, deadline - monotonic())))
                    continue
                if capture_error and monotonic() < deadline:
                    return Step(
                        node_id=node.id,
                        status="handled",
                        attempts=attempt,
                        output={"ok": False, "value": None, "error": str(exc)},
                        error=str(exc),
                    )
                return Step(
                    node_id=node.id, status="failed", attempts=attempt, error=str(exc)
                )
        raise AssertionError("Node execution did not report a result")

    for group in node_groups(nodes, incoming, definition.parallelism):
        if is_cancelled is not None and is_cancelled():
            return None
        if consume_step is not None:
            for _node in group:
                consume_step()
        if len(group) == 1:
            results = [run_node(group[0])]
        else:
            with ThreadPoolExecutor(max_workers=len(group)) as workers:
                results = list(workers.map(run_node, group))
        failure = None
        for node, step in zip(group, results, strict=True):
            if step.status in {"succeeded", "handled"}:
                try:
                    remaining_bytes -= json_size(step.output)
                    if remaining_bytes < 0:
                        raise ValueError("Execution outputs exceeded 1 MiB")
                except ValueError as exc:
                    step = Step(
                        node_id=node.id,
                        status="failed",
                        attempts=step.attempts,
                        error=str(exc),
                    )
                else:
                    outputs[node.id] = step.output
            record(step)
            if step.status == "failed" and failure is None:
                failure = f"{node.label}: {step.error}"
        if failure is not None:
            return failure
    return None
