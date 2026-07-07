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
from core.file_config import detect_file_type, validate_upload, UPLOAD_MAX_SIZE_BYTES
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

    # Initialize JLC MCP Client (嘉立创 EDA) — optional, graceful degradation if not available
    try:
        from core.jlc_mcp_client import init_jlc_client
        jlc_ok = await init_jlc_client()
        if jlc_ok:
            from core.jlc_mcp_client import get_jlc_client
            jlc = get_jlc_client()
            print(f"[Backend] JLC MCP Client ready: {jlc.tool_count} tools available")
        else:
            print("[Backend] JLC MCP Client not available (jlcmcp may not be built or gateway not running)")
    except Exception as e:
        print(f"[Backend] JLC MCP Client init skipped: {e}")

    # Initialize engineering rules engine
    rules = get_all_rules()
    print(f"[Backend] Rules engine loaded: {len(rules)} engineering rules")

    # Verify confidence scorer
    scorer = get_confidence_scorer()
    print(f"[Backend] Confidence scorer ready")

    yield

    # Shutdown
    print(f"[Backend] Shutting down...")
    # Shutdown JLC MCP client
    try:
        from core.jlc_mcp_client import shutdown_jlc_client
        await shutdown_jlc_client()
    except Exception:
        pass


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
            "mode": config.llm.mode,
            "base_url": config.llm.effective_base_url or "https://api.anthropic.com",
            "has_api_key": bool(config.llm.effective_api_key),
        }
    except Exception:
        llm_info = {"error": "LLM client not initialized"}

    # Check circuit breaker status
    breaker_status = {}
    try:
        from core.error_handler import _circuit_breakers
        for name, cb in _circuit_breakers.items():
            breaker_status[name] = cb.status
    except Exception:
        breaker_status = {"error": "unavailable"}

    # Check knowledge base health
    kb_healthy = False
    try:
        from knowledge.chroma_store import get_chroma_store
        kb_healthy = get_chroma_store().is_healthy
    except Exception:
        pass

    return {
        "status": "ok",
        "timestamp": datetime.now().isoformat(),
        "llm": llm_info,
        "mcp_tools": len(app.state.mcp_server.list_tools()) if hasattr(app.state, 'mcp_server') else 0,
        "circuit_breakers": breaker_status,
        "knowledge_base": "healthy" if kb_healthy else "degraded",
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

        except asyncio.CancelledError:
            # Client disconnected — normal, just stop
            yield format_sse("error", {"message": "客户端断开连接"})
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print(f"[Chat] ERROR: {e}\n{tb}")
            yield format_sse("error", {"message": str(e), "traceback": tb[:500]})

        finally:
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
    """Upload a file for analysis — validated + safe."""
    filename = file.filename or ""

    # --- validate before touching the file ---
    err = validate_upload(filename, file.size or 0, file.content_type or "", category="general")
    if err:
        raise HTTPException(status_code=400, detail=err)

    file_id = str(uuid.uuid4())
    ext = Path(filename).suffix if filename else ""
    saved_name = f"{file_id}{ext}"
    saved_path = config.uploads_dir / saved_name

    content = await file.read()
    async with aiofiles.open(saved_path, "wb") as f:
        await f.write(content)

    file_type = detect_file_type(filename, file.content_type or "")

    db = get_db()
    try:
        doc = Document(
            id=file_id,
            filename=filename,
            file_path=str(saved_path),
            file_type=file_type,
            file_size=len(content),
            mime_type=file.content_type or "application/octet-stream",
        )
        db.add(doc)
        db.commit()
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"文件保存失败: {e}")
    finally:
        db.close()

    return {
        "fileId": file_id,
        "filePath": str(saved_path),
        "filename": filename,
        "fileType": file_type,
        "fileSize": len(content),
    }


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
    """Upload a document to the knowledge base — validated + safe parsing."""
    from knowledge.chroma_store import chunk_document

    filename = file.filename or ""

    # --- validate ---
    err = validate_upload(filename, file.size or 0, file.content_type or "",
                         category="knowledge")
    if err:
        raise HTTPException(status_code=400, detail=err)

    content = await file.read()
    ext = Path(filename).suffix.lower() if filename else ""
    text = ""

    # --- parse based on extension, all wrapped in try/except ---
    try:
        if ext == '.pdf':
            text = _safe_parse_pdf_bytes(content, filename)
        elif ext in ('.txt', '.md', '.markdown'):
            text = content.decode('utf-8', errors='replace')
        else:
            return {"error": f"不支持的文件格式: {ext}"}
    except Exception as e:
        return {"error": f"文档解析失败: {str(e)}"}

    if not text.strip():
        return {"error": "文档内容为空"}

    # Chunk and add to knowledge base
    chunks = chunk_document(text, chunk_size=500, chunk_overlap=50)
    store = get_chroma_store()

    metadatas = [
        {
            "title": filename,
            "source": filename,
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


def _safe_parse_pdf_bytes(content: bytes, filename: str) -> str:
    """Parse PDF bytes with fitz, falling back to pdfplumber on any error."""
    import io

    # Try fitz first
    try:
        import fitz
        doc = fitz.open(stream=content, filetype="pdf")
        text_parts = []
        for page in doc:
            text_parts.append(page.get_text("text") or "")
        doc.close()
        text = "\n".join(text_parts)
        if text.strip():
            return text
    except Exception as e:
        print(f"[Knowledge] fitz PDF parse failed: {e}, trying pdfplumber fallback")

    # Fallback: pdfplumber
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            text_parts = []
            for page in pdf.pages:
                t = page.extract_text()
                if t:
                    text_parts.append(t)
            return "\n".join(text_parts)
    except Exception as e:
        raise RuntimeError(f"PDF解析失败(fitz+pdfplumber均不可用): {e}")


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


# ---- Circuit Breaker & Resilience Endpoints ----

@app.get("/api/resilience/status")
async def get_resilience_status():
    """Get circuit breaker and resilience status."""
    from core.error_handler import _circuit_breakers
    from config import resilience as res_cfg
    from knowledge.chroma_store import get_chroma_store

    breakers = {}
    for name, cb in _circuit_breakers.items():
        breakers[name] = {
            "status": cb.status,
            "failure_count": cb._failure_count,
            "is_open": cb._is_open,
        }

    return {
        "circuit_breakers": breakers,
        "config": {
            "mcp_call_timeout": res_cfg.mcp_call_timeout,
            "mcp_retry_max": res_cfg.mcp_retry_max,
            "llm_request_timeout": res_cfg.llm_request_timeout,
            "llm_retry_max": res_cfg.llm_retry_max,
            "llm_circuit_breaker_threshold": res_cfg.llm_circuit_breaker_threshold,
            "agent_execution_timeout": res_cfg.agent_execution_timeout,
        },
        "knowledge_base_healthy": get_chroma_store().is_healthy,
    }


@app.post("/api/resilience/reset")
async def reset_circuit_breakers():
    """Reset all circuit breakers to closed state."""
    from core.error_handler import _circuit_breakers
    for cb in _circuit_breakers.values():
        cb.record_success()
    return {"status": "ok", "message": "所有熔断器已重置"}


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
            "mode": config.llm.mode,
            "proxyPort": config.llm.proxy_port,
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
        config.llm.update_from_dict(request.llm)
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
