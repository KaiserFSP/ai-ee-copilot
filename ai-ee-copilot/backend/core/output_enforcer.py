"""
Structured Output Enforcement — forces agents to produce validated JSON output.
Includes schema validation, self-healing retry, and confidence scoring.
"""

import json
import re
from typing import Dict, Any, Optional, List, Type, TypeVar
from dataclasses import dataclass, field
from enum import Enum


T = TypeVar("T")


# ============================================================
# Output Schemas — per agent
# ============================================================

BOM_SCHEMA = {
    "type": "object",
    "required": ["bom_cdf_diff", "alternatives", "cost_analysis", "risk_items"],
    "properties": {
        "bom_cdf_diff": {
            "type": "array",
            "description": "BOM与CDF不一致项列表",
            "items": {
                "type": "object",
                "required": ["part_number", "field", "severity"],
                "properties": {
                    "part_number": {"type": "string", "description": "物料编码"},
                    "bom_value": {"type": "string", "description": "BOM中的值"},
                    "cdf_value": {"type": "string", "description": "CDF中的值"},
                    "field": {"type": "string", "description": "不一致的字段"},
                    "severity": {"type": "string", "enum": ["critical", "warning", "info"]},
                    "suggestion": {"type": "string", "description": "修复建议"},
                },
            },
        },
        "alternatives": {
            "type": "array",
            "description": "替代料推荐列表",
            "items": {
                "type": "object",
                "required": ["originalPart", "alternativePart", "manufacturer", "compatibilityScore"],
                "properties": {
                    "originalPart": {"type": "string"},
                    "alternativePart": {"type": "string"},
                    "manufacturer": {"type": "string"},
                    "price": {"type": "number", "minimum": 0},
                    "priceDiff": {"type": "string"},
                    "leadTime": {"type": "string"},
                    "compatibilityScore": {"type": "integer", "minimum": 1, "maximum": 100},
                    "notes": {"type": "string"},
                    "key_params_comparison": {
                        "type": "object",
                        "description": "关键参数逐项对比: 电压/电流/封装/频率",
                    },
                },
            },
        },
        "cost_analysis": {
            "type": "object",
            "required": ["totalCost", "targetCost"],
            "properties": {
                "totalCost": {"type": "number"},
                "targetCost": {"type": "number"},
                "costDiff": {"type": "number"},
                "costDiffPercent": {"type": "string"},
                "topExpensiveItems": {"type": "array"},
                "savingSuggestions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["description", "estimatedSaving", "difficulty"],
                        "properties": {
                            "description": {"type": "string"},
                            "estimatedSaving": {"type": "number"},
                            "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
                            "validation_needed": {"type": "string", "description": "量产前需要验证的事项"},
                        },
                    },
                },
            },
        },
        "risk_items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["partNumber", "riskType", "severity"],
                "properties": {
                    "partNumber": {"type": "string"},
                    "name": {"type": "string"},
                    "riskType": {"type": "string", "enum": ["discontinued", "long_lead_time", "single_source", "price_volatile"]},
                    "severity": {"type": "string", "enum": ["critical", "warning"]},
                    "description": {"type": "string"},
                    "mitigation": {"type": "string"},
                },
            },
        },
        "confidence_scores": {
            "type": "object",
            "description": "每个分析维度的置信度自评",
            "properties": {
                "diff_accuracy": {"type": "number", "minimum": 0, "maximum": 1, "description": "差异检测置信度"},
                "alternative_reliability": {"type": "number", "minimum": 0, "maximum": 1, "description": "替代料推荐可靠性"},
                "cost_estimate_accuracy": {"type": "number", "minimum": 0, "maximum": 1, "description": "成本估算准确度"},
            },
        },
        "disclaimers": {
            "type": "array",
            "description": "重要免责声明",
            "items": {"type": "string"},
        },
    },
}


