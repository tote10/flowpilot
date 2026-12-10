"""Private, bounded English OCR service for FlowPilot's pdf.ocr connector."""

import base64
import json
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

MAX_PDF = 128 * 1024
MAX_REQUEST = 4 * ((MAX_PDF + 2) // 3) + 256
MAX_TEXT = 16000


def recognize(pdf: bytes, pages: list[int]) -> list[str]:
    deadline = monotonic() + 4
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

    with TemporaryDirectory() as directory:
        source = Path(directory) / "document.pdf"
        source.write_bytes(pdf)
        for page in pages:
            image = Path(directory) / "page"
            output = Path(directory) / "result"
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
            run(["tesseract", str(image.with_suffix(".png")), str(output), "-l", "eng"])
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
        if self.path != "/ocr":
            self.reply(404, {"error": "Unknown path"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_REQUEST or self.headers.get("Transfer-Encoding"):
                raise ValueError
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict) or not isinstance(body.get("content"), str):
                raise TypeError
            pdf = base64.b64decode(body["content"], validate=True)
            pages = body.get("pages")
            if (
                not isinstance(pages, list)
                or not 1 <= len(pages) <= 3
                or any(type(page) is not int or not 1 <= page <= 20 for page in pages)
                or len(set(pages)) != len(pages)
                or not pdf.startswith(b"%PDF-")
                or len(pdf) > MAX_PDF
            ):
                raise ValueError
            text = recognize(pdf, pages)
        except (
            TypeError,
            ValueError,
            OSError,
            RecursionError,
            subprocess.SubprocessError,
        ):
            self.reply(422, {"error": "PDF OCR request failed or exceeded its limits"})
            return
        self.reply(200, {"pages": text})

    def log_message(self, *_args: object) -> None:
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8090), Handler).serve_forever()
