"""页面路由：单页应用只有一页，由 Jinja2 渲染骨架。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.templating import Jinja2Templates

from ..deps import get_settings

router = APIRouter()
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[1] / "templates"))


@router.get("/", include_in_schema=False)
def index(request: Request, settings=Depends(get_settings)):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "current_year": datetime.now().year,
            "min_buy_year": settings.min_buy_year,
            "asset_version": request.app.state.asset_version,
        },
    )
