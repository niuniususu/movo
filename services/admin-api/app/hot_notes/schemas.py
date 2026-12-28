"""Request schemas for hot-note collection and collector settings."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _http_url(value: str, *, allow_empty: bool = True) -> str:
    text = str(value or '').strip()
    if not text:
        if allow_empty:
            return ''
        raise ValueError('URL is required')
    if not text.lower().startswith(('http://', 'https://')):
        raise ValueError('Only http:// and https:// URLs are supported')
    return text.rstrip('/')


class HotNotesSettingsInput(BaseModel):
    model_config = ConfigDict(extra='ignore')

    cookie: str = Field(default='', max_length=12000)
    clearCookie: bool = False
    signUrl: str = Field(default='', max_length=1000)
    proxyUrl: str = Field(default='', max_length=1000)
    requestTimeoutSeconds: int = Field(default=15, ge=3, le=120)
    requestDelaySeconds: float = Field(default=3.0, ge=0, le=60)
    maxSearchNotes: int = Field(default=10, ge=1, le=20)

    @field_validator('signUrl')
    @classmethod
    def _validate_sign_url(cls, value: str) -> str:
        return _http_url(value)

    @field_validator('proxyUrl')
    @classmethod
    def _validate_proxy_url(cls, value: str) -> str:
        return _http_url(value)


class LinkIngestInput(BaseModel):
    model_config = ConfigDict(extra='ignore')

    text: str = Field(min_length=1, max_length=4000)
    downloadMedia: bool = True


class SearchCollectInput(BaseModel):
    model_config = ConfigDict(extra='ignore')

    keyword: str = Field(min_length=1, max_length=100)
    sort: Literal['general', 'popular', 'latest'] = 'popular'
    noteType: Literal['all', 'image', 'video'] = 'image'
    page: int = Field(default=1, ge=1, le=50)
    limit: int = Field(default=10, ge=1, le=20)
    downloadMedia: bool = True
