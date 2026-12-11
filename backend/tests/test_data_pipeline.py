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
