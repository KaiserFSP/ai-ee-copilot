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
        from core.jlc_mcp_client import init_jlc_client, get_jlc_client, run_full_discovery

        # Run discovery first (even without jlcmcp, shows what's available)
        discovery = run_full_discovery()
        print(f"[Backend] JLC Discovery: gateway={discovery.get('gateway_url', '?')} "
              f"node={discovery.get('node_path', '?')} "
              f"jlcmcp={discovery.get('jlcmcp_root', '?')} "
              f"ready={discovery.get('ready', False)}")
        if discovery.get("issues"):
            for issue in discovery["issues"]:
                print(f"[Backend] JLC Issue: {issue}")

        if discovery.get("ready"):
            jlc_ok = await init_jlc_client()
            if jlc_ok:
                jlc = get_jlc_client()
                print(f"[Backend] JLC MCP Client ready: {jlc.tool_count} tools available")

                # Full chain health check
                try:
                    health = await jlc.check_bridge_health()
                    for layer, status in health.get("layers", {}).items():
                        status_str = status if isinstance(status, str) else status.get("status", "?")
                        print(f"[Backend]   {layer}: {status_str}")
                    if health.get("suggestions"):
                        for s in health["suggestions"]:
                            print(f"[Backend]   ⚠ {s}")
                    print(f"[Backend] JLC Chain: {health.get('status', 'unknown')}")
                except Exception as e:
                    print(f"[Backend] JLC health check: {e}")
            else:
                print("[Backend] JLC MCP Client init FAILED (jlcmcp process could not start)")
        else:
            print("[Backend] JLC MCP Client NOT initialized (discovery not ready)")
    except Exception as e:
        print(f"[Backend] JLC MCP Client init skipped: {e}")
        import traceback
        traceback.print_exc()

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
class FileMetaInfo(BaseModel):
    """Minimal file metadata from the frontend."""
    id: str
    filename: str
    fileType: str = "other"
    filePath: str = ""


class ChatRequest(BaseModel):
    sessionId: str
    message: str
    projectId: Optional[str] = None
    fileIds: Optional[List[str]] = None
    fileMetas: Optional[List[FileMetaInfo]] = None  # NEW: file metadata from frontend
    context: Optional[dict] = None


def _derive_session_title(message: str) -> str:
    """Derive a session title from the first user message."""
    clean = message.strip()
    if len(clean) > 30:
        return clean[:30] + "..."
    return clean or "新会话"