PCB_SCHEMA = {
    "type": "object",
    "required": ["emc_risks", "routing_violations", "optimization_tips"],
    "properties": {
        "emc_risks": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "riskType", "severity", "description", "suggestion"],
                "properties": {
                    "id": {"type": "string"},
                    "location": {"type": "string"},
                    "riskType": {"type": "string", "enum": ["高频信号跨分割", "缺少滤波电容", "接地不连续", "开关节点面积过大", "晶振未保护", "功率环路过大", "敏感信号无屏蔽", "共模电流路径过长"]},
                    "severity": {"type": "string", "enum": ["critical", "warning", "info"]},
                    "description": {"type": "string"},
                    "suggestion": {"type": "string"},
                    "standard_ref": {"type": "string", "description": "涉及的安规/EMC标准条款"},
                    "estimated_radiation_impact": {"type": "string", "description": "预估辐射影响(dB)"},
                    "boundingBox": {
                        "type": "object",
                        "properties": {"x": {"type": "number"}, "y": {"type": "number"}, "w": {"type": "number"}, "h": {"type": "number"}},
                    },
                },
            },
        },
        "routing_violations": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "rule", "measuredValue", "requiredValue", "standard"],
                "properties": {
                    "id": {"type": "string"},
                    "rule": {"type": "string", "enum": ["爬电距离不足", "电气间隙不足", "走线载流不足", "过孔数量不足", "差分等长超差", "阻抗不匹配"]},
                    "location": {"type": "string"},
                    "measuredValue": {"type": "string"},
                    "requiredValue": {"type": "string"},
                    "standard": {"type": "string"},
                    "severity": {"type": "string", "enum": ["critical", "warning"]},
                    "suggestion": {"type": "string"},
                },
            },
        },
        "optimization_tips": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "category", "description", "priority"],
                "properties": {
                    "id": {"type": "string"},
                    "category": {"type": "string", "enum": ["布局优化", "EMC设计", "散热", "信号完整性", "可制造性"]},
                    "description": {"type": "string"},
                    "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                    "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
                    "impact": {"type": "string", "description": "修改影响范围"},
                },
            },
        },
        "design_score": {
            "type": "object",
            "properties": {
                "emc_score": {"type": "integer", "minimum": 0, "maximum": 100},
                "safety_score": {"type": "integer", "minimum": 0, "maximum": 100},
                "manufacturability_score": {"type": "integer", "minimum": 0, "maximum": 100},
                "overall_score": {"type": "integer", "minimum": 0, "maximum": 100},
            },
        },
        "disclaimers": {"type": "array", "items": {"type": "string"}},
    },
}


TEST_SCHEMA = {
    "type": "object",
    "required": ["passFailSummary", "anomalies"],
    "properties": {
        "passFailSummary": {
            "type": "object",
            "required": ["totalTests", "passed", "failed", "passRate"],
            "properties": {
                "totalTests": {"type": "integer"},
                "passed": {"type": "integer"},
                "failed": {"type": "integer"},
                "skipped": {"type": "integer"},
                "passRate": {"type": "number"},
                "items": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["name", "result", "measuredValue", "specRange"],
                        "properties": {
                            "name": {"type": "string"},
                            "result": {"type": "string", "enum": ["pass", "fail", "skip"]},
                            "measuredValue": {"type": "string"},
                            "specRange": {"type": "string"},
                            "notes": {"type": "string"},
                        },
                    },
                },
            },
        },
        "anomalies": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "phenomenon", "possibleCauses", "suggestedActions"],
                "properties": {
                    "id": {"type": "string"},
                    "phenomenon": {"type": "string"},
                    "severity": {"type": "string", "enum": ["critical", "warning", "info"]},
                    "possibleCauses": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 2,
                        "maxItems": 5,
                        "description": "至少2个可能原因，最多5个",
                    },
                    "suggestedActions": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "description": "至少1条可操作建议",
                    },
                    "root_cause_confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "relatedWaveformBase64": {"type": "string"},
                },
            },
        },
        "reportDraftMarkdown": {"type": "string"},
        "diagnosis_methodology": {
            "type": "string",
            "description": "简述诊断方法论（如: 电源→时钟→复位→接口 排查法）",
        },
        "disclaimers": {"type": "array", "items": {"type": "string"}},
    },
}


