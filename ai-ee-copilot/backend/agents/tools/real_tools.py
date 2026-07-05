"""
Real tool executors — wire engineering rules, calculators, and knowledge base
into the agent tool registries. These are NOT stubs — they produce real results.

Usage: Add these tools to any agent's ToolRegistry to give it real capabilities.
"""

import json
from pathlib import Path
from typing import Dict, Any


# ============================================================
# PCB DESIGN TOOLS — real calculations, not LLM guesses
# ============================================================

async def tool_trace_current_capacity(input_data: Dict[str, Any]) -> str:
    """
    Calculate PCB trace current capacity using IPC-2152 formula.
    Input: trace_width_mm, copper_oz (default 1.0), temp_rise_c (default 10), is_inner (default false)
    Output: max current with safety margin
    """
    from engineers import EngineeringCalculators

    calc = EngineeringCalculators()
    result = calc.trace_current_capacity(
        trace_width_mm=float(input_data.get("trace_width_mm", 0.3)),
        copper_weight_oz=float(input_data.get("copper_oz", 1.0)),
        temp_rise_c=float(input_data.get("temp_rise_c", 10.0)),
        is_inner=bool(input_data.get("is_inner", False)),
    )
    return json.dumps(result, ensure_ascii=False, indent=2)


async def tool_creepage_distance(input_data: Dict[str, Any]) -> str:
    """
    Calculate required creepage distance per GB 4943.1 / IEC 62368-1.
    Input: working_voltage_v, pollution_degree (default 2),
           material_group (default "IIIa"), insulation_type (default "basic")
    Output: required creepage in mm with standard reference
    """
    from engineers import EngineeringCalculators

    calc = EngineeringCalculators()
    result = calc.creepage_distance(
        working_voltage_v=float(input_data.get("working_voltage_v", 0)),
        pollution_degree=int(input_data.get("pollution_degree", 2)),
        material_group=input_data.get("material_group", "IIIa"),
        insulation_type=input_data.get("insulation_type", "basic"),
    )
    return json.dumps(result, ensure_ascii=False, indent=2)


async def tool_check_pcb_rules(input_data: Dict[str, Any]) -> str:
    """
    Run all applicable PCB/EMC/safety rules against design data.
    Input: design parameters dict (voltage, spacing, trace_width, etc.)
    Output: list of passed/failed rule checks with fix suggestions
    """
    from engineers import get_rule_checker

    checker = get_rule_checker()
    results = checker.check_all(input_data)

    output = []
    for r in results:
        status = "✅ 通过" if r.passed else "❌ 不通过"
        output.append({
            "rule_id": r.rule.id,
            "title": r.rule.title,
            "category": r.rule.category.value,
            "severity": r.rule.severity.value,
            "status": status,
            "passed": r.passed,
            "actual": r.actual_value,
            "expected": r.expected_value,
            "confidence": r.confidence,
            "standard": r.rule.standard_ref,
            "fix": r.rule.fix_suggestion if not r.passed else None,
        })

    return json.dumps({
        "total_rules_checked": len(results),
        "passed": sum(1 for r in results if r.passed),
        "failed": sum(1 for r in results if not r.passed),
        "details": output,
    }, ensure_ascii=False, indent=2)


async def tool_emc_filter_recommendation(input_data: Dict[str, Any]) -> str:
    """
    Recommend EMC filter components based on power level and topology.
    Input: power_w, topology (default "flyback"), emc_class (default "Class B")
    """
    from engineers import EngineeringCalculators

    calc = EngineeringCalculators()
    result = calc.emc_filter_recommendation(
        power_w=float(input_data.get("power_w", 0)),
        topology=input_data.get("topology", "flyback"),
        emc_class=input_data.get("emc_class", "Class B"),
    )
    return json.dumps(result, ensure_ascii=False, indent=2)


async def tool_power_dissipation(input_data: Dict[str, Any]) -> str:
    """
    Estimate power dissipation for MOSFETs, diodes, LDOs.
    Input: device_type ("mosfet_switch"|"diode_rectifier"|"ldo"),
           voltage_v, current_a, frequency_khz
    """
    from engineers import EngineeringCalculators

    calc = EngineeringCalculators()
    result = calc.power_dissipation_estimate(
        device_type=input_data.get("device_type", "mosfet_switch"),
        voltage_v=float(input_data.get("voltage_v", 0)),
        current_a=float(input_data.get("current_a", 0)),
        frequency_khz=float(input_data.get("frequency_khz", 0)),
    )
    return json.dumps(result, ensure_ascii=False, indent=2)


async def tool_decoupling_recommendation(input_data: Dict[str, Any]) -> str:
    """
    Recommend decoupling capacitor values based on IC type and frequency.
    Input: ic_type ("digital"|"analog"|"power"), vcc_voltage, max_frequency_mhz
    """
    from engineers import EngineeringCalculators

    calc = EngineeringCalculators()
    result = calc.decoupling_capacitor_value(
        ic_type=input_data.get("ic_type", "digital"),
        vcc_voltage=float(input_data.get("vcc_voltage", 3.3)),
        max_frequency_mhz=float(input_data.get("max_frequency_mhz", 100.0)),
    )
    return json.dumps(result, ensure_ascii=False, indent=2)


# ============================================================
# BOM / COMPONENT TOOLS
# ============================================================

async def tool_check_component_derating(input_data: Dict[str, Any]) -> str:
    """
    Check component derating compliance.
    Input: component_type ("capacitor"|"resistor"|"mosfet"),
           rated_value, working_value, [additional params]
    """
    from engineers import get_rule_checker

    component_type = input_data.get("component_type", "")

    design_data = {}
    if component_type == "capacitor":
        design_data.update({
            "capacitor_type": input_data.get("capacitor_type", "aluminum_electrolytic"),
            "capacitor_rated_voltage_v": float(input_data.get("rated_voltage", 0)),
            "capacitor_working_voltage_v": float(input_data.get("working_voltage", 0)),
        })
    elif component_type == "resistor":
        design_data.update({
            "resistor_rated_power_w": float(input_data.get("rated_power", 0)),
            "resistor_actual_power_w": float(input_data.get("working_power", 0)),
        })
    elif component_type == "mosfet":
        design_data.update({
            "mosfet_vds_rated_v": float(input_data.get("rated_vds", 0)),
            "mosfet_vds_max_working_v": float(input_data.get("working_vds_max", 0)),
        })

    checker = get_rule_checker()
    results = checker.check_all(design_data)

    output = [{
        "rule": r.rule.title,
        "passed": r.passed,
        "actual": r.actual_value,
        "expected": r.expected_value,
        "standard": r.rule.standard_ref,
        "suggestion": r.rule.fix_suggestion if not r.passed else None,
    } for r in results]

    return json.dumps({
        "component_type": component_type,
        "checks": output,
        "all_pass": all(r["passed"] for r in output),
    }, ensure_ascii=False, indent=2)


async def tool_parse_bom_file(input_data: Dict[str, Any]) -> str:
    """
    Parse a BOM Excel/CSV file and return structured data with column mapping.
    Input: file_path
    """
    from tools.file_parsers import parse_excel

    file_path = input_data.get("file_path", "")
    result = parse_excel(file_path)
    return json.dumps(result, ensure_ascii=False, default=str, indent=2)


