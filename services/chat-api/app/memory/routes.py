from typing import Literal
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field, ConfigDict

from app.services.end_user_session import resolve_session_user
from app.core.db import get_db
from app.core.tenant import resolve_main_id
from .personal import Personal

router = APIRouter(prefix="/memory", tags=["memory"])


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0)
    action: Literal["enable", "disable", "clear", "summary", "edit_item", "delete_item"]
    content: str = Field(default="", max_length=180000)
    item_id: str = Field(default="", max_length=128)


async def owner(authorization: str | None = Header(default=None)):
    auth = await resolve_session_user(authorization)
    return Personal(get_db(), resolve_main_id(auth["main_id"]), str(auth["user"]["_id"]))


@router.get("")
async def read(store: Personal = Depends(owner)):
    return await store.present(await store.read())


@router.post("")
async def update(change: Change, store: Personal = Depends(owner)):
    return await store.present(await store.change(**change.model_dump()))