def _load_file_preview(file_entry) -> Optional[str]:
    """
    Load a text preview from an uploaded file.
    Returns a short summary string (≤2000 chars) for the agent to understand
    what the file contains.  Handles: Excel, PDF, text, Gerber, images.
    """
    try:
        path = Path(file_entry.file_path)
        if not path.exists():
            return f"[文件不存在: {path}]"

        ft = file_entry.file_type or detect_file_type(file_entry.filename)
        size_kb = round((file_entry.file_size or 0) / 1024, 1)

        if ft == "excel":
            from tools.file_parsers import parse_excel
            result = parse_excel(str(path))
            if "error" in result:
                return f"[Excel解析失败: {result['error']}]"
            rows = len(result.get("data", []))
            cols = list(result["data"][0].keys()) if result.get("data") else []
            preview_lines = []
            for row in result.get("data", [])[:10]:
                preview_lines.append(", ".join(f"{k}={v}" for k, v in list(row.items())[:8]))
            preview_text = "\n".join(preview_lines)
            return (
                f"[Excel文件: {file_entry.filename} ({size_kb}KB, {rows}行, "
                f"列: {', '.join(cols[:15])})]\n"
                f"前10行预览:\n{preview_text[:1500]}"
            )

        elif ft == "pdf":
            from tools.file_parsers import parse_pdf_text
            result = parse_pdf_text(str(path), max_pages=3)
            text = result.get("full_text", "")[:2000]
            pages = result.get("total_pages", "?")
            return (
                f"[PDF文件: {file_entry.filename} ({size_kb}KB, {pages}页)]\n"
                f"内容预览(前3页):\n{text}"
            )

        elif ft == "image":
            return (
                f"[图片文件: {file_entry.filename} ({size_kb}KB)]\n"
                f"文件路径: {path}\n"
                f"提示: 可使用 prepare_image_for_vision 工具进行视觉分析。"
            )

        elif ft == "gerber":
            from tools.file_parsers import parse_gerber
            result = parse_gerber(str(path.parent) if path.is_file() else str(path))
            layers = result.get("layers", [])
            layer_info = "\n".join(
                f"  - {l.get('filename', '?')}: {l.get('description', '未知层')}"
                for l in layers[:15]
            )
            return (
                f"[Gerber文件: {file_entry.filename} ({size_kb}KB, "
                f"{len(layers)}层)]\n{layer_info}"
            )

        elif ft == "text":
            content = path.read_text(errors="replace")[:2000]
            return (
                f"[文本文件: {file_entry.filename} ({size_kb}KB)]\n"
                f"内容预览:\n{content}"
            )

        elif ft == "python":
            content = path.read_text(errors="replace")[:2000]
            return (
                f"[Python脚本: {file_entry.filename} ({size_kb}KB)]\n"
                f"内容预览:\n{content}"
            )

        elif ft == "jlc_eda":
            # JLC EDA files: .eprj/.eprj2/.esch/.epcb/.elib are ZIP archives
            # containing JSON; .lceda/.lcpro/.json are plain JSON
            ext = path.suffix.lower()
            if ext in ('.eprj', '.eprj2', '.esch', '.esch2', '.epcb', '.epcb2', '.elib', '.elib2'):
                # Try to peek inside the ZIP for a quick preview
                try:
                    import zipfile
                    with zipfile.ZipFile(path, 'r') as zf:
                        names = zf.namelist()
                        preview = "\n".join(f"  - {n}" for n in names[:20])
                        return (
                            f"[嘉立创EDA工程文件: {file_entry.filename} ({size_kb}KB)]\n"
                            f"内部文件 ({len(names)}个):\n{preview}\n"
                            f"提示: 此文件需要在嘉立创 EDA 中打开。可使用 jlc agent 的 "
                            f"pcb_get_state / sch_get_state 工具查看已打开的工程。"
                        )
                except Exception:
                    pass
                return (
                    f"[嘉立创EDA工程文件: {file_entry.filename} ({size_kb}KB)]\n"
                    f"此二进制格式需要在嘉立创 EDA 编辑器中打开。\n"
                    f"提示: 用 jlc agent 连接嘉立创 EDA 后可操作此工程。"
                )
            else:
                # Plain JSON: .lceda, .lcpro, .json — try to preview
                try:
                    data = json.loads(path.read_text("utf-8"))
                    # Extract top-level keys for a summary
                    if isinstance(data, dict):
                        keys = list(data.keys())[:20]
                        has_documents = "documents" in data or "schematics" in data or "boards" in data
                        doc_count = 0
                        for k in ("documents", "schematics", "boards", "pages"):
                            if k in data and isinstance(data[k], list):
                                doc_count += len(data[k])
                        return (
                            f"[嘉立创EDA工程文件: {file_entry.filename} ({size_kb}KB)]\n"
                            f"JSON 顶层键: {', '.join(keys)}\n"
                            + (f"包含 {doc_count} 个文档/页面\n" if doc_count else "") +
                            f"提示: 可使用 jlc agent 在嘉立创 EDA 中操作此工程。"
                        )
                except Exception:
                    pass
                content = path.read_text(errors="replace")[:1500]
                return (
                    f"[嘉立创EDA工程文件: {file_entry.filename} ({size_kb}KB)]\n"
                    f"内容预览:\n{content}"
                )

        elif ft == "altium":
            # Altium files are proprietary binary formats — can't preview content
            ext = path.suffix.lower()
            type_hint = {
                ".schdoc": "原理图文档",
                ".pcbdoc": "PCB 文档",
                ".prjpcb": "PCB 工程",
                ".schlib": "原理图库",
                ".pcblib": "PCB 封装库",
                ".intlib": "集成库",
                ".dblib": "数据库库",
                ".prjscr": "脚本工程",
                ".dsnwrk": "设计工作区",
                ".outjob": "输出任务配置",
            }.get(ext, "Altium 文档")
            return (
                f"[Altium Designer 文件: {file_entry.filename} ({size_kb}KB)]\n"
                f"类型: {type_hint}\n"
                f"此二进制格式需要在 Altium Designer 中打开。\n"
                f"提示: 可使用 altium agent 在 Altium Designer 中操作此文件。"
            )

        elif ft == "cad_mechanical":
            ext = path.suffix.lower()
            type_hint = {
                ".step": "3D STEP 模型",
                ".stp": "3D STEP 模型",
                ".dxf": "AutoCAD DXF 图纸",
                ".dwg": "AutoCAD DWG 图纸",
                ".idf": "IDF 3D 板框",
                ".emn": "IDF 中性文件 (板框)",
                ".emp": "IDF 中性文件 (元件)",
            }.get(ext, "CAD/机械文件")
            return (
                f"[CAD/机械文件: {file_entry.filename} ({size_kb}KB)]\n"
                f"类型: {type_hint}\n"
                f"文件路径: {path}\n"
                f"提示: 可使用 PCB 审查工具分析板框和 3D 结构。"
            )

        else:
            return (
                f"[文件: {file_entry.filename} ({size_kb}KB, "
                f"类型: {ft})]\n文件路径: {path}"
            )

    except Exception as e:
        return f"[文件读取失败: {file_entry.filename} - {str(e)[:200]}]"


