"""EXBOT API process."""

import asyncio
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from app import __version__
from app.api.router import router
from app.config import get_settings
from app.database import init_db
from app.logging_config import configure_logging
from app.market_data.service import QUOTES, STREAM
from app.security import decode_access_token
from app.services.runtime import bot_loop, news_loop, stream_loop

configure_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    app.state.tasks = [
        asyncio.create_task(bot_loop()),
        asyncio.create_task(news_loop()),
        asyncio.create_task(stream_loop()),
    ]
    yield
    for task in app.state.tasks:
        task.cancel()
    for task in app.state.tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="EXBOT", version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)

    @app.websocket("/api/ws/market")
    async def market_socket(websocket: WebSocket):
        await websocket.accept()
        try:
            hello = await asyncio.wait_for(websocket.receive_text(), timeout=8)
            payload = json.loads(hello)
            decode_access_token(payload.get("token") or "")
        except Exception:
            await websocket.close(code=4401)
            return
        try:
            while True:
                quotes = [quote.as_dict() for quote in QUOTES.values()]
                await websocket.send_json({"type": "quotes", "quotes": quotes, "stream": STREAM["state"]})
                await asyncio.sleep(2)
        except WebSocketDisconnect:
            return

    return app


app = create_app()
