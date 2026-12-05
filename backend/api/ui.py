"""服务端渲染页面路由（无前端构建步骤，简化部署）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from .deps import get_container

router = APIRouter(tags=["ui"])


def _templates(container) -> Jinja2Templates:
    return Jinja2Templates(directory=str(container.settings.templates_dir))


@router.get("/", response_class=HTMLResponse)
def index(request: Request, container=Depends(get_container)):
    return _templates(container).TemplateResponse(
        request,
        "index.html",
        {"page": "search", "app_name": container.settings.app_name,
         "version": container.settings.version, "default_alpha": container.settings.alpha},
    )


@router.get("/library", response_class=HTMLResponse)
def library(request: Request, container=Depends(get_container)):
    return _templates(container).TemplateResponse(
        request,
        "library.html",
        {"page": "library", "app_name": container.settings.app_name, "version": container.settings.version},
    )


@router.get("/system", response_class=HTMLResponse)
def system_page(request: Request, container=Depends(get_container)):
    return _templates(container).TemplateResponse(
        request,
        "system.html",
        {"page": "system", "app_name": container.settings.app_name, "version": container.settings.version},
    )
