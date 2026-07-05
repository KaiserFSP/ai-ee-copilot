"""
Verifier Agent — cross-checks other agent outputs against engineering rules.

The Verifier is a meta-agent that runs after other agents produce results.
It validates findings against:
  1. Codified engineering rules (creepage, EMC, thermal, etc.)
  2. Logical consistency checks
  3. Cross-agent conflict detection
"""

import json
import asyncio
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum


@dataclass
class VerificationFinding:
    """A single verification result for an agent finding."""
    original_finding_id: str
    original_agent: str
    verdict: str          # CONFIRMED | REFUTED | UNCERTAIN | AMENDED
    confidence: float     # 0.0-1.0
    rule_checks_passed: int
    rule_checks_failed: int
    amended_content: Optional[str] = None
    contradictions: List[str] = field(default_factory=list)
    supporting_rules: List[str] = field(default_factory=list)


@dataclass
class VerificationReport:
    """Complete verification report for an agent's output."""
    agent_name: str
    total_findings: int
    confirmed: int
    refuted: int
    uncertain: int
    amended: int
    overall_confidence: float
    findings: List[VerificationFinding]
    cross_agent_conflicts: List[Dict[str, Any]] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)


VETO_RULES = {
    # Rules that, if violated, should automatically flag a finding as suspicious
    "creepage_below_standard": {
        "condition": "finding claims creepage spacing is acceptable but actual < required",
        "action": "flag_as_suspicious",
        "severity": "critical",
    },
    "emc_claim_without_evidence": {
        "condition": "finding claims EMC pass without mentioning test data or standard clause",
        "action": "demand_evidence",
        "severity": "warning",
    },
    "component_recommendation_without_specs": {
        "condition": "finding recommends alternative component without comparing key parameters",
        "action": "demand_parameter_comparison",
        "severity": "warning",
    },
    "cost_claim_without_basis": {
        "condition": "finding makes specific cost claims without sourcing",
        "action": "demand_source",
        "severity": "info",
    },
    "safety_critical_without_standard_ref": {
        "condition": "finding relates to safety but doesn't reference applicable standard",
        "action": "demand_standard_reference",
        "severity": "critical",
    },
}


