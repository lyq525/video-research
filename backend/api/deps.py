"""FastAPI 依赖：从 app.state 取组合根中的服务。"""

from __future__ import annotations

from fastapi import Request

from ..container import Container


def get_container(request: Request) -> Container:
    return request.app.state.container
