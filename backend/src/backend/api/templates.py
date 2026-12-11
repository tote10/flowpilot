from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import JsonValue, TypeAdapter

from backend.api.access import SignedIn
from backend.schemas.workflows import StrictModel, WorkflowWrite

router = APIRouter(prefix="/templates", tags=["templates"])


class TemplateFile(StrictModel):
    input: str
    sample: str


class TemplateCredential(StrictModel):
    node_id: str
    kind: str


class Template(StrictModel):
    id: str
    name: str
    category: str
    files: list[TemplateFile]
    parameters: dict[str, str]
    configuration: list[str]
    credentials: list[TemplateCredential]
    connectors: list[str]
    sample_input: dict[str, JsonValue]
    expected: str


class TemplateDetail(Template):
    workflow: WorkflowWrite


CATALOG = TypeAdapter(list[Template])


def catalog(root: Path) -> list[Template]:
    return CATALOG.validate_json((root / "template-catalog.json").read_bytes())


def get_template(root: Path, template_id: str) -> Template:
    for item in catalog(root):
        if item.id == template_id:
            return item
    raise HTTPException(404, "Template not found")


@router.get("", response_model=list[Template])
def list_templates(request: Request, _user: SignedIn) -> list[Template]:
    return catalog(request.app.state.settings.template_root)


@router.get("/{template_id}", response_model=TemplateDetail)
def template_detail(
    template_id: str, request: Request, _user: SignedIn
) -> TemplateDetail:
    root = request.app.state.settings.template_root
    item = get_template(root, template_id)
    workflow = WorkflowWrite.model_validate_json(
        (root / "templates" / f"{item.id}.json").read_bytes()
    )
    return TemplateDetail(**item.model_dump(), workflow=workflow)


@router.get("/{template_id}/samples/{filename}", response_class=FileResponse)
def sample_file(
    template_id: str, filename: str, request: Request, _user: SignedIn
) -> FileResponse:
    root = request.app.state.settings.template_root
    item = get_template(root, template_id)
    if filename not in {entry.sample for entry in item.files}:
        raise HTTPException(404, "Template sample not found")
    return FileResponse(
        root / "samples" / filename,
        filename=filename,
        media_type="application/octet-stream",
    )
