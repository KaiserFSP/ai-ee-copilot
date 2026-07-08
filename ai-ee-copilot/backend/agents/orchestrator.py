"""
Multi-Round Orchestrator — workload analysis, task-graph scheduling,
dynamic re-dispatch, adversarial verification, and result aggregation.

Architecture
------------
  User Input
      │
      ▼
  Phase 0 — analyze_workload()        LLM pre-analysis: complexity, agent graph, deps
      │
      ▼
  Phase 1 ─┐                          Multi-round execution loop (up to 3 rounds)
            │  ┌─ resolve_ready()     Find tasks whose dependencies are all satisfied
            │  ├─ execute_round()     Run ready tasks in parallel
            │  ├─ verify_round()      Confidence check → re-dispatch if needed
            │  ├─ plan_next_round()   LLM-driven gap analysis → new tasks?
            │  └─ converge or repeat
            │
      ◄────┘
      │
      ▼
  Phase 2 — verify + aggregate        Final adversarial review + executive summary
"""

import json
import asyncio
import time
from typing import List, Dict, Any, Optional, AsyncGenerator, Set, Tuple
from dataclasses import dataclass, field
from enum import Enum

from agents.base import BaseAgent, AgentConfig, AgentResult
from core.llm_client import get_llm_client, LLMCircuitBreakerOpen
from core.output_enforcer import (
    get_output_enforcer, get_confidence_scorer, AGENT_SCHEMAS,
)
from agents.verifier import get_verifier, VerifierAgent, VerificationReport
from config import resilience


# ============================================================
# Data Types
# ============================================================

class TaskStatus(str, Enum):
    PENDING   = "pending"     # waiting on dependencies
    READY     = "ready"       # deps satisfied, can execute
    RUNNING   = "running"     # executing now
    DONE      = "done"        # completed successfully
    FAILED    = "failed"      # execution error
    SKIPPED   = "skipped"     # dependency failed → skipped


class Complexity(str, Enum):
    SIMPLE   = "simple"       # 1 agent, 1 round — straightforward
    MODERATE = "moderate"     # 2-3 agents, possibly 2 rounds
    COMPLEX  = "complex"      # 3+ agents, 2-3 rounds


@dataclass
class PlannedAgent:
    """One agent's entry in the workload plan."""
    agent_name: str           # "bom" | "pcb" | "test" | "knowledge"
    role: str                 # human-readable, e.g. "BOM核对"
    task: str                 # detailed task description
    priority: int = 0         # 0=highest
    must_have: bool = True    # False → nice-to-have, can skip
    wait_for: List[str] = field(default_factory=list)  # agent names to wait on


@dataclass
class WorkloadPlan:
    """Result of Phase-0 pre-analysis."""
    complexity: str           # "simple" | "moderate" | "complex"
    summary: str              # one-sentence analysis
    agents: List[PlannedAgent]
    max_rounds: int           # 1-3
    coverage_checklist: List[str] = field(default_factory=list)
    estimated_token_budget: int = 0
    raw_llm_response: str = ""


@dataclass
class AgentTask:
    """One node in the execution DAG."""
    task_id: str
    planned: PlannedAgent
    status: TaskStatus = TaskStatus.PENDING
    result: Optional[AgentResult] = None
    round_number: int = 0
    retry_of: Optional[str] = None   # task_id this is retrying


@dataclass
class RoundRecord:
    """Record of one execution round."""
    round_number: int
    tasks_run: List[str]
    tasks_completed: List[str]
    tasks_failed: List[str]
    new_tasks_generated: int
    insights: str = ""
    convergence_signal: bool = False  # True → all done, stop here


@dataclass
class MultiRoundResult:
    """Final aggregated result."""
    plan: WorkloadPlan
    rounds: List[RoundRecord]
    agent_results: Dict[str, AgentResult]
    executive_summary: str
    action_items: List[Dict[str, Any]]
    risk_summary: Dict[str, Any]
    verification_reports: Dict[str, Any] = field(default_factory=dict)
    confidence_scores: Dict[str, Any] = field(default_factory=dict)
    adversarial_conflicts: List[Dict[str, Any]] = field(default_factory=list)
    total_rounds: int = 0
    convergence_reason: str = ""  # "all_done" | "max_rounds" | "no_new_tasks" | "convergence_signal"


# ============================================================
# Prompts
# ============================================================

