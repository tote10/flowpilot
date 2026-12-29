from base64 import b64encode
from time import monotonic

import pytest

from backend.engine.executor import NodeError
from backend.integrations.registry import CONNECTORS
from backend.integrations.sdk import ConnectorContext


@pytest.fixture
def context():
    return ConnectorContext(deadline=monotonic() + 10)


@pytest.mark.parametrize(
    "headers", [["批次", "€ quantity", "accepted"], ["zone", "weight kg", "enabled"]]
)
def test_general_pipeline_with_typed_nested_conditions_and_calculation(
    context, headers
):
    category, amount, enabled = headers
    original = [
        headers,
        [" A ", "2", True],
        [" A ", "2", True],
        ["B", "3", False],
        ["C", "", True],
    ]
    operations = [
        {"operation": "normalize", "column": category},
        {
            "operation": "filter",
            "condition": {
                "mode": "all",
                "conditions": [
                    {
                        "column": amount,
                        "comparison": "ge",
                        "type": "number",
                        "value": 2,
                    },
                    {
                        "mode": "any",
                        "conditions": [
                            {"column": enabled, "comparison": "eq", "value": True}
                        ],
                    },
                ],
            },
        },
        {"operation": "deduplicate", "columns": [category]},
        {
            "operation": "calculate",
            "left": amount,
            "right": amount,
            "name": "total",
            "operator": "multiply",
        },
        {"operation": "select", "columns": ["total", category]},
    ]
    result = CONNECTORS["table.pipeline"].invoke(
        {"rows": original, "operations": operations}, context
    )
    assert result["rows"] == [["total", category], [4.0, "A"]]
    assert (result["input_count"], result["output_count"]) == (4, 1)
    assert original[1] == [" A ", "2", True]


def test_deduplicate_preserves_ambiguous_composite_keys_and_types(context):
    rows = [
        ["key", "region", "label"],
        [None, "north", "none one"],
        [None, "north", "none two"],
        ["", "north", "empty one"],
        ["", "north", "empty two"],
        ["   ", "north", "spaces one"],
        ["   ", "north", "spaces two"],
        ["alpha", None, "missing one"],
        ["alpha", None, "missing two"],
        [7, "west", "number"],
        ["7", "west", "text"],
        ["alpha", "east", "composite first"],
        ["alpha", "south", "composite distinct"],
        ["alpha", "east", "composite duplicate"],
    ]

    result = CONNECTORS["table.pipeline"].invoke(
        {
            "rows": rows,
            "operations": [{"operation": "deduplicate", "columns": ["key", "region"]}],
        },
        context,
    )

    assert (result["input_count"], result["output_count"]) == (13, 12)
    assert [row[2] for row in result["rows"][1:]] == [
        "none one",
        "none two",
        "empty one",
        "empty two",
        "spaces one",
        "spaces two",
        "missing one",
        "missing two",
        "number",
        "text",
        "composite first",
        "composite distinct",
    ]


def test_deduplicate_observes_trim_step_order(context):
    rows = [["key", "id"], [" Ada ", 1], ["Ada", 2]]
    trim_then_deduplicate = CONNECTORS["table.pipeline"].invoke(
        {
            "rows": rows,
            "operations": [
                {"operation": "normalize", "column": "key", "normalization": "trim"},
                {"operation": "deduplicate", "columns": ["key"]},
            ],
        },
        context,
    )
    deduplicate_then_trim = CONNECTORS["table.pipeline"].invoke(
        {
            "rows": rows,
            "operations": [
                {"operation": "deduplicate", "columns": ["key"]},
                {"operation": "normalize", "column": "key", "normalization": "trim"},
            ],
        },
        context,
    )

    assert trim_then_deduplicate["rows"] == [["key", "id"], ["Ada", 1]]
    assert deduplicate_then_trim["rows"] == [["key", "id"], ["Ada", 1], ["Ada", 2]]


def test_deduplicate_can_keep_last_matching_record_in_input_order(context):
    result = CONNECTORS["table.pipeline"].invoke(
        {
            "rows": [
                ["key", "label"],
                ["a", "first a"],
                [None, "blank one"],
                ["b", "only b"],
                ["a", "last a"],
                [None, "blank two"],
            ],
            "operations": [
                {"operation": "deduplicate", "columns": ["key"], "keep": "last"}
            ],
        },
        context,
    )

    assert result["rows"] == [
        ["key", "label"],
        ["b", "only b"],
        ["a", "last a"],
        [None, "blank one"],
        [None, "blank two"],
    ]


def test_invalid_columns_and_numbers_identify_operation(context):
    with pytest.raises(NodeError, match=r"Operation 1 \(rename\): Unknown column"):
        CONNECTORS["table.pipeline"].invoke(
            {
                "rows": [["x"], [1]],
                "operations": [
                    {"operation": "rename", "column": "missing", "name": "a"}
                ],
            },
            context,
        )
    with pytest.raises(NodeError, match="division operands"):
        CONNECTORS["table.pipeline"].invoke(
            {
                "rows": [["a", "b"], [1, 0]],
                "operations": [
                    {
                        "operation": "calculate",
                        "left": "a",
                        "right": "b",
                        "name": "q",
                        "operator": "divide",
                    }
                ],
            },
            context,
        )


