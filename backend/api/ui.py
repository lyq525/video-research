"""Serve the compiled Vue 3 application from the same origin as the API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, FileResponse

from .deps import get_container

router = APIRouter(tags=["ui"])


@router.get("/", response_class=HTMLResponse)
@router.get("/library", response_class=HTMLResponse)
@router.get("/system", response_class=HTMLResponse)
def frontend(container=Depends(get_container)):
    entry = container.settings.frontend_dist / "index.html"
    if not entry.is_file():
        return HTMLResponse(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>视界 VidScope</title>'
            '<h1>Vue3 前端尚未构建</h1><p>在 frontend 目录准备依赖并执行 npm run build，'
            '然后刷新页面。API 文档仍可访问：<a href="/api/docs">/api/docs</a></p></html>',
            status_code=503,
        )
    return FileResponse(entry, media_type="text/html")