async def tool_parse_cdf_file(input_data: Dict[str, Any]) -> str:
    """
    Parse a CDF PDF/Excel file and extract key component list.
    Input: file_path
    """
    from tools.file_parsers import parse_pdf_text, parse_pdf_tables, parse_excel

    file_path = input_data.get("file_path", "")
    ext = Path(file_path).suffix.lower() if file_path else ""

    if ext in ('.xlsx', '.xls', '.csv'):
        result = parse_excel(file_path)
    elif ext == '.pdf':
        tables = parse_pdf_tables(file_path)
        text = parse_pdf_text(file_path)
        result = {"tables": tables, "text_summary": text.get("full_text", "")[:2000] if "full_text" in text else ""}
    else:
        result = {"error": f"Unsupported CDF format: {ext}"}

    return json.dumps(result, ensure_ascii=False, default=str, indent=2)


# ============================================================
# KNOWLEDGE BASE TOOLS (now with real ChromaDB integration)
# ============================================================

async def tool_search_knowledge(input_data: Dict[str, Any]) -> str:
    """
    Search the ChromaDB knowledge base with semantic search.
    Input: query, category (case|standard|datasheet|all), top_k (default 5)
    Output: ranked search results with relevance scores
    """
    from knowledge.chroma_store import get_chroma_store

    query = input_data.get("query", "")
    category = input_data.get("category", "all")
    top_k = int(input_data.get("top_k", 5))

    if not query.strip():
        return json.dumps({"error": "搜索查询不能为空", "results": []}, ensure_ascii=False)

    try:
        store = get_chroma_store()
        results = store.search(
            query=query,
            collection_name=(None if category == "all" else category),
            top_k=top_k,
        )

        formatted = []
        for r in results:
            formatted.append({
                "id": r.id,
                "relevance": round(r.relevance_score, 1),
                "collection": r.metadata.get("collection", ""),
                "title": r.metadata.get("title", r.metadata.get("standard", "")),
                "content_preview": r.content[:300],
                "metadata": {k: v for k, v in r.metadata.items() if k != "collection"},
            })

        return json.dumps({
            "query": query,
            "total_results": len(formatted),
            "results": formatted,
            "note": "搜索结果来自本地ChromaDB知识库" if formatted else "知识库为空，请先导入数据或使用seed接口",
        }, ensure_ascii=False, indent=2)

    except Exception as e:
        return json.dumps({
            "error": f"搜索异常: {str(e)}",
            "results": [],
            "suggestion": "请确认ChromaDB已正确安装并初始化",
        }, ensure_ascii=False)


async def tool_lookup_standard(input_data: Dict[str, Any]) -> str:
    """
    Look up a specific safety standard clause.
    Input: standard_id (e.g. "GB 4943.1-2022"), clause (e.g. "5.4.2")
    """
    from knowledge.chroma_store import get_chroma_store

    standard_id = input_data.get("standard_id", "")
    clause = input_data.get("clause", "")

    store = get_chroma_store()
    query = f"{standard_id} {clause}"
    results = store.search(query=query, collection_name="standards", top_k=3)

    if results:
        return json.dumps({
            "standard_id": standard_id,
            "clause": clause,
            "found": True,
            "content": results[0].content[:1000],
            "relevance": round(results[0].relevance_score, 1),
            "source": "ChromaDB知识库",
        }, ensure_ascii=False, indent=2)
    else:
        return json.dumps({
            "standard_id": standard_id,
            "clause": clause,
            "found": False,
            "note": "知识库中未找到匹配项。如需要，可手动导入该标准PDF文件。",
        }, ensure_ascii=False)


async def tool_extract_datasheet(input_data: Dict[str, Any]) -> str:
    """
    Extract key parameters from a component datasheet PDF.
    Input: file_path
    """
    from tools.file_parsers import parse_pdf_text

    file_path = input_data.get("file_path", "")
    if not file_path or not Path(file_path).exists():
        return json.dumps({"error": f"文件不存在: {file_path}"}, ensure_ascii=False)

    try:
        result = parse_pdf_text(file_path, max_pages=8)
        full_text = result.get("full_text", "")[:5000]

        # Return extracted text for LLM to analyze
        return json.dumps({
            "file": Path(file_path).name,
            "pages_parsed": result.get("total_pages", 0),
            "text_content": full_text,
            "extraction_hint": (
                "请从以上文本中提取以下关键参数："
                "1. 工作电压范围 (Operating Voltage Range)"
                "2. 最大额定电流 (Maximum Rated Current)"
                "3. 封装类型 (Package Type)"
                "4. 工作温度范围 (Operating Temperature Range)"
                "5. 关键电气特性 (如Rds(on), Vf, hFE, GBW等)"
                "6. 典型应用电路 (Typical Application Circuit)"
            ),
        }, ensure_ascii=False, indent=2)
    except Exception as e:
        return json.dumps({"error": f"规格书解析失败: {str(e)}"}, ensure_ascii=False)


# ============================================================
# PDF / REPORT TOOLS
# ============================================================

async def tool_parse_pdf_tables(input_data: Dict[str, Any]) -> str:
    """
    Extract tables from a PDF report (test report, datasheet, standard doc).
    Input: file_path, max_pages (default 20)
    """
    from tools.file_parsers import parse_pdf_tables

    file_path = input_data.get("file_path", "")
    max_pages = int(input_data.get("max_pages", 20))

    result = parse_pdf_tables(file_path, max_pages=max_pages)
    return json.dumps(result, ensure_ascii=False, default=str, indent=2)


async def tool_generate_report(input_data: Dict[str, Any]) -> str:
    """
    Generate a formatted report in HTML or Markdown.
    Input: format ("html"|"markdown"), title, executive_summary, sections[], action_items[]
    """
    from tools.report_generator import (
        generate_html_report, generate_markdown_report, save_report
    )

    fmt = input_data.get("format", "markdown")
    title = input_data.get("title", "分析报告")
    summary = input_data.get("executive_summary", "")
    sections = input_data.get("sections", [])
    action_items = input_data.get("action_items", [])
    project = input_data.get("project_name", "")

    if fmt == "html":
        content = generate_html_report(title, summary, sections, action_items, project)
    else:
        content = generate_markdown_report(title, summary, sections, action_items, project)

    # Save to disk
    filepath = save_report(content, "html" if fmt == "html" else "md")

    return json.dumps({
        "format": fmt,
        "file_path": filepath,
        "content_preview": content[:500],
    }, ensure_ascii=False, indent=2)


# ============================================================
# MISSING TOOL #1: compare_bom_cdf — Direct BOM vs CDF comparison
# ============================================================

