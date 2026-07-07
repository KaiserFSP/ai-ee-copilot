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


# ---- Knowledge Base Seed Data ----
SEED_CASES = [
    {
        "title": "EMC辐射骚扰超标整改案例",
        "content": """## 问题描述
某型号碎纸机电源板在EMC测试中，30MHz-100MHz频段辐射骚扰超标8dB。

## 原因分析
1. 开关电源初级SW节点铜皮面积过大，形成高效辐射天线
2. 输出整流二极管反向恢复产生高频振铃，未加RC吸收电路
3. 变压器初级未加屏蔽层

## 解决方案
1. 将SW节点铜皮面积减少60%，在满足载流前提下最小化
2. 输出整流二极管并联RC吸收(100Ω+470pF)
3. 变压器初级和次级之间增加铜箔屏蔽层接地
4. 在MOSFET D-S间增加RC snubber(47Ω+2.2nF)

## 整改效果
辐射骚扰余量从-8dB提升至+4dB，满足GB 4343.1要求。""",
    },
    {
        "title": "BOM物料停产替代案例",
        "content": """## 问题描述
某型号电源板使用的PWM控制器芯片OB2269停产，需要找兼容替代料。

## 替代方案对比
| 型号 | 制造商 | 封装 | 价格 | 兼容性 | 交期 |
|------|--------|------|------|--------|------|
| OB2269 (原) | On-Bright | SOT23-6 | ¥0.85 | - | 停产 |
| LD7535 | Leadtrend | SOT23-6 | ¥0.78 | 95% | 现货 |
| RT7736 | Richtek | SOT23-6 | ¥1.05 | 90% | 2周 |
| SF1530 | SiFirst | SOT23-6 | ¥0.62 | 85% | 现货 |

## 推荐方案
使用LD7535替代，引脚完全兼容，只需微调补偿网络参数(Rcomp 24k→18k)。

## 验证结果
- 效率测试: 原85.2% -> 新85.0% (差异<0.3%)
- 纹波: 原120mV -> 新115mV (略有改善)
- EMC: 传导骚扰结果相近""",
    },
    {
        "title": "PCB爬电距离不合格整改",
        "content": """## 问题描述
某电源板初次安全测试时，变压器初级-次级之间爬电距离仅5.2mm，不满足GB 4943.1要求的6.4mm(加强绝缘，工作电压250V)。

## 整改措施
1. 变压器下方开槽(宽度1.5mm)，增加爬电距离约3mm
2. 优化走线，变压器次级侧铜皮内缩0.8mm
3. 在光耦下方同样增加开槽，确保初次级隔离

## 验证
整改后最小爬电距离8.5mm，满足加强绝缘6.4mm要求。""",
    },
    {
        "title": "试产不良率偏高5W2H分析",
        "content": """## 问题
某型号控制板首次试产100台，不良率8%，主要表现为上电不工作(5台)和电机驱动异常(3台)。

## 5W2H分析
| 维度 | 内容 |
|------|------|
| What | 上电不工作(5台)、电机不转或抖动(3台) |
| Where | 上电不良发生在功能测试工位；电机异常在带载测试工位 |
| When | 第一次工程试产 |
| Why | 1) MCU晶振虚焊 2) 电机驱动MOSFET G极电阻错料 |
| How | 8/100 = 8%不良率 |

## 永久对策
1. 晶振封装改为3225(原为HC-49S)，减少手工补焊
2. MOSFET栅极电阻BOM中增加特殊标注和来料检验重点
3. SMT后增加AOI检查晶振焊点""",
    },
]

SEED_STANDARDS = [
    {
        "standard": "GB 4343.1-2018",
        "clause": "第4章",
        "title": "家用电器、电动工具和类似器具的电磁兼容要求 发射",
        "content": "家用电器和类似用途器具在0.15MHz-30MHz频段的传导骚扰限值：额定功率≤700W的设备，准峰值限值在0.15-0.5MHz为66-56dBμV(随频率对数递减)，0.5-5MHz为56dBμV，5-30MHz为60dBμV。在30MHz-300MHz频段的辐射骚扰限值：3m法测量，准峰值限值为45-55dBμV/m(随频率递增)。",
    },
    {
        "standard": "GB 4943.1-2022",
        "clause": "第5.4.2条",
        "title": "音视频、信息技术和通信技术设备 安全要求",
        "content": "对于加强绝缘，电气间隙和爬电距离的要求：工作电压峰值≤210V时，电气间隙≥2.0mm(基本绝缘)或≥4.0mm(加强绝缘)；工作电压峰值210-420V时，电气间隙≥2.5mm(基本绝缘)或≥5.0mm(加强绝缘)。爬电距离根据材料组别和污染等级确定。",
    },
    {
        "standard": "GB 4706.1-2005",
        "clause": "第19章",
        "title": "家用和类似用途电器的安全 通用要求",
        "content": "器具在异常工作条件下(如电机堵转、元件开路或短路、定时器停止等)，应能防止产生火灾危险、机械危险或触电危险。电子电路在任何一个元件发生单一故障时，不应导致器具不安全。通过19.11条的低功率电路测试来判定电子电路是否安全。",
    },
]

SEED_DATASHEET_PARAMS = {
    "LD7535": {
        "manufacturer": "Leadtrend",
        "type": "PWM Controller",
        "voltage": "10V-28V",
        "startup_current": "15uA (typ)",
        "frequency": "65kHz (fixed)",
        "duty_max": "75%",
        "package": "SOT23-6",
        "protection": "OLP, OVP, OCP, OTP",
    },
    "STM32F103C8T6": {
        "manufacturer": "STMicroelectronics",
        "type": "ARM Cortex-M3 MCU",
        "voltage": "2.0V-3.6V",
        "frequency": "72MHz",
        "flash": "64KB",
        "sram": "20KB",
        "adc": "12-bit x2, 10ch",
        "package": "LQFP48",
        "temperature": "-40C ~ +85C",
    },
}


def seed_knowledge_base():
    """Seed the knowledge base with initial data."""
    store = get_chroma_store()

    # Seed cases
    case_docs = []
    case_metadatas = []
    case_ids = []
    for i, case in enumerate(SEED_CASES):
        case_docs.append(case["content"])
        case_metadatas.append({
            "title": case["title"],
            "category": "case",
            "date": f"2024-0{(i % 6) + 1}-01",
        })
        case_ids.append(f"seed_case_{i}")

    if case_docs:
        store.add_documents("cases", case_docs, case_metadatas, case_ids)
        print(f"[Seed] Added {len(case_docs)} cases")

    # Seed standards
    std_docs = []
    std_metadatas = []
    std_ids = []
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
