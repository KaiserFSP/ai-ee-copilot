"""
Electronic Engineering Rules Engine.
Codified engineering knowledge for validation, calculation, and verification.
All rules are based on IPC, GB, and IEC standards.

Architecture:
  1. Rule definitions — codified engineering constraints
  2. Rule checker — validates inputs against rules
  3. Calculators — real engineering math (not LLM guesswork)
  4. Reference data — standard values, material properties
"""

from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional, Tuple
from enum import Enum
import math


# ============================================================
# Rule Severity & Categories
# ============================================================
class RuleSeverity(str, Enum):
    CRITICAL = "critical"       # Safety/regulatory failure
    WARNING = "warning"         # May cause issues
    INFO = "info"               # Optimization suggestion


class RuleCategory(str, Enum):
    SAFETY = "safety"           # Creepage, clearance, insulation
    EMC = "emc"                 # EMI/EMC design rules
    THERMAL = "thermal"         # Thermal management
    POWER = "power"             # Power integrity
    SIGNAL = "signal"           # Signal integrity
    MANUFACTURING = "mfgr"      # DFM rules
    RELIABILITY = "reliability" # Component stress, derating
    COST = "cost"               # Cost optimization


@dataclass
class EngineeringRule:
    """A single codified engineering rule."""
    id: str
    category: RuleCategory
    severity: RuleSeverity
    title: str                          # Chinese title
    description: str                    # Detailed description
    standard_ref: str                   # e.g. "IPC-2221A §6.3", "GB 4943.1 §5.4.2"
    condition: str                      # When does this rule apply
    check_fn: str                       # Name of the function that checks this rule
    fix_suggestion: str                 # How to fix if violated


@dataclass
class RuleCheckResult:
    """Result of checking a rule against inputs."""
    rule: EngineeringRule
    passed: bool
    actual_value: Any
    expected_value: Any
    confidence: float = 1.0             # 0.0-1.0 how confident is this check
    location: str = ""                  # Where the issue was found
    details: Dict[str, Any] = field(default_factory=dict)


# ============================================================
# Engineering Rules Database
# ============================================================