async def tool_compare_bom_cdf(input_data: Dict[str, Any]) -> str:
    """
    Directly compare BOM data with CDF data, item by item.
    Returns structured diff with severity levels.
    """
    bom_data_raw = input_data.get("bom_data", "[]")
    cdf_data_raw = input_data.get("cdf_data", "[]")

    try:
        bom_data = json.loads(bom_data_raw) if isinstance(bom_data_raw, str) else bom_data_raw
        cdf_data = json.loads(cdf_data_raw) if isinstance(cdf_data_raw, str) else cdf_data_raw
    except json.JSONDecodeError:
        return json.dumps({"error": "BOM或CDF数据格式错误，需要JSON"}, ensure_ascii=False)

    # Normalize to list of dicts
    bom_items = bom_data if isinstance(bom_data, list) else bom_data.get("data", [])
    cdf_items = cdf_data if isinstance(cdf_data, list) else cdf_data.get("data", [])

    # Build lookup by part number (support Chinese+English column names)
    def get_pn(item: dict) -> str:
        return str(item.get("物料编码") or item.get("part_number") or item.get("型号") or item.get("Part Number", "")).strip()

    def get_spec(item: dict) -> str:
        return str(item.get("规格型号") or item.get("规格") or item.get("specification") or item.get("Description", "")).strip()

    bom_by_pn = {}
    for item in bom_items:
        pn = get_pn(item)
        if pn:
            bom_by_pn[pn] = item

    cdf_by_pn = {}
    for item in cdf_items:
        pn = get_pn(item)
        if pn:
            cdf_by_pn[pn] = item

    diffs = []
    # Items in BOM but not in CDF
    for pn, item in bom_by_pn.items():
        if pn not in cdf_by_pn:
            diffs.append({
                "part_number": pn,
                "bom_spec": get_spec(item),
                "cdf_spec": "缺失",
                "field": "整体",
                "severity": "warning",
                "suggestion": f"请确认{pn}是否需要加入CDF清单",
            })

    # Items in CDF but not in BOM → CRITICAL
    for pn, item in cdf_by_pn.items():
        if pn not in bom_by_pn:
            diffs.append({
                "part_number": pn,
                "bom_spec": "缺失",
                "cdf_spec": get_spec(item),
                "field": "整体",
                "severity": "critical",
                "suggestion": f"安规关键件{pn}在BOM中缺失，必须补全",
            })

    # Items in both — compare key fields
    for pn in set(bom_by_pn.keys()) & set(cdf_by_pn.keys()):
        bom_item = bom_by_pn[pn]
        cdf_item = cdf_by_pn[pn]

        bom_spec = get_spec(bom_item)
        cdf_spec = get_spec(cdf_item)

        if bom_spec != cdf_spec and bom_spec and cdf_spec:
            diffs.append({
                "part_number": pn,
                "bom_spec": bom_spec,
                "cdf_spec": cdf_spec,
                "field": "规格型号",
                "severity": "warning",
                "suggestion": f"规格不一致: BOM={bom_spec}, CDF={cdf_spec}，请确认哪个为准",
            })

    return json.dumps({
        "total_bom_items": len(bom_by_pn),
        "total_cdf_items": len(cdf_by_pn),
        "matched_items": len(set(bom_by_pn.keys()) & set(cdf_by_pn.keys())),
        "differences": diffs,
        "diff_count": len(diffs),
        "critical_count": sum(1 for d in diffs if d["severity"] == "critical"),
        "warning_count": sum(1 for d in diffs if d["severity"] == "warning"),
    }, ensure_ascii=False, indent=2)


# ============================================================
# MISSING TOOL #2: search_alternatives — Component alternative search
# ============================================================

async def tool_search_alternatives(input_data: Dict[str, Any]) -> str:
    """
    Search for alternative components using knowledge base + parametric matching.
    Since we don't have a real-time component database, we use:
    1. ChromaDB knowledge base (pre-loaded cases with known alternatives)
    2. LLM parametric reasoning (the agent will interpret results)
    """
    from knowledge.chroma_store import get_chroma_store

    part_number = input_data.get("part_number", "")
    specs = input_data.get("specs", {})  # voltage, current, package, etc.

    if not part_number:
        return json.dumps({"error": "请提供物料编码"}, ensure_ascii=False)

    alternatives = []

    # Search knowledge base for known alternatives
    try:
        store = get_chroma_store()
        query = f"{part_number} 替代 兼容 {specs.get('type', '')} {specs.get('package', '')}"
        results = store.search(query=query, collection_name="datasheets", top_k=5)

        for r in results:
            alternatives.append({
                "source": "knowledge_base",
                "title": r.metadata.get("title", ""),
                "content": r.content[:300],
                "relevance": round(r.relevance_score, 1),
            })
    except Exception:
        pass  # KB search is best-effort

    # Also search cases for "替代" references
    try:
        store = get_chroma_store()
        case_results = store.search(
            query=f"{part_number} OR 替代 OR 兼容料 OR replacement",
            collection_name="cases",
            top_k=3,
        )
        for r in case_results:
            alternatives.append({
                "source": "historical_case",
                "title": r.metadata.get("title", ""),
                "content": r.content[:300],
                "relevance": round(r.relevance_score, 1),
            })
    except Exception:
        pass

    return json.dumps({
        "query": {"part_number": part_number, "specs": specs},
        "alternatives_found": len(alternatives),
        "alternatives": alternatives,
        "parametric_checklist": [
            "1. 工作电压 ≥ 原规格 × 1.2",
            "2. 额定电流 ≥ 原规格 × 1.5",
            "3. 封装完全兼容(Pin-to-Pin)",
            "4. 工作温度范围包含原规格",
            "5. 安规认证与原型号一致(UL/CE/CQC)",
        ],
        "recommendation_process": (
            "替代料搜索流程: "
            "1) 知识库搜索已知替代方案 → "
            "2) 参数对比(电压/电流/封装/温度/认证) → "
            "3) 供应链评估(交期/价格/多源) → "
            "4) 工程师样机验证"
        ),
    }, ensure_ascii=False, indent=2)


# ============================================================
# MISSING TOOL #3: estimate_bom_cost — BOM cost estimation
# ============================================================

