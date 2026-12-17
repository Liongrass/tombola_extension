from http import HTTPStatus

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from lnbits.core.views.generic import index
from lnbits.decorators import check_user_exists
from lnbits.helpers import template_renderer

from .crud import get_tombola, get_tombola_by_display_id
from .services import display_view, public_view

tombola_generic_router = APIRouter()

# Organizer dashboard: an LNbits SPA page (static/routes.json).
tombola_generic_router.add_api_route(
    "/", methods=["GET"], endpoint=index, dependencies=[Depends(check_user_exists)]
)


def tombola_renderer():
    return template_renderer(["tombola/templates"])


@tombola_generic_router.get("/{tombola_id}", response_class=HTMLResponse)
async def tombola_device(request: Request, tombola_id: str):
    """The public selling screen, opened on the device (or in the TPoS wrapper)."""
    tombola = await get_tombola(tombola_id)
    if not tombola:
        raise HTTPException(HTTPStatus.NOT_FOUND, "Tombola does not exist.")
    view = await public_view(tombola)
    response = tombola_renderer().TemplateResponse(
        request,
        "tombola/device.html",
        {"tombola": view.model_dump(mode="json"), "tombola_name": tombola.name},
    )
    # Hides the account UI on the public page; not a security measure.
    response.set_cookie("is_lnbits_user_authorized", "false", path=request.url.path)
    return response


@tombola_generic_router.get("/display/{display_id}", response_class=HTMLResponse)
async def tombola_display(request: Request, display_id: str):
    """A read-only venue screen: the current pot and tickets sold, kept live.

    Addressed by the display ID, so showing it never reveals the selling ID.
    """
    tombola = await get_tombola_by_display_id(display_id)
    if not tombola:
        raise HTTPException(HTTPStatus.NOT_FOUND, "Display does not exist.")
    view = await display_view(tombola)
    response = tombola_renderer().TemplateResponse(
        request,
        "tombola/display.html",
        {"display": view.model_dump(mode="json"), "tombola_name": tombola.name},
    )
    response.set_cookie("is_lnbits_user_authorized", "false", path=request.url.path)
    return response
