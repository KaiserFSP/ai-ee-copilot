"""
FastAPI application — main entry point for the AI-EE-Copilot backend.
"""
import json
import uuid
import asyncio
from pathlib import Path
from datetime import datetime
from typing import Optional, List
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, UploadFile, HTTPException, Query
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import aiofiles

from config import config
from db import init_db, get_db, Project, Session, Message, Document
from agents import setup_orchestrator, Orchestrator
from knowledge import get_chroma_store, seed_knowledge_base
from engineers import get_rule_checker, get_all_rules
from core.output_enforcer import get_confidence_scorer
from mcp_server import get_mcp_server, get_mcp_transport


# ---- Lifespan ----
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup/shutdown."""
    # Startup
    print(f"[Backend] Starting AI-EE-Copilot backend...")
    print(f"[Backend] Data directory: {config.data_dir}")
    init_db()
    print(f"[Backend] Database initialized at: {config.db_path}")

    # Initialize orchestrator
    app.state.orchestrator = setup_orchestrator()
    print(f"[Backend] Orchestrator ready with agents: {list(app.state.orchestrator.agents.keys())}")

    # Initialize MCP Server — the single source of truth for all engineering tools
    mcp = get_mcp_server()
    mcp.register_all_builtin_tools()
    app.state.mcp_server = mcp
    app.state.mcp_transport = get_mcp_transport()
    print(f"[Backend] MCP Server ready: {mcp.SERVER_NAME} v{mcp.SERVER_VERSION} ({len(mcp.list_tools())} tools)")

    # Initialize engineering rules engine
    rules = get_all_rules()
    print(f"[Backend] Rules engine loaded: {len(rules)} engineering rules")

    # Verify confidence scorer
    scorer = get_confidence_scorer()
    print(f"[Backend] Confidence scorer ready")

    yield

    # Shutdown
    print(f"[Backend] Shutting down...")


# ---- App ----
app = FastAPI(
    title="AI电子工程师副驾驶",
    description="多Agent协作的电子工程智能助手后端服务",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- Health Check ----
@app.get("/health")
async def health_check():
    llm_client = None
    try:
        from core.llm_client import get_llm_client
        llm_client = get_llm_client()
        llm_info = {
            "provider": config.llm.provider,
            "model": config.llm.model,
            "base_url": config.llm.base_url or "https://api.anthropic.com",
            "has_api_key": bool(config.llm.api_key),
        }
    except Exception:
        llm_info = {"error": "LLM client not initialized"}

    return {
        "status": "ok",
        "timestamp": datetime.now().isoformat(),
        "llm": llm_info,
        "mcp_tools": len(app.state.mcp_server.list_tools()) if hasattr(app.state, 'mcp_server') else 0,
    }


# ---- Chat Endpoint (SSE Streaming) ----
class ChatRequest(BaseModel):
    sessionId: str
    message: str
    projectId: Optional[str] = None
    fileIds: Optional[List[str]] = None
    context: Optional[dict] = None


def _derive_session_title(message: str) -> str:
    """Derive a session title from the first user message."""
    clean = message.strip()
    if len(clean) > 30:
        return clean[:30] + "..."
    return clean or "新会话"


@app.post("/api/chat/send")
async def chat_send(request: ChatRequest):
    """Send a message and get streaming agent response."""
    orchestrator: Orchestrator = app.state.orchestrator
    session_id = request.sessionId

    # Save user message to DB
    user_content = json.dumps(
        [{"type": "text", "text": request.message}], ensure_ascii=False
    )
    db = get_db()
    try:
        user_msg = Message(
            session_id=session_id,
            role="user",
            content=user_content,
        )
        db.add(user_msg)
        session = db.query(Session).filter(Session.id == session_id).first()
        if session:
            session.updated_at = datetime.utcnow()
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"[Chat] Failed to save user message: {e}")
    finally:
        db.close()

    async def event_stream():
        full_response = ""
        agent_type = None
        try:
            # Execute orchestrator with streaming — yields events as they happen
            async for sse_event in orchestrator.execute_stream(
                user_message=request.message,
                context=request.context,
            ):
                # Track the full response content
                if sse_event.get("event") == "message":
                    full_response += sse_event.get("content", "")
                if sse_event.get("agentType"):
                    agent_type = sse_event.get("agentType")

                yield format_sse(sse_event["event"], {
                    k: v for k, v in sse_event.items() if k != "event"
                })

            # Save assistant message to DB after streaming completes
            if full_response.strip():
                db2 = get_db()
                try:
                    assistant_content = json.dumps(
                        [{"type": "text", "text": full_response}], ensure_ascii=False
                    )
                    assistant_msg = Message(
                        session_id=session_id,
                        role="assistant",
                        content=assistant_content,
                        agent_type=agent_type,
                    )
                    db2.add(assistant_msg)
                    session = db2.query(Session).filter(Session.id == session_id).first()
                    if session:
                        session.updated_at = datetime.utcnow()
                        # Auto-title: only update if session still has default title
                        if session.title == "新会话":
                            session.title = _derive_session_title(request.message)
                    db2.commit()
                except Exception as e:
                    db2.rollback()
                    print(f"[Chat] Failed to save assistant message: {e}")
                finally:
                    db2.close()

        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print(f"[Chat] ERROR: {e}\n{tb}")
            yield format_sse("error", {"message": str(e), "traceback": tb[:500]})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def format_sse(event: str, data: dict) -> str:
    """Format a Server-Sent Event."""
    payload = {"event": event, "data": data}
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


# ---- File Upload ----
@app.post("/api/files/upload")
async def upload_file(file: UploadFile = File(...)):
    """Upload a file for analysis."""
    # Generate unique filename
    file_id = str(uuid.uuid4())
    ext = Path(file.filename).suffix if file.filename else ""
    saved_name = f"{file_id}{ext}"
    saved_path = config.uploads_dir / saved_name

    # Save file
    async with aiofiles.open(saved_path, "wb") as f:
        content = await file.read()
        await f.write(content)

    # Detect file type
    file_type = detect_file_type(file.filename or "", file.content_type or "")

    # Save to database
    db = get_db()
    try:
        doc = Document(
            id=file_id,
            filename=file.filename,
            file_path=str(saved_path),
            file_type=file_type,
            file_size=len(content),
            mime_type=file.content_type or "application/octet-stream",
        )
        db.add(doc)
        db.commit()
    finally:
        db.close()

    return {
        "fileId": file_id,
        "filePath": str(saved_path),
        "filename": file.filename,
        "fileType": file_type,
        "fileSize": len(content),
    }


def detect_file_type(filename: str, mime_type: str) -> str:
    """Detect the file type from filename and mime type."""
    ext = filename.lower().split(".")[-1] if "." in filename else ""

    if ext in ("xlsx", "xls", "csv"):
        return "excel"
    elif ext == "pdf":
        return "pdf"
    elif ext in ("png", "jpg", "jpeg", "gif", "bmp", "webp"):
        return "image"
    elif ext in ("gbr", "gbl", "gtl", "gbs", "gbo", "gko"):
        return "gerber"
    else:
        return "other"


# ---- Project Endpoints ----
@app.get("/api/projects")
async def list_projects():
    db = get_db()
    try:
        projects = db.query(Project).order_by(Project.updated_at.desc()).all()
        return [
            {
                "id": p.id,
                "name": p.name,
                "description": p.description,
                "phase": p.phase,
                "createdAt": p.created_at.isoformat() if p.created_at else None,
                "updatedAt": p.updated_at.isoformat() if p.updated_at else None,
            }
            for p in projects
        ]
    finally:
        db.close()


class CreateProjectRequest(BaseModel):
    name: str
    description: Optional[str] = ""
    phase: Optional[str] = "方案设计"


@app.post("/api/projects")
async def create_project(request: CreateProjectRequest):
    db = get_db()
    try:
        project = Project(
            name=request.name,
            description=request.description or "",
            phase=request.phase or "方案设计",
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        return {
            "id": project.id,
            "name": project.name,
            "description": project.description,
            "phase": project.phase,
            "createdAt": project.created_at.isoformat() if project.created_at else None,
            "updatedAt": project.updated_at.isoformat() if project.updated_at else None,
        }
    finally:
        db.close()


# ---- Session Endpoints ----
@app.get("/api/sessions")
async def list_sessions(projectId: Optional[str] = None):
    db = get_db()
    try:
        query = db.query(Session)
        if projectId:
            query = query.filter(Session.project_id == projectId)
        sessions = query.order_by(Session.updated_at.desc()).all()
        return [
            {
                "id": s.id,
                "projectId": s.project_id,
                "title": s.title,
                "isPinned": s.is_pinned,
                "messageCount": len(s.messages),
                "createdAt": s.created_at.isoformat() if s.created_at else None,
                "updatedAt": s.updated_at.isoformat() if s.updated_at else None,
            }
            for s in sessions
        ]
    finally:
        db.close()


class CreateSessionRequest(BaseModel):
    projectId: Optional[str] = None
    title: Optional[str] = "新会话"


@app.post("/api/sessions")
async def create_session(request: CreateSessionRequest):
    db = get_db()
    try:
        session = Session(
            project_id=request.projectId,
            title=request.title or "新会话",
        )
        db.add(session)
        db.commit()
        db.refresh(session)
        return {
            "id": session.id,
            "projectId": session.project_id,
            "title": session.title,
            "isPinned": session.is_pinned,
            "messageCount": 0,
            "createdAt": session.created_at.isoformat() if session.created_at else None,
            "updatedAt": session.updated_at.isoformat() if session.updated_at else None,
        }
    finally:
        db.close()


# ---- Session Messages ----
@app.get("/api/sessions/{session_id}/messages")
async def get_session_messages(session_id: str):
    """Get all messages for a session."""
    db = get_db()
    try:
        messages = (
            db.query(Message)
            .filter(Message.session_id == session_id)
            .order_by(Message.created_at.asc())
            .all()
        )
        return [
            {
                "id": m.id,
                "sessionId": m.session_id,
                "role": m.role,
                "content": json.loads(m.content) if m.content else [],
                "agentType": m.agent_type,
                "tokensUsed": m.tokens_used,
                "createdAt": m.created_at.isoformat() if m.created_at else None,
            }
            for m in messages
        ]
    finally:
        db.close()


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str):
    """Delete a session and its messages."""
    db = get_db()
    try:
        session = db.query(Session).filter(Session.id == session_id).first()
        if not session:
            raise HTTPException(status_code=404, detail="会话不存在")
        db.delete(session)
        db.commit()
        return {"status": "ok"}
    finally:
        db.close()




# ---- Knowledge Base Endpoints ----
class SearchKnowledgeRequest(BaseModel):
    query: str
    category: Optional[str] = "all"
    topK: Optional[int] = 5


@app.get("/api/knowledge/stats")
async def get_knowledge_stats():
    """Get document counts per knowledge collection."""
    store = get_chroma_store()
    try:
        stats = store.get_collection_stats()
        return {"stats": stats}
    except Exception as e:
        return {"error": str(e)}


@app.post("/api/knowledge/search")
async def search_knowledge(request: SearchKnowledgeRequest):
    """Semantic search in the knowledge base."""
    store = get_chroma_store()
    try:
        results = store.search(
            query=request.query,
            collection_name=request.category if request.category != "all" else None,
            top_k=request.topK or 5,
        )
        return {
            "results": [
                {
                    "id": r.id,
                    "content": r.content[:500],
                    "metadata": r.metadata,
                    "relevanceScore": round(r.relevance_score, 1),
                }
                for r in results
            ]
        }
    except Exception as e:
        return {"error": str(e)}


@app.post("/api/knowledge/seed")
async def seed_knowledge():
    """Seed the knowledge base with initial data."""
    try:
        seed_knowledge_base()
        store = get_chroma_store()
        stats = store.get_collection_stats()
        return {"status": "ok", "stats": stats}
    except Exception as e:
        return {"error": str(e)}


@app.post("/api/knowledge/upload")
async def upload_knowledge_document(
    file: UploadFile = File(...),
    category: str = "user_docs",
):
    """Upload a document to the knowledge base."""
    import tempfile
    from knowledge.chroma_store import chunk_document

    # Save to temp file
    content = await file.read()
    text = ""

    ext = Path(file.filename).suffix.lower() if file.filename else ""

    if ext == '.pdf':
        # Parse PDF
        import fitz
        import io
        doc = fitz.open(stream=content, filetype="pdf")
        text = ""
        for page in doc:
            text += page.get_text("text") + "\n"
        doc.close()

    elif ext in ('.txt', '.md'):
        text = content.decode('utf-8', errors='replace')

    else:
        return {"error": f"不支持的文件格式: {ext}"}

    if not text.strip():
        return {"error": "文档内容为空"}

    # Chunk and add to knowledge base
    chunks = chunk_document(text, chunk_size=500, chunk_overlap=50)
    store = get_chroma_store()

    metadatas = [
        {
            "title": file.filename,
            "source": file.filename,
            "chunk_index": i,
            "chunk_total": len(chunks),
        }
        for i in range(len(chunks))
    ]

    ids = store.add_documents(
        collection_name=category,
        documents=chunks,
        metadatas=metadatas,
    )

    return {
        "status": "ok",
        "chunks_added": len(chunks),
        "ids": ids,
    }


@app.delete("/api/knowledge/{collection_name}/{doc_id}")
async def delete_knowledge_entry(collection_name: str, doc_id: str):
    """Delete a document from the knowledge base."""
    store = get_chroma_store()
    try:
        success = store.delete_document(collection_name, doc_id)
        return {"status": "ok" if success else "not_found"}
    except Exception as e:
        return {"error": str(e)}


# ---- MCP Server Endpoints (Model Context Protocol) ----
from fastapi.responses import StreamingResponse as SSEStreamingResponse
import asyncio as mcp_asyncio


@app.post("/mcp/message")
async def mcp_message(request: dict):
    """
    MCP JSON-RPC 2.0 message endpoint.
    Clients send JSON-RPC requests and get JSON-RPC responses.
    Supports: initialize, tools/list, tools/call, ping
    """
    mcp = app.state.mcp_server
    response = await mcp.handle_message_dict(request)
    return response


@app.get("/mcp/sse")
async def mcp_sse_connect(session_id: str = None):
    """
    MCP SSE streaming endpoint — for server→client notifications.
    Clients connect here to receive real-time events.
    """
    transport = app.state.mcp_transport
    if not session_id:
        session_id = transport.create_session()

    async def sse_generator():
        async for event in transport.sse_stream(session_id):
            yield event

    return SSEStreamingResponse(
        sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/mcp/tools")
async def mcp_list_tools():
    """Convenience endpoint — list all MCP tools with their schemas."""
    mcp = app.state.mcp_server
    return {
        "protocol": mcp.PROTOCOL_VERSION,
        "server": mcp.SERVER_NAME,
        "version": mcp.SERVER_VERSION,
        "tools": mcp.list_tools(),
    }


@app.get("/mcp/stats")
async def mcp_stats():
    """Get MCP server statistics."""
    mcp = app.state.mcp_server
    return mcp.get_stats()


# ---- Settings Endpoints ----
@app.get("/api/settings")
async def get_settings():
    return {
        "llm": {
            "provider": config.llm.provider,
            "model": config.llm.model,
            "maxTokens": config.llm.max_tokens,
            "temperature": config.llm.temperature,
            "baseUrl": config.llm.base_url,
        },
        "embedding": {
            "provider": config.embedding.provider,
            "model": config.embedding.model,
        },
    }


class UpdateSettingsRequest(BaseModel):
    llm: Optional[dict] = None
    embedding: Optional[dict] = None


@app.put("/api/settings")
async def update_settings(request: UpdateSettingsRequest):
    if request.llm:
        for key, value in request.llm.items():
            if hasattr(config.llm, key):
                setattr(config.llm, key, value)
    if request.embedding:
        for key, value in request.embedding.items():
            if hasattr(config.embedding, key):
                setattr(config.embedding, key, value)
    config.save_config()
    return {"status": "ok"}


# ---- Report Export Endpoint ----
class ExportReportRequest(BaseModel):
    format: str  # "html" | "markdown" | "word"
    content: dict


@app.post("/api/report/export")
async def export_report(request: ExportReportRequest):
    """Export a report in the specified format."""
    from tools.report_generator import (
        generate_html_report,
        generate_markdown_report,
        generate_word_report,
        save_report,
    )

    content = request.content
    title = content.get("title", "分析报告")
    executive_summary = content.get("executiveSummary", "")
    sections = content.get("sections", [])
    action_items = content.get("actionItems", [])
    project_name = content.get("projectName", "")

    try:
        if request.format == "html":
            html = generate_html_report(title, executive_summary, sections, action_items, project_name)
            filepath = save_report(html, "html")
            return {"status": "ok", "filepath": filepath, "format": "html"}

        elif request.format == "markdown":
            md = generate_markdown_report(title, executive_summary, sections, action_items, project_name)
            filepath = save_report(md, "md")
            return {"status": "ok", "filepath": filepath, "format": "markdown"}

        elif request.format == "word":
            filepath = generate_word_report(title, executive_summary, sections, action_items, project_name)
            if filepath:
                return {"status": "ok", "filepath": filepath, "format": "word"}
            else:
                return {"error": "Word导出需要安装python-docx库"}

        else:
            return {"error": f"不支持的格式: {request.format}"}

    except Exception as e:
        return {"error": f"导出失败: {str(e)}"}


# ---- Run ----
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8777)
