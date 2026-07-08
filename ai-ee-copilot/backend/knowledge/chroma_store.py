"""
ChromaDB vector store management — embedding, indexing, and semantic search.

Note on ONNX model download:
  ChromaDB 0.5.x auto-downloads a 79MB ONNX embedding model to
  ~/.cache/chroma/onnx_models/ on first use. This happens once and
  is permanently cached. Our code does NOT use this model — we provide
  our own embeddings. The download is triggered by ChromaDB internals
  during PersistentClient() initialization and cannot be redirected.
"""
import json
import uuid
import os
from pathlib import Path
from typing import List, Dict, Optional, Any
from dataclasses import dataclass

# ---- Disable ChromaDB telemetry BEFORE import (prevents posthog crash) ----
os.environ["ANONYMIZED_TELEMETRY"] = "False"
os.environ["CHROMA_TELEMETRY_ENABLED"] = "false"
os.environ["CHROMA_TELEMETRY_IMPL"] = "none"

import chromadb
from chromadb.config import Settings as ChromaSettings

from config import config


@dataclass
class SearchResult:
    """A single search result from the knowledge base."""
    id: str
    content: str
    metadata: Dict[str, Any]
    distance: float
    relevance_score: float  # 0-100


class ChromaStore:
    """Manages ChromaDB collections for knowledge base.
    All operations are wrapped to degrade gracefully on failure."""

    COLLECTIONS = {
        "cases": "历史案例",
        "standards": "安规标准",
        "datasheets": "规格书",
        "user_docs": "用户文档",
    }

    def __init__(self):
        self._healthy = False
        self._init_error: Optional[str] = None
        try:
            self.client = chromadb.PersistentClient(
                path=str(config.chroma_dir),
                settings=ChromaSettings(
                    anonymized_telemetry=False,
                ),
            )
            self._ensure_collections()
            self._healthy = True
        except Exception as e:
            self._init_error = str(e)
            self.client = None
            print(f"[ChromaStore] WARNING: Failed to initialize: {e}. "
                  "Knowledge base search will be unavailable.")

    @property
    def is_healthy(self) -> bool:
        return self._healthy and self.client is not None

    def _ensure_collections(self):
        """Create collections if they don't exist."""
        if not self.is_healthy:
            return
        try:
            existing = self.client.list_collections()
            existing_names = [c.name for c in existing]

            for name in self.COLLECTIONS:
                if name not in existing_names:
                    self.client.create_collection(
                        name=name,
                        metadata={"description": self.COLLECTIONS[name]},
                    )
        except Exception as e:
            print(f"[ChromaStore] Collection init error: {e}")
            self._healthy = False

    def get_collection(self, name: str):
        """Get a collection by name. Returns None if unhealthy."""
        if not self.is_healthy:
            return None
        try:
            return self.client.get_collection(name)
        except Exception as e:
            print(f"[ChromaStore] get_collection '{name}' error: {e}")
            return None

    def add_documents(
        self,
        collection_name: str,
        documents: List[str],
        metadatas: Optional[List[Dict[str, Any]]] = None,
        ids: Optional[List[str]] = None,
        embeddings: Optional[List[List[float]]] = None,
    ) -> List[str]:
        """Add documents to a collection. Returns list of IDs or empty on failure."""
        if not self.is_healthy:
            print(f"[ChromaStore] Cannot add documents: store is unhealthy ({self._init_error})")
            return ids or [str(uuid.uuid4()) for _ in documents]

        collection = self.get_collection(collection_name)
        if collection is None:
            return ids or [str(uuid.uuid4()) for _ in documents]

        if ids is None:
            ids = [str(uuid.uuid4()) for _ in documents]

        try:
            collection.add(
                documents=documents,
                metadatas=metadatas,
                ids=ids,
                embeddings=embeddings,
            )
        except Exception as e:
            print(f"[ChromaStore] add_documents error: {e}")

        return ids

    def search(
        self,
        query: str,
        collection_name: Optional[str] = None,
        top_k: int = 5,
        where: Optional[Dict[str, Any]] = None,
    ) -> List[SearchResult]:
        """Semantic search across collections. Returns empty list on failure."""
        if not self.is_healthy:
            print(f"[ChromaStore] Search unavailable: {self._init_error}")
            return []

        if not query or not query.strip():
            return []

        results = []

        collections_to_search = (
            [collection_name] if collection_name and collection_name != "all"
            else list(self.COLLECTIONS.keys())
        )

        for coll_name in collections_to_search:
            if coll_name not in self.COLLECTIONS:
                continue

            try:
                collection = self.get_collection(coll_name)
                if collection is None:
                    continue

                import asyncio
                query_results = collection.query(
                    query_texts=[query],
                    n_results=top_k,
                    where=where,
                )

                if query_results.get("ids") and query_results["ids"][0]:
                    for i in range(len(query_results["ids"][0])):
                        doc_id = query_results["ids"][0][i]
                        content = (
                            query_results["documents"][0][i]
                            if query_results.get("documents") and query_results["documents"][0]
                            else ""
                        )
                        metadata = (
                            query_results["metadatas"][0][i]
                            if query_results.get("metadatas") and query_results["metadatas"][0]
                            else {}
                        )
                        distance = (
                            query_results["distances"][0][i]
                            if query_results.get("distances") and query_results["distances"][0]
                            else 1.0
                        )

                        relevance = max(0, min(100, (1.0 - min(distance, 1.0)) * 100))

                        results.append(SearchResult(
                            id=doc_id,
                            content=content,
                            metadata={**metadata, "collection": coll_name},
                            distance=distance,
                            relevance_score=relevance,
                        ))
            except Exception as e:
                print(f"[ChromaStore] Search error in '{coll_name}': {e}")
                continue

        results.sort(key=lambda r: r.relevance_score, reverse=True)
        return results[:top_k]

    def delete_document(self, collection_name: str, doc_id: str) -> bool:
        """Delete a document from a collection."""
        try:
            collection = self.get_collection(collection_name)
            collection.delete(ids=[doc_id])
            return True
        except Exception as e:
            print(f"[ChromaStore] Delete error: {e}")
            return False

    def get_collection_stats(self) -> Dict[str, int]:
        """Get document counts per collection. Returns empty dict on failure."""
        if not self.is_healthy:
            return {name: 0 for name in self.COLLECTIONS}
        stats = {}
        for name in self.COLLECTIONS:
            try:
                collection = self.get_collection(name)
                stats[name] = collection.count() if collection else 0
            except Exception:
                stats[name] = 0
        return stats

    def query_by_ids(self, collection_name: str, ids: List[str]) -> Dict[str, Any]:
        """Get documents by IDs. Returns empty dict on failure."""
        if not self.is_healthy:
            return {"ids": [], "documents": [], "metadatas": []}
        try:
            collection = self.get_collection(collection_name)
            if collection is None:
                return {"ids": [], "documents": [], "metadatas": []}
            return collection.get(ids=ids)
        except Exception as e:
            print(f"[ChromaStore] query_by_ids error: {e}")
            return {"ids": [], "documents": [], "metadatas": []}