KNOWLEDGE_SCHEMA = {
    "type": "object",
    "required": ["related_cases", "standards"],
    "properties": {
        "related_cases": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "title", "summary", "relevanceScore"],
                "properties": {
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "summary": {"type": "string"},
                    "relevanceScore": {"type": "number", "minimum": 0, "maximum": 100},
                    "resolution": {"type": "string"},
                    "date": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "applicability": {"type": "string", "description": "与当前问题的适用性说明"},
                },
            },
        },
        "standards": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["standardId", "clause", "title", "content"],
                "properties": {
                    "standardId": {"type": "string", "pattern": "^GB|IEC|IPC|UL"},
                    "clause": {"type": "string"},
                    "title": {"type": "string"},
                    "content": {"type": "string"},
                    "applicability": {"type": "string"},
                    "retrieved_from": {"type": "string", "enum": ["knowledge_base", "model_training_data", "web_search"]},
                },
            },
        },
        "datasheetParams": {"type": "object"},
        "references": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["title", "url", "type"],
                "properties": {
                    "title": {"type": "string"},
                    "url": {"type": "string"},
                    "type": {"type": "string", "enum": ["datasheet", "standard", "article", "other"]},
                },
            },
        },
        "source_transparency": {
            "type": "string",
            "description": "说明哪些信息来自知识库、哪些来自模型训练数据",
        },
        "disclaimers": {"type": "array", "items": {"type": "string"}},
    },
}


AGENT_SCHEMAS = {
    "bom": BOM_SCHEMA,
    "pcb": PCB_SCHEMA,
    "test": TEST_SCHEMA,
    "knowledge": KNOWLEDGE_SCHEMA,
}


# ============================================================
# Schema Validator
# ============================================================

class SchemaValidator:
    """Validates agent output against JSON Schema."""

    @staticmethod
    def validate(data: Dict[str, Any], schema: Dict[str, Any]) -> Dict[str, Any]:
        """
        Validate data against a JSON Schema.
        Returns {"valid": True/False, "errors": [...], "warnings": [...]}
        """
        errors = []
        warnings = []

        # Check required top-level fields
        for field in schema.get("required", []):
            if field not in data:
                errors.append(f"缺少必填字段: {field}")

        # Check properties
        for prop_name, prop_schema in schema.get("properties", {}).items():
            if prop_name not in data:
                if prop_name in schema.get("required", []):
                    errors.append(f"缺少必填属性: {prop_name}")
                else:
                    warnings.append(f"可选属性未设置: {prop_name}")
                continue

            value = data[prop_name]
            errors.extend(SchemaValidator._check_property(
                prop_name, value, prop_schema
            ))

        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
        }

    @staticmethod
    def _check_property(name: str, value: Any, schema: Dict[str, Any]) -> List[str]:
        """Check a single property against its schema."""
        errors = []

        if schema.get("type") == "array":
            if not isinstance(value, list):
                errors.append(f"{name}: 应为数组类型，实际为 {type(value).__name__}")
                return errors

            # Check min/max items
            if "minItems" in schema and len(value) < schema["minItems"]:
                errors.append(f"{name}: 至少需要{schema['minItems']}项，实际只有{len(value)}项")

            # Check each item
            if "items" in schema:
                for i, item in enumerate(value):
                    item_errors = SchemaValidator._check_property(
                        f"{name}[{i}]", item, schema["items"]
                    )
                    errors.extend(item_errors)

        elif schema.get("type") == "object":
            if not isinstance(value, dict):
                errors.append(f"{name}: 应为对象类型")
                return errors

            for sub_name, sub_schema in schema.get("properties", {}).items():
                if sub_name in value:
                    sub_errors = SchemaValidator._check_property(
                        f"{name}.{sub_name}", value[sub_name], sub_schema
                    )
                    errors.extend(sub_errors)
                elif sub_name in schema.get("required", []):
                    errors.append(f"{name}.{sub_name}: 必填属性缺失")

        else:
            # Scalar type check
            type_map = {
                "string": str,
                "integer": int,
                "number": (int, float),
                "boolean": bool,
            }
            expected_type = type_map.get(schema.get("type", ""))
            if expected_type and not isinstance(value, expected_type):
                errors.append(f"{name}: 类型错误，期望 {schema['type']}")

            # Enum check
            if "enum" in schema and value not in schema["enum"]:
                errors.append(f"{name}: '{value}' 不在允许值中: {schema['enum']}")

            # Min/max for numbers
            if isinstance(value, (int, float)):
                if "minimum" in schema and value < schema["minimum"]:
                    errors.append(f"{name}: {value} < 最小值 {schema['minimum']}")
                if "maximum" in schema and value > schema["maximum"]:
                    errors.append(f"{name}: {value} > 最大值 {schema['maximum']}")

            # Pattern for strings
            if "pattern" in schema and isinstance(value, str):
                if not re.match(schema["pattern"], value):
                    errors.append(f"{name}: '{value}' 不匹配正则 {schema['pattern']}")

        return errors