async def tool_estimate_bom_cost(input_data: Dict[str, Any]) -> str:
    """
    Estimate BOM cost based on component categories and market price ranges.
    Uses component category pricing heuristics (NOT real-time market data).
    Clearly labeled as estimates only.
    """
    bom_data_raw = input_data.get("bom_data", "[]")
    bom_items = json.loads(bom_data_raw) if isinstance(bom_data_raw, str) else bom_data_raw
    if isinstance(bom_items, dict):
        bom_items = bom_items.get("data", [])

    # Component category price ranges (CNY, 2024 market estimates)
    # These are RANGES — the LLM will help narrow based on specs
    CATEGORY_PRICE_RANGES = {
        "电阻": (0.005, 0.05, "片式厚膜, ±1%, 0603/0805"),
        "电容": (0.01, 0.50, "MLCC X7R, 0603/0805"),
        "电解电容": (0.10, 5.00, "铝电解, 耐压越高越贵"),
        "电感": (0.05, 2.00, "功率电感, 屏蔽/非屏蔽"),
        "二极管": (0.05, 1.00, "普通整流/快速恢复/肖特基"),
        "三极管": (0.05, 0.50, "通用小信号BJT"),
        "MOSFET": (0.20, 8.00, "中低压/高压, Rds(on)越低越贵"),
        "IC-电源": (0.50, 15.00, "LDO/DC-DC控制器/PMIC"),
        "IC-MCU": (3.00, 50.00, "ARM Cortex-M, 按Flash/RAM定价"),
        "IC-接口": (1.00, 20.00, "USB/RS485/CAN收发器"),
        "光耦": (0.20, 2.00, "普通/高速, CTR等级"),
        "变压器": (2.00, 30.00, "工频/高频, 功率越大越贵"),
        "连接器": (0.10, 10.00, "排针/排母/端子, 镀金越厚越贵"),
        "PCB": (5.00, 50.00, "按面积和层数计价, 4层约¥15-30"),
    }

    cost_estimate = 0.0
    items_analyzed = []
    unknown_count = 0

    for item in bom_items:
        pn = str(item.get("物料编码") or item.get("part_number") or "")
        desc = str(item.get("规格型号") or item.get("规格") or item.get("Description") or "")
        qty = int(item.get("用量") or item.get("Quantity") or 1)

        # Try to categorize
        category = "未知"
        desc_lower = desc.lower()
        if any(kw in desc_lower for kw in ["电阻", "resistor", "ohm", "Ω"]):
            category = "电阻"
        elif any(kw in desc_lower for kw in ["电容", "capacitor", "nf", "μf", "pf", "uf"]):
            if "电解" in desc or "electrolytic" in desc_lower:
                category = "电解电容"
            else:
                category = "电容"
        elif any(kw in desc_lower for kw in ["电感", "inductor", "μh", "uh", "nh"]):
            category = "电感"
        elif any(kw in desc_lower for kw in ["二极管", "diode"]):
            category = "二极管"
        elif any(kw in desc_lower for kw in ["mosfet", "mos", "场效应"]):
            category = "MOSFET"
        elif any(kw in desc_lower for kw in ["三极管", "bjt", "transistor"]):
            category = "三极管"
        elif any(kw in desc_lower for kw in ["mcu", "stm32", "单片机", "arm", "cortex"]):
            category = "IC-MCU"
        elif any(kw in desc_lower for kw in ["ldo", "dc-dc", "dc/dc", "buck", "boost", "电源芯片"]):
            category = "IC-电源"
        elif any(kw in desc_lower for kw in ["光耦", "optocoupler", "photocoupler"]):
            category = "光耦"
        elif any(kw in desc_lower for kw in ["变压器", "transformer"]):
            category = "变压器"
        elif any(kw in desc_lower for kw in ["ic", "芯片", "集成电路", "sensor", "传感器"]):
            category = "IC-接口"
        elif any(kw in desc_lower for kw in ["连接器", "connector", "端子", "排针"]):
            category = "连接器"

        price_range = CATEGORY_PRICE_RANGES.get(category)
        if price_range:
            est_unit_price = (price_range[0] + price_range[1]) / 2
            est_total = est_unit_price * qty
            cost_estimate += est_total
            items_analyzed.append({
                "part_number": pn,
                "description": desc[:60],
                "category": category,
                "quantity": qty,
                "est_unit_price_range": f"¥{price_range[0]:.2f}~¥{price_range[1]:.2f}",
                "est_unit_price_mid": round(est_unit_price, 3),
                "est_total": round(est_total, 3),
                "price_note": price_range[2],
            })
        else:
            unknown_count += 1

    return json.dumps({
        "estimated_total_cost": round(cost_estimate, 2),
        "items_analyzed": len(items_analyzed),
        "unknown_category_count": unknown_count,
        "top_10_by_cost": sorted(items_analyzed, key=lambda x: x["est_total"], reverse=True)[:10],
        "methodology": "基于元器件类别市场价格范围估算(2024年参考)，非实时报价",
        "saving_opportunities": [
            "1. 重点关注TOP10高成本物料 — 占BOM总成本通常>70%",
            "2. 被动元件(阻容感)通过多家比价可降20-40%",
            "3. 有源器件(IC/MOSFET)评估国产替代可降30-60%",
            "4. PCB板费优化: 减小面积/降低层数/增加拼板利用率",
        ],
        "disclaimer": "⚠️ 此为基于类别均价的经验估算，实际价格需向供应商询价确认。偏差可能在±30%。",
    }, ensure_ascii=False, indent=2)


# ============================================================
# MISSING TOOL #4: generate_ecn — Engineering Change Notice
# ============================================================

async def tool_generate_ecn(input_data: Dict[str, Any]) -> str:
    """
    Generate an Engineering Change Notice (ECN) draft.
    Input: change_type, affected_items, reason, suggested_by
    """
    change_type = input_data.get("change_type", "物料变更")
    affected_items = input_data.get("affected_items", [])
    reason = input_data.get("reason", "")
    project = input_data.get("project_name", "")
    suggested_by = input_data.get("suggested_by", "")

    from datetime import datetime

    ecn_id = f"ECN-{datetime.now().strftime('%Y%m%d')}-{hash(str(affected_items)) % 10000:04d}"

    # Build items table
    items_table = "| 序号 | 物料编码 | 变更前 | 变更后 | 变更类型 |\n"
    items_table += "|------|---------|--------|--------|----------|\n"
    for i, item in enumerate(affected_items[:20]):
        pn = item.get("part_number", "")
        before = item.get("before", "")
        after = item.get("after", "")
        itype = item.get("change_type", "替换")
        items_table += f"| {i+1} | {pn} | {before} | {after} | {itype} |\n"

    ecn_content = f"""# 工程变更通知单 (ECN)

| 项目 | 内容 |
|------|------|
| **ECN编号** | {ecn_id} |
| **项目名称** | {project or '请填写'} |
| **变更类型** | {change_type} |
| **提出人** | {suggested_by or '请填写'} |
| **提出日期** | {datetime.now().strftime('%Y-%m-%d')} |
| **紧急程度** | {input_data.get('urgency', '普通')} |
| **影响范围** | {input_data.get('impact_scope', '待评估')} |

## 变更原因
{reason or '请填写变更原因'}

## 变更内容明细

{items_table}

## 验证要求
- [ ] 功能测试: 验证变更后产品功能正常
- [ ] 安规测试: {input_data.get('safety_test_needed', '待确认')}
- [ ] EMC测试: {input_data.get('emc_test_needed', '待确认')}
- [ ] 可靠性测试: {input_data.get('reliability_test_needed', '待确认')}
- [ ] 试产验证: 小批量试产{input_data.get('trial_quantity', '100')}台，不良率<{input_data.get('trial_defect_rate', '3%')}

## 关联文件
- 原BOM版本: {input_data.get('original_bom_version', '')}
- 新BOM版本: {input_data.get('new_bom_version', '')}
- 关联CDF: {input_data.get('related_cdf', '')}

## 审批流程
| 角色 | 签名 | 日期 |
|------|------|------|
| 研发工程师 | | |
| 品质工程师 | | |
| 采购代表 | | |
| 项目经理 | | |

---
*此ECN由AI电子工程师副驾驶自动生成草稿，请审核后签字生效*
"""
    return json.dumps({
        "ecn_id": ecn_id,
        "ecn_markdown": ecn_content,
        "affected_item_count": len(affected_items),
        "suggested_approvers": ["研发工程师", "品质工程师(QE)", "采购代表", "项目经理"],
    }, ensure_ascii=False, indent=2)


# ============================================================
# MISSING TOOL #5: parse_gerber — Gerber file parsing
# ============================================================

