from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import config
from .database import Base, engine
from .routes import images, chat, ask

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Photo Generation API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(images.router, prefix="/api/images", tags=["images"])
app.include_router(chat.router, prefix="/api/chat", tags=["chat"])
# Adapter for the Jarvis frontend (Jarvis_6.html) — see app/routes/ask.py for the contract.
app.include_router(ask.router, prefix="/ask", tags=["ask"])


@app.get("/health")
def health():
    return {"status": "ok"}
