"""Private, bounded multilingual OCR service for FlowPilot's pdf.ocr connector."""

import base64
import json
import subprocess
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import parse_qs, urlsplit

MAX_PDF = 128 * 1024
MAX_REQUEST = 4 * ((MAX_PDF + 2) // 3) + 256
MAX_TEXT = 16000
MAX_BINARY = 10 * 1024**2
LANGUAGES = {"eng", "fra", "amh"}


@lru_cache(maxsize=1)
def installed_languages() -> set[str]:
    output = subprocess.check_output(
        ["tesseract", "--list-langs"], timeout=2, stderr=subprocess.DEVNULL, text=True
    )
    return set(output.splitlines()[1:])


def recognize(source: Path, pages: list[int], languages: list[str]) -> list[str]:
    deadline = monotonic() + 20
    result = []

    def run(args: list[str]) -> None:
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError
        subprocess.run(
            args,
            check=True,
            timeout=remaining,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    for page in pages:
        image = source.parent / "page"
        output = source.parent / "result"
        run(
            [
                "pdftoppm",
                "-f",
                str(page),
                "-l",
                str(page),
                "-scale-to",
                "1600",
                "-singlefile",
                "-png",
                str(source),
                str(image),
            ]
        )
        run(
            [
                "tesseract",
                str(image.with_suffix(".png")),
                str(output),
                "-l",
                "+".join(languages),
            ]
        )
        with output.with_suffix(".txt").open("rb") as result_file:
            value = result_file.read(MAX_TEXT + 1)
        if len(value) > MAX_TEXT:
            raise ValueError
        result.append(value.decode("utf-8"))
        image.with_suffix(".png").unlink()
        output.with_suffix(".txt").unlink()
    return result


class Handler(BaseHTTPRequestHandler):
    def setup(self) -> None:
        self.request.settimeout(5)
        super().setup()

    def reply(self, status: int, body: dict[str, object]) -> None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        target = urlsplit(self.path)
        if target.path != "/ocr":
            self.reply(404, {"error": "Unknown path"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            binary = self.headers.get("Content-Type") == "application/octet-stream"
            if not 0 < length <= (
                MAX_BINARY if binary else MAX_REQUEST
            ) or self.headers.get("Transfer-Encoding"):
                raise ValueError
            with TemporaryDirectory() as directory:
                source = Path(directory) / "document.pdf"
                if binary:
                    query = parse_qs(
                        target.query, max_num_fields=2, strict_parsing=True
                    )
                    pages = [int(part) for part in query["pages"][0].split(",")]
                    languages = query.get("languages", ["eng"])[0].split("+")
                    with source.open("wb") as output:
                        remaining = length
                        deadline = monotonic() + 8
                        while remaining:
                            if monotonic() >= deadline:
                                raise TimeoutError
                            chunk = self.rfile.read(min(remaining, 64 * 1024))
                            if not chunk:
                                raise ValueError
                            output.write(chunk)
                            remaining -= len(chunk)
                else:
                    body = json.loads(self.rfile.read(length))
                    if not isinstance(body, dict) or not isinstance(
                        body.get("content"), str
                    ):
                        raise TypeError
                    pdf = base64.b64decode(body["content"], validate=True)
                    if len(pdf) > MAX_PDF:
                        raise ValueError
                    source.write_bytes(pdf)
                    pages = body.get("pages")
                    languages = body.get("languages", ["eng"])
                with source.open("rb") as uploaded:
                    signature = uploaded.read(5)
                if (
                    not isinstance(pages, list)
                    or not 1 <= len(pages) <= 3
                    or any(
                        type(page) is not int or not 1 <= page <= 20 for page in pages
                    )
                    or len(set(pages)) != len(pages)
                    or signature != b"%PDF-"
                    or not isinstance(languages, list)
                    or not 1 <= len(languages) <= 3
                    or any(
                        not isinstance(code, str) or code not in LANGUAGES
                        for code in languages
                    )
                    or len(set(languages)) != len(languages)
                ):
                    raise ValueError
                if not set(languages) <= installed_languages():
                    self.reply(
                        422, {"error": "Requested OCR language data is not installed"}
                    )
                    return
                text = recognize(source, pages, languages)
        except (
            TypeError,
            ValueError,
            OSError,
            RecursionError,
            KeyError,
            subprocess.SubprocessError,
        ):
            self.reply(422, {"error": "PDF OCR request failed or exceeded its limits"})
            return
        self.reply(200, {"pages": text})

    def log_message(self, *_args: object) -> None:
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8090), Handler).serve_forever()