WORKLOAD_ANALYSIS_PROMPT = """你是一个**资深电子工程项目经理**，负责评估工程任务的复杂度并制定执行计划。

## ⚠️ 关键原则（优先级最高）

1. **用户消息中可能包含了已上传文件的内容预览。** 如果用户消息中出现了 `## 📎 用户上传的文件` 区块，说明用户附带了文件。请基于文件内容判断用户意图，选择最相关的 agent。
2. **上下文决定一切。** 如果用户问"这个文件有什么功能"但消息中包含了 PCB 文件内容，你应该派 PCB 审查专家（pcb agent）。如果包含了 BOM 表格，派 BOM 管家（bom agent）。
3. **如果用户消息中没有任何文件内容，且问题过于模糊（如"这个有什么功能"、"分析一下"），你的派发必须保守**：优先选择 knowledge agent 做通用检索，并在 task 中明确说明"无法确定分析目标，请用户补充信息"。
4. **不要猜测文件类型**——用户消息中的文件内容区块会明确标注文件格式。

## 文件→Agent 映射建议
| 文件类型 | 优先 Agent | 典型任务描述 |
|---------|-----------|-------------|
| Excel/BOM表格/CDF | bom | 解析BOM表，核对物料信息，评估成本 |
| PDF/规格书/数据手册 | knowledge | 提取关键参数，查询相关标准 |
| 图片/PCB截图/原理图 | pcb | 审查布局，检测EMC隐患，分析走线 |
| Gerber/PCB制板文件 | pcb | 解析层信息，检查设计规则 |
| 文本/代码/脚本 | knowledge | 理解内容，给出建议 |
| 嘉立创EDA工程 (.eprj/.eprj2/.lceda/.lcpro) | jlc | 在嘉立创EDA中打开，查询/操作PCB和原理图 |
| Altium文件 (.SchDoc/.PcbDoc/.PrjPcb) | pcb | 分析Altium设计内容，审查布局 |
| CAD/3D文件 (.step/.stp/.dxf/.dwg) | pcb | 分析板框结构、3D封装 |

## 可调度的专家 Agent

| Agent | 擅长领域 | 典型任务 |
|-------|---------|---------|
| bom | BOM管理、CDF核对、元器件选型、替代料推荐、成本分析 | BOM与CDF一致性比对、寻找降本空间、评估替代料 |
| pcb | PCB布局审查、EMC风险检测、走线规则检查、爬电距离验证 | 检查PCB Layout EMC隐患、验证安规间距、散热评估 |
| test | 测试数据分析、不良诊断、5W2H分析、波形异常检测 | 分析试产测试数据、判读不良品、生成5W2H报告 |
| knowledge | 历史案例检索、安规标准查询、规格书参数提取、通用文件分析 | 查询类似问题的历史解决方案、引用GB/IEC标准条款、分析文件内容 |
| jlc | 嘉立创EDA操作、PCB/原理图状态查询、元件布局、走线、铺铜、DRC检查、阻抗计算 | 在嘉立创EDA中查询PCB状态、移动元件、调整走线、铺铜、运行DRC |

## 你的任务

分析用户输入，输出一个**完整的工作量评估和执行计划**（JSON格式）。

### 评估维度
1. **复杂度**: 简单(1 agent, 1轮) / 中等(2-3 agents, 可能2轮) / 复杂(3+ agents, 2-3轮)
2. **必选Agent**: 哪些agent是MUST参与才能回答问题的
3. **可选Agent**: 哪些agent是锦上添花，可加可不加
4. **依赖关系**: 哪个agent需要等另一个agent出结果才能开始工作？
   - 例: PCB审查可能需要BOM分析中确定的元器件型号才能检查封装兼容性
   - 例: test分析可能需要先查knowledge获取标准限值
5. **覆盖度检查**: 列出必须覆盖的分析维度（防止遗漏）

### 输出格式（严格JSON，无其他文字）
```json
{
  "complexity": "simple|moderate|complex",
  "summary": "一句话概括用户需求和执行策略",
  "max_rounds": 1,
  "agents": [
    {
      "agent_name": "bom",
      "role": "BOM核对",
      "task": "具体任务描述，引用文件内容中的关键信息",
      "priority": 0,
      "must_have": true,
      "wait_for": []
    }
  ],
  "coverage_checklist": [
    "需要覆盖的分析维度1",
    "需要覆盖的分析维度2"
  ]
}
```

### 重要规则
- `wait_for` 必须是其他agent的 `agent_name`，不能自依赖
- 如果请求很简单（"帮我查一下GB 4943.1爬电距离要求"），只派1个agent，max_rounds=1
- 如果请求复杂（"核对BOM和CDF，然后分析PCB布局EMC隐患，最后出综合报告"），需要3个agent
- 如果agent之间有顺序依赖，用 `wait_for` 表示，`max_rounds` 至少为2
- **task 字段必须包含文件内容中的具体信息**，例如"分析用户上传的 [文件名] 的PCB布局EMC风险"，而不是"分析用户输入"
"""

NEXT_ROUND_PLANNING_PROMPT = """你是一个**电子工程项目经理**，正在审查第一轮分析的结果，决定是否需要追加分析。

## 已完成的 Agent 分析

{previous_results}

## 原始用户请求

{user_message}

## 覆盖度检查清单

{coverage_checklist}

## 你的判断

基于以上信息，判断：
1. 当前分析是否已经完整覆盖了用户的需求？
2. 是否有重要的分析维度被遗漏？
3. 是否有某个agent的发现**暗示**需要另一个agent介入？
   - 例: BOM发现某器件停产→需要knowledge查替代案例
   - 例: PCB发现EMC风险→需要test分析相关波形
   - 例: test发现异常→需要PCB检查对应区域布局
4. 是否有agent输出质量不够好，需要用更精确的prompt重新执行？

## 输出格式（严格JSON，无其他文字）
```json
{
  "analysis_complete": true,
  "reasoning": "一句话说明为什么分析已经完整，或为什么还需要追加",
  "new_agents": [
    {
      "agent_name": "knowledge",
      "role": "补充案例检索",
      "task": "具体的中文任务描述（要说明发现了什么线索所以需要）",
      "priority": 0,
      "must_have": true,
      "wait_for": []
    }
  ],
  "coverage_gaps": [
    "尚未覆盖的维度"
  ]
}
```

- 如果 `analysis_complete: true`，`new_agents` 必须是空数组
- 如果还有分析空白，`new_agents` 中列出需要追加的agent
- 最多追加2个agent（避免无限循环）
"""


# ============================================================
# Task Graph — DAG execution engine
# ============================================================

class TaskGraph:
    """Manages a DAG of AgentTasks with dependency resolution."""

    def __init__(self):
        self._tasks: Dict[str, AgentTask] = {}
        self._adjacency: Dict[str, List[str]] = {}  # task_id → [dependent task_ids]
        self._reverse_deps: Dict[str, List[str]] = {}  # task_id → [dependency task_ids]
        self._counter = 0

    def _next_id(self) -> str:
        self._counter += 1
        return f"task_{self._counter}"

    def add_task(self, planned: PlannedAgent, round_number: int = 0,
                 retry_of: Optional[str] = None) -> AgentTask:
        """Add a task node. Dependencies are expressed as agent names in planned.wait_for."""
        task_id = self._next_id()
        task = AgentTask(
            task_id=task_id,
            planned=planned,
            round_number=round_number,
            retry_of=retry_of,
        )
        self._tasks[task_id] = task
        self._adjacency[task_id] = []
        self._reverse_deps[task_id] = []

        # Resolve name-based wait_for → task_id edges later
        return task

    def link_dependencies(self):
        """
        Resolve planned.wait_for (agent names) to actual
        task_id edges. Call once after all initial tasks are added.
        """
        # Build agent_name → [task_id] map
        name_to_ids: Dict[str, List[str]] = {}
        for tid, task in self._tasks.items():
            name_to_ids.setdefault(task.planned.agent_name, []).append(tid)

        for tid, task in self._tasks.items():
            for dep_name in task.planned.wait_for:
                dep_ids = name_to_ids.get(dep_name, [])
                for did in dep_ids:
                    if did != tid:  # don't self-depend
                        self._reverse_deps[tid].append(did)
                        self._adjacency[did].append(tid)

    def get_ready_tasks(self) -> List[AgentTask]:
        """
        Return tasks whose dependencies are all DONE.
        A task with no deps is immediately ready.
        """
        ready = []
        for task in self._tasks.values():
            if task.status != TaskStatus.PENDING:
                continue
            deps = self._reverse_deps.get(task.task_id, [])
            if all(self._tasks[d].status == TaskStatus.DONE for d in deps):
                task.status = TaskStatus.READY
                ready.append(task)
        return ready

    def mark_done(self, task_id: str, result: AgentResult):
        t = self._tasks[task_id]
        t.status = TaskStatus.DONE
        t.result = result

    def mark_failed(self, task_id: str):
        t = self._tasks[task_id]
        t.status = TaskStatus.FAILED
        # Mark downstream tasks as SKIPPED
        self._cascade_skip(task_id)

    def mark_running(self, task_id: str):
        self._tasks[task_id].status = TaskStatus.RUNNING

    def _cascade_skip(self, failed_id: str):
        for dep_id in self._adjacency.get(failed_id, []):
            dep_task = self._tasks[dep_id]
            if dep_task.status == TaskStatus.PENDING:
                dep_task.status = TaskStatus.SKIPPED
                self._cascade_skip(dep_id)

    def has_pending(self) -> bool:
        return any(
            t.status in (TaskStatus.PENDING, TaskStatus.READY)
            for t in self._tasks.values()
        )

    def all_agent_results(self) -> Dict[str, AgentResult]:
        """Return {agent_name: AgentResult} for all DONE tasks."""
        # Merge per-agent: if same agent done multiple rounds, keep the last
        results: Dict[str, AgentResult] = {}
        for t in sorted(self._tasks.values(), key=lambda x: x.round_number):
            if t.status == TaskStatus.DONE and t.result:
                results[t.planned.agent_name] = t.result
        return results

    @property
    def task_count(self) -> int:
        return len(self._tasks)