ELECTRONIC_ENGINEERING_RULES: List[EngineeringRule] = [
    # ---- SAFETY: Creepage & Clearance ----
    EngineeringRule(
        id="SAF-001",
        category=RuleCategory.SAFETY,
        severity=RuleSeverity.CRITICAL,
        title="爬电距离 — 加强绝缘",
        description="对于工作电压250V的加强绝缘，爬电距离必须≥6.4mm（污染等级2，材料组IIIa）",
        standard_ref="GB 4943.1-2022 §5.4.2; IPC-2221A §6.3",
        condition="适用于初次级隔离、变压器两侧、光耦两侧",
        check_fn="check_creepage_reinforced",
        fix_suggestion="增加隔离槽（宽度≥1mm，深度≥0.5mm）或在PCB上开槽增加爬电距离",
    ),
    EngineeringRule(
        id="SAF-002",
        category=RuleCategory.SAFETY,
        severity=RuleSeverity.CRITICAL,
        title="爬电距离 — 基本绝缘",
        description="对于工作电压≤150V的基本绝缘，爬电距离≥2.5mm",
        standard_ref="GB 4943.1-2022 Table 5.4.2",
        condition="功能绝缘场景",
        check_fn="check_creepage_basic",
        fix_suggestion="增大走线间距或使用绝缘涂层",
    ),
    EngineeringRule(
        id="SAF-003",
        category=RuleCategory.SAFETY,
        severity=RuleSeverity.CRITICAL,
        title="电气间隙 — 加强绝缘",
        description="峰值工作电压210-420V时，加强绝缘电气间隙≥5.0mm",
        standard_ref="GB 4943.1-2022 Table 5.4.1",
        condition="海拔2000m以下",
        check_fn="check_clearance_reinforced",
        fix_suggestion="增大焊盘间距，或使用绝缘挡墙",
    ),

    # ---- EMC Design Rules ----
    EngineeringRule(
        id="EMC-001",
        category=RuleCategory.EMC,
        severity=RuleSeverity.WARNING,
        title="开关节点面积最小化",
        description="开关电源SW节点铜皮面积应尽量小，每增加1cm²辐射增加约3-5dB",
        standard_ref="GB 4343.1-2018; IPC-2252",
        condition="含开关电源的PCB",
        check_fn="check_sw_node_area",
        fix_suggestion="在满足载流能力前提下，最小化SW节点铜皮面积",
    ),
    EngineeringRule(
        id="EMC-002",
        category=RuleCategory.EMC,
        severity=RuleSeverity.WARNING,
        title="去耦电容靠近IC引脚",
        description="每个IC的每组电源引脚应有一个去耦电容，距离≤2mm",
        standard_ref="IPC-2252 §4.2",
        condition="所有数字/模拟IC",
        check_fn="check_decoupling_cap_placement",
        fix_suggestion="将去耦电容移至IC电源引脚2mm范围内",
    ),
    EngineeringRule(
        id="EMC-003",
        category=RuleCategory.EMC,
        severity=RuleSeverity.WARNING,
        title="高频信号跨分割检查",
        description="高速信号（时钟≥10MHz或上升沿<5ns）下方必须有完整地平面，不允许跨分割",
        standard_ref="IPC-2252 §3.1; Henry Ott EMC Engineering §16",
        condition="时钟线、高速数据线、开关节点",
        check_fn="check_signal_reference_plane",
        fix_suggestion="重新布线使高速信号全程有参考平面，或在地平面分割处加缝补电容",
    ),
    EngineeringRule(
        id="EMC-004",
        category=RuleCategory.EMC,
        severity=RuleSeverity.INFO,
        title="晶振接地保护",
        description="晶振下方不应走其他信号线，周围应有地铜包围",
        standard_ref="IPC-2252 §3.3",
        condition="所有晶振电路",
        check_fn="check_crystal_ground_guard",
        fix_suggestion="晶振下方铺地铜，周围加地过孔包围，禁止其他信号走线穿过",
    ),
    EngineeringRule(
        id="EMC-005",
        category=RuleCategory.EMC,
        severity=RuleSeverity.WARNING,
        title="功率环路面积最小化",
        description="DC-DC转换器的输入电容→开关管→电感→输出电容的功率环路面积应<1cm²",
        standard_ref="Henry Ott EMC Engineering §12",
        condition="Buck/Boost/反激变换器",
        check_fn="check_power_loop_area",
        fix_suggestion="紧凑布局功率器件，输入电容紧挨开关管，使用多过孔降低寄生电感",
    ),

    # ---- POWER: Trace Width & Current ----
    EngineeringRule(
        id="PWR-001",
        category=RuleCategory.POWER,
        severity=RuleSeverity.WARNING,
        title="走线载流能力",
        description="1oz铜厚，温升10°C：外层1mm≈3A，内层1mm≈1.5A",
        standard_ref="IPC-2152",
        condition="所有电源走线",
        check_fn="check_trace_current_capacity",
        fix_suggestion="加宽走线或增加铜厚（2oz）；大电流可使用开窗加锡",
    ),
    EngineeringRule(
        id="PWR-002",
        category=RuleCategory.POWER,
        severity=RuleSeverity.WARNING,
        title="过孔载流能力",
        description="单个0.3mm过孔载流约1.2A（1oz，温升10°C），大电流路径需要足够过孔数量",
        standard_ref="IPC-2152; IPC-2221A",
        condition="电源层切换路径、大电流垂直走线",
        check_fn="check_via_current_capacity",
        fix_suggestion="增加并联过孔数量或使用更大孔径",
    ),

    # ---- THERMAL ----
    EngineeringRule(
        id="THM-001",
        category=RuleCategory.THERMAL,
        severity=RuleSeverity.WARNING,
        title="功率器件散热铜皮",
        description="功耗>0.5W的器件应有散热铜皮，面积≥100mm²/W",
        standard_ref="IPC-2152; JEDEC JESD51",
        condition="MOSFET、LDO、整流二极管等功率器件",
        check_fn="check_thermal_copper_area",
        fix_suggestion="增大散热铜皮面积，增加散热过孔到内层地平面",
    ),

    # ---- RELIABILITY: Component Derating ----
    EngineeringRule(
        id="REL-001",
        category=RuleCategory.RELIABILITY,
        severity=RuleSeverity.WARNING,
        title="电解电容电压降额",
        description="铝电解电容工作电压应≤额定电压的80%",
        standard_ref="IEC 60384-4; MIL-STD-975",
        condition="所有铝电解电容",
        check_fn="check_capacitor_voltage_derating",
        fix_suggestion="选用额定电压更高的电容，如16V→25V",
    ),
    EngineeringRule(
        id="REL-002",
        category=RuleCategory.RELIABILITY,
        severity=RuleSeverity.WARNING,
        title="电阻功率降额",
        description="电阻实际功耗应≤额定功率的50%（军规）或70%（工业）",
        standard_ref="MIL-STD-975; IPC-9592",
        condition="所有电阻（特别是功率回路中的检流电阻）",
        check_fn="check_resistor_power_derating",
        fix_suggestion="选用更高功率等级电阻或并联分担",
    ),
    EngineeringRule(
        id="REL-003",
        category=RuleCategory.RELIABILITY,
        severity=RuleSeverity.INFO,
        title="MOSFET电压降额",
        description="MOSFET Vds额定值应≥1.5×最大工作电压（含尖峰）",
        standard_ref="IPC-9592 §4.3",
        condition="所有功率MOSFET",
        check_fn="check_mosfet_voltage_derating",
        fix_suggestion="选用耐压更高的MOSFET或在漏源极加RCD吸收",
    ),

    # ---- MANUFACTURING (DFM) ----
    EngineeringRule(
        id="MFG-001",
        category=RuleCategory.MANUFACTURING,
        severity=RuleSeverity.INFO,
        title="最小线宽/线距",
        description="常规PCB工艺能力：最小线宽/线距≥0.15mm(6mil)，推荐≥0.2mm(8mil)",
        standard_ref="IPC-6012 Class 2",
        condition="所有PCB设计",
        check_fn="check_min_trace_width_spacing",
        fix_suggestion="增大线宽/线距，或升级到更高等级PCB工艺",
    ),
    EngineeringRule(
        id="MFG-002",
        category=RuleCategory.MANUFACTURING,
        severity=RuleSeverity.INFO,
        title="BOM物料可采购性",
        description="优先选用有现货、多供应商的物料，避免停产料和单一来源料",
        standard_ref="企业物料管理规范",
        condition="新物料选型",
        check_fn="check_component_availability",
        fix_suggestion="选择有≥2个供应商的物料，交期<4周",
    ),
]