async def tool_parse_gerber(input_data: Dict[str, Any]) -> str:
    """
    Parse Gerber PCB fabrication files.
    Input: directory_path (folder containing .gbr/.gtl/.gbl files)
    """
    from tools.file_parsers import parse_gerber

    dir_path = input_data.get("directory_path", input_data.get("file_path", ""))
    if not dir_path:
        return json.dumps({"error": "请提供Gerber文件目录路径"}, ensure_ascii=False)

    result = parse_gerber(dir_path)

    if "error" in result:
        return json.dumps(result, ensure_ascii=False)

    # Add PCB design rule checks based on layer stack
    rules_to_check = []
    for layer in result.get("layers", []):
        if "Top Copper" in layer.get("description", ""):
            rules_to_check.append("顶层线路 → 检查走线宽度、间距、焊盘")
        if "Bottom Copper" in layer.get("description", ""):
            rules_to_check.append("底层线路 → 检查走线宽度、间距、焊盘")
        if "Drill" in layer.get("description", ""):
            rules_to_check.append("钻孔文件 → 检查孔径、孔环、孔到铜距离")

    return json.dumps({
        **result,
        "parsed_layers": len(result.get("layers", [])),
        "design_rule_checklist": rules_to_check,
        "next_steps": [
            "1. 确认层叠结构: 几层板? 铜厚? 板厚?",
            "2. 调用 check_pcb_rules 工具验证设计参数",
            "3. 检查最小线宽/线距是否满足PCB工艺能力",
            "4. 确认钻孔文件与线路层对齐",
        ],
    }, ensure_ascii=False, indent=2)


# ============================================================
# MISSING TOOL #6: prepare_image_for_vision — Image prep for Vision API
# ============================================================

async def tool_prepare_image_for_vision(input_data: Dict[str, Any]) -> str:
    """
    Prepare a PCB/schematic image for analysis by LLM Vision API.
    Resizes, compresses, and base64-encodes the image.
    Also returns an EMC/PCB checklist for structured vision analysis.
    """
    from tools.file_parsers import parse_image_for_vision

    file_path = input_data.get("file_path", "")
    analysis_type = input_data.get("analysis_type", "pcb_review")  # pcb_review | schematic | waveform

    if not file_path:
        return json.dumps({"error": "请提供图片路径"}, ensure_ascii=False)

    result = parse_image_for_vision(file_path)

    if "error" in result:
        return json.dumps(result, ensure_ascii=False)

    # Add structured analysis checklists based on type
    checklists = {
        "pcb_review": [
            "1. 识别开关电源区域(查找变压器/电感/MOSFET/电解电容聚类)",
            "2. 检查初次级隔离带(是否有开槽/间距是否足够)",
            "3. 定位SW节点(开关管输出到变压器/电感的铜皮区域)",
            "4. 识别高频信号路径(晶振/时钟线/高速数据线)",
            "5. 检查每个IC的去耦电容位置(距电源引脚<2mm?)",
            "6. 电源走线宽度是否与功率匹配",
            "7. PCB板边是否有地铜边框(20H规则)",
            "8. 大电流回路面积是否最小化",
        ],
        "schematic": [
            "1. 确认电源拓扑(Buck/Boost/Flyback/正激/反激)",
            "2. 检查安规器件(保险丝/压敏电阻/X电容/Y电容/光耦)",
            "3. 确认反馈回路拓扑(电压反馈/电流反馈)",
            "4. 检查保护电路(OVP/OCP/OTP/SCP)",
            "5. 确认关键元件参数标注(电压/功率/精度)",
        ],
        "waveform": [
            "1. 确认波形类型(开关波形/纹波/瞬态响应/启动波形)",
            "2. 读取水平时基(时间/格)和垂直刻度(电压/格)",
            "3. 检查异常: 过大振铃/非单调边沿/周期性跌落",
            "4. 测量关键参数: 频率/占空比/峰峰值/上升时间",
            "5. 对比预期波形: 是否有明显偏差",
        ],
    }

    checklist = checklists.get(analysis_type, checklists["pcb_review"])

    return json.dumps({
        **result,
        "analysis_type": analysis_type,
        "structured_checklist": checklist,
        "vision_api_ready": True,
        "note": "图片已预处理(base64), 可通过Vision API进行结构化分析。请逐项回答checklist中的问题。",
    }, ensure_ascii=False, indent=2)


# ============================================================
# MISSING TOOL #7: generate_5w2h — 5W2H analysis template
# ============================================================

async def tool_generate_5w2h(input_data: Dict[str, Any]) -> str:
    """
    Generate a structured 5W2H failure analysis template.
    Input: phenomenon, location, quantity, severity
    """
    phenomenon = input_data.get("phenomenon", "")
    location = input_data.get("location", "待确认")
    quantity = input_data.get("quantity", "待确认")
    who = input_data.get("who", "待确认")
    when = input_data.get("when", "待确认")

    if not phenomenon:
        return json.dumps({"error": "请描述不良现象(phenomenon)"}, ensure_ascii=False)

    template = f"""## 5W2H 不良分析报告

### 基本信息
| 维度 | 内容 |
|------|------|
| **What** (什么不良) | {phenomenon} |
| **Where** (在哪里发现) | {location} |
| **When** (何时发生) | {when} |
| **Who** (涉及人员/工序) | {who} |
| **Why** (初步原因分析) | 待分析 — 可能原因:\n1. ...\n2. ...\n3. ... |
| **How** (不良数量/比例) | {quantity} |
| **How much** (影响程度/成本) | 待评估 |

### 原因分析 (鱼骨图)
```
      人(Man)        机(Machine)      料(Material)
        │                │                │
   ─────┼────────────────┼────────────────┼─────→ 不良现象
        │                │                │
      法(Method)      环(Environment)   测(Measurement)
```

### 排查步骤
1. [ ] 交叉验证: 更换不良板上的疑似故障元件 → 不良是否跟随?
2. [ ] 对比测试: 良品vs不良品关键节点波形对比
3. [ ] 应力测试: 高低温/振动/电压拉偏 → 复现条件?
4. [ ] 来料检查: 批次追溯/外观检查/X-Ray

### 临时对策
- [ ] 产线100%加测{input_data.get('temp_test', '关键参数')}
- [ ] 不良品隔离并标识批次

### 永久对策
- [ ] 根据根因确定永久方案
- [ ] 更新FMEA/PFMEA

### 横向展开
- [ ] 是否影响其他机型: {input_data.get('other_models', '待确认')}
- [ ] 是否影响其他批次: {input_data.get('other_batches', '待确认')}

---
*此5W2H分析表由AI电子工程师副驾驶自动生成草稿*
"""
    return json.dumps({
        "phenomenon": phenomenon,
        "template_markdown": template,
        "analysis_framework": "5W2H + 鱼骨图(5M1E) + 排查步骤",
        "next_steps": [
            "1. 填写初步原因分析的三条可能原因",
            "2. 执行交叉验证以隔离故障",
            "3. 制定临时对策和永久对策",
            "4. 评估横向展开影响",
        ],
    }, ensure_ascii=False, indent=2)


# ============================================================
# MISSING TOOL #8: judge_pass_fail — Automated test judgment
# ============================================================