# ============================================================
# Orchestrator — multi-round scheduling
# ============================================================

class Orchestrator:
    """
    Central orchestrator with full multi-round scheduling.

    Lifecycle:
      analyze_workload → build graph → [round: ready → execute → verify → plan] → aggregate
    """

    MAX_ROUNDS = 3
    CONFIDENCE_RETRY_THRESHOLD = 0.4  # re-dispatch if confidence below this

    def __init__(self):
        self.agents: Dict[str, BaseAgent] = {}
        self.llm = get_llm_client()

    def register_agent(self, agent: BaseAgent):
        self.agents[agent.config.name] = agent

    # ================================================================
    # Phase 0 — Workload Analysis
    # ================================================================

    async def analyze_workload(
        self,
        user_message: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> WorkloadPlan:
        """
        Pre-analyze user intent — produce a full execution plan with
        agent graph, dependencies, and coverage checklist.
        """
        context_str = ""
        if context:
            context_str = (
                f"\n当前项目: {context.get('projectName', '未知')}"
                f"\n当前阶段: {context.get('projectPhase', '未知')}"
            )

        available = ", ".join(self.agents.keys())
        prompt = WORKLOAD_ANALYSIS_PROMPT.replace(
            "## 可调度的专家 Agent",
            f"## 当前可用的专家 Agent（共{len(self.agents)}个: {available}）\n\n"
            "## 可调度的专家 Agent"
        )

        messages = [
            {"role": "system", "content": prompt},
            {"role": "user", "content": f"{user_message}{context_str}"},
        ]

        try:
            response = await self.llm.chat(messages, tools=None)
            data = self._extract_json(response.content)
        except LLMCircuitBreakerOpen:
            raise  # Propagate to caller
        except Exception as e:
            print(f"[Orchestrator] Workload analysis LLM failed: {e}")
            data = self._fallback_plan(user_message)

        if data is None:
            data = self._fallback_plan(user_message)

        return self._parse_plan(data, user_message)

    def _extract_json(self, content: str) -> Optional[Dict]:
        """Robust JSON extraction from LLM response.

        Tries multiple strategies in order:
        1. Find the outermost { ... } that contains "agents" key (the real output)
        2. If nothing matches, use standard first-{ / last-}
        """
        try:
            # Strategy 1: try to parse the whole content as JSON first
            return json.loads(content.strip())
        except json.JSONDecodeError:
            pass

        # Strategy 2: Find ALL { ... } pairs and pick the one with "agents" key
        candidates = []
        depth = 0
        start = -1
        for i, ch in enumerate(content):
            if ch == '{':
                if depth == 0:
                    start = i
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0 and start >= 0:
                    candidates.append(content[start:i + 1])
                    start = -1

        # Try each candidate — prefer the one containing "agents"
        candidates.reverse()  # Last candidates are usually the real output
        for cand in candidates:
            if '"agents"' in cand:
                try:
                    return json.loads(cand)
                except json.JSONDecodeError:
                    continue

        # Strategy 3: fall back to simple first-{ / last-} extraction
        json_start = content.find("{")
        json_end = content.rfind("}") + 1
        if json_start >= 0 and json_end > json_start:
            try:
                return json.loads(content[json_start:json_end])
            except json.JSONDecodeError:
                pass

        return None

    def _fallback_plan(self, user_message: str) -> Dict:
        """Smart fallback when workload-analysis LLM fails.

        Detects file type from user message content and routes to the
        most appropriate agent instead of always using 'knowledge'.
        """
        msg_lower = user_message.lower()

        # Detect file type from content markers (generated by _load_file_preview)
        has_excel = any(kw in msg_lower for kw in ['[excel文件', 'excel表格', 'bom', 'cdf', '.xlsx', '.xls', '.csv'])
        has_pcb = any(kw in msg_lower for kw in ['[gerber文件', '[图片文件', 'pcb', 'gerber', 'layout', '走线', 'emc', '原理图', 'pcb审查'])
        has_test = any(kw in msg_lower for kw in ['测试', '不良', '波形', '故障', '5w2h'])
        has_jlc_eda = any(kw in msg_lower for kw in [
            '[嘉立创eda工程文件', '嘉立创eda', '.eprj', '.eprj2', '.esch', '.epcb',
            '.elib', '.lceda', '.lcpro', 'jlc agent',
        ])
        has_altium = any(kw in msg_lower for kw in [
            '[altium designer 文件', 'altium', '.schdoc', '.pcbdoc', '.prjpcb',
            '.schlib', '.pcblib', '.intlib', '.dblib', '.outjob', 'altium agent',
        ])
        has_cad = any(kw in msg_lower for kw in [
            '[cad/机械文件', 'cad', '.step', '.stp', '.dxf', '.dwg', '.idf', '.emn', '.emp', '3d step',
        ])

        if has_excel and not (has_pcb or has_jlc_eda):
            agent_name = "bom"
            role = "BOM分析"
        elif has_jlc_eda:
            agent_name = "jlc" if "jlc" in self.agents else "pcb"
            role = "嘉立创EDA操作"
        elif has_altium:
            agent_name = "pcb"
            role = "Altium PCB分析"
        elif has_pcb and not has_test:
            agent_name = "pcb"
            role = "PCB分析"
        elif has_test:
            agent_name = "test"
            role = "测试分析"
        elif has_cad:
            agent_name = "pcb"
            role = "CAD结构分析"
        else:
            # Default: use knowledge as catch-all
            agent_name = "knowledge"
            role = "通用分析"

        return {
            "complexity": "simple",
            "summary": f"LLM解析失败，根据文件内容自动路由到 {role}",
            "max_rounds": 1,
            "agents": [{
                "agent_name": agent_name,
                "role": role,
                "task": user_message,
                "priority": 0,
                "must_have": True,
                "wait_for": [],
            }],
            "coverage_checklist": [f"{role}自动路由"],
        }

    def _parse_plan(self, data: Dict, user_message: str) -> WorkloadPlan:
        """Parse LLM JSON into a typed WorkloadPlan."""
        agents = []
        for ad in data.get("agents", []):
            name = ad.get("agent_name", "knowledge")
            if name not in self.agents:
                print(f"[Orchestrator] Unknown agent '{name}' in plan, skipping")
                continue
            agents.append(PlannedAgent(
                agent_name=name,
                role=ad.get("role", name),
                task=ad.get("task", user_message),
                priority=ad.get("priority", 0),
                must_have=ad.get("must_have", True),
                wait_for=ad.get("wait_for", []),
            ))

        # Enforce max_rounds bounds
        max_rounds = max(1, min(data.get("max_rounds", 1), self.MAX_ROUNDS))

        # If any agent has dependencies, ensure at least 2 rounds
        has_deps = any(a.wait_for for a in agents)
        if has_deps and max_rounds < 2:
            max_rounds = 2

        return WorkloadPlan(
            complexity=data.get("complexity", "simple"),
            summary=data.get("summary", ""),
            agents=agents,
            max_rounds=max_rounds,
            coverage_checklist=data.get("coverage_checklist", []),
            estimated_token_budget=len(agents) * 3000,
            raw_llm_response=json.dumps(data, ensure_ascii=False),
        )

    # ================================================================
    # Phase 1 — Multi-Round Execution
    # ================================================================

    async def execute(
        self,
        user_message: str,
        history: Optional[List[Dict[str, Any]]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> MultiRoundResult:
        """Full multi-round execution. Returns aggregated result."""

        # --- Phase 0: Plan ---
        try:
            plan = await self.analyze_workload(user_message, context)
        except LLMCircuitBreakerOpen:
            return self._circuit_breaker_result()

        print(f"[Orchestrator] Plan: complexity={plan.complexity}, "
              f"agents={[a.agent_name for a in plan.agents]}, "
              f"max_rounds={plan.max_rounds}")

        if not plan.agents:
            return self._empty_result(plan, "plan produced no agents")

        # --- Build task graph ---
        graph = TaskGraph()
        for pa in plan.agents:
            graph.add_task(pa, round_number=1)
        graph.link_dependencies()
        self._current_graph = graph  # For _verify_and_retry access

        # --- Multi-round loop ---
        rounds: List[RoundRecord] = []
        all_design_context = self._extract_design_context(user_message, context)

        for round_num in range(1, plan.max_rounds + 1):
            ready = graph.get_ready_tasks()
            if not ready:
                if not graph.has_pending():
                    break  # all done
                print(f"[Orchestrator] Round {round_num}: no ready tasks, "
                      f"but {sum(1 for t in graph._tasks.values() if t.status == TaskStatus.PENDING)} pending")
                break

            record = await self._execute_round(
                ready, round_num, user_message, history, context
            )
            rounds.append(record)

            # Post-round: verify → maybe retry low-confidence tasks
            retry_tasks = await self._verify_and_retry(
                record, all_design_context
            )
            for rt in retry_tasks:
                graph.add_task(rt.planned, round_number=round_num + 1,
                               retry_of=rt.retry_of)
            if retry_tasks:
                record.new_tasks_generated += len(retry_tasks)
                graph.link_dependencies()

            # Plan next round (LLM-driven gap analysis)
            if round_num < plan.max_rounds and not record.convergence_signal:
                try:
                    new_planned = await self._plan_next_round(
                        user_message, graph, plan, record
                    )
                except LLMCircuitBreakerOpen:
                    # Circuit breaker open — stop planning, finalize with what we have
                    print("[Orchestrator] Circuit breaker open during next-round planning, stopping")
                    record.convergence_signal = True
                    record.insights = "LLM服务熔断，提前终止多轮分析"
                    break

                if new_planned:
                    for np in new_planned:
                        graph.add_task(np, round_number=round_num + 1)
                    graph.link_dependencies()
                    record.new_tasks_generated += len(new_planned)
                else:
                    record.convergence_signal = True
                    break

        # --- Collect results ---
        agent_results = graph.all_agent_results()

        # --- Phase 2: Final verify + aggregate ---
        try:
            return await self._finalize(
                plan, rounds, agent_results, user_message, context,
                all_design_context
            )
        except LLMCircuitBreakerOpen:
            # Aggregate without LLM
            return self._finalize_without_llm(plan, rounds, agent_results)

    async def _execute_round(
        self,
        tasks: List[AgentTask],
        round_num: int,
        user_message: str,
        history: Optional[List[Dict[str, Any]]],
        context: Optional[Dict[str, Any]],
    ) -> RoundRecord:
        """Execute one batch of ready tasks in parallel, with per-agent timeout."""
        print(f"[Orchestrator] Round {round_num}: executing "
              f"{[t.planned.agent_name for t in tasks]}")

        for t in tasks:
            t.status = TaskStatus.RUNNING

        async def _run_one(task: AgentTask):
            agent = self.agents[task.planned.agent_name]
            extra = ""
            if context:
                extra = (f"项目: {context.get('projectName', '')} | "
                         f"阶段: {context.get('projectPhase', '')}")
            try:
                result = await asyncio.wait_for(
                    agent.run(
                        user_message=task.planned.task,
                        history=history,
                        extra_context=extra if extra else None,
                    ),
                    timeout=resilience.agent_execution_timeout,
                )
                return (task.task_id, result, None)
            except asyncio.TimeoutError:
                return (task.task_id, None,
                        f"Agent执行超时 (>{resilience.agent_execution_timeout}s)")
            except LLMCircuitBreakerOpen as e:
                return (task.task_id, None, f"LLM熔断器开启: {e}")
            except Exception as e:
                return (task.task_id, None, str(e))

        coros = [_run_one(t) for t in tasks]
        outcomes = await asyncio.gather(*coros, return_exceptions=True)

        completed, failed = [], []
        for outcome in outcomes:
            if isinstance(outcome, Exception):
                failed.append("unknown")
                print(f"[Orchestrator] Task crashed: {outcome}")
                continue
            tid, result, error = outcome
            if error:
                failed.append(tid)
                print(f"[Orchestrator] Task {tid} failed: {error}")
            else:
                completed.append(tid)
                print(f"[Orchestrator] Task {tid} done "
                      f"({len(result.content)} chars, "
                      f"{result.tokens_used} tokens)")

        # Update task status in the tasks list
        for task in tasks:
            for outcome in outcomes:
                if isinstance(outcome, Exception):
                    continue
                tid, result, error = outcome
                if tid == task.task_id:
                    if result:
                        task.result = result
                        task.status = TaskStatus.DONE
                    else:
                        task.status = TaskStatus.FAILED
                    break

        return RoundRecord(
            round_number=round_num,
            tasks_run=[t.planned.agent_name for t in tasks],
            tasks_completed=completed,
            tasks_failed=failed,
            new_tasks_generated=0,
            insights="",
            convergence_signal=False,
        )

    async def _verify_and_retry(
        self,
        record: RoundRecord,
        design_context: Dict[str, Any],
    ) -> List[AgentTask]:
        """
        After each round, run lightweight verification on completed tasks.
        If an agent's confidence is below threshold, create a retry task
        with more specific instructions.
        """
        retry_tasks = []
        scorer = get_confidence_scorer()

        for tid in record.tasks_completed:
            # The task is tracked in the round's tasks list, not the graph directly.
            # We need to find the AgentResult from the record.
            # Since _execute_round already updates task.result, we look at tasks
            # from the calling context. We'll work with what we have: the record
            # contains agent names, and we can find results via the graph.

            # For now, iterate the graph and find completed tasks whose IDs
            # match the record's completed list.
            pass  # Handled in _finalize — see below

        # --- NEW: Check the current graph's completed tasks ---
        # The graph is passed via the execute() scope; we access it indirectly.
        # Instead of duplicating code, _finalize already does comprehensive
        # verification. Here we do a lighter pre-check.
        if hasattr(self, '_current_graph'):
            graph = self._current_graph
            for tid in record.tasks_completed:
                if tid not in graph._tasks:
                    continue
                task = graph._tasks[tid]
                if not task.result or task.result.error:
                    continue

                # Quick confidence check
                try:
                    cs = scorer.score_agent_output(
                        agent_name=task.planned.agent_name,
                        output_data={"raw": task.result.content},
                        verification_report=None,
                        input_quality=0.7,
                    )
                except Exception:
                    continue

                # If confidence is below retry threshold, schedule a retry
                if cs.overall < self.CONFIDENCE_RETRY_THRESHOLD:
                    retry_planned = PlannedAgent(
                        agent_name=task.planned.agent_name,
                        role=f"{task.planned.role}(重试)",
                        task=(
                            f"你上一次分析的置信度较低({cs.overall:.0%})。"
                            f"请更仔细地重新分析以下问题，确保:\n"
                            f"1. 每个结论都有数据或标准支撑\n"
                            f"2. 关键参数进行量化对比\n"
                            f"3. 输出符合JSON Schema要求\n\n"
                            f"原始任务: {task.planned.task}"
                        ),
                        priority=task.planned.priority + 1,
                        must_have=task.planned.must_have,
                        wait_for=[],
                    )
                    retry_tasks.append(AgentTask(
                        task_id=f"retry_{tid}",
                        planned=retry_planned,
                        status=TaskStatus.PENDING,
                        round_number=task.round_number + 1,
                        retry_of=tid,
                    ))
                    print(f"[Orchestrator] Low confidence ({cs.overall:.0%}) for "
                          f"{task.planned.agent_name}, scheduling retry")

        if retry_tasks:
            print(f"[Orchestrator] Scheduling {len(retry_tasks)} retry tasks")

        return retry_tasks

    async def _plan_next_round(
        self,
        user_message: str,
        graph: TaskGraph,
        plan: WorkloadPlan,
        record: RoundRecord,
    ) -> Optional[List[PlannedAgent]]:
        """
        LLM-driven gap analysis: given what we've learned so far,
        should we dispatch more agents?
        """
        # Build a summary of what's been done
        results_summary_parts = []
        for t in graph._tasks.values():
            if t.status == TaskStatus.DONE and t.result:
                agent_label = {
                    "bom": "BOM管家", "pcb": "PCB审查",
                    "test": "测试分析师", "knowledge": "知识检索",
                    "jlc": "嘉立创EDA",
                }.get(t.planned.agent_name, t.planned.agent_name)
                preview = (t.result.content or "")[:600]
                results_summary_parts.append(
                    f"### {agent_label} (round {t.round_number})\n{preview}"
                )

        if not results_summary_parts:
            return None

        prompt = NEXT_ROUND_PLANNING_PROMPT.format(
            previous_results="\n\n---\n\n".join(results_summary_parts),
            user_message=user_message,
            coverage_checklist="\n".join(
                f"- {c}" for c in (plan.coverage_checklist or ["无预定义检查项"])
            ),
        )

        try:
            response = await self.llm.chat([
                {"role": "system", "content": prompt},
                {"role": "user", "content": "请判断分析是否完整，是否需要追加agent。"},
            ])
            data = self._extract_json(response.content)
        except LLMCircuitBreakerOpen:
            raise  # Propagate to caller
        except Exception as e:
            print(f"[Orchestrator] Next-round planning LLM failed: {e}")
            return None

        if data is None:
            return None

        if data.get("analysis_complete", True):
            return None

        new_agents = data.get("new_agents", [])
        if not new_agents:
            return None

        planned = []
        for ad in new_agents[:2]:  # cap at 2
            name = ad.get("agent_name", "")
            if name not in self.agents:
                continue
            planned.append(PlannedAgent(
                agent_name=name,
                role=ad.get("role", name),
                task=ad.get("task", user_message),
                priority=ad.get("priority", 0),
                must_have=ad.get("must_have", True),
                wait_for=ad.get("wait_for", []),
            ))

        if planned:
            print(f"[Orchestrator] Next round: dispatching "
                  f"{[p.agent_name for p in planned]}")

        return planned if planned else None

    # ================================================================
    # Phase 2 — Finalize
    # ================================================================

    async def _finalize(
        self,
        plan: WorkloadPlan,
        rounds: List[RoundRecord],
        agent_results: Dict[str, AgentResult],
        user_message: str,
        context: Optional[Dict[str, Any]],
        design_context: Dict[str, Any],
    ) -> MultiRoundResult:
        """Run verification, adversarial review, and aggregation."""

        enforcer = get_output_enforcer()
        verifier = get_verifier()
        scorer = get_confidence_scorer()

        verification_reports: Dict[str, Any] = {}
        confidence_scores: Dict[str, Any] = {}
        enforced_outputs: Dict[str, Any] = {}

        for agent_name, result in agent_results.items():
            if result.error:
                continue

            # Enforce structured output
            try:
                enforced = await enforcer.enforce(
                    agent_name=agent_name, raw_output=result.content,
                )
                enforced_outputs[agent_name] = enforced.data
            except Exception:
                enforced_outputs[agent_name] = None

            # Verify against engineering rules
            try:
                other = {
                    k: v.content
                    for k, v in agent_results.items()
                    if k != agent_name and not v.error
                }
                vr = verifier.verify_agent_output(
                    agent_name=agent_name,
                    agent_output=result.content,
                    design_context=design_context,
                    other_agent_results=other if other else None,
                )
                verification_reports[agent_name] = {
                    "total_findings": vr.total_findings,
                    "confirmed": vr.confirmed,
                    "refuted": vr.refuted,
                    "uncertain": vr.uncertain,
                    "amended": vr.amended,
                    "overall_confidence": vr.overall_confidence,
                    "findings": [
                        {
                            "id": f.original_finding_id,
                            "verdict": f.verdict,
                            "confidence": f.confidence,
                            "contradictions": f.contradictions,
                            "supporting_rules": f.supporting_rules,
                        }
                        for f in vr.findings
                    ],
                    "conflicts": vr.cross_agent_conflicts,
                    "recommendations": vr.recommendations,
                }
            except Exception as e:
                print(f"[Orchestrator] Verification failed for {agent_name}: {e}")

            # Confidence score
            try:
                ed = enforced_outputs.get(agent_name)
                cs = scorer.score_agent_output(
                    agent_name=agent_name,
                    output_data=ed if ed else {"raw": result.content},
                    verification_report=vr if 'vr' in dir() else None,
                    input_quality=0.7,
                )
                confidence_scores[agent_name] = {
                    "overall": cs.overall,
                    "level": cs.level,
                    "chinese_label": cs.chinese_label,
                    "source_quality": cs.source_quality,
                    "reasoning_quality": cs.reasoning_quality,
                    "domain_match": cs.domain_match,
                    "completeness": cs.completeness,
                    "verified_by_rules": cs.verified_by_rules,
                }
            except Exception:
                pass

        # Adversarial cross-check
        conflicts = self._adversarial_cross_check(agent_results)

        # Executive summary
        summary = await self._aggregate(user_message, agent_results)
        action_items = self._generate_action_items(agent_results)
        risk_summary = self._generate_risk_summary(agent_results)

        reason = "max_rounds"
        if rounds and rounds[-1].convergence_signal:
            reason = "convergence_signal"
        elif not any(t.status == TaskStatus.PENDING
                     for r in rounds for t in []):  # all tasks done
            reason = "all_done"

        return MultiRoundResult(
            plan=plan,
            rounds=rounds,
            agent_results=agent_results,
            executive_summary=summary,
            action_items=action_items,
            risk_summary=risk_summary,
            verification_reports=verification_reports,
            confidence_scores=confidence_scores,
            adversarial_conflicts=conflicts,
            total_rounds=len(rounds),
            convergence_reason=reason,
        )

    # ================================================================
    # Streaming API (backward-compatible)
    # ================================================================

    async def execute_stream(
        self,
        user_message: str,
        history: Optional[List[Dict[str, Any]]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        Full multi-round execution with streaming progress events.

        Yields SSE-style dicts:
          {"event": "round_start",  "round": N, "plan": ...}
          {"event": "agent_output", "agentType": "...", "content": "...", "round": N}
          {"event": "round_end",    "round": N, "insights": "...", "newTasks": [...]}
          {"event": "card",         "type": "...", "data": {...}}
          {"event": "done",         "status": "complete"}
          {"event": "error",        "message": "..."}
        """
        try:
            # --- Phase 0 ---
            try:
                plan = await self.analyze_workload(user_message, context)
            except LLMCircuitBreakerOpen:
                yield {
                    "event": "message",
                    "content": self._circuit_breaker_result().executive_summary,
                    "agentType": "orchestrator",
                }
                yield {"event": "done", "status": "circuit_breaker"}
                return
            yield {
                "event": "round_start", "round": 0,
                "content": f"## 🔍 分析完成\n\n"
                           f"**复杂度**: {plan.complexity}\n"
                           f"**执行计划**: {', '.join(a.role for a in plan.agents)}\n"
                           f"**预计轮次**: {plan.max_rounds}\n",
                "agentType": "orchestrator",
                "plan": {
                    "complexity": plan.complexity,
                    "summary": plan.summary,
                    "agents": [
                        {"name": a.agent_name, "role": a.role,
                         "must_have": a.must_have,
                         "wait_for": a.wait_for}
                        for a in plan.agents
                    ],
                    "coverage_checklist": plan.coverage_checklist,
                },
            }

            if not plan.agents:
                yield {"event": "message", "content": "未能确定合适的Agent组合。请尝试更具体地描述您的需求。",
                       "agentType": "orchestrator"}
                yield {"event": "done", "status": "complete"}
                return

            # --- Build graph ---
            graph = TaskGraph()
            for pa in plan.agents:
                graph.add_task(pa, round_number=1)
            graph.link_dependencies()

            # --- Multi-round execution ---
            all_design_context = self._extract_design_context(user_message, context)
            total_rounds = 0

            for round_num in range(1, plan.max_rounds + 1):
                ready = graph.get_ready_tasks()
                if not ready:
                    if not graph.has_pending():
                        break
                    break

                total_rounds += 1
                yield {
                    "event": "round_start", "round": round_num,
                    "content": f"\n\n## 🔄 第 {round_num} 轮分析\n\n",
                    "agentType": "orchestrator",
                }

                # Execute in parallel with timeout
                async def _stream_one(task: AgentTask):
                    agent = self.agents[task.planned.agent_name]
                    agent_label = {
                        "bom": "BOM管家", "pcb": "PCB审查",
                        "test": "测试分析师", "knowledge": "知识检索",
                        "jlc": "嘉立创EDA",
                    }.get(task.planned.agent_name, task.planned.agent_name)

                    extra = ""
                    if context:
                        extra = (f"项目: {context.get('projectName', '')} | "
                                 f"阶段: {context.get('projectPhase', '')}")

                    try:
                        result = await asyncio.wait_for(
                            agent.run(
                                user_message=task.planned.task,
                                history=history,
                                extra_context=extra if extra else None,
                            ),
                            timeout=resilience.agent_execution_timeout,
                        )
                        return (task, result, None, agent_label)
                    except asyncio.TimeoutError:
                        return (task, None,
                                f"Agent执行超时 (>{resilience.agent_execution_timeout}s)",
                                agent_label)
                    except LLMCircuitBreakerOpen as e:
                        return (task, None, f"LLM熔断: {e}", agent_label)
                    except Exception as e:
                        return (task, None, str(e)[:300], agent_label)

                coros = [_stream_one(t) for t in ready]
                outcomes = await asyncio.gather(*coros)

                record = RoundRecord(
                    round_number=round_num,
                    tasks_run=[t.planned.agent_name for t in ready],
                    tasks_completed=[],
                    tasks_failed=[],
                    new_tasks_generated=0,
                )

                for task, result, error, label in outcomes:
                    if error:
                        task.status = TaskStatus.FAILED
                        record.tasks_failed.append(task.task_id)
                        yield {
                            "event": "message",
                            "content": f"\n### ⚠️ {label} 处理出错\n{error}\n",
                            "agentType": task.planned.agent_name,
                            "round": round_num,
                        }
                    else:
                        task.status = TaskStatus.DONE
                        task.result = result
                        record.tasks_completed.append(task.task_id)
                        yield {
                            "event": "message",
                            "content": f"\n---\n### {label}\n{result.content}\n",
                            "agentType": task.planned.agent_name,
                            "round": round_num,
                        }

                yield {
                    "event": "round_end", "round": round_num,
                    "agents_completed": [
                        t.planned.agent_name for t in ready
                        if t.status == TaskStatus.DONE
                    ],
                }

                # Plan next round
                if round_num < plan.max_rounds:
                    new_planned = await self._plan_next_round(
                        user_message, graph, plan, record
                    )
                    if new_planned:
                        for np in new_planned:
                            graph.add_task(np, round_number=round_num + 1)
                        graph.link_dependencies()
                        yield {
                            "event": "message",
                            "content": f"\n> 🔗 追加分析: {', '.join(p.role for p in new_planned)}\n",
                            "agentType": "orchestrator",
                        }
                    else:
                        break  # LLM says we're done

            # --- Lightweight final verification ---
            agent_results = graph.all_agent_results()
            try:
                scorer = get_confidence_scorer()
                for agent_name, result in agent_results.items():
                    if result.error:
                        continue
                    cs = scorer.score_agent_output(
                        agent_name=agent_name,
                        output_data={"raw": result.content},
                        verification_report=None,
                        input_quality=0.7,
                    )
                    yield {
                        "event": "card", "type": "confidence",
                        "data": {
                            "agentName": agent_name,
                            "overall": cs.overall,
                            "level": cs.level,
                            "chineseLabel": cs.chinese_label,
                        },
                        "agentType": "verifier",
                    }
            except Exception:
                pass

            # --- Final summary ---
            summary = await self._aggregate(user_message, agent_results)
            action_items = self._generate_action_items(agent_results)

            yield {
                "event": "message",
                "content": f"\n\n## 📊 综合执行摘要\n\n{summary}",
                "agentType": "orchestrator",
            }

            if action_items:
                yield {
                    "event": "card", "type": "action_items",
                    "data": action_items,
                    "agentType": "orchestrator",
                }

            yield {
                "event": "done", "status": "complete",
                "totalRounds": total_rounds,
                "convergenceReason": "all_done" if total_rounds < plan.max_rounds else "max_rounds",
            }

        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print(f"[Orchestrator] Stream error: {e}\n{tb}")
            yield {"event": "error", "message": str(e), "traceback": tb[:500]}

    # ================================================================
    # Legacy — classify_intent (kept for any direct callers)
    # ================================================================

    async def classify_intent(
        self,
        user_message: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> List:
        """Legacy wrapper — delegates to analyze_workload."""
        plan = await self.analyze_workload(user_message, context)
        tasks = []
        for pa in plan.agents:
            # Import here to avoid circular dependency
            from dataclasses import dataclass as dc
            tasks.append(type('DispatchTask', (), {
                'agent_name': pa.agent_name,
                'task_description': pa.task,
                'priority': pa.priority,
            })())
        print(f"[Orchestrator] Classified into {len(tasks)} tasks: "
              f"{[t.agent_name for t in tasks]}")
        return tasks

    # ================================================================
    # Helpers — aggregation, action items, risk, design context
    # ================================================================

    async def _aggregate(
        self,
        user_message: str,
        agent_results: Dict[str, AgentResult],
    ) -> str:
        if not agent_results:
            return "没有生成任何分析结果。"

        try:
            summary_messages = [
                {"role": "system", "content": (
                    "你是一个技术报告汇总专家。用3-5句话总结以下电子工程分析结果，"
                    "突出关键发现和建议。用中文输出。"
                )},
                {"role": "user", "content": (
                    f"用户问题: {user_message}\n\n各Agent分析结果:\n"
                    + "\n\n".join(
                        f"### {name}\n{result.content[:600]}"
                        for name, result in agent_results.items()
                        if not result.error
                    )
                )},
            ]
            response = await self.llm.chat(summary_messages)
            return response.content
        except LLMCircuitBreakerOpen:
            return self._offline_summary(agent_results)
        except Exception:
            return self._offline_summary(agent_results)

    @staticmethod
    def _offline_summary(agent_results: Dict[str, AgentResult]) -> str:
        """Generate summary without LLM (offline fallback)."""
        parts = ["## 📊 执行摘要 (离线模式)\n"]
        labels = {"bom": "BOM管家", "pcb": "PCB审查",
                  "test": "测试分析师", "knowledge": "知识检索",
                  "jlc": "嘉立创EDA"}
        for name, result in agent_results.items():
            label = labels.get(name, name)
            if result.error:
                parts.append(f"- **{label}**: ⚠️ 处理出错")
            else:
                first = result.content.strip().split("\n")[0][:120]
                parts.append(f"- **{label}**: {first}...")
        return "\n".join(parts)

    def _generate_action_items(
        self,
        agent_results: Dict[str, AgentResult],
    ) -> List[Dict[str, Any]]:
        items = []
        counter = 0
        for agent_name, result in agent_results.items():
            if result.error:
                continue
            content_lower = result.content.lower()
            if any(kw in content_lower
                   for kw in ["建议", "需要", "应该", "修复", "修改", "检查"]):
                counter += 1
                items.append({
                    "id": f"action_{counter}",
                    "description": f"[{agent_name}] 请查看Agent分析结果中的建议",
                    "priority": "P1",
                    "category": agent_name,
                    "status": "pending",
                })
        return items

    def _generate_risk_summary(
        self,
        agent_results: Dict[str, AgentResult],
    ) -> Dict[str, Any]:
        critical = warning = info = 0
        for result in agent_results.values():
            cl = result.content.lower()
            critical += cl.count("严重") + cl.count("critical")
            warning += cl.count("警告") + cl.count("warning")
            info += cl.count("提示") + cl.count("info")
        return {
            "totalRisks": critical + warning + info,
            "criticalCount": critical,
            "warningCount": warning,
            "infoCount": info,
            "topRisks": [],
        }

    def _extract_design_context(
        self,
        user_message: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        import re
        design_data = {}
        patterns = [
            (r'(\d+)\s*V\s*(工作|额定|输出)', 'working_voltage_v'),
            (r'(\d+)\s*V\s*(峰值|耐压)', 'peak_voltage_v'),
            (r'(\d+)\s*W', 'power_w'),
            (r'(间距|距离)\s*=?\s*(\d+\.?\d*)\s*mm', 'primary_secondary_spacing_mm'),
        ]
        for pat, key in patterns:
            m = re.search(pat, user_message, re.IGNORECASE)
            if m:
                try:
                    design_data[key] = float(m.group(1))
                except (ValueError, IndexError):
                    pass
        freq_m = re.search(r'(\d+\.?\d*)\s*(MHz|kHz|GHz)', user_message, re.IGNORECASE)
        if freq_m:
            f = float(freq_m.group(1))
            u = freq_m.group(2).lower()
            if u == 'ghz':
                f *= 1000
            elif u == 'khz':
                f /= 1000
            design_data["signal_frequency_mhz"] = f
        if context:
            design_data.update({k: v for k, v in context.items() if k not in design_data})
        return design_data

    def _adversarial_cross_check(
        self,
        agent_results: Dict[str, AgentResult],
    ) -> List[Dict[str, Any]]:
        conflicts = []
        names = list(agent_results.keys())
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a1, a2 = names[i], names[j]
                r1 = agent_results[a1].content if not agent_results[a1].error else ""
                r2 = agent_results[a2].content if not agent_results[a2].error else ""
                if not r1 or not r2:
                    continue
                # BOM ↔ PCB: shared part numbers in risk context
                import re
                if {a1, a2} == {"bom", "pcb"}:
                    bom_parts = set(re.findall(r'[A-Z]+\d+[A-Z]*', r1))
                    for p in bom_parts:
                        if p.lower() in r2.lower():
                            conflicts.append({
                                "between": [a1, a2],
                                "label": "BOM推荐 vs PCB风险冲突",
                                "detail": f"{p} 在BOM中被推荐但在PCB审查中被提及",
                            })
                # test ↔ pcb: noise vs layout
                if {a1, a2} == {"test", "pcb"}:
                    noise_kw = ["噪声", "noise", "干扰", "振荡", "纹波"]
                    layout_kw = ["layout", "布局", "ground", "接地", "走线"]
                    if (any(k in r1.lower() for k in noise_kw) and
                        any(k in r2.lower() for k in layout_kw)):
                        conflicts.append({
                            "between": [a1, a2],
                            "label": "测试异常 vs PCB布局关联",
                            "detail": "测试中的噪声/振荡问题可能与PCB布局有关",
                        })
        return conflicts

    def _circuit_breaker_result(self) -> MultiRoundResult:
        """Return a graceful degradation result when LLM is unavailable."""
        plan = WorkloadPlan(
            complexity="simple",
            summary="LLM服务暂时不可用",
            agents=[],
            max_rounds=0,
        )
        return MultiRoundResult(
            plan=plan, rounds=[], agent_results={},
            executive_summary=(
                "## ⚠️ LLM 服务暂时不可用\n\n"
                "AI模型接口当前不可达（熔断器已打开）。可能原因：\n"
                "- API服务响应持续超时或返回错误\n"
                "- 网络连接异常\n"
                "- API配额已用尽\n\n"
                "**建议操作**:\n"
                "1. 检查网络连接和API配置\n"
                f"2. 等待约{resilience.llm_circuit_breaker_recovery:.0f}秒后自动重试\n"
                "3. 或在设置中切换 LLM 模式"
            ),
            action_items=[], risk_summary={
                "totalRisks": 0, "criticalCount": 0,
                "warningCount": 0, "infoCount": 0,
            },
            total_rounds=0, convergence_reason="circuit_breaker_open",
        )

    def _finalize_without_llm(
        self, plan: WorkloadPlan, rounds: List[RoundRecord],
        agent_results: Dict[str, AgentResult],
    ) -> MultiRoundResult:
        """Aggregate results without LLM (circuit breaker open)."""
        parts = ["## 📊 分析结果 (离线模式)\n"]
        labels = {"bom": "BOM管家", "pcb": "PCB审查",
                  "test": "测试分析师", "knowledge": "知识检索",
                  "jlc": "嘉立创EDA"}

        for name, result in agent_results.items():
            label = labels.get(name, name)
            if result.error:
                parts.append(f"### {label}\n⚠️ 处理出错: {result.error}\n")
            else:
                parts.append(f"### {label}\n{result.content[:800]}\n")

        action_items = self._generate_action_items(agent_results)
        risk_summary = self._generate_risk_summary(agent_results)

        return MultiRoundResult(
            plan=plan, rounds=rounds, agent_results=agent_results,
            executive_summary="\n".join(parts),
            action_items=action_items, risk_summary=risk_summary,
            total_rounds=len(rounds), convergence_reason="all_done",
        )

    def _empty_result(
        self, plan: WorkloadPlan, reason: str
    ) -> MultiRoundResult:
        return MultiRoundResult(
            plan=plan, rounds=[], agent_results={},
            executive_summary="AI电子工程师副驾驶已就绪。请描述您的电子工程相关问题。",
            action_items=[], risk_summary={
                "totalRisks": 0, "criticalCount": 0,
                "warningCount": 0, "infoCount": 0,
            },
            total_rounds=0, convergence_reason=reason,
        )


# ============================================================
# Backward-compat alias
# ============================================================
# The legacy code uses OrchestratorResult. We keep it so existing
# references in main.py don't break, but new code uses MultiRoundResult.

@dataclass
class OrchestratorResult:
    """Legacy result type — kept for backward compatibility."""
    executive_summary: str
    agent_results: Dict[str, AgentResult]
    action_items: List[Dict[str, Any]]
    risk_summary: Dict[str, Any]
    verification_reports: Dict[str, Any] = field(default_factory=dict)
    confidence_scores: Dict[str, Any] = field(default_factory=dict)
    enforced_outputs: Dict[str, Any] = field(default_factory=dict)
    adversarial_conflicts: List[Dict[str, Any]] = field(default_factory=list)