@pytest.mark.parametrize("previous_value", [None, "invalid date"])
def test_blank_filter_ignores_previous_typed_comparison(
    context: ConnectorContext, previous_value: str | None
) -> None:
    result = CONNECTORS["table.pipeline"].invoke(
        {
            "rows": [
                ["due", "id"],
                [None, 1],
                ["", 2],
                ["pending", 3],
                ["2026-12-13", 4],
                [False, 5],
                [0, 6],
            ],
            "operations": [
                {
                    "operation": "filter",
                    "condition": {
                        "conditions": [
                            {
                                "column": "due",
                                "comparison": "blank",
                                "type": "date",
                                "value": previous_value,
                            }
                        ]
                    },
                }
            ],
        },
        context,
    )
    assert result["rows"] == [["due", "id"], [None, 1], ["", 2]]
    assert (result["input_count"], result["output_count"]) == (6, 2)


def test_flat_json_roundtrip_with_unicode_and_sparse_records(context):
    content = b64encode('[{"city":"Zürich","ok":true},{"count":3}]'.encode()).decode()
    rows = CONNECTORS["json.read"].invoke({"content": content}, context)["rows"]
    assert rows == [["city", "ok", "count"], ["Zürich", True, None], [None, None, 3]]
    artifact = CONNECTORS["json.write"].invoke({"rows": rows}, context)
    assert (
        CONNECTORS["json.read"].invoke({"content": artifact["content"]}, context)[
            "rows"
        ]
        == rows
    )
    with pytest.raises(NodeError, match="flat records"):
        CONNECTORS["json.read"].invoke(
            {"content": b64encode(b'[{"x": {"y": 4}}]').decode()}, context
        )


def test_left_join_preserves_duplicates_and_does_not_match_nulls(context):
    result = CONNECTORS["table.join"].invoke(
        {
            "rows": [["id", "label"], [1, "A"], [None, "B"], ["1", "C"]],
            "right": [["key", "label"], [1, "D"], [1, "E"], [None, "F"]],
            "left_key": "id",
            "right_key": "key",
            "mode": "left",
        },
        context,
    )
    assert result["rows"] == [
        ["id", "label", "label (right)"],
        [1, "A", "D"],
        [1, "A", "E"],
        [None, "B", None],
        ["1", "C", None],
    ]


def test_studio_preview_uses_workspace_scope_and_real_pipeline(security_client):
    from conftest import WORKSPACE_HEADER, bootstrap

    client, _ = security_client
    bootstrap(client)
    contents = b64encode(b"priority,units\nnow,2\nlater,5\n").decode()
    uploaded = client.post(
        "/api/v1/files",
        headers=WORKSPACE_HEADER,
        json={"filename": "sample.csv", "content": contents},
    )
    assert uploaded.status_code == 201, uploaded.text
    route = f"/api/v1/files/{uploaded.json()['id']}/preview"
    query = {
        "operations": [
            {
                "operation": "filter",
                "condition": {
                    "conditions": [
                        {
                            "column": "units",
                            "type": "number",
                            "comparison": "gt",
                            "value": 2,
                        }
                    ]
                },
            }
        ]
    }
    result = client.post(route, headers=WORKSPACE_HEADER, json=query)
    assert result.status_code == 200, result.text
    assert result.json()["output_rows"] == [["later", "5"]]
    assert result.json()["input_count"] == 2
    first = client.post(route, headers=WORKSPACE_HEADER, json={"limit": 1}).json()
    assert first["output_rows"] == [["now", "2"]]
    assert first["window_limited"] is True
    second = client.post(
        route, headers=WORKSPACE_HEADER, json={"offset": 1, "limit": 1}
    ).json()
    assert second["output_rows"] == [["later", "5"]]
    assert second["window_limited"] is False
    other = client.post("/api/v1/workspaces", json={"name": "Other workspace"}).json()[
        "id"
    ]
    assert (
        client.post(route, headers={"X-Workspace-Id": other}, json=query).status_code
        == 404
    )


def test_headerless_grouping_and_append_reuse(context):
    data = CONNECTORS["table.pipeline"].invoke(
        {
            "rows": [["north", 2], ["north", 3], ["south", 9]],
            "header": False,
            "operations": [
                {
                    "operation": "group",
                    "group_by": ["Column 1"],
                    "measures": [
                        {"name": "Sum", "operation": "sum", "column": "Column 2"}
                    ],
                }
            ],
        },
        context,
    )
    assert data["rows"] == [["Column 1", "Sum"], ["north", 5], ["south", 9]]
    assert data["input_count"] == 3
    assert CONNECTORS["table.combine"].invoke(
        {
            "rows": [["zone"], [" north "]],
            "right": [["zone"], ["south"]],
        },
        context,
    )["rows"] == [["zone"], [" north "], ["south"]]
