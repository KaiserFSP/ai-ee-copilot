"""
Orchestrator Agent — intent classification, task dispatching, result aggregation.
Now with verifier integration and adversarial review pipeline for reliability.
"""
import json
import asyncio
from typing import List, Dict, Any, Optional, AsyncGenerator
from dataclasses import dataclass, field
from agents.base import BaseAgent, AgentConfig, AgentResult
from core.llm_client import get_llm_client
from core.output_enforcer import (
    get_output_enforcer, get_confidence_scorer, AGENT_SCHEMAS,
)
from agents.verifier import get_verifier, VerifierAgent, VerificationReport


@dataclass
class DispatchTask:
    """A task dispatched to a specialized agent."""
    agent_name: str        # "bom" | "pcb" | "test" | "knowledge"
    task_description: str  # What this agent should do
    priority: int = 0      # 0 = highest


@dataclass
class OrchestratorResult:
    """Aggregated result from the orchestrator."""
    executive_summary: str
    agent_results: Dict[str, AgentResult]  # agent_name -> result
    action_items: List[Dict[str, Any]]
    risk_summary: Dict[str, Any]
    verification_reports: Dict[str, Any] = field(default_factory=dict)
    confidence_scores: Dict[str, Any] = field(default_factory=dict)
    enforced_outputs: Dict[str, Any] = field(default_factory=dict)
    adversarial_conflicts: List[Dict[str, Any]] = field(default_factory=list)


ORCHESTRATOR_SYSTEM_PROMPT = """你是一个电子工程任务编排专家。你的职责是：

1. **分析用户输入**：理解用户的意图，确定需要哪些专业Agent参与处理
2. **分解任务**：将复杂需求拆解为可并行处理的子任务
3. **汇总结果**：将各Agent的结果整合为结构化的综合报告

## 可用的专业Agent

| Agent | 擅长领域 | 何时使用 |
|-------|---------|---------|
| bom | BOM管理、CDF核对、元器件选型与替代、成本分析 | 涉及BOM/CDF/物料清单/替代料/降本 |
| pcb | PCB布局审查、EMC风险检测、布线规则检查 | 涉及PCB/布局/布线/EMC/爬电距离 |
| test | 测试数据分析、故障诊断、5W2H分析、报告生成 | 涉及测试/调试/不良分析/波形/报告 |
| knowledge | 历史案例检索、安规标准查询、规格书参数提取 | 涉及标准/案例/规格书/法规查询 |

## 输出格式

你必须以JSON格式输出，不要包含其他文字：

```json
{
  "analysis": "对用户需求的一句话概括",
  "agents": [
    {
      "name": "bom",
      "task": "具体的任务描述（中文）",
      "priority": 0
    }
  ],
  "overall_priority": "对整体任务的优先级建议"
}
```

注意：
- 如果用户需求只需一个Agent处理，agents数组只包含一个元素
- priority: 0=最高优先级, 1=中, 2=低
- task描述要具体明确，包含用户输入中的关键信息
"""