@app.post("/api/chat/send")
async def chat_send(request: ChatRequest):
    """Send a message and get streaming agent response."""
    orchestrator: Orchestrator = app.state.orchestrator
    session_id = request.sessionId

    # ── Load file information from DB ──
    file_previews: List[str] = []
    file_metas_for_db: List[dict] = []
    file_paths: List[str] = []

    db = get_db()
    try:
        # Determine which file IDs to use (prefer fileMetas from frontend,
        # fall back to fileIds → DB lookup)
        all_ids = set(request.fileIds or [])

        if request.fileMetas:
            for fm in request.fileMetas:
                if fm.id:
                    all_ids.add(fm.id)
                file_metas_for_db.append({
                    "id": fm.id, "filename": fm.filename, "fileType": fm.fileType,
                })
                file_paths.append(fm.filePath)

        # Query DB for files by ID
        for fid in all_ids:
            if not fid:
                continue
            try:
                doc = db.query(Document).filter(Document.id == fid).first()
                if doc:
                    preview = _load_file_preview(doc)
                    if preview:
                        file_previews.append(preview)
                    if not any(m.get("id") == fid for m in file_metas_for_db):
                        file_metas_for_db.append({
                            "id": doc.id, "filename": doc.filename,
                            "fileType": doc.file_type,
                        })
                    file_paths.append(doc.file_path)
            except Exception as e:
                print(f"[Chat] Failed to load file {fid}: {e}")
    except Exception as e:
        print(f"[Chat] File loading error: {e}")
    finally:
        db.close()

    # ── Build enriched user message ──
    enriched_message = request.message
    if file_previews:
        # Append file content previews so the orchestrator and agents see them
        joined = "\n\n---\n\n".join(file_previews)
        enriched_message = (
            f"{request.message}\n\n"
            f"## 📎 用户上传的文件 ({len(file_previews)}个)\n\n"
            f"{joined}\n\n"
            f"---\n"
            f"⚠️ 以上文件信息已自动提取。请基于文件内容回答用户问题，不要说'我无法查看文件'。"
        )

    # ── Build enriched context ──
    enriched_context = dict(request.context) if request.context else {}
    enriched_context["filePaths"] = file_paths
    enriched_context["fileCount"] = len(file_metas_for_db)

    # ── Save user message to DB (with file references) ──
    user_content_blocks = [{"type": "text", "text": request.message}]
    for fm in file_metas_for_db:
        user_content_blocks.append({
            "type": "file-attachment",
            "fileId": fm.get("id"),
            "filename": fm.get("filename"),
            "fileType": fm.get("fileType"),
        })

    db2 = get_db()
    try:
        user_msg = Message(
            session_id=session_id,
            role="user",
            content=json.dumps(user_content_blocks, ensure_ascii=False),
        )
        db2.add(user_msg)
        session = db2.query(Session).filter(Session.id == session_id).first()
        if session:
            session.updated_at = datetime.utcnow()
        db2.commit()
    except Exception as e:
        db2.rollback()
        print(f"[Chat] Failed to save user message: {e}")
    finally:
        db2.close()

    async def event_stream():
        full_response = ""
        agent_type = None

        # ── Load conversation history from DB ──
        history: List[Dict[str, Any]] = []
        try:
            db_hist = get_db()
            try:
                recent = (
                    db_hist.query(Message)
                    .filter(Message.session_id == session_id)
                    .order_by(Message.created_at.asc())
                    .all()
                )
                # Convert DB messages to LLM history format (last 10 exchanges)
                for m in recent[-20:]:  # max 20 messages
                    try:
                        blocks = json.loads(m.content) if isinstance(m.content, str) else m.content
                        text_parts = []
                        for b in blocks:
                            if b.get("type") == "text":
                                text_parts.append(b.get("text", ""))
                            elif b.get("type") == "file-attachment":
                                fname = b.get("filename", "未知文件")
                                text_parts.append(f"[上传文件: {fname}]")
                        text = "\n".join(text_parts)
                        if text.strip():
                            history.append({
                                "role": m.role,
                                "content": text,
                            })
                    except Exception:
                        history.append({
                            "role": m.role,
                            "content": str(m.content),
                        })
            finally:
                db_hist.close()
        except Exception as e:
            print(f"[Chat] Failed to load history: {e}")

        try:
            # Execute orchestrator with streaming — yields events as they happen
            async for sse_event in orchestrator.execute_stream(
                user_message=enriched_message,
                history=history if history else None,
                context=enriched_context,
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
                db3 = get_db()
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
                    db3.add(assistant_msg)
                    session = db3.query(Session).filter(Session.id == session_id).first()
                    if session:
                        session.updated_at = datetime.utcnow()
                        # Auto-title: only update if session still has default title
                        if session.title == "新会话":
                            session.title = _derive_session_title(request.message)
                    db3.commit()
                except Exception as e:
                    db3.rollback()
                    print(f"[Chat] Failed to save assistant message: {e}")
                finally:
                    db3.close()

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


@app.get("/api/jlc/health")
async def jlc_health_check():
    """Full JLC chain diagnostics: discovery → jlcmcp → gateway → bridge → EDA."""
    try:
        from core.jlc_mcp_client import get_jlc_client, get_discovery_result, run_full_discovery

        discovery = get_discovery_result()
        result = {
            "discovery": {
                "gateway_url": discovery.get("gateway_url"),
                "node_path": discovery.get("node_path"),
                "jlcmcp_root": discovery.get("jlcmcp_root"),
                "eda_installation": discovery.get("eda_installation"),
                "issues": discovery.get("issues", []),
                "ready": discovery.get("ready", False),
            },
            "bridge_health": None,
            "overall_status": "unknown",
        }

        if discovery.get("ready"):
            try:
                jlc = get_jlc_client()
                await jlc.ensure_alive()
                health = await jlc.check_bridge_health()
                result["bridge_health"] = health
                result["overall_status"] = health.get("status", "unknown")
            except Exception as e:
                result["bridge_health"] = {"error": str(e)}
                result["overall_status"] = "error"
        else:
            result["overall_status"] = "not_ready"

        return result
    except Exception as e:
        return {"overall_status": "unknown", "error": str(e)}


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