async def tool_judge_pass_fail(input_data: Dict[str, Any]) -> str:
    """
    Automatically judge test results as Pass/Fail/Borderline.
    Input: test_items list with measured values and spec limits.
    """
    test_items = input_data.get("test_items", [])

    if not test_items:
        return json.dumps({"error": "请提供测试项列表(test_items)"}, ensure_ascii=False)

    results = []
    pass_count = fail_count = borderline_count = 0

    for item in test_items:
        name = item.get("name", "未知测试项")
        measured = float(item.get("measured", 0))
        unit = item.get("unit", "")
        spec_min = float(item.get("spec_min", float("-inf")))
        spec_max = float(item.get("spec_max", float("inf")))
        spec_typical = item.get("spec_typical")

        # Judge result
        if measured < spec_min or measured > spec_max:
            verdict = "FAIL"
            fail_count += 1
        else:
            # Check if borderline (< 10% margin)
            if spec_typical:
                margin = abs(measured - float(spec_typical)) / float(spec_typical) * 100
            else:
                range_width = spec_max - spec_min
                if range_width > 0:
                    distance_to_nearest = min(abs(measured - spec_min), abs(measured - spec_max))
                    margin = distance_to_nearest / range_width * 100
                else:
                    margin = 100

            if margin < 10:
                verdict = "BORDERLINE"
                borderline_count += 1
            else:
                verdict = "PASS"
                pass_count += 1

        results.append({
            "name": name,
            "measured": f"{measured} {unit}".strip(),
            "spec_range": f"{spec_min}~{spec_max} {unit}".strip(),
            "verdict": verdict,
            "margin_percent": round(margin, 1) if verdict != "FAIL" else 0.0,
            "recommendation": (
                "无需处理" if verdict == "PASS"
                else "注意观察量产一致性" if verdict == "BORDERLINE"
                else f"不满足规格({spec_min}~{spec_max})，需要整改"
            ),
        })

    total = len(results)
    return json.dumps({
        "total_tests": total,
        "pass": pass_count,
        "fail": fail_count,
        "borderline": borderline_count,
        "pass_rate": round(pass_count / total * 100, 1) if total > 0 else 0,
        "items": results,
        "summary": f"通过{pass_count}/{total} (通过率{round(pass_count/total*100, 1)}%)" if total > 0 else "无数据",
        "attention_items": [r for r in results if r["verdict"] in ("FAIL", "BORDERLINE")],
    }, ensure_ascii=False, indent=2)


# ============================================================
# MISSING TOOL #9: analyze_waveform — Waveform analysis
# ============================================================

async def tool_analyze_waveform(input_data: Dict[str, Any]) -> str:
    """
    Analyze a waveform based on provided measurements or image.
    Supports both structured data and image-based analysis.
    """
    waveform_type = input_data.get("waveform_type", "unknown")  # switching|ripple|transient|startup|unknown
    measurements = input_data.get("measurements", {})
    image_path = input_data.get("image_path")

    analysis = {
        "waveform_type": waveform_type,
        "expected_characteristics": {},
        "anomaly_checks": [],
        "recommendations": [],
    }

    # Set expected characteristics based on type
    if waveform_type == "switching":
        freq = measurements.get("frequency_khz", 0)
        duty = measurements.get("duty_cycle_percent", 0)
        vds_max = measurements.get("vds_max_v", 0)
        ringing = measurements.get("ringing_amplitude_v", 0)

        analysis["expected_characteristics"] = {
            "frequency": f"{freq}kHz" if freq else "需要确认",
            "duty_cycle": f"{duty}%" if duty else "需要确认",
            "vds_max": f"{vds_max}V" if vds_max else "需要确认",
        }

        # Check for common switching issues
        if ringing > 0:
            if ringing > vds_max * 0.3:
                analysis["anomaly_checks"].append({
                    "issue": f"Vds振铃过大(振铃幅度{ringing}V, 占Vds的{round(ringing/vds_max*100, 1)}%)",
                    "possible_causes": ["变压器漏感过大", "RCD钳位参数不合适", "PCB走线电感大"],
                    "suggested_fix": "调整RCD吸收: 减小R(至47Ω)/增大C(至2.2nF) / 检查变压器漏感(<5%Lp)",
                })
            else:
                analysis["anomaly_checks"].append({
                    "issue": "Vds振铃在正常范围内",
                    "status": "ok",
                })

    elif waveform_type == "ripple":
        ripple_mv = measurements.get("ripple_amplitude_mv", 0)
        ripple_spec_mv = measurements.get("ripple_spec_mv", 120)

        analysis["expected_characteristics"] = {
            "ripple_amplitude": f"{ripple_mv}mVpp",
            "spec_limit": f"{ripple_spec_mv}mVpp",
        }

        if ripple_mv > ripple_spec_mv:
            analysis["anomaly_checks"].append({
                "issue": f"纹波超标({ripple_mv}mV > {ripple_spec_mv}mV)",
                "possible_causes": ["输出电容ESR过大", "LC滤波参数不足", "PCB layout导致耦合"],
                "suggested_fix": f"增加输出电容/减小ESR / 加一级LC滤波({ripple_spec_mv/ripple_mv*100:.0f}%衰减需提供)",
            })
        elif ripple_mv > ripple_spec_mv * 0.8:
            analysis["anomaly_checks"].append({
                "issue": f"纹波接近限值({ripple_mv}mV / {ripple_spec_mv}mV, 裕量{(1-ripple_mv/ripple_spec_mv)*100:.0f}%)",
                "possible_causes": ["批量偏差", "高低温变化"],
                "suggested_fix": "关注量产一致性，建议增加设计裕量",
            })

    elif waveform_type == "transient":
        overshoot = measurements.get("overshoot_percent", 0)
        recovery_time_us = measurements.get("recovery_time_us", 0)

        analysis["expected_characteristics"] = {
            "overshoot": f"{overshoot}%",
            "recovery_time": f"{recovery_time_us}μs",
        }

        if overshoot > 10:
            analysis["anomaly_checks"].append({
                "issue": f"负载瞬态过冲过大({overshoot}%)",
                "possible_causes": ["反馈环路带宽不足", "输出电容太小", "补偿网络参数不合理"],
                "suggested_fix": "增大输出电容 / 检查补偿网络(Type II/III) / 提高穿越频率",
            })

    # Add image analysis note if image provided
    if image_path:
        from tools.file_parsers import parse_image_for_vision
        img_data = parse_image_for_vision(image_path)
        if "base64" in img_data:
            analysis["image_ready_for_vision"] = True
            analysis["image_dimensions"] = f"{img_data.get('width')}×{img_data.get('height')}"

    return json.dumps(analysis, ensure_ascii=False, indent=2)


# ============================================================
# MISSING TOOL #10: web_search — Web search capability
# ============================================================

async def tool_web_search(input_data: Dict[str, Any]) -> str:
    """
    Perform a web search for electronic engineering topics.
    Searches for component datasheets, standards, and technical references.
    Note: Requires the LLM provider's web search capability or a separate search API.
    """
    query = input_data.get("query", "")
    search_type = input_data.get("search_type", "general")  # general|datasheet|standard|price

    if not query:
        return json.dumps({"error": "请提供搜索查询"}, ensure_ascii=False)

    # Format search query based on type
    type_formats = {
        "datasheet": f"{query} datasheet PDF filetype:pdf",
        "standard": f"{query} 国家标准 GB 标准",
        "price": f"{query} 价格 元器件 采购",
        "general": query,
    }

    formatted_query = type_formats.get(search_type, query)

    return json.dumps({
        "query": formatted_query,
        "search_type": search_type,
        "suggested_sources": {
            "datasheet": ["alldatasheet.com", "lcsc.com", "ti.com", "st.com"],
            "standard": ["std.samr.gov.cn (国家标准全文公开系统)", "ansipedia.com"],
            "price": ["lcsc.com (立创商城)", "digikey.cn", "mouser.cn", "1688.com"],
            "general": ["cn.bing.com", "google.com"],
        },
        "note": (
            "此工具提供搜索策略和推荐来源。实际搜索需要:"
            "1) LLM Provider支持web_search工具(如Anthropic的web_search)"
            "2) 或配置第三方搜索API(如SerpAPI/Bing Search API)"
            "3) 或手动在推荐网站搜索后粘贴结果"
        ),
        "manual_search_prompt": f"请在以下网站搜索: {formatted_query}",
    }, ensure_ascii=False, indent=2)