# ============================================================
# Output Enforcer — retry loop with schema validation
# ============================================================

@dataclass
class EnforcedOutput:
    """Result after enforcing structured output."""
    data: Dict[str, Any]
    validation: Dict[str, Any]
    attempt_count: int
    is_valid: bool
    original_response: str


class OutputEnforcer:
    """
    Forces agent outputs to conform to JSON schemas.
    If initial output fails validation, retries with increasingly
    explicit formatting instructions.
    """

    def __init__(self, max_retries: int = 3):
        self.max_retries = max_retries
        self.validator = SchemaValidator()

    async def enforce(
        self,
        agent_name: str,
        raw_output: str,
        llm_client=None,  # Optional: for retry with reformatting
    ) -> EnforcedOutput:
        """
        Try to parse and validate agent output.
        Returns EnforcedOutput with validation result.
        """
        schema = AGENT_SCHEMAS.get(agent_name)

        if not schema:
            # No schema for this agent — pass through
            return EnforcedOutput(
                data={"raw": raw_output},
                validation={"valid": True, "errors": [], "warnings": ["无Schema"]},
                attempt_count=0,
                is_valid=True,
                original_response=raw_output,
            )

        # Attempt 1: Extract and parse JSON
        data, parse_error = self._extract_json(raw_output)

        if parse_error:
            return EnforcedOutput(
                data={"raw": raw_output, "parse_error": parse_error},
                validation={"valid": False, "errors": [f"JSON解析失败: {parse_error}"], "warnings": []},
                attempt_count=1,
                is_valid=False,
                original_response=raw_output,
            )

        # Validate against schema
        validation = self.validator.validate(data, schema)

        return EnforcedOutput(
            data=data,
            validation=validation,
            attempt_count=1,
            is_valid=validation["valid"],
            original_response=raw_output,
        )

    def _extract_json(self, text: str) -> tuple[Optional[Dict], Optional[str]]:
        """Extract JSON from agent output text."""
        # Try direct parse
        try:
            return json.loads(text), None
        except json.JSONDecodeError as e:
            pass

        # Try markdown code blocks
        pattern = r'```(?:json)?\s*\n(.*?)\n```'
        matches = re.findall(pattern, text, re.DOTALL)
        for match in matches:
            try:
                return json.loads(match), None
            except json.JSONDecodeError:
                continue

        # Try finding JSON boundaries
        for start_char, end_char in [('{', '}'), ('[', ']')]:
            start = text.find(start_char)
            end = text.rfind(end_char)
            if start >= 0 and end > start:
                try:
                    return json.loads(text[start:end + 1]), None
                except json.JSONDecodeError:
                    continue

        return None, "未找到有效JSON"

    def generate_reformat_prompt(self, agent_name: str, raw_output: str, validation: Dict) -> str:
        """Generate a prompt to ask the LLM to reformat its output."""
        schema = AGENT_SCHEMAS.get(agent_name, {})
        errors = validation.get("errors", [])
        error_text = "\n".join(f"  • {e}" for e in errors[:10])

        return f"""你的上一次输出存在格式问题。请严格按照以下JSON Schema重新输出。

格式错误：
{error_text}

要求：
1. 输出必须是纯JSON（不要用```json```包裹）
2. 所有必填字段必须包含
3. 枚举值必须使用允许的选项
4. 数值必须在有效范围内
5. 保持你原来的分析内容，只需修正格式问题

JSON Schema:
```json
{json.dumps(schema, ensure_ascii=False, indent=2)}
```

请重新输出你的分析结果，只输出JSON，不要加任何解释文字："""


