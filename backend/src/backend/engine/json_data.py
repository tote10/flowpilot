import json

from pydantic import JsonValue

MAX_JSON_BYTES = 256 * 1024


def json_size(value: JsonValue) -> int:
    remaining = MAX_JSON_BYTES
    try:
        for chunk in json.JSONEncoder(ensure_ascii=False, allow_nan=False).iterencode(
            value
        ):
            remaining -= len(chunk.encode())
            if remaining < 0:
                raise ValueError("JSON exceeds 256 KiB")
        return MAX_JSON_BYTES - remaining
    except RecursionError:
        raise ValueError("JSON is nested too deeply") from None
    except UnicodeError:
        raise ValueError("JSON contains invalid Unicode") from None