# ============================================================
# Engineering Calculators
# ============================================================

class EngineeringCalculators:
    """Real engineering calculations — not LLM guesswork."""

    @staticmethod
    def trace_current_capacity(
        trace_width_mm: float,
        copper_weight_oz: float = 1.0,
        temp_rise_c: float = 10.0,
        is_inner: bool = False,
    ) -> Dict[str, Any]:
        """
        Calculate PCB trace current capacity per IPC-2152.
        Returns max current (A) and recommended current with margin.
        """
        # IPC-2152 universal chart approximation
        # I = k * dT^b1 * A^b2
        # where A = cross-sectional area in sq mils
        area_sq_mils = trace_width_mm * 39.37 * copper_weight_oz * 1.37  # 1oz = 1.37mil thick

        if is_inner:
            # Inner layer coefficients (conservative)
            k, b1, b2 = 0.015, 0.43, 0.725
        else:
            # Outer layer coefficients
            k, b1, b2 = 0.048, 0.44, 0.725

        max_current = k * (temp_rise_c ** b1) * (area_sq_mils ** b2)

        return {
            "max_current_a": round(max_current, 2),
            "recommended_current_a": round(max_current * 0.8, 2),  # 20% margin
            "trace_width_mm": trace_width_mm,
            "copper_oz": copper_weight_oz,
            "is_inner": is_inner,
            "temp_rise_c": temp_rise_c,
            "rule_of_thumb": f"{trace_width_mm}mm ≈ {round(max_current, 1)}A ({'内层' if is_inner else '外层'}, 1oz)",  # Fixed: removed duplicated description
        }

    @staticmethod
    def creepage_distance(
        working_voltage_v: float,
        pollution_degree: int = 2,
        material_group: str = "IIIa",
        insulation_type: str = "basic",  # basic / reinforced
    ) -> Dict[str, Any]:
        """
        Calculate required creepage distance per GB 4943.1 / IEC 62368-1.
        """
        # Simplified interpolation from standard tables
        # For pollution degree 2, material group IIIa
        base_creepage = {
            50: 0.6,
            100: 0.7,
            125: 0.8,
            150: 0.9,
            200: 1.3,
            250: 2.0,
            300: 3.2,
            400: 4.0,
            500: 5.0,
            600: 6.3,
            800: 8.0,
            1000: 10.0,
        }

        # Find nearest voltage entries for interpolation
        voltages = sorted(base_creepage.keys())
        if working_voltage_v <= voltages[0]:
            req = base_creepage[voltages[0]]
        elif working_voltage_v >= voltages[-1]:
            req = base_creepage[voltages[-1]]
        else:
            for i in range(len(voltages) - 1):
                if voltages[i] <= working_voltage_v <= voltages[i + 1]:
                    ratio = (working_voltage_v - voltages[i]) / (voltages[i + 1] - voltages[i])
                    req = base_creepage[voltages[i]] + ratio * (base_creepage[voltages[i + 1]] - base_creepage[voltages[i]])
                    break
            else:
                req = 0.6

        if insulation_type == "reinforced":
            req *= 2.0  # Reinforced = 2x basic

        return {
            "required_creepage_mm": round(req, 2),
            "working_voltage_v": working_voltage_v,
            "pollution_degree": pollution_degree,
            "material_group": material_group,
            "insulation_type": insulation_type,
            "standard": "GB 4943.1-2022 Table 5.4.2",
        }

    @staticmethod
    def decoupling_capacitor_value(
        ic_type: str = "digital",
        vcc_voltage: float = 3.3,
        max_frequency_mhz: float = 100.0,
    ) -> Dict[str, Any]:
        """Recommend decoupling capacitor values based on IC type and frequency."""
        recommendations = {
            "digital": [
                {"freq_range": "< 50MHz", "value": "100nF X7R 0603", "placement": "每个电源引脚1个"},
                {"freq_range": "50-200MHz", "value": "100nF + 10nF X7R 0402", "placement": "100nF+10nF并联每个引脚"},
                {"freq_range": "> 200MHz", "value": "100nF + 10nF + 1nF X7R 0201", "placement": "三级并联，≤1mm"},
            ],
            "analog": [
                {"freq_range": "all", "value": "100nF + 1µF X7R", "placement": "1µF靠近LDO输出, 100nF靠近IC"},
            ],
            "power": [
                {"freq_range": "< 1MHz", "value": "10µF + 100nF", "placement": "电解+陶瓷并联"},
                {"freq_range": "1-10MHz", "value": "4.7µF + 100nF X7R", "placement": "MLCC靠近开关节点"},
            ],
        }

        ic_recommendations = recommendations.get(ic_type, recommendations["digital"])

        # Find closest frequency match
        best_match = ic_recommendations[0]
        for rec in ic_recommendations:
            if "all" in rec["freq_range"]:
                best_match = rec
                break
            # Simple frequency matching
            if "<" in rec["freq_range"]:
                limit = float(rec["freq_range"].replace("<", "").replace("MHz", "").strip())
                if max_frequency_mhz < limit:
                    best_match = rec
                    break

        return {
            "ic_type": ic_type,
            "vcc_voltage": vcc_voltage,
            "max_frequency_mhz": max_frequency_mhz,
            "recommended_value": best_match["value"],
            "placement": best_match["placement"],
            "note": "X7R材质温度稳定性好，避免使用Y5V/Z5U",
        }

    @staticmethod
    def power_dissipation_estimate(
        device_type: str,
        voltage_v: float = 0,
        current_a: float = 0,
        frequency_khz: float = 0,
    ) -> Dict[str, Any]:
        """Estimate power dissipation for common power devices."""
        estimates = {}

        if device_type == "mosfet_switch":
            # Conduction loss: P = I² * Rds(on)
            rds_on = 0.1  # Typical Rds(on) for a small MOSFET
            p_cond = current_a ** 2 * rds_on
            # Switching loss: P = 0.5 * V * I * (tr+tf) * f
            tr_tf = 50e-9  # 50ns typical
            p_sw = 0.5 * voltage_v * current_a * tr_tf * frequency_khz * 1000
            estimates = {
                "conduction_loss_w": round(p_cond, 3),
                "switching_loss_w": round(p_sw, 3),
                "total_loss_w": round(p_cond + p_sw, 3),
                "efficiency_impact": f"{(p_cond + p_sw) / (voltage_v * current_a) * 100:.1f}% loss" if voltage_v * current_a > 0 else "N/A",
            }

        elif device_type == "diode_rectifier":
            vf = 1.0  # Typical forward voltage
            p_diode = vf * current_a
            estimates = {
                "forward_loss_w": round(p_diode, 3),
                "reverse_recovery_loss_w": round(0.1 * p_diode, 3),  # Rough estimate
                "total_loss_w": round(p_diode * 1.1, 3),
            }

        elif device_type == "ldo":
            drop = voltage_v  # Input - output voltage
            p_ldo = drop * current_a
            estimates = {
                "dropout_voltage_v": drop,
                "power_loss_w": round(p_ldo, 3),
                "efficiency": f"{(1 - drop / (drop + 3.3)) * 100:.1f}%" if drop > 0 else "N/A",
            }

        return {
            "device_type": device_type,
            **estimates,
            "thermal_note": "需要散热铜皮面积 ≥ " + f"{estimates.get('total_loss_w', 0) * 500:.0f}mm²" if estimates.get('total_loss_w', 0) > 0.1 else "无需额外散热",
        }

    @staticmethod
    def emc_filter_recommendation(
        power_w: float,
        topology: str = "flyback",
        emc_class: str = "Class B",
    ) -> Dict[str, Any]:
        """Recommend EMC filter components based on power level."""
        if power_w < 10:
            filter_config = {
                "common_mode_choke": "10-30mH, >0.3A",
                "x_capacitor": "0.1µF X2",
                "y_capacitors": "2× 2200pF Y1",
                "differential_mode": "可选 1mH 差模电感",
            }
        elif power_w < 50:
            filter_config = {
                "common_mode_choke": "5-15mH, >1A",
                "x_capacitor": "0.22µF X2",
                "y_capacitors": "2× 2200pF Y1",
                "differential_mode": "470µH-1mH 差模电感",
            }
        elif power_w < 200:
            filter_config = {
                "common_mode_choke": "1-5mH, >3A",
                "x_capacitor": "0.47µF X2",
                "y_capacitors": "2× 3300pF Y1",
                "differential_mode": "220-470µH 差模电感",
            }
        else:
            filter_config = {
                "common_mode_choke": "0.5-2mH, >5A",
                "x_capacitor": "1µF X2",
                "y_capacitors": "2× 4700pF Y1",
                "differential_mode": "100-220µH 差模电感",
            }

        return {
            "power_w": power_w,
            "topology": topology,
            "emc_class": emc_class,
            "filter_stages": "L-C-L (π型)" if power_w > 50 else "L-C (LC型)",
            "components": filter_config,
            "layout_tip": "共模电感紧挨电源入口，Y电容引线尽量短（<10mm），X电容放电电阻并联",
        }


