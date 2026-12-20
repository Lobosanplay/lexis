"""FastAPI dependencies shared by all routers (ADR 0009).

Usage in an endpoint:

    @router.get("/example")
    async def example(settings: SettingsDep) -> ...:
        settings.postgres_port
"""

from typing import Annotated

from fastapi import Depends, Request

from lexis.core.settings import Settings


def get_settings(request: Request) -> Settings:
    """Return the settings of the app handling this request.

    Each app built by `create_app` stores its own `Settings` on `app.state`, so two apps
    (e.g. in tests) never share configuration and there is no global cache to reset.
    """
    settings: object = request.app.state.settings
    # Only possible if an app wasn't built by create_app.
    if not isinstance(settings, Settings):  # pragma: no cover
        raise RuntimeError("app.state.settings missing: build the app with lexis.main.create_app")
    return settings


SettingsDep = Annotated[Settings, Depends(get_settings)]