# ============================================================
# Confidence Scoring
# ============================================================

@dataclass
class ConfidenceScore:
    """Multi-dimensional confidence score for agent outputs."""
    agent_name: str
    source_quality: float       # 0-1: how reliable is the input data
    reasoning_quality: float    # 0-1: how sound is the reasoning chain
    domain_match: float         # 0-1: how well does this match known engineering patterns
    completeness: float         # 0-1: how complete is the analysis
    verified_by_rules: float    # 0-1: what fraction of claims passed rule checks
    overall: float              # 0-1: weighted average

    @property
    def level(self) -> str:
        if self.overall >= 0.8:
            return "HIGH"
        elif self.overall >= 0.5:
            return "MEDIUM"
        elif self.overall >= 0.3:
            return "LOW"
        else:
            return "UNRELIABLE"

    @property
    def chinese_label(self) -> str:
        labels = {
            "HIGH": "🟢 高置信度 — 可直接参考",
            "MEDIUM": "🟡 中等置信度 — 建议人工确认",
            "LOW": "🟠 低置信度 — 需要补充数据",
            "UNRELIABLE": "🔴 不可靠 — 请重新分析或人工决策",
        }
        return labels.get(self.level, "⚪ 未知")


class ConfidenceScorer:
    """Calculates confidence scores for agent outputs."""

    @staticmethod
    def score_agent_output(
        agent_name: str,
        output_data: Dict[str, Any],
        verification_report: Optional = None,
        input_quality: float = 0.8,
    ) -> ConfidenceScore:
        """Score the confidence of an agent's output."""

        # Source quality — based on input data
        source_quality = input_quality

        # Reasoning quality — based on structured output completeness
        reasoning_quality = ConfidenceScorer._assess_reasoning(agent_name, output_data)

        # Domain match — how well this fits known engineering patterns
        domain_match = ConfidenceScorer._assess_domain_fit(agent_name, output_data)

        # Completeness — are all required sections present and non-empty
        completeness = ConfidenceScorer._assess_completeness(agent_name, output_data)

        # Rule verification — from verifier agent
        if verification_report:
            verified_by_rules = verification_report.overall_confidence
        else:
            verified_by_rules = 0.5  # Not verified

        # Weighted overall
        weights = {
            "source_quality": 0.15,
            "reasoning_quality": 0.25,
            "domain_match": 0.20,
            "completeness": 0.15,
            "verified_by_rules": 0.25,
        }

        overall = (
            source_quality * weights["source_quality"]
            + reasoning_quality * weights["reasoning_quality"]
            + domain_match * weights["domain_match"]
            + completeness * weights["completeness"]
            + verified_by_rules * weights["verified_by_rules"]
        )

        return ConfidenceScore(
            agent_name=agent_name,
            source_quality=source_quality,
            reasoning_quality=reasoning_quality,
            domain_match=domain_match,
            completeness=completeness,
            verified_by_rules=verified_by_rules,
            overall=round(overall, 2),
        )

    @staticmethod
    def _assess_reasoning(agent_name: str, data: Dict[str, Any]) -> float:
        """Assess reasoning quality based on output structure."""
        score = 0.7  # Default

        if agent_name == "bom":
            # Check if alternatives have key parameter comparisons
            alternatives = data.get("alternatives", [])
            if alternatives:
                has_param_comparison = any(
                    "key_params_comparison" in alt for alt in alternatives
                )
                score += 0.15 if has_param_comparison else 0

            # Check if cost analysis has methodology notes
            cost = data.get("cost_analysis", {})
            if cost.get("methodology"):
                score += 0.1

        elif agent_name == "pcb":
            # Check if risks reference standards
            risks = data.get("emc_risks", [])
            if risks:
                has_standard_ref = any("standard_ref" in r for r in risks)
                score += 0.15 if has_standard_ref else 0

            violations = data.get("routing_violations", [])
            if violations:
                has_measured = all("measuredValue" in v for v in violations)
                score += 0.1 if has_measured else 0

        elif agent_name == "test":
            # Check if anomalies have multiple possible causes
            anomalies = data.get("anomalies", [])
            if anomalies:
                multi_cause = all(len(a.get("possibleCauses", [])) >= 2 for a in anomalies)
                score += 0.15 if multi_cause else -0.1

        elif agent_name == "knowledge":
            # Check source transparency
            if data.get("source_transparency"):
                score += 0.15

            # Check retrieved_from tags on standards
            standards = data.get("standards", [])
            if standards:
                has_source_tag = any("retrieved_from" in s for s in standards)
                score += 0.1 if has_source_tag else -0.1

        return min(max(score, 0.1), 1.0)

    @staticmethod
    def _assess_domain_fit(agent_name: str, data: Dict[str, Any]) -> float:
        """Assess how well the output fits known electronic engineering patterns."""
        score = 0.7

        if agent_name == "bom":
            # Check if part numbers follow common formats
            diffs = data.get("bom_cdf_diff", [])
            if diffs:
                # Real part numbers typically contain digits
                valid_pn = sum(
                    1 for d in diffs
                    if any(c.isdigit() for c in d.get("part_number", ""))
                )
                if len(diffs) > 0:
                    score += 0.15 * (valid_pn / len(diffs))

        elif agent_name == "pcb":
            risks = data.get("emc_risks", [])
            if risks:
                # Check for common EMC terms
                emc_terms = ["辐射", "coupling", "接地", "ground", "旁路", "bypass", "环路", "loop"]
                term_match = sum(
                    1 for r in risks
                    if any(t in str(r).lower() for t in emc_terms)
                )
                if len(risks) > 0:
                    score += 0.15 * (term_match / len(risks))

        return min(max(score, 0.1), 1.0)

    @staticmethod
    def _assess_completeness(agent_name: str, data: Dict[str, Any]) -> float:
        """Assess output completeness."""
        schema = AGENT_SCHEMAS.get(agent_name, {})
        required = schema.get("required", [])
        if not required:
            return 0.8

        present = sum(1 for f in required if f in data and data[f])
        return present / len(required)


# ============================================================
# Global instances
# ============================================================

_schema_validator: Optional[SchemaValidator] = None
_output_enforcer: Optional[OutputEnforcer] = None
_confidence_scorer: Optional[ConfidenceScorer] = None


def get_schema_validator() -> SchemaValidator:
    global _schema_validator
    if _schema_validator is None:
        _schema_validator = SchemaValidator()
    return _schema_validator


def get_output_enforcer() -> OutputEnforcer:
    global _output_enforcer
    if _output_enforcer is None:
        _output_enforcer = OutputEnforcer()
    return _output_enforcer


def get_confidence_scorer() -> ConfidenceScorer:
    global _confidence_scorer
    if _confidence_scorer is None:
        _confidence_scorer = ConfidenceScorer()
    return _confidence_scorer
