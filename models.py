import uuid
from datetime import datetime

from sqlalchemy import Column, String, DateTime, Integer

from .database import Base


def gen_id():
    return uuid.uuid4().hex


class Image(Base):
    __tablename__ = "images"

    id = Column(String, primary_key=True, default=gen_id)
    filename = Column(String, nullable=False)
    prompt = Column(String, nullable=True)       # null for uploaded (non-generated) photos
    source = Column(String, nullable=False)       # "generated" or "uploaded"
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(String, primary_key=True, default=gen_id)
    created_at = Column(DateTime, default=datetime.utcnow)


class Message(Base):
    __tablename__ = "messages"

    id = Column(String, primary_key=True, default=gen_id)
    conversation_id = Column(String, nullable=False, index=True)
    role = Column(String, nullable=False)  # "user" or "assistant"
    content = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
