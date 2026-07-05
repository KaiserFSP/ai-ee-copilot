"""
SQLAlchemy database models and connection management.
"""
import uuid
from datetime import datetime
from sqlalchemy import (
    create_engine, Column, String, Text, Integer, Float, Boolean, ForeignKey, DateTime
)
from sqlalchemy.orm import DeclarativeBase, relationship, Session as DBSession
from config import config


class Base(DeclarativeBase):
    pass


# ---- Project ----
class Project(Base):
    __tablename__ = "projects"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String, nullable=False)
    description = Column(Text, default="")
    phase = Column(String, default="方案设计")  # 方案设计/PCB设计/样机调试/试产跟进/量产支持
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    sessions = relationship("Session", back_populates="project", cascade="all, delete-orphan")
    documents = relationship("Document", back_populates="project", cascade="all, delete-orphan")


# ---- Session (Conversation) ----
class Session(Base):
    __tablename__ = "sessions"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String, ForeignKey("projects.id"), nullable=True)
    title = Column(String, default="新会话")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    is_pinned = Column(Boolean, default=False)

    project = relationship("Project", back_populates="sessions")
    messages = relationship("Message", back_populates="session", cascade="all, delete-orphan", order_by="Message.created_at")


# ---- Message ----
class Message(Base):
    __tablename__ = "messages"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    session_id = Column(String, ForeignKey("sessions.id"), nullable=False)
    role = Column(String, nullable=False)  # user / assistant / system
    content = Column(Text, nullable=False)  # JSON string for structured content
    agent_type = Column(String, nullable=True)  # orchestrator/bom/pcb/test/knowledge
    tokens_used = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    session = relationship("Session", back_populates="messages")


# ---- Document ----
class Document(Base):
    __tablename__ = "documents"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id = Column(String, ForeignKey("projects.id"), nullable=True)
    session_id = Column(String, ForeignKey("sessions.id"), nullable=True)
    filename = Column(String, nullable=False)
    file_path = Column(String, nullable=False)
    file_type = Column(String, nullable=False)  # excel/pdf/image/gerber/other
    file_size = Column(Integer, default=0)
    mime_type = Column(String, default="application/octet-stream")
    parsed_content = Column(Text, nullable=True)  # JSON: structured data after parsing
    created_at = Column(DateTime, default=datetime.utcnow)

    project = relationship("Project", back_populates="documents")


# ---- Knowledge Entry ----
class KnowledgeEntry(Base):
    __tablename__ = "knowledge_entries"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    category = Column(String, nullable=False)  # case/standard/datasheet
    title = Column(String, nullable=False)
    content = Column(Text, nullable=False)
    source = Column(String, nullable=True)
    tags = Column(Text, nullable=True)  # JSON array of tags
    embedding_id = Column(String, nullable=True)  # ID in ChromaDB
    created_at = Column(DateTime, default=datetime.utcnow)


# ---- Engine & Session Factory ----
engine = create_engine(
    f"sqlite:///{config.db_path}",
    connect_args={"check_same_thread": False},
    echo=False,
)

def init_db():
    """Create all tables."""
    Base.metadata.create_all(engine)

def get_db() -> DBSession:
    """Get a new database session."""
    return DBSession(engine)