# Map of tool_name -> (description, input_schema, executor_function)
ALL_REAL_TOOLS: Dict[str, tuple] = {
    # --- PCB / Safety ---
    "check_pcb_rules": (
        "运行全部16条PCB/安规/EMC工程规则，逐条检查设计数据。输入: 设计参数JSON(电压/间距/线宽/铜厚/层信息等)",
        {
            "type": "object",
            "properties": {
                "working_voltage_v": {"type": "number", "description": "工作电压(V)"},
                "primary_secondary_spacing_mm": {"type": "number", "description": "初次级间距(mm)"},
                "trace_width_mm": {"type": "number", "description": "走线宽度(mm)"},
                "expected_current_a": {"type": "number", "description": "期望载流(A)"},
                "copper_oz": {"type": "number", "description": "铜厚(oz), 默认1"},
                "is_inner_layer": {"type": "boolean", "description": "是否为内层"},
                "sw_node_area_mm2": {"type": "number", "description": "SW节点铜皮面积(mm²)"},
                "power_loop_area_mm2": {"type": "number", "description": "功率环路面积(mm²)"},
                "power_dissipation_w": {"type": "number", "description": "功率器件功耗(W)"},
                "thermal_copper_area_mm2": {"type": "number", "description": "散热铜皮面积(mm²)"},
            },
        },
        tool_check_pcb_rules,
    ),
    "trace_current_capacity": (
        "基于IPC-2152计算PCB走线载流能力。输入: trace_width_mm, copper_oz, temp_rise_c, is_inner",
        {
            "type": "object",
            "properties": {
                "trace_width_mm": {"type": "number", "description": "走线宽度(mm)"},
                "copper_oz": {"type": "number", "description": "铜厚, 默认1oz"},
                "temp_rise_c": {"type": "number", "description": "允许温升, 默认10°C"},
                "is_inner": {"type": "boolean", "description": "是否内层"},
            },
            "required": ["trace_width_mm"],
        },
        tool_trace_current_capacity,
    ),
    "creepage_distance": (
        "基于GB 4943.1计算所需的爬电距离。输入: working_voltage_v, insulation_type, pollution_degree",
        {
            "type": "object",
            "properties": {
                "working_voltage_v": {"type": "number", "description": "工作电压(V)"},
                "insulation_type": {"type": "string", "enum": ["basic", "reinforced"], "description": "basic=基本绝缘, reinforced=加强绝缘"},
                "pollution_degree": {"type": "integer", "description": "污染等级, 默认2"},
                "material_group": {"type": "string", "description": "材料组别, 默认IIIa"},
            },
            "required": ["working_voltage_v"],
        },
        tool_creepage_distance,
    ),
    "emc_filter_recommendation": (
        "基于功率等级和拓扑推荐EMC滤波器组件。输入: power_w, topology, emc_class",
        {
            "type": "object",
            "properties": {
                "power_w": {"type": "number", "description": "功率(W)"},
                "topology": {"type": "string", "description": "拓扑: flyback/buck/boost/forward"},
                "emc_class": {"type": "string", "description": "EMC等级: Class A/Class B"},
            },
            "required": ["power_w"],
        },
        tool_emc_filter_recommendation,
    ),
    "power_dissipation": (
        "估算功率器件的功耗和散热需求。输入: device_type, voltage_v, current_a, frequency_khz",
        {
            "type": "object",
            "properties": {
                "device_type": {"type": "string", "enum": ["mosfet_switch", "diode_rectifier", "ldo"]},
                "voltage_v": {"type": "number"},
                "current_a": {"type": "number"},
                "frequency_khz": {"type": "number"},
            },
            "required": ["device_type", "voltage_v", "current_a"],
        },
        tool_power_dissipation,
    ),
    # --- BOM / Component ---
    "parse_bom_file": (
        "解析BOM Excel/CSV文件，自动识别中文/英文表头。输入: file_path",
        {
            "type": "object",
            "properties": {"file_path": {"type": "string", "description": "BOM文件完整路径"}},
            "required": ["file_path"],
        },
        tool_parse_bom_file,
    ),
    "parse_cdf_file": (
        "解析CDF PDF/Excel文件。输入: file_path",
        {
            "type": "object",
            "properties": {"file_path": {"type": "string", "description": "CDF文件完整路径"}},
            "required": ["file_path"],
        },
        tool_parse_cdf_file,
    ),
    "check_component_derating": (
        "检查元器件降额合规性(电阻/电容/MOSFET)。输入: component_type, rated_value, working_value",
        {
            "type": "object",
            "properties": {
                "component_type": {"type": "string", "enum": ["capacitor", "resistor", "mosfet"]},
                "rated_voltage": {"type": "number", "description": "额定电压(V) — capacitor用"},
                "working_voltage": {"type": "number", "description": "工作电压(V) — capacitor用"},
                "rated_power": {"type": "number", "description": "额定功率(W) — resistor用"},
                "working_power": {"type": "number", "description": "实际功耗(W) — resistor用"},
                "rated_vds": {"type": "number", "description": "额定Vds(V) — MOSFET用"},
                "working_vds_max": {"type": "number", "description": "最大工作Vds(V) — MOSFET用"},
            },
            "required": ["component_type"],
        },
        tool_check_component_derating,
    ),
    # --- Knowledge Base ---
    "search_knowledge": (
        "在本地ChromaDB知识库中语义搜索历史案例、安规标准、规格书。输入: query, category, top_k",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索查询"},
                "category": {"type": "string", "enum": ["case", "standard", "datasheet", "all"], "description": "知识类别"},
                "top_k": {"type": "integer", "description": "返回结果数, 默认5"},
            },
            "required": ["query"],
        },
        tool_search_knowledge,
    ),
    "lookup_standard": (
        "查询特定安规标准条款。输入: standard_id, clause",
        {
            "type": "object",
            "properties": {
                "standard_id": {"type": "string", "description": "标准编号, 如GB 4943.1-2022"},
                "clause": {"type": "string", "description": "条款编号, 如5.4.2"},
            },
            "required": ["standard_id"],
        },
        tool_lookup_standard,
    ),
    "extract_datasheet": (
        "从元器件规格书PDF中提取关键电气参数。输入: file_path",
        {
            "type": "object",
            "properties": {"file_path": {"type": "string", "description": "规格书PDF路径"}},
            "required": ["file_path"],
        },
        tool_extract_datasheet,
    ),
    # --- PDF / Reports ---
    "parse_pdf_tables": (
        "提取PDF文档中的表格数据。输入: file_path, max_pages",
        {
            "type": "object",
            "properties": {
                "file_path": {"type": "string", "description": "PDF文件路径"},
                "max_pages": {"type": "integer", "description": "最大解析页数, 默认20"},
            },
            "required": ["file_path"],
        },
        tool_parse_pdf_tables,
    ),
    "generate_report": (
        "生成HTML/Markdown格式的分析报告并保存到磁盘。输入: format, title, executive_summary, sections, action_items",
        {
            "type": "object",
            "properties": {
                "format": {"type": "string", "enum": ["html", "markdown"]},
                "title": {"type": "string"},
                "executive_summary": {"type": "string"},
                "sections": {"type": "array"},
                "action_items": {"type": "array"},
                "project_name": {"type": "string"},
            },
            "required": ["format", "title"],
        },
        tool_generate_report,
    ),
    "decoupling_recommendation": (
        "基于IC类型和频率推荐去耦电容方案。输入: ic_type, vcc_voltage, max_frequency_mhz",
        {
            "type": "object",
            "properties": {
                "ic_type": {"type": "string", "enum": ["digital", "analog", "power"]},
                "vcc_voltage": {"type": "number", "description": "供电电压(V)"},
                "max_frequency_mhz": {"type": "number", "description": "最高工作频率(MHz)"},
            },
            "required": ["ic_type"],
        },
        tool_decoupling_recommendation,
    ),
    # --- NEW: BOM Gap Tools ---
    "compare_bom_cdf": (
        "逐项比对BOM与CDF清单，标记不一致项并评级(严重/警告)。输入: bom_data(JSON), cdf_data(JSON)",
        {
            "type": "object",
            "properties": {
                "bom_data": {"type": "string", "description": "JSON格式的BOM数据(列表或{data: [...]})"},
                "cdf_data": {"type": "string", "description": "JSON格式的CDF数据(列表或{data: [...]})"},
            },
            "required": ["bom_data", "cdf_data"],
        },
        tool_compare_bom_cdf,
    ),
    "search_alternatives": (
        "搜索元器件替代料方案(知识库+参数匹配)。输入: part_number, specs{type, package, voltage, current}",
        {
            "type": "object",
            "properties": {
                "part_number": {"type": "string", "description": "原器件型号"},
                "specs": {"type": "object", "description": "关键参数: type, package, voltage, current"},
            },
            "required": ["part_number"],
        },
        tool_search_alternatives,
    ),
    "estimate_bom_cost": (
        "基于元器件类别市场价格范围估算BOM总成本(±30%精度)。输入: bom_data(JSON列表)",
        {
            "type": "object",
            "properties": {
                "bom_data": {"type": "string", "description": "JSON格式的BOM物料列表"},
            },
            "required": ["bom_data"],
        },
        tool_estimate_bom_cost,
    ),
    "generate_ecn": (
        "生成工程变更通知单(ECN)草稿。输入: change_type, affected_items, reason, project_name",
        {
            "type": "object",
            "properties": {
                "change_type": {"type": "string", "description": "变更类型: 物料变更/PCB改版/工艺变更"},
                "affected_items": {"type": "array", "description": "受影响的物料列表 [{part_number, before, after, change_type}]"},
                "reason": {"type": "string", "description": "变更原因"},
                "project_name": {"type": "string", "description": "项目名称"},
                "suggested_by": {"type": "string", "description": "提出人"},
                "urgency": {"type": "string", "enum": ["紧急", "普通", "低优先级"]},
                "impact_scope": {"type": "string", "description": "影响范围"},
            },
            "required": ["change_type", "affected_items", "reason"],
        },
        tool_generate_ecn,
    ),
    # --- NEW: PCB Gap Tools ---
    "parse_gerber": (
        "解析Gerber PCB制板文件，提取层信息、钻孔数据。输入: directory_path(Gerber文件目录)",
        {
            "type": "object",
            "properties": {
                "directory_path": {"type": "string", "description": "Gerber文件所在目录路径"},
            },
            "required": ["directory_path"],
        },
        tool_parse_gerber,
    ),
    "prepare_image_for_vision": (
        "将PCB/原理图/波形图预处理后送Vision API分析。输入: file_path, analysis_type(pcb_review|schematic|waveform)",
        {
            "type": "object",
            "properties": {
                "file_path": {"type": "string", "description": "图片文件路径"},
                "analysis_type": {"type": "string", "enum": ["pcb_review", "schematic", "waveform"], "description": "分析类型"},
            },
            "required": ["file_path"],
        },
        tool_prepare_image_for_vision,
    ),
    # --- NEW: Test Gap Tools ---
    "generate_5w2h": (
        "生成5W2H不良分析报告草稿(含鱼骨图框架)。输入: phenomenon, location, quantity",
        {
            "type": "object",
            "properties": {
                "phenomenon": {"type": "string", "description": "不良现象描述"},
                "location": {"type": "string", "description": "发现位置/工位"},
                "quantity": {"type": "string", "description": "不良数量或比例"},
                "who": {"type": "string", "description": "涉及人员/工序"},
                "when": {"type": "string", "description": "发生时间/频率"},
            },
            "required": ["phenomenon"],
        },
        tool_generate_5w2h,
    ),
    "judge_pass_fail": (
        "自动判读测试数据Pass/Fail/Borderline(含裕量分析)。输入: test_items[{name, measured, unit, spec_min, spec_max}]",
        {
            "type": "object",
            "properties": {
                "test_items": {
                    "type": "array",
                    "description": "测试项列表",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "measured": {"type": "number"},
                            "unit": {"type": "string"},
                            "spec_min": {"type": "number"},
                            "spec_max": {"type": "number"},
                            "spec_typical": {"type": "number"},
                        },
                        "required": ["name", "measured", "spec_min", "spec_max"],
                    },
                },
            },
            "required": ["test_items"],
        },
        tool_judge_pass_fail,
    ),
    "analyze_waveform": (
        "分析开关/纹波/瞬态波形，检测异常并给出诊断建议。输入: waveform_type, measurements, image_path(可选)",
        {
            "type": "object",
            "properties": {
                "waveform_type": {"type": "string", "enum": ["switching", "ripple", "transient", "startup", "unknown"]},
                "measurements": {"type": "object", "description": "测量数据: frequency_khz, duty_cycle_percent, vds_max_v, ripple_amplitude_mv 等"},
                "image_path": {"type": "string", "description": "波形截图路径(可选, 用于Vision分析)"},
            },
            "required": ["waveform_type"],
        },
        tool_analyze_waveform,
    ),
    # --- NEW: Knowledge Gap Tool ---
    "web_search": (
        "电子工程主题联网搜索策略(数据手册/标准/价格)。输入: query, search_type(datasheet|standard|price|general)",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜索查询"},
                "search_type": {"type": "string", "enum": ["datasheet", "standard", "price", "general"], "description": "搜索类型"},
            },
            "required": ["query"],
        },
        tool_web_search,
    ),
}


def register_real_tools(registry, tool_names: list = None):
    """
    Register real tools into an agent's ToolRegistry.
    If tool_names is None, register all tools.
    """
    for name, (desc, schema, executor) in ALL_REAL_TOOLS.items():
        if tool_names is None or name in tool_names:
            registry.register(name=name, description=desc, input_schema=schema, executor=executor)
    return registry
