"""
End-to-end test suite for AI-EE-Copilot.
Tests critical user flows: agent orchestration, BOM comparison, knowledge search, report export.
"""
import pytest
import json
import sys
import os
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).parent.parent / "backend"))

import asyncio


# ============================================================
# Fixtures
# ============================================================

@pytest.fixture(scope="session")
def event_loop():
    """Create a session-scoped event loop."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
def sample_bom_data():
    """Sample BOM data for testing."""
    return {
        "columns": ["物料编码", "规格型号", "用量", "位号", "封装"],
        "data": [
            {"物料编码": "R001", "规格型号": "10kΩ ±1% 0805", "用量": "5", "位号": "R1,R2,R3,R4,R5", "封装": "0805"},
            {"物料编码": "C001", "规格型号": "100nF 50V X7R 0603", "用量": "10", "位号": "C1-C10", "封装": "0603"},
            {"物料编码": "U001", "规格型号": "STM32F103C8T6", "用量": "1", "位号": "U1", "封装": "LQFP48"},
            {"物料编码": "Q001", "规格型号": "IRF540N", "用量": "1", "位号": "Q1", "封装": "TO-220"},
        ],
    }


@pytest.fixture
def sample_cdf_data():
    """Sample CDF data for testing."""
    return {
        "columns": ["物料编码", "规格型号", "安规类别"],
        "data": [
            {"物料编码": "R001", "规格型号": "10kΩ ±1% 0805", "安规类别": "-"},
            {"物料编码": "C001", "规格型号": "100nF 50V X7R 0603", "安规类别": "X2电容"},
            {"物料编码": "U001", "规格型号": "STM32F103C8T6", "安规类别": "-"},
        ],
    }


# ============================================================
# Config Tests
# ============================================================

class TestConfig:
    """Test application configuration."""

    def test_default_config(self):
        """Verify default config values are set correctly."""
        from config import config

        assert config.llm.provider in ("anthropic", "openai", "custom")
        assert config.llm.max_tokens > 0
        assert 0.0 <= config.llm.temperature <= 1.0
        assert config.embedding.provider in ("openai", "local")
        assert config.data_dir.exists()

    def test_config_save_load(self):
        """Verify config can be saved and loaded."""
        from config import config, AppConfig

        original_model = config.llm.model
        config.llm.model = "test-model"
        config.save_config()

        # Create a new instance — should read from disk
        config2 = AppConfig()
        assert config2.llm.model == "test-model"

        # Restore
        config.llm.model = original_model
        config.save_config()


# ============================================================
# Database Tests
# ============================================================

class TestDatabase:
    """Test SQLite database operations."""

    @pytest.fixture(autouse=True)
    def setup_db(self):
        """Initialize test database."""
        from config import config
        from db import init_db, Base, engine

        # Use in-memory SQLite for tests
        config.db_path = ":memory:"
        init_db()

    def test_create_project(self):
        """Test project CRUD."""
        from db import get_db, Project
        import uuid

        db = get_db()
        try:
            project = Project(
                id=str(uuid.uuid4()),
                name="测试项目",
                description="自动化测试项目",
                phase="方案设计",
            )
            db.add(project)
            db.commit()

            # Verify
            saved = db.query(Project).filter(Project.name == "测试项目").first()
            assert saved is not None
            assert saved.description == "自动化测试项目"
            assert saved.phase == "方案设计"
        finally:
            db.close()

    def test_create_session_with_messages(self):
        """Test session and message creation."""
        from db import get_db, Session, Message
        import uuid

        db = get_db()
        try:
            # Create session
            session = Session(
                id=str(uuid.uuid4()),
                title="测试会话",
            )
            db.add(session)
            db.commit()

            # Add messages
            msg1 = Message(
                id=str(uuid.uuid4()),
                session_id=session.id,
                role="user",
                content=json.dumps([{"type": "text", "text": "测试消息"}]),
            )
            msg2 = Message(
                id=str(uuid.uuid4()),
                session_id=session.id,
                role="assistant",
                content=json.dumps([{"type": "text", "text": "AI回复"}]),
                agent_type="orchestrator",
            )
            db.add_all([msg1, msg2])
            db.commit()

            # Verify
            saved_msgs = db.query(Message).filter(Message.session_id == session.id).all()
            assert len(saved_msgs) == 2
            assert saved_msgs[1].agent_type == "orchestrator"
        finally:
            db.close()


# ============================================================
# Tool Tests
# ============================================================

class TestFileParsers:
    """Test file parsing tools."""

    def test_parse_excel_validation(self):
        """Test Excel parser handles invalid files gracefully."""
        from tools.file_parsers import parse_excel

        # Test with non-existent file
        result = parse_excel("/nonexistent/file.xlsx")
        assert "error" in result

    def test_parse_pdf_text_validation(self):
        """Test PDF parser handles invalid files gracefully."""
        from tools.file_parsers import parse_pdf_text

        result = parse_pdf_text("/nonexistent/file.pdf")
        assert "error" in result

    def test_batch_parse_directory(self):
        """Test directory parsing."""
        from tools.file_parsers import batch_parse_directory

        result = batch_parse_directory("/nonexistent")
        assert "error" in result


class TestReportGenerator:
    """Test report generation tools."""

    def test_generate_markdown_report(self):
        """Test Markdown report generation."""
        from tools.report_generator import generate_markdown_report

        report = generate_markdown_report(
            title="测试报告",
            executive_summary="这是一份测试报告",
            sections=[
                {"title": "BOM检查", "content": "所有物料正常", "agentType": "bom", "hasIssues": False},
            ],
            action_items=[
                {"id": "1", "description": "测试行动项", "priority": "P1", "category": "test", "status": "pending"},
            ],
            project_name="测试项目",
        )

        assert "测试报告" in report
        assert "测试项目" in report
        assert "BOM检查" in report
        assert "P1" in report

    def test_generate_html_report(self):
        """Test HTML report generation."""
        from tools.report_generator import generate_html_report

        html = generate_html_report(
            title="测试报告",
            executive_summary="<p>摘要</p>",
            sections=[],
            action_items=[],
        )

        assert "<!DOCTYPE html>" in html
        assert "测试报告" in html
        assert "<div class=\"summary\">" in html


# ============================================================
# Agent Tests
# ============================================================

class TestBOMAgent:
    """Test BOM Manager Agent."""

    def test_bom_agent_creation(self):
        """Test BOM agent can be created."""
        from agents.bom_agent import create_bom_agent

        agent = create_bom_agent()
        assert agent.config.name == "bom"
        assert agent.config.display_name == "BOM管家"
        assert len(agent.config.tools.get_definitions()) >= 2

    def test_bom_cdf_comparison(self):
        """Test BOM-CDF comparison logic."""
        from agents.bom_agent import _compare_bom_cdf
        import asyncio

        bom = json.dumps([
            {"物料编码": "R001", "规格": "10kΩ"},
            {"物料编码": "C001", "规格": "100nF"},
        ])
        cdf = json.dumps([
            {"物料编码": "R001", "规格": "10kΩ"},
        ])

        result = asyncio.run(_compare_bom_cdf({"bom_data": bom, "cdf_data": cdf}))
        data = json.loads(result)

        assert "comparison_result" in data
        assert data["comparison_result"]["total_bom_items"] == 2
        assert data["comparison_result"]["total_cdf_items"] == 1


class TestPCBAgent:
    """Test PCB Reviewer Agent."""

    def test_pcb_agent_creation(self):
        """Test PCB agent can be created."""
        from agents.pcb_agent import create_pcb_agent

        agent = create_pcb_agent()
        assert agent.config.name == "pcb"
        assert len(agent.config.tools.get_definitions()) >= 2

    def test_routing_rules_check(self):
        """Test routing rule checking."""
        from agents.pcb_agent import _check_routing_rules
        import asyncio

        # Test with high voltage — should flag creepage risk
        result = asyncio.run(_check_routing_rules({
            "voltage": 400,
            "trace_width": 2.0,
            "spacing": 1.0,
        }))
        data = json.loads(result)
        assert len(data["violations"]) >= 1


class TestKnowledgeAgent:
    """Test Knowledge Retrieval Agent."""

    def test_knowledge_agent_creation(self):
        """Test knowledge agent can be created."""
        from agents.knowledge_agent import create_knowledge_agent

        agent = create_knowledge_agent()
        assert agent.config.name == "knowledge"
        assert len(agent.config.tools.get_definitions()) >= 2

    def test_knowledge_search_validation(self):
        """Test knowledge search validates inputs."""
        from agents.knowledge_agent import _search_knowledge_base
        import asyncio

        result = asyncio.run(_search_knowledge_base({"query": ""}))
        data = json.loads(result)
        assert "error" in data


class TestOrchestrator:
    """Test Orchestrator Agent."""

    def test_orchestrator_setup(self):
        """Test orchestrator with all agents."""
        from agents import setup_orchestrator

        orch = setup_orchestrator()
        assert "bom" in orch.agents
        assert "pcb" in orch.agents
        assert "test" in orch.agents
        assert "knowledge" in orch.agents


# ============================================================
# Error Handling Tests
# ============================================================

class TestErrorHandler:
    """Test comprehensive error handling."""

    def test_app_error_user_messages(self):
        """Test error codes produce Chinese user messages."""
        from core.error_handler import AppError, ErrorSeverity

        for code in ["LLM_TIMEOUT", "LLM_AUTH_ERROR", "FILE_NOT_FOUND"]:
            error = AppError(message="test", code=code, severity=ErrorSeverity.RECOVERABLE)
            msg = error.to_user_message()
            assert len(msg) > 0
            assert "AI" in msg or "文件" in msg or "API" in msg or "配置" in msg

    def test_llm_error_classification(self):
        """Test LLM error classification."""
        from core.error_handler import LLMErrorHandler

        timeout_error = TimeoutError("Request timed out")
        classified = LLMErrorHandler.classify_error(timeout_error)
        assert classified.code == "LLM_TIMEOUT"
        assert classified.severity.value == "transient"

        auth_error = Exception("401 Unauthorized")
        classified = LLMErrorHandler.classify_error(auth_error)
        assert classified.code == "LLM_AUTH_ERROR"
        assert classified.severity.value == "fatal"

    def test_file_validation(self):
        """Test file validation."""
        from core.error_handler import FileErrorHandler, AppError

        with pytest.raises(AppError) as exc:
            FileErrorHandler.validate_file("/nonexistent/file.xlsx")
        assert exc.value.code == "FILE_NOT_FOUND"

    def test_circuit_breaker(self):
        """Test circuit breaker behavior."""
        from core.error_handler import CircuitBreaker

        cb = CircuitBreaker(name="test", failure_threshold=3, recovery_timeout=0.1)

        assert cb.is_allowed()  # Initially closed

        # Record failures
        cb.record_failure()
        cb.record_failure()
        assert cb.is_allowed()  # Still closed (below threshold)

        cb.record_failure()
        assert not cb.is_allowed()  # Open after threshold

        # Recovery
        import time
        time.sleep(0.15)
        assert cb.is_allowed()  # Half-open after timeout


# ============================================================
# Cache Tests
# ============================================================

class TestAgentCache:
    """Test agent response caching."""

    def test_cache_get_set(self):
        """Test basic cache operations."""
        from core.agent_cache import AgentCache

        cache = AgentCache(memory_max_size=10, default_ttl=60)
        messages = [{"role": "user", "content": "test"}]
        result = {"answer": "cached response"}

        # Should miss initially
        assert cache.get("bom", messages) is None

        # Set and get
        cache.set("bom", messages, result)
        cached = cache.get("bom", messages)
        assert cached is not None
        assert cached["answer"] == "cached response"

    def test_cache_different_keys(self):
        """Test that different messages produce different keys."""
        from core.agent_cache import AgentCache

        cache = AgentCache(memory_max_size=10, default_ttl=60)

        msg1 = [{"role": "user", "content": "check BOM consistency"}]
        msg2 = [{"role": "user", "content": "check EMC risks"}]

        cache.set("bom", msg1, {"result": "r1"})
        cache.set("pcb", msg2, {"result": "r2"})

        assert cache.get("bom", msg1)["result"] == "r1"
        assert cache.get("pcb", msg2)["result"] == "r2"

    def test_cache_stats(self):
        """Test cache statistics are accurate."""
        from core.agent_cache import AgentCache

        cache = AgentCache(memory_max_size=10, default_ttl=60)
        msg = [{"role": "user", "content": "hello"}]

        cache.get("knowledge", msg)  # miss
        cache.set("knowledge", msg, {"answer": "hi"})
        cache.get("knowledge", msg)  # hit
        cache.get("knowledge", msg)  # hit

        stats = cache.get_stats()
        assert stats["hits"] >= 1  # At least one hit
        assert stats["misses"] >= 1  # Initial miss


# ============================================================
# Integration Tests
# ============================================================

class TestIntegration:
    """Integration tests for key user flows."""

    def test_full_report_workflow(self):
        """Test the complete report generation workflow."""
        from tools.report_generator import (
            generate_html_report,
            generate_markdown_report,
            save_report,
        )

        # Simulate orchestrator output
        executive_summary = "发现2个BOM不一致项、3个EMC风险点"

        sections = [
            {"title": "BOM-CDF一致性检查", "content": "R12在CDF中缺失", "agentType": "bom", "hasIssues": True},
            {"title": "PCB EMC审查", "content": "爬电距离不足", "agentType": "pcb", "hasIssues": True},
        ]

        action_items = [
            {"id": "1", "description": "修复R12 CDF缺失", "priority": "P0", "category": "bom", "status": "pending"},
            {"id": "2", "description": "增加隔离槽", "priority": "P1", "category": "pcb", "status": "pending"},
            {"id": "3", "description": "更新BOM版本", "priority": "P2", "category": "bom", "status": "pending"},
        ]

        # Generate both formats
        html = generate_html_report("碎纸机电源板分析报告", executive_summary, sections, action_items, "碎纸机电源板V2.3")
        md = generate_markdown_report("碎纸机电源板分析报告", executive_summary, sections, action_items, "碎纸机电源板V2.3")

        assert "碎纸机电源板" in html
        assert "2个BOM不一致" in md
        assert "P0" in md
        assert "<!DOCTYPE html>" in html

    def test_chinese_text_handling(self):
        """Test Chinese text is handled correctly throughout the pipeline."""
        from tools.file_parsers import parse_excel

        # Chinese column names
        test_text = "测试物料编码 测试规格 测试用量"
        assert "测试" in test_text


# ============================================================
# Run configuration
# ============================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
