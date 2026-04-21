from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field

from fastapi import Request, Response
from fastapi.responses import Response as FastAPIResponse

from app.config import Settings, get_settings
from app.mock_data import SAMPLE_DRAFT_EXTRACTION, clone_mock_invoices
from app.schemas import DraftExtraction, InvoiceRecord
from app.security import create_workspace_cookie_value, verify_workspace_cookie_value


@dataclass
class PreviewAsset:
    content: bytes
    mime_type: str


@dataclass
class WorkspaceState:
    invoices: list[InvoiceRecord] = field(default_factory=clone_mock_invoices)
    draft: DraftExtraction | None = None
    previews: dict[str, PreviewAsset] = field(default_factory=dict)


WORKSPACE_STORE: dict[str, WorkspaceState] = {}


def _settings() -> Settings:
    return get_settings()


def get_or_create_workspace_id(request: Request) -> tuple[str, str | None]:
    cookie_value = request.cookies.get(_settings().workspace_cookie_name)
    workspace_id = verify_workspace_cookie_value(cookie_value)
    if workspace_id is not None:
        return workspace_id, None
    workspace_id = str(uuid.uuid4())
    return workspace_id, create_workspace_cookie_value(workspace_id)


def attach_workspace_cookie(response: Response | FastAPIResponse, cookie_value: str | None) -> None:
    if cookie_value is None:
        return
    settings = _settings()
    response.set_cookie(
        settings.workspace_cookie_name,
        cookie_value,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        path="/",
        max_age=60 * 60 * 24 * 30,
    )


def get_workspace_state(request: Request) -> tuple[str, WorkspaceState, str | None]:
    workspace_id, cookie_value = get_or_create_workspace_id(request)
    if workspace_id not in WORKSPACE_STORE:
        WORKSPACE_STORE[workspace_id] = WorkspaceState()
    return workspace_id, WORKSPACE_STORE[workspace_id], cookie_value


def list_demo_invoices(workspace: WorkspaceState) -> list[InvoiceRecord]:
    return [InvoiceRecord.model_validate(item.model_dump()) for item in copy.deepcopy(workspace.invoices)]


def save_demo_invoices(workspace: WorkspaceState, invoices: list[InvoiceRecord]) -> None:
    workspace.invoices = [InvoiceRecord.model_validate(item.model_dump()) for item in invoices]


def store_preview(workspace_id: str, workspace: WorkspaceState, content: bytes, mime_type: str) -> str:
    preview_id = str(uuid.uuid4())
    workspace.previews[preview_id] = PreviewAsset(content=content, mime_type=mime_type)
    return f"{_settings().temp_preview_path_prefix}/{workspace_id}/{preview_id}"


def clear_workspace_draft(workspace: WorkspaceState) -> None:
    workspace.draft = None


def set_workspace_draft(workspace: WorkspaceState, draft: DraftExtraction | None) -> None:
    workspace.draft = DraftExtraction.model_validate(draft.model_dump()) if draft is not None else None


def get_review_draft(workspace: WorkspaceState) -> DraftExtraction:
    if workspace.draft is None:
        return DraftExtraction.model_validate(SAMPLE_DRAFT_EXTRACTION.model_dump())
    return DraftExtraction.model_validate(workspace.draft.model_dump())


def resolve_preview(workspace_id: str, preview_id: str) -> PreviewAsset | None:
    workspace = WORKSPACE_STORE.get(workspace_id)
    if workspace is None:
        return None
    return workspace.previews.get(preview_id)