class VerifierAgent:
    """
    Meta-agent that verifies outputs from other agents.

    Verification pipeline:
      1. Receives agent output (structured or unstructured)
      2. Extracts individual findings/claims
      3. Checks each finding against engineering rules
      4. Cross-checks with other agent results for conflicts
      5. Produces a verification report
    """

    def __init__(self):
        from engineers import get_rule_checker, get_all_rules
        self.rule_checker = get_rule_checker()
        self.all_rules = get_all_rules()

    def verify_agent_output(
        self,
        agent_name: str,
        agent_output: str,
        design_context: Optional[Dict[str, Any]] = None,
        other_agent_results: Optional[Dict[str, str]] = None,
    ) -> VerificationReport:
        """
        Verify an agent's output text or structured data.
        """
        # Extract findings from agent output
        findings = self._extract_findings(agent_name, agent_output)

        # Check each finding
        verified_findings = []
        for finding in findings:
            vf = self._verify_single_finding(finding, agent_name, design_context or {})
            verified_findings.append(vf)

        # Cross-agent conflict detection
        conflicts = []
        if other_agent_results:
            conflicts = self._detect_conflicts(agent_name, agent_output, other_agent_results)

        # Calculate overall confidence
        if verified_findings:
            overall_confidence = sum(f.confidence for f in verified_findings) / len(verified_findings)
        else:
            overall_confidence = 0.5

        # Generate recommendations
        recommendations = self._generate_recommendations(
            verified_findings, conflicts, agent_name
        )

        return VerificationReport(
            agent_name=agent_name,
            total_findings=len(findings),
            confirmed=sum(1 for f in verified_findings if f.verdict == "CONFIRMED"),
            refuted=sum(1 for f in verified_findings if f.verdict == "REFUTED"),
            uncertain=sum(1 for f in verified_findings if f.verdict == "UNCERTAIN"),
            amended=sum(1 for f in verified_findings if f.verdict == "AMENDED"),
            overall_confidence=round(overall_confidence, 2),
            findings=verified_findings,
            cross_agent_conflicts=conflicts,
            recommendations=recommendations,
        )

    def _extract_findings(
        self, agent_name: str, output: str
    ) -> List[Dict[str, Any]]:
        """
        Extract individual claims/findings from agent output.
        Each finding = a verifiable claim made by the agent.
        """
        findings = []

        # Try to parse as structured JSON first
        json_data = self._try_parse_json(output)

        if json_data and isinstance(json_data, dict):
            # Structured output — extract from known schemas
            findings = self._extract_from_structured(agent_name, json_data)
        else:
            # Unstructured text — heuristic extraction
            findings = self._extract_from_text(agent_name, output)

        return findings

    def _try_parse_json(self, text: str) -> Optional[Any]:
        """Try to extract JSON from text."""
        # Direct JSON
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # JSON in markdown code blocks
        import re
        pattern = r'```(?:json)?\s*\n(.*?)\n```'
        matches = re.findall(pattern, text, re.DOTALL)
        for match in matches:
            try:
                return json.loads(match)
            except json.JSONDecodeError:
                continue

        # Look for JSON-like structures
        for start_char, end_char in [('{', '}'), ('[', ']')]:
            start = text.find(start_char)
            end = text.rfind(end_char)
            if start >= 0 and end > start:
                try:
                    return json.loads(text[start:end + 1])
                except json.JSONDecodeError:
                    continue

        return None

    def _extract_from_structured(
        self, agent_name: str, data: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Extract findings from structured agent output."""
        findings = []

        if agent_name == "bom":
            # BOM Agent findings: diffs, alternatives, cost items, risks
            for diff in data.get("bom_cdf_diff", []):
                findings.append({
                    "id": f"bom_diff_{diff.get('part_number', 'unknown')}",
                    "type": "bom_cdf_diff",
                    "claim": f"{diff.get('part_number', '')}: {diff.get('field', '')}不匹配",
                    "severity": diff.get("severity", "warning"),
                    "data": diff,
                })
            for alt in data.get("alternatives", []):
                findings.append({
                    "id": f"bom_alt_{alt.get('alternativePart', 'unknown')}",
                    "type": "alternative_recommendation",
                    "claim": f"推荐替代料 {alt.get('alternativePart', '')} 替代 {alt.get('originalPart', '')}",
                    "severity": "info",
                    "data": alt,
                })
            for risk in data.get("risk_items", []):
                findings.append({
                    "id": f"bom_risk_{risk.get('partNumber', 'unknown')}",
                    "type": "risk_identification",
                    "claim": f"{risk.get('partNumber', '')}: {risk.get('riskType', '')}",
                    "severity": risk.get("severity", "warning"),
                    "data": risk,
                })

        elif agent_name == "pcb":
            for risk in data.get("emc_risks", []):
                findings.append({
                    "id": risk.get("id", f"emc_{len(findings)}"),
                    "type": "emc_risk",
                    "claim": f"{risk.get('location', '')}: {risk.get('riskType', '')} — {risk.get('description', '')}",
                    "severity": risk.get("severity", "warning"),
                    "data": risk,
                })
            for violation in data.get("routing_violations", []):
                findings.append({
                    "id": violation.get("id", f"routing_{len(findings)}"),
                    "type": "routing_violation",
                    "claim": f"{violation.get('rule', '')}: {violation.get('location', '')}",
                    "severity": violation.get("severity", "warning"),
                    "data": violation,
                })

        elif agent_name == "test":
            for anomaly in data.get("anomalies", []):
                findings.append({
                    "id": anomaly.get("id", f"anomaly_{len(findings)}"),
                    "type": "test_anomaly",
                    "claim": f"{anomaly.get('phenomenon', '')} — 可能原因: {', '.join(anomaly.get('possibleCauses', []))}",
                    "severity": anomaly.get("severity", "info"),
                    "data": anomaly,
                })

        elif agent_name == "knowledge":
            for case in data.get("related_cases", []):
                findings.append({
                    "id": case.get("id", f"case_{len(findings)}"),
                    "type": "case_reference",
                    "claim": f"相关案例: {case.get('title', '')}",
                    "severity": "info",
                    "data": case,
                })
            for std in data.get("standards", []):
                findings.append({
                    "id": f"std_{len(findings)}",
                    "type": "standard_reference",
                    "claim": f"引用 {std.get('standardId', '')} {std.get('clause', '')}: {std.get('title', '')}",
                    "severity": "info",
                    "data": std,
                })

        return findings

    def _extract_from_text(
        self, agent_name: str, text: str
    ) -> List[Dict[str, Any]]:
        """Heuristic extraction of findings from unstructured text."""
        findings = []
        import re

        # Split by lines and look for finding-like patterns
        lines = text.split('\n')
        current_finding = None

        for line in lines:
            line = line.strip()
            if not line:
                continue

            # Check for finding indicators
            finding_markers = [
                r'^[🔴🟡🔵⚠️✅❌]',
                r'^\*\*[问题风险建议]',
                r'^###?\s',
                r'^[-•]\s*(问题|风险|建议|发现)',
                r'^\d+\.\s',
            ]

            is_finding_line = any(re.match(m, line) for m in finding_markers)

            if is_finding_line and current_finding:
                findings.append(current_finding)

            if is_finding_line:
                severity = "info"
                if any(kw in line for kw in ['严重', 'critical', '🔴', '必须']):
                    severity = "critical"
                elif any(kw in line for kw in ['警告', 'warning', '🟡', '建议']):
                    severity = "warning"

                current_finding = {
                    "id": f"{agent_name}_text_{len(findings)}",
                    "type": "text_finding",
                    "claim": line[:200],
                    "severity": severity,
                    "data": {"source_line": line},
                }
            elif current_finding:
                # Append to current finding's claim
                current_finding["claim"] += " " + line[:100]

        if current_finding:
            findings.append(current_finding)

        return findings

    def _verify_single_finding(
        self,
        finding: Dict[str, Any],
        agent_name: str,
        design_context: Dict[str, Any],
    ) -> VerificationFinding:
        """
        Verify a single finding against engineering rules.
        """
        # Run relevant rule checks
        rule_results = self._run_relevant_checks(finding, agent_name, design_context)

        passed = sum(1 for r in rule_results if r.passed)
        failed = sum(1 for r in rule_results if not r.passed)

        # Check veto rules
        veto_applied = self._check_veto_rules(finding, agent_name)

        # Determine verdict
        if veto_applied == "critical":
            verdict = "REFUTED"
            confidence = 0.1
        elif failed > 0 and passed == 0:
            verdict = "REFUTED"
            confidence = 0.2
        elif failed > passed:
            verdict = "AMENDED"
            confidence = 0.4
        elif passed >= failed and finding.get("severity") in ("critical", "warning") and failed > 0:
            verdict = "AMENDED"
            confidence = 0.6
        elif passed > 0 and failed == 0:
            verdict = "CONFIRMED"
            confidence = 0.85
        else:
            verdict = "UNCERTAIN"
            confidence = 0.5

        # Collect supporting rules and contradictions
        supporting = [r.rule.id for r in rule_results if r.passed]
        contradictions = [r.rule.title for r in rule_results if not r.passed]

        return VerificationFinding(
            original_finding_id=finding["id"],
            original_agent=agent_name,
            verdict=verdict,
            confidence=confidence,
            rule_checks_passed=passed,
            rule_checks_failed=failed,
            contradictions=contradictions,
            supporting_rules=supporting,
        )

    def _run_relevant_checks(
        self,
        finding: Dict[str, Any],
        agent_name: str,
        context: Dict[str, Any],
    ) -> List:
        """Run engineering rule checks relevant to this finding."""
        results = []
        finding_type = finding.get("type", "")
        data = finding.get("data", {})

        # Map finding types to relevant rule categories
        type_to_categories = {
            "bom_cdf_diff": ["SAFETY"],
            "alternative_recommendation": ["RELIABILITY"],
            "risk_identification": ["RELIABILITY", "COST"],
            "emc_risk": ["EMC"],
            "routing_violation": ["SAFETY", "EMC", "MANUFACTURING"],
            "test_anomaly": ["RELIABILITY", "SAFETY"],
            "case_reference": [],
            "standard_reference": [],
            "text_finding": ["EMC", "SAFETY", "POWER"],  # Generic check
        }

        relevant_cats = type_to_categories.get(finding_type, ["SAFETY", "EMC"])

        # Merge finding data with context for rule checks
        check_data = {**context, **data}

        # Run category-specific rules
        from engineers import RuleCategory
        for cat_str in relevant_cats:
            try:
                cat = RuleCategory(cat_str.lower())
                rules = self.rule_checker.get_rules_by_category(cat)
                for rule in rules[:3]:  # Limit to top 3 most relevant per category
                    check_fn = getattr(self.rule_checker, rule.check_fn, None)
                    if check_fn:
                        try:
                            result = check_fn(check_data)
                            if result:
                                results.append(result)
                        except Exception:
                            pass
            except (ValueError, KeyError):
                pass

        return results

    def _check_veto_rules(self, finding: Dict[str, Any], agent_name: str) -> Optional[str]:
        """Check if any veto rules apply to this finding."""
        claim = finding.get("claim", "").lower()
        finding_type = finding.get("type", "")
        severity = finding.get("severity", "")

        # Safety-critical without standard reference
        if severity == "critical" and finding_type in ("emc_risk", "routing_violation"):
            if not any(ref in finding.get("data", {}).get("standard", "") for ref in ["GB", "IEC", "IPC", "UL"]):
                return "critical"

        # EMC claim without evidence
        if finding_type == "emc_risk":
            data = finding.get("data", {})
            if not data.get("standard") and not data.get("measuredValue"):
                return "warning"

        return None

    def _detect_conflicts(
        self,
        agent_name: str,
        agent_output: str,
        other_results: Dict[str, str],
    ) -> List[Dict[str, Any]]:
        """
        Detect conflicts between agents' findings.
        e.g., BOM agent says a part is fine, but PCB agent flags it as EMC risk.
        """
        conflicts = []

        # Check for known conflict patterns
        conflict_patterns = [
            {
                "agents": ("bom", "pcb"),
                "pattern": "bom recommends a part that pcb flags in emc findings",
                "check": lambda a, b: self._check_bom_pcb_conflict(a, b),
            },
            {
                "agents": ("test", "pcb"),
                "pattern": "test anomaly may relate to pcb layout issue",
                "check": lambda a, b: self._check_test_pcb_conflict(a, b),
            },
        ]

        for pattern in conflict_patterns:
            other_agent = pattern["agents"][0] if pattern["agents"][1] == agent_name else pattern["agents"][1]
            if other_agent in other_results:
                conflict = pattern["check"](agent_output, other_results[other_agent])
                if conflict:
                    conflicts.append({
                        "between": [agent_name, other_agent],
                        "pattern": pattern["pattern"],
                        "detail": conflict,
                    })

        return conflicts

    def _check_bom_pcb_conflict(self, bom_output: str, pcb_output: str) -> Optional[str]:
        """Detect if BOM component choices conflict with PCB EMC findings."""
        # Heuristic: check if any part numbers in BOM appear in PCB EMC findings
        # This is a simplified version — in production, use NLP similarity
        return None  # Simplified — full implementation would use semantic matching

    def _check_test_pcb_conflict(self, test_output: str, pcb_output: str) -> Optional[str]:
        """Detect if test anomalies could be PCB layout related."""
        pcb_keywords = ["布局", "布线", "layout", "routing", "走线", "接地", "ground"]
        test_keywords = ["噪声", "noise", "干扰", "串扰", "振荡", "oscillation"]

        pcb_has_issues = any(kw in pcb_output.lower() for kw in pcb_keywords)
        test_has_noise = any(kw in test_output.lower() for kw in test_keywords)

        if pcb_has_issues and test_has_noise:
            return "测试异常中的噪声/振荡问题可能与PCB布局有关，建议交叉分析"

        return None

    def _generate_recommendations(
        self,
        findings: List[VerificationFinding],
        conflicts: List[Dict[str, Any]],
        agent_name: str,
    ) -> List[str]:
        """Generate actionable recommendations based on verification results."""
        recommendations = []

        refuted_count = sum(1 for f in findings if f.verdict == "REFUTED")
        uncertain_count = sum(1 for f in findings if f.verdict == "UNCERTAIN")
        amended_count = sum(1 for f in findings if f.verdict == "AMENDED")

        if refuted_count > 0:
            recommendations.append(
                f"⚠️ {refuted_count}个发现被规则引擎驳回，建议{agent_name} Agent重新分析相关项目"
            )

        if uncertain_count > len(findings) / 2 and len(findings) > 3:
            recommendations.append(
                f"❓ {uncertain_count}/{len(findings)}个发现无法确认，建议工程师人工审核"
            )

        if amended_count > 0:
            recommendations.append(
                f"📝 {amended_count}个发现需要修正后重新验证"
            )

        if conflicts:
            recommendations.append(
                f"🔗 检测到{finding_conflicts_count(conflicts)}个跨Agent冲突，建议调度中心重新协调"
            )

        confidence_threshold = 0.6
        low_conf = [f for f in findings if f.confidence < confidence_threshold]
        if low_conf:
            recommendations.append(
                f"🔍 {len(low_conf)}个发现置信度<{confidence_threshold * 100:.0f}%，建议补充数据后重新分析"
            )

        if not recommendations:
            recommendations.append("✅ 所有发现通过规则引擎验证，建议工程师进行最终确认")

        return recommendations


def finding_conflicts_count(conflicts: List[Dict[str, Any]]) -> int:
    """Count the number of finding conflicts."""
    return len(conflicts)


# Global verifier instance
_verifier: Optional[VerifierAgent] = None


def get_verifier() -> VerifierAgent:
    global _verifier
    if _verifier is None:
        _verifier = VerifierAgent()
    return _verifier
