import asyncio

from fastapi import APIRouter
from loguru import logger

from .crud import db
from .tasks import on_invoice_paid
from .views import tombola_generic_router
from .views_api import tombola_api_router

tombola_ext: APIRouter = APIRouter(prefix="/tombola", tags=["Tombola"])
tombola_ext.include_router(tombola_api_router)
# The generic router has the catch-all "/{tombola_id}" device page, so it goes last.
tombola_ext.include_router(tombola_generic_router)

tombola_static_files = [
    {
        "path": "/tombola/static",
        "name": "tombola_static",
    }
]

scheduled_tasks: list[asyncio.Task] = []


def tombola_stop():
    for task in scheduled_tasks:
        try:
            task.cancel()
        except Exception as ex:
            logger.warning(ex)


def tombola_start():
    from lnbits.task_manager import task_manager

    task = task_manager.register_invoice_listener(on_invoice_paid, "ext_tombola")
    scheduled_tasks.append(task)


__all__ = [
    "db",
    "tombola_ext",
    "tombola_start",
    "tombola_static_files",
    "tombola_stop",
]