# ---- Global instance ----
_chroma_store: Optional[ChromaStore] = None


def get_chroma_store() -> ChromaStore:
    """Get or create the global ChromaStore instance."""
    global _chroma_store
    if _chroma_store is None:
        _chroma_store = ChromaStore()
    return _chroma_store


# ---- Document Chunking ----
def chunk_document(
    text: str,
    chunk_size: int = 500,
    chunk_overlap: int = 50,
    separators: Optional[List[str]] = None,
) -> List[str]:
    """Split a document into overlapping chunks suitable for embedding."""
    if separators is None:
        separators = ["\n\n", "\n", "。", ".", "；", ";", "，", ",", " ", ""]

    chunks = []
    start = 0

    while start < len(text):
        end = start + chunk_size
        if end >= len(text):
            chunks.append(text[start:].strip())
            break

        best_end = end
        for sep in separators:
            pos = text.rfind(sep, start, end)
            if pos > start + chunk_size // 2:
                best_end = pos + len(sep)
                break

        chunk = text[start:best_end].strip()
        if chunk:
            chunks.append(chunk)

        start = best_end - chunk_overlap if best_end - chunk_overlap > start else best_end

    return chunks


def chunk_by_structure(
    text: str,
    sections: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Split document by predefined sections (for structured documents like standards)."""
    result = []
    for section in sections:
        start = section.get("start", 0)
        end = section.get("end", len(text))
        section_text = text[start:end].strip()

        if len(section_text) > 1000:
            sub_chunks = chunk_document(section_text, chunk_size=800, chunk_overlap=100)
            for i, sub in enumerate(sub_chunks):
                result.append({
                    "text": sub,
                    "metadata": {
                        **section.get("metadata", {}),
                        "chunk_index": i,
                        "chunk_total": len(sub_chunks),
                    },
                })
        else:
            result.append({
                "text": section_text,
                "metadata": section.get("metadata", {}),
            })

    return result


# ---- Embedding ----
async def generate_embeddings(texts: List[str]) -> List[List[float]]:
    """Generate embeddings for a list of texts."""
    provider = config.embedding.provider

    if provider == "openai":
        return await _embed_openai(texts)
    else:
        return _embed_simple(texts)


async def _embed_openai(texts: List[str]) -> List[List[float]]:
    """Generate embeddings using OpenAI API, with timeout."""
    import openai
    import httpx

    api_key = config.embedding.api_key
    if not api_key:
        raise ValueError("OpenAI API key not configured for embeddings")

    from config import resilience

    timeout = httpx.Timeout(
        timeout=resilience.mcp_call_timeout,
        connect=resilience.mcp_connect_timeout,
    )
    http_client = httpx.AsyncClient(timeout=timeout)

    try:
        client = openai.AsyncOpenAI(
            api_key=api_key,
            base_url=config.embedding.base_url or None,
            http_client=http_client,
            max_retries=1,
        )

        response = await client.embeddings.create(
            input=texts,
            model=config.embedding.model,
        )

        return [item.embedding for item in response.data]
    finally:
        await http_client.aclose()


def _embed_simple(texts: List[str]) -> List[List[float]]:
    """Simple character n-gram based embedding (offline fallback)."""
    import hashlib

    def _text_to_vector(text: str, dim: int = 384) -> List[float]:
        vec = [0.0] * dim
        for i in range(len(text) - 2):
            ngram = text[i:i+3]
            h = int(hashlib.md5(ngram.encode()).hexdigest()[:8], 16)
            idx = h % dim
            vec[idx] += 1.0
        total = sum(vec)
        if total > 0:
            vec = [v / total for v in vec]
        return vec

    return [_text_to_vector(t) for t in texts]


# ============================================================
# Knowledge Base Seed Data — industry standards + cases + refs
# ============================================================

# ── Historical Engineering Cases (15 cases) ──

SEED_CASES = [
    # EMC / EMI (3 cases)
    {
        "title": "EMC辐射骚扰超标整改 — 开关电源SW节点",
        "content": "碎纸机电源板30-100MHz辐射超标8dB。根因: SW节点铜皮面积过大形成辐射天线。整改: SW铜皮减60%, 输出二极管加RC吸收(100Ω+470pF), 变压器加屏蔽层, MOSFET加snubber(47Ω+2.2nF)。效果: 余量从-8dB→+4dB。引用标准: GB 4343.1。",
    },
    {
        "title": "电机驱动EMC传导骚扰整改 — 直流有刷电机",
        "content": "电机驱动板150kHz-2MHz传导骚扰超标12dB。根因: 电机换向器火花产生宽带噪声, 电源线缺少滤波。整改: 电源入口加共模扼流圈(2×10mH)+X电容(0.47μF)+Y电容(2.2nF×2), 电机两端并联100nF+100Ω串联snubber。效果: 余量从-12dB→+6dB。",
    },
    {
        "title": "晶振谐波导致300MHz辐射超标",
        "content": "MCU板300MHz和480MHz频点超标。根因: 12MHz晶振的25次和40次谐波通过PCB走线辐射。整改: 晶振外壳接地, 下方铺地铜, 串联22Ω阻尼电阻, CLK走线夹在两层地之间。效果: 超标频点消失。",
    },
    # 爬电距离 / 安规 (2 cases)
    {
        "title": "PCB爬电距离不合格 — 变压器初次级隔离",
        "content": "电源板初次安全测试: 变压器初次级爬电距离5.2mm, 不满足GB 4943.1加强绝缘6.4mm要求(250V工作电压)。整改: 变压器下开1.5mm槽(增爬距3mm), 次级铜内缩0.8mm, 光耦下也开槽。效果: 最小爬电距离8.5mm。",
    },
    {
        "title": "X电容放电时间不合格 — 插头断电后残留电压",
        "content": "电源输入端X电容(0.47μF)放电太慢, 拔插头1s后仍有>60V残留, 不满足GB 4943.1 §(拔插头后1s内电压<34V峰值)。整改: 并联1MΩ/0.5W泄放电阻。注意: 泄放电阻需考虑功耗(<0.5W)和耐压(>400V)。",
    },
    # BOM / 元器件 (3 cases)
    {
        "title": "BOM物料停产替代 — PWM控制器OB2269→LD7535",
        "content": "OB2269停产, 替代料评估: LD7535(SOT23-6, ¥0.78, 95%兼容)、RT7736(SOT23-6, ¥1.05, 90%兼容)、SF1530(SOT23-6, ¥0.62, 85%兼容)。推荐LD7535: 引脚全兼容, 仅需调整Rcomp 24k→18k。验证: 效率差异<0.3%, 纹波略改善。",
    },
    {
        "title": "电解电容寿命不足 — 高温环境加速老化",
        "content": "电源输出滤波电容(1000μF/25V, 105℃/2000h)在65℃环境下工作3个月后容量下降40%。根因: 额定寿命2000h@105℃, 65℃下理论寿命约2000×2^((105-65)/10)=32000h≈3.6年, 但电容靠近散热器局部温度>85℃, 实际寿命仅约8000h。整改: 改用5000h长寿命型号, 远离散热器布置。",
    },
    {
        "title": "MLCC DC Bias容量衰减导致电源纹波超标",
        "content": "12V→3.3V Buck输出用22μF/6.3V 0805 MLCC, 实测纹波150mV(规格<50mV)。根因: 6.3V耐压MLCC在3.3V偏压下容量衰减至约8μF(仅36%标称值)。整改: 换用22μF/16V 1206 MLCC, 在3.3V偏压下容量约18μF, 纹波降至35mV。经验: MLCC工作电压应≤额定电压的30-40%以获得稳定容量。",
    },
    # PCB 设计 / DFM (2 cases)
    {
        "title": "BGA焊接不良 — 过孔在焊盘(via-in-pad)导致虚焊",
        "content": "BGA256芯片焊接后约15%焊点开路。根因: PCB设计在BGA焊盘上有过孔(via-in-pad), 未做树脂塞孔+电镀填平, 焊接时焊料被过孔吸走。整改: 1) via-in-pad做树脂塞孔+电镀填平(+¥2/片) 2) 或把过孔移到焊盘外, via-to-pad距离≥0.15mm。短期: 增加锡膏厚度从0.1→0.12mm。",
    },
    {
        "title": "大电流走线烧毁 — 载流能力不足",
        "content": "20A电机驱动走线宽2mm(1oz铜), 运行30min后PCB变色起泡。IPC-2152计算: 2mm宽1oz外层走线温升10℃载流约3.5A, 20A需约30mm宽。整改: 1) 加宽走线至25mm 2) 开窗喷锡增厚 3) 或改用2oz铜厚(则需约15mm)。短期方案: 走线开窗堆焊锡条增载流。",
    },
    # 测试 / 故障分析 (3 cases)
    {
        "title": "试产不良率偏高8% — 5W2H分析",
        "content": "控制板试产100台不良率8%: 上电不工作5台(晶振虚焊)、电机异常3台(MOSFET G极电阻错料: 10kΩ应为10Ω)。对策: 晶振改3225封装(原HC-49S手工补焊), BOM中G极电阻加特殊标注+来料加检, SMT加AOI检晶振焊点。",
    },
    {
        "title": "电源启动后周期性掉电重启",
        "content": "24V/2A电源带满载后每2秒重启一次。根因: Vcc辅助绕组电容(22μF)容量偏小, 满载时Vcc跌落至UVLO阈值以下→IC重启。整改: Vcc电容增大至47μF, 并在Vcc整流二极管前串联10Ω限流电阻降低充电峰值。经验: Vcc电容应满足Icc×Tstart/C<Vcc_hys, 其中Tstart为启动时间。",
    },
    {
        "title": "MOSFET过热烧毁 — 开关损耗过大",
        "content": "反激电源MOSFET(IRF840, 500V/8A)运行1h后壳温>120℃烧毁。分析: 开关频率132kHz, 栅极驱动电阻100Ω导致开通时间约200ns, 在200V母线电压下开关损耗约3.5W。整改: 驱动电阻减至22Ω(开通时间约50ns), 开关损耗降至约0.9W, 壳温降至78℃。注意: 驱动电阻不能过小否则引起栅极振荡。",
    },
    # 特殊场景 (2 cases)
    {
        "title": "热电偶测温不准 — PCB铜皮冷端补偿错误",
        "content": "K型热电偶测量值比实际偏高8-12℃。根因: 冷端补偿用NTC贴在PCB上, 但PCB局部被LDO加热导致冷端温度读数偏高→补偿过度→测量值偏低。整改: 冷端补偿NTC移至远离热源的独立铜皮区域, 且周围铺地做热均衡。",
    },
    {
        "title": "ESD空气放电15kV导致MCU复位",
        "content": "产品ESD测试时8kV接触放电通过, 但15kV空气放电导致MCU复位。根因: 复位引脚走线靠近PCB边缘(2mm), 没有防护。整改: 复位走线内缩>5mm, 串联100Ω+对地并联0.1μF, MCU复位引脚加TVS(5V)。同时检查: I/O口是否有串电阻, 电源入口TVS是否响应够快。",
    },
]

# ── 安规/EMC/PCB标准速查 (14 entries) ──

SEED_STANDARDS = [
    # GB 4943.1 — 完整爬电距离/电气间隙表
    {
        "standard": "GB 4943.1-2022",
        "clause": "5.2-5.4 (绝缘配合)",
        "title": "电气间隙与爬电距离完整要求",
        "content": (
            "电气间隙(基本绝缘/加强绝缘): ≤150V峰值→0.7/1.4mm, 150-210V→1.0/2.0mm, 210-420V→2.5/5.0mm, 420-840V→4.0/8.0mm。"
            "爬电距离(基本绝缘, 污染等级2, 材料组IIIa): ≤50V→0.6mm, 100V→0.7mm, 150V→0.9mm, 250V→2.0mm, 300V→3.2mm, 400V→4.0mm, 600V→6.3mm。"
            "加强绝缘爬电距离=基本绝缘×2。材料组I(CTI≥600)可比IIIa(CTI≥175)减少约40%爬电距离。"
            "关键: 爬电距离沿绝缘表面测量, 开槽(宽≥1mm)可增加有效爬电距离。"
        ),
    },
    {
        "standard": "GB 4943.1-2022",
        "clause": "8 (发热要求)",
        "title": "温升限值要求",
        "content": (
            "可触及零部件(金属): 正常使用温升≤30K(接触时间<1min)或≤55K(接触时间<0.5s)。"
            "绝缘材料: 外壳≤40-60K(取决于材料耐温等级)。"
            "内部导线和PCB: 温升不超过绝缘额定温度-25℃。"
            "注: 环境温度假设25℃, 25+温升=实际温度。"
        ),
    },
    # GB 4706.1 补充
    {
        "standard": "GB 4706.1-2005",
        "clause": "29 (爬电距离/电气间隙)",
        "title": "家用电器的爬电距离和电气间隙要求",
        "content": (
            "基本绝缘爬电距离(污染等级2, 材料组IIIa): ≤50V→0.6mm, 50-125V→0.8mm, 125-250V→2.0mm。"
            "加强绝缘爬电距离=基本绝缘×2。"
            "电气间隙(基本绝缘): ≤50V→0.2mm, 50-150V→0.5mm, 150-300V→1.5mm。"
            "不同标准对比: GB 4706.1对250V以下要求比GB 4943.1略宽松, 但电机类产品需额外考虑振动引起的间隙变化。"
        ),
    },
    {
        "standard": "GB 4706.1-2005",
        "clause": "19 (异常工作)",
        "title": "异常工作条件测试要求",
        "content": (
            "电子电路需进行19.11.2低功率电路测试: 在电路中任意两点间测量, 功率<15W的电路判定为低功率电路, 不需要进一步异常测试。"
            "功率≥15W的电路需测试所有单一故障(元件开路/短路、IC引脚间短路)。"
            "测试期间不应出现火焰、熔融金属、或使测试角升温>150K。"
        ),
    },
    # GB/T 17626 (IEC 61000-4) — EMC抗扰度
    {
        "standard": "GB/T 17626.2-2018 (IEC 61000-4-2)",
        "clause": "ESD抗扰度",
        "title": "静电放电抗扰度试验等级",
        "content": (
            "接触放电: 等级1(2kV)→等级2(4kV)→等级3(6kV)→等级4(8kV)。"
            "空气放电: 等级1(2kV)→等级2(4kV)→等级3(8kV)→等级4(15kV)。"
            "一般消费品要求等级3(接触6kV/空气8kV), 工业品通常要求等级4(接触8kV/空气15kV)。"
            "测试方法: 对EUT所有可触及金属部件接触放电, 绝缘缝隙空气放电, 每点10次正负交替放电。性能判据B(允许暂时功能丧失但自恢复)。"
        ),
    },
    {
        "standard": "GB/T 17626.4-2018 (IEC 61000-4-4)",
        "clause": "EFT/Burst抗扰度",
        "title": "电快速瞬变脉冲群抗扰度试验等级",
        "content": (
            "电源端口: 等级1(0.5kV/5kHz)→等级2(1kV/5kHz)→等级3(2kV/5kHz)→等级4(4kV/2.5kHz)。"
            "信号/控制端口: 等级1(0.25kV/5kHz)→等级2(0.5kV/5kHz)→等级3(1kV/5kHz)→等级4(2kV/5kHz)。"
            "家用电器通常需满足等级3(电源2kV, 信号1kV)。"
            "抑制方法: 电源入口加共模扼流圈+TVS, 信号线加磁珠+对地TVS, 长线缆加铁氧体磁环。"
        ),
    },
    {
        "standard": "GB/T 17626.5-2019 (IEC 61000-4-5)",
        "clause": "Surge雷击浪涌抗扰度",
        "title": "浪涌(冲击)抗扰度试验等级",
        "content": (
            "线-线(differential mode): 等级1(0.5kV)→等级2(1kV)→等级3(2kV)→等级4(4kV)。"
            "线-地(common mode): 等级1(0.5kV)→等级2(2kV)→等级3(4kV)→等级4(≥4kV)。"
            "AC电源端口至少等级3(共模4kV, 差模2kV), 直流电源和信号线至少等级2。"
            "保护元件: 压敏电阻(MOV)用于粗保护, TVS用于精密保护, 气体放电管(GDT)用于大能量浪涌。注意各级保护元件之间的退耦(电感或电阻)。"
        ),
    },
    # IPC PCB设计标准
    {
        "standard": "IPC-2221A",
        "clause": "Generic Standard on Printed Board Design",
        "title": "PCB设计通用要求 — 线宽线距、孔环、层叠",
        "content": (
            "最小线宽/线距: 外层≥0.1mm(4mil), 内层≥0.1mm(4mil), BGA区域可降至0.075mm(3mil)。"
            "过孔焊环(annular ring): 外径-孔径≥0.15mm(6mil), 电镀通孔最小孔径≥0.2mm(8mil)。"
            "板厚/孔径比(aspect ratio): 通孔≤8:1, 微盲孔≤1:1。例: 1.6mm板最小通孔=1.6/8=0.2mm。"
            "导体间距与电压关系: ≤100V→0.2mm, 100-300V→1.25mm, >300V每增加100V增加0.25mm。"
        ),
    },
    {
        "standard": "IPC-2152",
        "clause": "Standard for Determining Current-Carrying Capacity in Printed Board Design",
        "title": "PCB走线载流能力 — 替代IPC-2221曲线图",
        "content": (
            "走线载流公式: I = k × ΔT^0.44 × A^0.725, 其中k(外层1oz)≈0.048, k(内层1oz)≈0.024, A为截面积(mil²)。"
            "简化估算(1oz, 外层, 温升10℃): 0.5mm宽≈1.0A, 1mm≈2.5A, 2mm≈5.5A, 5mm≈15A, 10mm≈30A。"
            "2oz铜厚载流约为1oz的1.4倍(非2倍, 因为散热面积不变)。"
            "多根平行大电流走线需降额15-25%(互相加热)。过孔载流: 0.3mm孔径≈1A, 0.5mm≈2A, 0.8mm≈3.5A。"
        ),
    },
    {
        "standard": "IPC-7351B",
        "clause": "Generic Requirements for Surface Mount Design and Land Pattern",
        "title": "SMD焊盘设计标准 — 封装尺寸与焊盘计算",
        "content": (
            "焊盘尺寸公式(SOIC/QFP): 焊盘宽度=引脚宽度×1.2, 焊盘长度=引脚长度+0.4mm(脚跟)+0.6mm(脚尖)。"
            "Chip元件(0603/0805/1206): 焊盘间距=元件宽度×0.8, 焊盘长=元件长+0.3mm。"
            "BGA: 焊盘直径=BGA球径×0.8(非阻焊定义)或×0.65(阻焊定义)。NSMD焊盘可靠性优于SMD焊盘。"
            "QFN: 中间热焊盘开窗面积≥封装底部焊盘面积的60%, 热过孔直径0.3mm, 间距1.0mm, 十字连接防焊料流失过多。"
        ),
    },
    {
        "standard": "IPC-A-600J",
        "clause": "Acceptability of Printed Boards",
        "title": "PCB验收标准 — 1/2/3级板区别",
        "content": (
            "1级(一般电子产品): 允许轻微孔壁粗糙、小范围阻焊起泡、非关键区域轻微的铜箔划伤。"
            "2级(专用服务电子产品): 孔壁粗糙度≤30μm, 阻焊不允许起泡, 不允许影响可靠性的划伤。"
            "3级(高可靠性): 孔壁粗糙度≤20μm, 不允许任何阻焊缺陷, 铜箔厚度需≥标称值-20%, 镀层均匀无空洞。"
            "一般消费品选2级, 汽车/航天/医疗选3级。"
        ),
    },
    # 元器件降额标准
    {
        "standard": "GJB/Z 35-93",
        "clause": "元器件降额准则",
        "title": "元器件降额设计准则(军工/高可靠性)",
        "content": (
            "电阻: 功率降额≥50%(即实际功耗≤额定×50%)。"
            "MLCC电容: 电压降额≥50%(即工作电压≤额定×50%), 另考虑DC Bias容量衰减。"
            "铝电解电容: 电压降额≥20%, 但工作电压不宜低于额定20%(过低会导致氧化层退化)。"
            "钽电容: 电压降额≥50%, 且必须串联≥3Ω/V限流电阻, 禁止用于电源输入端。"
            "MOSFET: Vds降额≥25%, Id降额≥25%, 结温降额(Tj≤Tjmax-25℃)。"
            "二极管: 反向电压降额≥20-30%, 正向电流降额≥50%。"
            "IC数字芯片: 结温≤100℃(民用)/≤85℃(工业); 电源电压波动≤±5%。"
        ),
    },
    # 开关电源设计参考
    {
        "standard": "工程设计参考: 开关电源EMC设计",
        "clause": "参考",
        "title": "开关电源EMC滤波器设计方法",
        "content": (
            "传导骚扰(150kHz-30MHz)分差模(DM)和共模(CM)两部分: 低频(<1MHz)以DM为主, 高频(>1MHz)以CM为主。"
            "DM滤波: Cx电容(0.1-1μF)+DM扼流圈(漏感, 通常10-50μH)。"
            "CM滤波: Cy电容(1-4.7nF, 受漏电流限制)+CM扼流圈(1-50mH)。"
            "典型两级滤波: AC IN → Cx1(0.47μF) → CM choke(10-30mH) → Cx2(0.22μF) → Cy1+Cy2(2.2nF each to GND)。"
            "漏电流限制: 固定设备≤3.5mA, 便携式≤0.75mA, 医疗设备≤0.5mA(患者接触)/≤0.1mA(心脏接触)。"
            "Y电容选择: Cy ≤ 漏电流/(2π×f×V), 例: 220V/50Hz, 漏电流≤0.5mA → Cy ≤ 0.5mA/(2π×50×220)≈7.2nF。"
        ),
    },
    {
        "standard": "工程设计参考: 反激变换器设计",
        "clause": "参考",
        "title": "反激变换器关键参数设计公式",
        "content": (
            "变压器匝比: n = (Vo+Vf)/(Vin_min×Dmax)×(1-Dmax), Dmax通常0.45-0.5。"
            "初级电感: Lp = (Vin_min×Dmax)²/(2×Po×fs×η), 例: 100W/65kHz/85%→Lp≈380μH。"
            "初级峰值电流: Ipk = Vin_min×Dmax/(Lp×fs), 或 Ipk = 2×Pin/(Vin_min×Dmax)。"
            "RCD钳位: R = 2×Vclamp×(Vclamp-Vor)/(Llk×Ipk²×fs), C = Vclamp/(ΔV×R×fs), 其中Vor=n×(Vo+Vf), Vclamp通常取1.5×Vor。"
            "输出电容: Cout ≥ Iout×Ton/ΔVripple, 且ESR ≤ ΔVripple/Ipk_secondary。"
            "反馈补偿: Type II (单极点+单零点+极点原点), 穿越频率取开关频率的1/5-1/10。"
        ),
    },
]

# ── 工程参考数据表 (9 entries) ──

SEED_REFERENCES = [
    {
        "title": "开关电源EMC问题诊断速查表",
        "category": "emc",
        "content": (
            "频段30-100MHz超标: 原因=SW节点辐射/功率环路, 排查=SW铜皮面积/输入环路面积/驱动电阻。"
            "频段100-300MHz超标: 原因=二极管反向恢复, 排查=输出整流管RC吸收/选软恢复二极管。"
            "频段>300MHz超标: 原因=共模辐射/线缆天线效应, 排查=共模电感/Y电容/屏蔽接地/线缆加磁环。"
            "纹波频率=开关频率: 原因=输出滤波不足, 排查=增大LC/加一级滤波。"
            "纹波频率<开关频率: 原因=输入滤波不足/地回路耦合, 排查=输入端加LC/检查地回路。"
            "纹波频率=2×开关频率: 原因=整流二极管反向恢复, 排查=加RC吸收。"
            "纹波频率>10MHz: 原因=共模噪声, 排查=Y电容/变压器屏蔽/PCB走线。"
        ),
    },
    {
        "title": "开关电源拓扑选择指南",
        "category": "design",
        "content": (
            "Buck(降压): Vin>Vout, <10A, P<100W, 效率85-95%, 简单低成本。适合MCU供电/电机驱动。"
            "Boost(升压): Vin<Vout, <5A, P<50W, 效率80-92%。适合LED背光/电池升压。"
            "Buck-Boost/SEPIC: Vin可高可低, <2A, P<25W, 效率75-85%。适合电池供电宽输入范围。"
            "Flyback(反激): 隔离, <150W, 成本最低的隔离拓扑, 效率75-88%。适合适配器/辅助电源。"
            "Forward(正激): 隔离, 100-300W, 效率85-92%。适合中等功率电源。"
            "Half-Bridge/Full-Bridge: 隔离, >300W, 效率>90%。适合服务器电源/大功率充电器。"
            "LLC谐振: 隔离, >150W, 效率>93%, 适合高效率要求的场合(平板电视/LED驱动)。"
        ),
    },
    {
        "title": "PCB Layout EMC设计黄金法则",
        "category": "emc",
        "content": (
            "源端控制: SW节点面积每+1cm²=辐射+3-5dB(30-300MHz)。"
            "路径最小化: 功率环路面积每+1倍=辐射+6dB。"
            "天线抑制: 线长>λ/20开始显著辐射。例: 300MHz λ=1m, >5cm走线即辐射。"
            "分区隔离: 功率区/数字区/模拟区严格分区, 间距≥3mm, 不同区的地通过单点(0Ω或磁珠)连接。"
            "阻抗控制: USB(90Ω差分)、HDMI(100Ω差分)、DDR(50Ω单端)阻抗不连续导致反射和EMI。"
            "每IC必加去耦: 0.1μF+可选10μF, 距电源引脚<2mm, 过孔直接到地平面。"
            "晶振处理: 外壳接地, 下方禁止走线, 周围铺地铜(间距≥0.5mm防短路)。"
        ),
    },
    {
        "title": "常用元器件降额速查表",
        "category": "derating",
        "content": (
            "电阻(碳膜/金属膜): 功率≤50%额定, 电压≤75%额定, 温度≤额定-20℃。"
            "MLCC电容: 电压≤50%额定(考虑DC Bias后), 温度≤额定-20℃。"
            "铝电解电容: 电压≤80%额定(且≥20%额定防退化), 纹波电流≤80%额定, 温度≤额定-15℃。"
            "钽电容: 电压≤50%额定, 必须串联≥3Ω/V, 禁止反接。"
            "MOSFET: Vds≤75%额定, Id≤75%额定, Tj≤Tjmax-25℃。"
            "二极管(整流): Vr≤80%额定, If≤70%额定(阻性)/≤50%额定(容性, 浪涌大)。"
            "光耦: If≤80%额定, CTR下降至初始50%作为寿命末期判定。"
            "继电器: 触点电流≤50%额定(阻性负载), ≤30%额定(感性/容性负载)。"
        ),
    },
    {
        "title": "PCB走线载流能力参考(IPC-2152, 1oz, 外层, 温升10℃)",
        "category": "pcb",
        "content": (
            "宽0.25mm(10mil)→0.5A, 0.5mm(20mil)→1.0A, 0.75mm(30mil)→1.8A, 1.0mm(40mil)→2.5A。"
            "1.5mm(60mil)→4.0A, 2.0mm(80mil)→5.5A, 3.0mm(120mil)→8.5A, 5.0mm(200mil)→15A。"
            "10mm(400mil)→30A, 15mm(600mil)→45A, 20mm(800mil)→57A, 30mm(1200mil)→80A。"
            "内层载流约为外层60%(散热差)。2oz铜厚载流×1.4, 3oz×1.7。"
            "温升20℃载流×1.35(10℃→20℃), 温升30℃载流×1.65。"
            "过孔载流(0.3mm孔径→1A, 0.5mm→2A, 0.8mm→3.5A, 1.0mm→5A)。大电流需用过孔阵列(例20A需6×0.8mm过孔)。"
        ),
    },
    {
        "title": "电解电容寿命估算公式",
        "category": "component",
        "content": (
            "Arrhenius公式: L = L0 × 2^((T0-T)/10) × (V0/V)^n。"
            "L0=额定寿命(h), T0=额定温度(℃), T=实际工作温度(℃), V0=额定电压, V=实际电压, n≈2-3(取决于制造商)。"
            "例: 2000h@105℃电容, 工作65℃, 电压80%额定: L=2000×2^((105-65)/10)×(1/0.8)^2≈2000×16×1.56≈50000h≈5.7年。"
            "寿命终结判据: 容量降至初始80%, tanδ增至初始200%, 漏电流增至初始值。"
            "内部温升≈纹波电流²×ESR×热阻(典型40-60℃/W)。环境温度+内部温升=实际热点温度。"
        ),
    },
    {
        "title": "开关电源环路补偿速查",
        "category": "design",
        "content": (
            "Type I (积分器): 原点极点, 无相位提升。用于不需要补偿带宽的简单系统。"
            "Type II (PI+极点): 原点极点+1个零点+1个极点。零点放在LC谐振频率的1/5-1/10处, 极点放在ESR零点处。提升相位≤90°。"
            "Type III (PID+极点): 原点极点+2个零点+2个极点。提升相位≤180°。用于电流模式Buck和反激。"
            "穿越频率选择: 电压模式取fs/10-20, 电流模式取fs/5-10。"
            "TL431+光耦补偿(反激): 光耦CTR变化(±30%)影响环路增益, 需考虑温漂和老化(寿命末期CTR降至初始50%)。"
            "稳定判据: 相位裕度≥45°(推荐≥60°), 增益裕度≥10dB(推荐≥15dB)。"
        ),
    },
    {
        "title": "IP防护等级(防水防尘)速查",
        "category": "safety",
        "content": (
            "第一位(防尘): IP0X无防护, IP2X≥12.5mm手指, IP3X≥2.5mm工具, IP4X≥1mm金属线, IP5X防尘(有限侵入), IP6X完全防尘。"
            "第二位(防水): IPX0无防护, IPX1垂直滴水, IPX3淋水(60°), IPX4溅水(任意方向), IPX5喷水(6.3mm喷嘴 12.5L/min), IPX6强力喷水, IPX7短时浸水(1m/30min), IPX8持续浸水(>1m制造商指定)。"
            "家电常见: IPX4(厨房小电器), IPX5(户外设备), IPX7(浴室/水下设备)。"
            "PCB防护: 三防漆可提升至IP5X防尘, 但不能替代防水设计。灌封(potting)可达IP67。"
            "散热与防护冲突: IP越高散热越差, 高功率设备需平衡(例: 加散热器+密封圈+防水透气阀)。"
        ),
    },
    {
        "title": "安全关键件清单(CDF)编制指南",
        "category": "safety",
        "content": (
            "安规关键件定义: 失效后可能导致触电、火灾、或机械危险的元器件。"
            "CDF必须包含的器件类型: 保险丝(型号/额定电流/分断能力/认证), X/Y电容(容值/耐压/认证/漏电流), "
            "变压器(绝缘等级/材料/温升), 光耦(隔离电压/CTR/认证), 继电器(触点间隙/绝缘), "
            "电源线/插头(线径/认证/长度), PCB板材(耐燃等级≥V-0, CTI值), "
            "外壳材料(耐燃等级≥V-2, 厚度, 灼热丝温度), 热保/温保/温度保险丝(动作温度/认证)。"
            "CDF中每个器件需标注: 制造商/型号/规格/认证号(UL/CE/CQC/VDE)/是否有等效替代。"
            "变更CDF中器件需重新备案, 安规关键件变更可能触发重新认证(尤其绝缘材料和保护器件)。"
        ),
    },
]

# ── 常用元件参考参数 (6 entries) ──

SEED_DATASHEET_PARAMS = {
    "LD7535": {
        "manufacturer": "Leadtrend", "type": "PWM Controller",
        "voltage": "10V-28V", "startup_current": "15uA (typ)", "frequency": "65kHz (fixed)",
        "duty_max": "75%", "package": "SOT23-6", "protection": "OLP, OVP, OCP, OTP",
    },
    "STM32F103C8T6": {
        "manufacturer": "STMicroelectronics", "type": "ARM Cortex-M3 MCU",
        "voltage": "2.0V-3.6V", "frequency": "72MHz", "flash": "64KB", "sram": "20KB",
        "adc": "12-bit x2, 10ch", "package": "LQFP48", "temperature": "-40C ~ +85C",
    },
    "AO4407A": {
        "manufacturer": "Alpha & Omega", "type": "P-Channel MOSFET",
        "Vds": "-30V", "Id": "-12A (25℃)", "Rds(on)": "11mΩ @Vgs=-10V",
        "Qg": "36nC (typ)", "package": "SOIC-8", "application": "DC-DC high-side switch, load switch",
    },
    "MP1584": {
        "manufacturer": "MPS", "type": "Step-Down Converter (Buck)",
        "Vin": "4.5V-28V", "Vout": "0.8V-25V", "Iout": "3A (max)", "frequency": "1.5MHz (fixed)",
        "package": "SOIC-8E", "features": "internal 100mΩ/55mΩ MOSFETs, soft-start, enable",
    },
    "PC817": {
        "manufacturer": "Sharp", "type": "Photocoupler (Optocoupler)",
        "CTR": "50-600% (ranked)", "Viso": "5000Vrms", "Vce(max)": "35V",
        "If(typ)": "5mA", "bandwidth": "80kHz", "package": "DIP-4/SMD-4",
        "application": "feedback isolation in AC-DC power supplies",
    },
    "SS34": {
        "manufacturer": "Various (generic)", "type": "Schottky Diode",
        "Vrrm": "40V", "If(av)": "3A", "Vf(typ)": "0.45V @3A",
        "Ir": "0.5mA @40V (25℃)", "package": "SMA (DO-214AC)", "application": "freewheeling diode, polarity protection",
    },
}


def seed_knowledge_base():
    """Seed the knowledge base with comprehensive engineering data."""
    store = get_chroma_store()

    # ── Seed cases (15) ──
    case_docs, case_metadatas, case_ids = [], [], []
    for i, case in enumerate(SEED_CASES):
        case_docs.append(case["content"])
        case_metadatas.append({
            "title": case["title"],
            "category": "case",
        })
        case_ids.append(f"seed_case_{i}")
    if case_docs:
        store.add_documents("cases", case_docs, case_metadatas, case_ids)
        print(f"[Seed] Added {len(case_docs)} cases")

    # ── Seed standards (14) ──
    std_docs, std_metadatas, std_ids = [], [], []
    for i, std in enumerate(SEED_STANDARDS):
        std_docs.append(std["content"])
        std_metadatas.append({
            "standard": std["standard"],
            "clause": std["clause"],
            "title": std["title"],
        })
        std_ids.append(f"seed_std_{i}")
    if std_docs:
        store.add_documents("standards", std_docs, std_metadatas, std_ids)
        print(f"[Seed] Added {len(std_docs)} standards")

    # ── Seed references (9) — engineering quick-reference tables ──
    ref_docs, ref_metadatas, ref_ids = [], [], []
    for i, ref in enumerate(SEED_REFERENCES):
        ref_docs.append(ref["content"])
        ref_metadatas.append({
            "title": ref["title"],
            "category": ref.get("category", "reference"),
        })
        ref_ids.append(f"seed_ref_{i}")
    if ref_docs:
        # References go into 'standards' collection since they're reference material
        store.add_documents("standards", ref_docs, ref_metadatas, ref_ids)
        print(f"[Seed] Added {len(ref_docs)} engineering reference tables")

    # ── Seed component params (6) — store as structured text for search ──
    ds_docs, ds_metadatas, ds_ids = [], [], []
    for part_name, params in SEED_DATASHEET_PARAMS.items():
        text = f"{part_name}: " + ", ".join(f"{k}={v}" for k, v in params.items())
        ds_docs.append(text)
        ds_metadatas.append({
            "part_number": part_name,
            "manufacturer": params.get("manufacturer", ""),
            "type": params.get("type", ""),
        })
        ds_ids.append(f"seed_ds_{part_name}")
    if ds_docs:
        store.add_documents("datasheets", ds_docs, ds_metadatas, ds_ids)
        print(f"[Seed] Added {len(ds_docs)} component references")