class Orchestrator:
    """Central orchestrator that coordinates multiple specialized agents."""

    def __init__(self):
        self.agents: Dict[str, BaseAgent] = {}
        self.llm = get_llm_client()

    def register_agent(self, agent: BaseAgent):
        """Register a specialized agent."""
        self.agents[agent.config.name] = agent

    async def classify_intent(
        self,
        user_message: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> List[DispatchTask]:
        """Classify user intent and determine which agents to dispatch."""
        context_str = ""
        if context:
            context_str = f"\n当前项目: {context.get('projectName', '未知')}\n当前阶段: {context.get('projectPhase', '未知')}"

        messages = [
            {"role": "system", "content": ORCHESTRATOR_SYSTEM_PROMPT},
            {"role": "user", "content": f"{user_message}{context_str}"},
        ]

        try:
            response = await self.llm.chat(messages, tools=None)
            content = response.content.strip()
            try:
                print(f"[Orchestrator] LLM response ok ({len(content)} chars)", flush=True)
            except Exception:
                pass

            # Extract JSON from response — try multiple patterns
            data = None
            json_start = content.find("{")
            json_end = content.rfind("}") + 1
            if json_start >= 0 and json_end > json_start:
                try:
                    data = json.loads(content[json_start:json_end])
                except json.JSONDecodeError:
                    print(f"[Orchestrator] JSON parse failed, raw: {content[:500]}")

            if data is None:
                # Fallback: if DeepSeek didn't output JSON, extract intent heuristically
                print(f"[Orchestrator] No JSON found, using fallback routing")
                data = {
                    "analysis": "LLM未返回JSON，使用知识检索",
                    "agents": [{"name": "knowledge", "task": user_message, "priority": 0}],
                }

        except Exception as e:
            error_msg = str(e)
            print(f"[Orchestrator] LLM call failed: {error_msg}")
            raise RuntimeError(f"LLM call failed: {error_msg}") from e

        # Parse tasks from LLM response (outside try/except)
        tasks = []
        for agent_data in data.get("agents", []):
            agent_name = agent_data.get("name", "knowledge")
            if agent_name in self.agents:
                tasks.append(DispatchTask(
                    agent_name=agent_name,
                    task_description=agent_data.get("task", user_message),
                    priority=agent_data.get("priority", 0),
                ))

        print(f"[Orchestrator] Classified into {len(tasks)} tasks: {[t.agent_name for t in tasks]}")
        return tasks

    async def execute(
        self,
        user_message: str,
        history: Optional[List[Dict[str, Any]]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> OrchestratorResult:
        """Execute the full orchestration pipeline."""
        # Step 1: Classify intent
        tasks = await self.classify_intent(user_message, context)

        if not tasks:
            # No engineering-specific task needed — route to knowledge agent for general response
            if "knowledge" in self.agents:
                tasks = [DispatchTask(agent_name="knowledge", task_description=user_message, priority=0)]
            else:
                return OrchestratorResult(
                    executive_summary="AI电子工程师副驾驶已就绪。请描述您的电子工程相关问题，例如：BOM核对、PCB审查、测试分析、安规查询。",
                    agent_results={},
                    action_items=[],
                    risk_summary={"totalRisks": 0, "criticalCount": 0, "warningCount": 0, "infoCount": 0},
                )

        # Step 2: Execute agents in parallel (by priority group)
        agent_results: Dict[str, AgentResult] = {}

        # Group tasks by priority
        priority_groups: Dict[int, List[DispatchTask]] = {}
        for task in tasks:
            priority_groups.setdefault(task.priority, []).append(task)

        for priority in sorted(priority_groups.keys()):
            group = priority_groups[priority]

            # Run agents in this priority group in parallel
            async def run_agent(task: DispatchTask) -> tuple[str, AgentResult]:
                agent = self.agents[task.agent_name]
                result = await agent.run(
                    user_message=task.task_description,
                    history=history,
                    extra_context=f"项目: {context.get('projectName', '')} | 阶段: {context.get('projectPhase', '')}" if context else None,
                )
                return (task.agent_name, result)

            group_results = await asyncio.gather(*[run_agent(t) for t in group])
            for name, result in group_results:
                agent_results[name] = result

        # Step 3: Verify agent outputs against engineering rules (RELIABILITY)
        enforcer = get_output_enforcer()
        verifier = get_verifier()
        scorer = get_confidence_scorer()

        verification_reports: Dict[str, VerificationReport] = {}
        confidence_scores: Dict[str, Any] = {}
        enforced_outputs: Dict[str, Any] = {}

        # Build design context from user message
        design_context = self._extract_design_context(user_message, context)

        for agent_name, result in agent_results.items():
            if result.error:
                continue

            # 3a: Enforce structured output
            enforced = await enforcer.enforce(
                agent_name=agent_name,
                raw_output=result.content,
            )
            enforced_outputs[agent_name] = enforced.data

            # 3b: Run verification against engineering rules
            other_results = {
                k: v.content for k, v in agent_results.items() if k != agent_name
            }
            verification = verifier.verify_agent_output(
                agent_name=agent_name,
                agent_output=result.content if not enforced.is_valid else json.dumps(enforced.data, ensure_ascii=False),
                design_context=design_context,
                other_agent_results=other_results if len(other_results) > 0 else None,
            )
            verification_reports[agent_name] = verification

            # 3c: Calculate confidence score
            confidence = scorer.score_agent_output(
                agent_name=agent_name,
                output_data=enforced.data if enforced.is_valid else {"raw": result.content},
                verification_report=verification,
                input_quality=0.7,
            )
            confidence_scores[agent_name] = confidence

        # Step 4: Adversarial review — cross-check agent results
        conflicts = []
        agent_names = list(agent_results.keys())
        if len(agent_names) >= 2:
            for i in range(len(agent_names)):
                for j in range(i + 1, len(agent_names)):
                    a1, a2 = agent_names[i], agent_names[j]
                    conflict = self._adversarial_check(
                        a1, agent_results[a1].content if not agent_results[a1].error else "",
                        a2, agent_results[a2].content if not agent_results[a2].error else "",
                    )
                    if conflict:
                        conflicts.append(conflict)

        # Step 5: Aggregate results with verification data
        summary = await self._aggregate(user_message, tasks, agent_results)
        action_items = self._generate_action_items(agent_results)
        risk_summary = self._generate_risk_summary(agent_results)

        # Attach verification data to the result
        return OrchestratorResult(
            executive_summary=summary,
            agent_results=agent_results,
            action_items=action_items,
            risk_summary=risk_summary,
            verification_reports={
                name: {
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
                for name, vr in verification_reports.items()
            },
            confidence_scores={
                name: {
                    "overall": cs.overall,
                    "level": cs.level,
                    "chinese_label": cs.chinese_label,
                    "source_quality": cs.source_quality,
                    "reasoning_quality": cs.reasoning_quality,
                    "domain_match": cs.domain_match,
                    "completeness": cs.completeness,
                    "verified_by_rules": cs.verified_by_rules,
                }
                for name, cs in confidence_scores.items()
            },
            enforced_outputs=enforced_outputs,
            adversarial_conflicts=conflicts,
        )

    async def execute_stream(
        self,
        user_message: str,
        history: Optional[List[Dict[str, Any]]] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Execute the full orchestration pipeline with streaming progress events.

        Yields SSE-style dicts: {"event": "message"|"card"|"done"|"error", ...}
        """
        # Step 0: Signal that analysis has started
        yield {"event": "message", "content": "", "agentType": "orchestrator"}

        # Step 1: Classify intent
        tasks = await self.classify_intent(user_message, context)

        if not tasks:
            if "knowledge" in self.agents:
                tasks = [DispatchTask(agent_name="knowledge", task_description=user_message, priority=0)]
            else:
                yield {"event": "message", "content": "AI电子工程师副驾驶已就绪。请描述您的电子工程相关问题，例如：BOM核对、PCB审查、测试分析、安规查询。", "agentType": "orchestrator"}
                yield {"event": "done", "status": "complete"}
                return

        # Step 2: Execute agents and stream each result as it completes
        agent_results: Dict[str, AgentResult] = {}

        # Group tasks by priority
        priority_groups: Dict[int, List[DispatchTask]] = {}
        for task in tasks:
            priority_groups.setdefault(task.priority, []).append(task)

        for priority in sorted(priority_groups.keys()):
            group = priority_groups[priority]

            async def run_agent(task: DispatchTask) -> tuple[str, AgentResult]:
                agent = self.agents[task.agent_name]
                result = await agent.run(
                    user_message=task.task_description,
                    history=history,
                    extra_context=f"项目: {context.get('projectName', '')} | 阶段: {context.get('projectPhase', '')}" if context else None,
                )
                return (task.agent_name, result)

            group_results = await asyncio.gather(*[run_agent(t) for t in group])
            for name, result in group_results:
                agent_results[name] = result
                # Stream each agent's result immediately as it completes
                if result.error:
                    yield {"event": "message", "content": f"\n### {name} 处理出错\n{result.error}\n", "agentType": name}
                else:
                    yield {"event": "message", "content": f"\n---\n{result.content}\n", "agentType": name}

        # Step 3: Yield action items as a card
        action_items = self._generate_action_items(agent_results)
        if action_items:
            yield {"event": "card", "type": "action_items", "data": action_items, "agentType": "orchestrator"}

        # Step 4: Generate and stream the executive summary
        summary = await self._aggregate(user_message, tasks, agent_results)
        yield {"event": "message", "content": "\n\n## 📊 执行摘要\n\n" + summary, "agentType": "orchestrator"}

        # Step 5: (Lightweight) verification — run in background but don't block streaming
        try:
            enforcer = get_output_enforcer()
            verifier = get_verifier()
            scorer = get_confidence_scorer()
            design_context = self._extract_design_context(user_message, context)

            for agent_name, result in agent_results.items():
                if result.error:
                    continue
                try:
                    enforced = await enforcer.enforce(agent_name=agent_name, raw_output=result.content)
                    verification = verifier.verify_agent_output(
                        agent_name=agent_name,
                        agent_output=result.content if not enforced.is_valid else json.dumps(enforced.data, ensure_ascii=False),
                        design_context=design_context,
                        other_agent_results={k: v.content for k, v in agent_results.items() if k != agent_name and not v.error},
                    )
                    confidence = scorer.score_agent_output(
                        agent_name=agent_name,
                        output_data=enforced.data if enforced.is_valid else {"raw": result.content},
                        verification_report=verification,
                        input_quality=0.7,
                    )
                    yield {"event": "card", "type": "confidence", "data": {
                        "agentName": agent_name,
                        "overall": confidence.overall,
                        "level": confidence.level,
                        "chineseLabel": confidence.chinese_label,
                    }, "agentType": "verifier"}
                except Exception:
                    pass  # Verification is best-effort; don't block streaming
        except Exception:
            pass

        # Signal completion
        yield {"event": "done", "status": "complete"}

    async def _aggregate(
        self,
        user_message: str,
        tasks: List[DispatchTask],
        agent_results: Dict[str, AgentResult],
    ) -> str:
        """Aggregate agent results into an executive summary."""
        if not agent_results:
            return "没有生成任何分析结果。"

        # Build a structured summary from agent results
        summary_parts = ["## 📊 执行摘要\n"]

        for task in tasks:
            result = agent_results.get(task.agent_name)
            if result:
                agent_label = {
                    "bom": "BOM管家",
                    "pcb": "PCB审查",
                    "test": "测试分析师",
                    "knowledge": "知识检索",
                }.get(task.agent_name, task.agent_name)

                if result.error:
                    summary_parts.append(f"- **{agent_label}**: ⚠️ 处理出错 — {result.error}")
                else:
                    # Extract first meaningful line
                    first_line = result.content.strip().split("\n")[0][:100]
                    summary_parts.append(f"- **{agent_label}**: {first_line}...")

        # Use LLM to generate a concise summary
        try:
            summary_messages = [
                {"role": "system", "content": "你是一个技术报告汇总专家。请用3-5句话总结以下电子工程分析结果，突出关键发现和建议。用中文输出。"},
                {"role": "user", "content": f"用户问题: {user_message}\n\n各Agent分析结果:\n" + "\n\n".join(
                    f"### {name}\n{result.content[:500]}"
                    for name, result in agent_results.items()
                )},
            ]
            response = await self.llm.chat(summary_messages)
            return response.content
        except Exception:
            return "\n".join(summary_parts)

    def _generate_action_items(
        self,
        agent_results: Dict[str, AgentResult],
    ) -> List[Dict[str, Any]]:
        """Generate prioritized action items from agent results."""
        items = []
        counter = 0

        for agent_name, result in agent_results.items():
            if result.error:
                continue
            # Simple heuristic: look for keywords suggesting actionable items
            content_lower = result.content.lower()
            if any(kw in content_lower for kw in ["建议", "需要", "应该", "修复", "修改", "检查"]):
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
        """Generate risk summary from agent results."""
        critical = 0
        warning = 0
        info = 0

        for result in agent_results.values():
            content_lower = result.content.lower()
            # Count severity mentions
            critical += content_lower.count("严重") + content_lower.count("critical")
            warning += content_lower.count("警告") + content_lower.count("warning")
            info += content_lower.count("提示") + content_lower.count("info")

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
        """Extract engineering design parameters from user message and context."""
        design_data = {}

        # Try to extract voltage mentions
        import re
        voltage_patterns = [
            (r'(\d+)\s*V\s*(工作|额定|输出)', 'working_voltage_v'),
            (r'(\d+)\s*V\s*(峰值|耐压)', 'peak_voltage_v'),
        ]
        for pattern, key in voltage_patterns:
            match = re.search(pattern, user_message, re.IGNORECASE)
            if match:
                design_data[key] = float(match.group(1))

        # Extract power mentions
        power_match = re.search(r'(\d+)\s*W', user_message)
        if power_match:
            design_data["power_w"] = float(power_match.group(1))

        # Extract spacing mentions
        spacing_match = re.search(r'(间距|距离|spacing|clearance)\s*=?\s*(\d+\.?\d*)\s*mm', user_message, re.IGNORECASE)
        if spacing_match:
            design_data["primary_secondary_spacing_mm"] = float(spacing_match.group(2))

        # Extract frequency mentions
        freq_match = re.search(r'(\d+\.?\d*)\s*(MHz|kHz|GHz)', user_message, re.IGNORECASE)
        if freq_match:
            freq = float(freq_match.group(1))
            unit = freq_match.group(2).lower()
            if unit == 'ghz':
                freq *= 1000
            elif unit == 'khz':
                freq /= 1000
            design_data["signal_frequency_mhz"] = freq

        # Merge context data
        if context:
            design_data.update({
                k: v for k, v in context.items()
                if k not in design_data
            })

        return design_data

    def _adversarial_check(
        self,
        agent1_name: str,
        agent1_output: str,
        agent2_name: str,
        agent2_output: str,
    ) -> Optional[Dict[str, Any]]:
        """
        Cross-check two agents' outputs for contradictions.
        Returns conflict details if found.
        """
        # Define conflict patterns to check
        conflict_checks = [
            {
                "agents": {"bom", "pcb"},
                "check": self._check_bom_pcb_adversarial,
                "label": "BOM推荐 vs PCB风险冲突",
            },
            {
                "agents": {"test", "pcb"},
                "check": self._check_test_pcb_adversarial,
                "label": "测试异常 vs PCB布局关联",
            },
            {
                "agents": {"bom", "knowledge"},
                "check": self._check_bom_knowledge_adversarial,
                "label": "BOM选型 vs 历史案例匹配",
            },
        ]

        agents_set = {agent1_name, agent2_name}
        for cc in conflict_checks:
            if cc["agents"] == agents_set:
                result = cc["check"](agent1_output, agent2_output)
                if result:
                    return {
                        "between": [agent1_name, agent2_name],
                        "label": cc["label"],
                        "detail": result,
                    }

        return None

    def _check_bom_pcb_adversarial(self, output1: str, output2: str) -> Optional[str]:
        """Check if BOM component choices conflict with PCB EMC/thermal findings."""
        # Look for shared component references
        import re
        # Extract part numbers from BOM output
        bom_parts = set(re.findall(r'[A-Z]+\d+[A-Z]*', output1))
        pcb_risks = output2.lower()

        conflicts = []
        for part in bom_parts:
            if part.lower() in pcb_risks:
                # Check if PCB mentions this part in a negative context
                # Simple heuristic
                conflicts.append(f"{part} 在BOM中被推荐, 但在PCB审查中被提及")

        return "; ".join(conflicts) if conflicts else None

    def _check_test_pcb_adversarial(self, output1: str, output2: str) -> Optional[str]:
        """Check if test anomalies could be PCB-related."""
        test_keywords = ["噪声", "noise", "干扰", "振荡", "oscillation", "纹波", "ripple"]
        pcb_keywords = ["layout", "布局", "ground", "接地", "routing", "走线"]

        test_has_issues = any(kw in output1.lower() for kw in test_keywords)
        pcb_has_issues = any(kw in output2.lower() for kw in pcb_keywords)

        if test_has_issues and pcb_has_issues:
            return "测试中发现的噪声/振荡问题可能与PCB布局/接地有关。建议交叉分析测试异常项与PCB审查问题点"

        return None

    def _check_bom_knowledge_adversarial(self, output1: str, output2: str) -> Optional[str]:
        """Check if BOM selections match historical case recommendations."""
        # Check if knowledge agent found relevant cases that contradict BOM choices
        if "替代" in output1 and "案例" in output2:
            return "知识库中有历史替代案例，建议与BOM推荐方案交叉验证"
        return None