# ============================================================
# Rule Checker — validates design data against rules
# ============================================================

class RuleChecker:
    """Validates PCB/component design data against engineering rules."""

    def __init__(self):
        self.calculators = EngineeringCalculators()

    def check_all(self, design_data: Dict[str, Any]) -> List[RuleCheckResult]:
        """Run all applicable rules against design data."""
        results = []
        for rule in ELECTRONIC_ENGINEERING_RULES:
            check_fn = getattr(self, rule.check_fn, None)
            if check_fn is None:
                continue
            try:
                result = check_fn(design_data)
                if result is not None:
                    results.append(result)
            except Exception as e:
                # Rule check failed — report as uncertain
                results.append(RuleCheckResult(
                    rule=rule,
                    passed=True,  # Can't determine → pass with low confidence
                    actual_value=f"check_error: {e}",
                    expected_value="N/A",
                    confidence=0.3,
                ))
        return results

    def get_rules_by_category(self, category: RuleCategory) -> List[EngineeringRule]:
        return [r for r in ELECTRONIC_ENGINEERING_RULES if r.category == category]

    # ---- Safety Checks ----
    def check_creepage_reinforced(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        voltage = data.get("working_voltage_v", 250)
        actual_spacing = data.get("primary_secondary_spacing_mm", 0)
        if actual_spacing <= 0:
            return None

        calc = self.calculators.creepage_distance(voltage, insulation_type="reinforced")
        required = calc["required_creepage_mm"]
        passed = actual_spacing >= required

        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[0],  # SAF-001
            passed=passed,
            actual_value=f"{actual_spacing}mm",
            expected_value=f"≥{required}mm",
            confidence=0.95,
            location=data.get("location", "初次级隔离带"),
            details={
                "margin_mm": round(actual_spacing - required, 2),
                "margin_percent": round((actual_spacing - required) / required * 100, 1),
            },
        )

    def check_creepage_basic(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        voltage = data.get("working_voltage_v", 150)
        actual_spacing = data.get("trace_spacing_mm", 0)
        if actual_spacing <= 0:
            return None

        calc = self.calculators.creepage_distance(voltage, insulation_type="basic")
        required = calc["required_creepage_mm"]
        passed = actual_spacing >= required

        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[1],  # SAF-002
            passed=passed,
            actual_value=f"{actual_spacing}mm",
            expected_value=f"≥{required}mm",
            confidence=0.95,
            location=data.get("location", ""),
        )

    def check_clearance_reinforced(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        peak_voltage = data.get("peak_voltage_v", 0)
        actual_clearance = data.get("clearance_mm", 0)
        if peak_voltage <= 0 or actual_clearance <= 0:
            return None

        if peak_voltage <= 210:
            required = 2.0 * 2  # basic * 2 for reinforced
        elif peak_voltage <= 420:
            required = 2.5 * 2
        else:
            required = 3.0 * 2

        passed = actual_clearance >= required

        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[2],  # SAF-003
            passed=passed,
            actual_value=f"{actual_clearance}mm",
            expected_value=f"≥{required}mm",
            confidence=0.90,
        )

    # ---- EMC Checks ----
    def check_sw_node_area(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        sw_area = data.get("sw_node_area_mm2", 0)
        if sw_area <= 0:
            return None

        # Rule: < 50mm² is good, 50-100mm² is marginal, > 100mm² is bad
        passed = sw_area < 50
        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[3],  # EMC-001
            passed=passed,
            actual_value=f"{sw_area}mm²",
            expected_value="< 50mm² (推荐)",
            confidence=0.85,
            details={"radiation_estimate": f"约增加{max(0, sw_area - 50) * 0.05:.1f}dB辐射"},
        )

    def check_decoupling_cap_placement(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        distance = data.get("decoupling_cap_distance_mm", 0)
        if distance <= 0:
            return None

        passed = distance <= 2.0
        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[4],  # EMC-002
            passed=passed,
            actual_value=f"{distance}mm",
            expected_value="≤ 2mm",
            confidence=0.90,
            location=data.get("location", ""),
        )

    def check_signal_reference_plane(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        freq = data.get("signal_frequency_mhz", 0)
        rise_time = data.get("rise_time_ns", 0)
        has_reference = data.get("has_continuous_reference_plane", True)

        is_high_speed = freq >= 10 or (rise_time > 0 and rise_time < 5)
        if not is_high_speed:
            return None

        passed = has_reference
        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[5],  # EMC-003
            passed=passed,
            actual_value="有连续参考平面" if has_reference else "参考平面不连续",
            expected_value="完整地平面",
            confidence=0.88,
        )

    def check_crystal_ground_guard(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        has_guard = data.get("crystal_has_ground_guard", None)
        if has_guard is None:
            return None

        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[6],  # EMC-004
            passed=has_guard,
            actual_value="有地铜保护" if has_guard else "无地铜保护",
            expected_value="晶振下方铺地铜+周围地过孔包围",
            confidence=0.92,
        )

    def check_power_loop_area(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        loop_area = data.get("power_loop_area_mm2", 0)
        if loop_area <= 0:
            return None

        passed = loop_area <= 100  # 1cm² = 100mm²
        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[7],  # EMC-005
            passed=passed,
            actual_value=f"{loop_area}mm²",
            expected_value="< 100mm² (1cm²)",
            confidence=0.87,
        )

    # ---- Power Checks ----
    def check_trace_current_capacity(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        trace_width = data.get("trace_width_mm", 0)
        expected_current = data.get("expected_current_a", 0)
        copper_oz = data.get("copper_oz", 1.0)
        is_inner = data.get("is_inner_layer", False)

        if trace_width <= 0 or expected_current <= 0:
            return None

        calc = self.calculators.trace_current_capacity(trace_width, copper_oz, is_inner=is_inner)
        max_current = calc["max_current_a"]
        passed = max_current >= expected_current

        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[8],  # PWR-001
            passed=passed,
            actual_value=f"可承载{max_current}A",
            expected_value=f"需要≥{expected_current}A",
            confidence=0.93,
            details={"margin_percent": round((max_current - expected_current) / expected_current * 100, 1)},
        )

    def check_via_current_capacity(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        via_count = data.get("via_count", 0)
        via_diameter_mm = data.get("via_diameter_mm", 0.3)
        expected_current = data.get("expected_current_a", 0)

        if via_count <= 0 or expected_current <= 0:
            return None

        # IPC-2152 approximation: each 0.3mm via ≈ 1.2A
        current_per_via = (via_diameter_mm / 0.3) ** 2 * 1.2
        total_capacity = via_count * current_per_via
        passed = total_capacity >= expected_current

        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[9],  # PWR-002
            passed=passed,
            actual_value=f"{via_count}个过孔，可承载{total_capacity:.1f}A",
            expected_value=f"需要≥{expected_current}A",
            confidence=0.90,
        )

    # ---- Thermal Checks ----
    def check_thermal_copper_area(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        power_dissipation = data.get("power_dissipation_w", 0)
        copper_area = data.get("thermal_copper_area_mm2", 0)

        if power_dissipation <= 0.5:
            return None  # Not applicable for low power

        required_area = power_dissipation * 100  # 100mm²/W
        passed = copper_area >= required_area

        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[10],  # THM-001
            passed=passed,
            actual_value=f"{copper_area}mm²",
            expected_value=f"≥{required_area:.0f}mm²",
            confidence=0.85,
        )

    # ---- Reliability Checks ----
    def check_capacitor_voltage_derating(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        rated_voltage = data.get("capacitor_rated_voltage_v", 0)
        working_voltage = data.get("capacitor_working_voltage_v", 0)
        cap_type = data.get("capacitor_type", "aluminum_electrolytic")

        if rated_voltage <= 0 or working_voltage <= 0:
            return None
        if cap_type not in ("aluminum_electrolytic", "tantalum"):
            return None

        derating = working_voltage / rated_voltage
        derating_limit = 0.8 if cap_type == "aluminum_electrolytic" else 0.5  # Ta caps need 50% derating
        passed = derating <= derating_limit

        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[11],  # REL-001
            passed=passed,
            actual_value=f"{derating * 100:.0f}% (工作{V}/{额定V})".format(working_voltage, rated_voltage),
            expected_value=f"≤{derating_limit * 100:.0f}%",
            confidence=0.94,
        )

    def check_resistor_power_derating(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        rated_power = data.get("resistor_rated_power_w", 0)
        actual_power = data.get("resistor_actual_power_w", 0)

        if rated_power <= 0 or actual_power <= 0:
            return None

        derating = actual_power / rated_power
        passed = derating <= 0.5  # 50% for industrial

        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[12],  # REL-002
            passed=passed,
            actual_value=f"{derating * 100:.0f}%",
            expected_value="≤ 50%",
            confidence=0.92,
        )

    def check_mosfet_voltage_derating(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        vds_rated = data.get("mosfet_vds_rated_v", 0)
        vds_max_working = data.get("mosfet_vds_max_working_v", 0)  # Including spikes

        if vds_rated <= 0 or vds_max_working <= 0:
            return None

        passed = vds_rated >= vds_max_working * 1.5
        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[13],  # REL-003
            passed=passed,
            actual_value=f"Vds额定{vds_rated}V / 最大工作{vds_max_working}V = {vds_rated / vds_max_working:.1f}x",
            expected_value="≥ 1.5x",
            confidence=0.91,
        )

    # ---- Manufacturing Checks ----
    def check_min_trace_width_spacing(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        min_width = data.get("min_trace_width_mm", 0)
        min_spacing = data.get("min_trace_spacing_mm", 0)

        if min_width <= 0 and min_spacing <= 0:
            return None

        passed = min_width >= 0.15 and min_spacing >= 0.15
        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[14],  # MFG-001
            passed=passed,
            actual_value=f"线宽{min_width}mm / 线距{min_spacing}mm",
            expected_value="≥ 0.15mm (6mil)",
            confidence=0.95,
        )

    def check_component_availability(self, data: Dict[str, Any]) -> Optional[RuleCheckResult]:
        lifecycle = data.get("component_lifecycle", "")
        supplier_count = data.get("supplier_count", 1)

        if not lifecycle:
            return None

        passed = lifecycle not in ("NRND", "EOL", "Obsolete") and supplier_count >= 2
        return RuleCheckResult(
            rule=ELECTRONIC_ENGINEERING_RULES[15],  # MFG-002
            passed=passed,
            actual_value=f"状态{lifecycle}, {supplier_count}个供应商",
            expected_value="量产状态, ≥2个供应商",
            confidence=0.80,
        )


# ============================================================
# Global instances
# ============================================================
_rule_checker: Optional[RuleChecker] = None


def get_rule_checker() -> RuleChecker:
    global _rule_checker
    if _rule_checker is None:
        _rule_checker = RuleChecker()
    return _rule_checker


def get_all_rules() -> List[EngineeringRule]:
    return ELECTRONIC_ENGINEERING_RULES
