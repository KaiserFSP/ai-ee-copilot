"""
File type configuration and validation — single source of truth for all
file-type decisions across the backend.

To add support for a NEW file type, extend the SUPPORTED_TYPES dict below.
All upload endpoints, parsers, and UI components derive their whitelists from here.
"""

from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, List, Set


# ============================================================
# Hard limits — protect against OOM / disk exhaustion
# ============================================================
UPLOAD_MAX_SIZE_BYTES   = 50 * 1024 * 1024   # 50 MiB  — general upload
KNOWLEDGE_MAX_SIZE_BYTES = 20 * 1024 * 1024   # 20 MiB  — knowledge-base docs
MAX_FILENAME_LENGTH      = 255                # safe across OS
MAX_UPLOADS_PER_REQUEST  = 10                 # single-request file count cap

# ============================================================
# Parser safety limits
# ============================================================
PANDAS_MAX_ROWS       = 5000   # read_excel / read_csv row cap
PDF_MAX_PAGES         = 50     # per-document page cap
IMAGE_MAX_PIXELS      = 50_000_000   # ~50 Mpix (PIL default is ~89 Mpix)
IMAGE_MAX_DIMENSION   = 8192          # single-side pixel cap

# ============================================================
# Detect file type → canonical key
# ============================================================

@dataclass
class FileTypeDef:
    """Definition of one supported file-type category."""
    key: str                        # canonical key used everywhere, e.g. "excel"
    label: str                      # human-readable, e.g. "Excel 表格"
    extensions: Set[str] = field(default_factory=set)   # e.g. {".xlsx", ".xls", ".csv"}
    mime_types: Set[str] = field(default_factory=set)   # e.g. {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
    max_size_override: Optional[int] = None  # per-type size cap (None → use global)
    parser: Optional[str] = None    # parser function key (for tool dispatch)


# ============================================================
# Supported types registry — ADD NEW TYPES HERE
# ============================================================

SUPPORTED_TYPES: List[FileTypeDef] = [
    FileTypeDef(
        key="excel",
        label="Excel 表格",
        extensions={".xlsx", ".xls", ".csv"},
        mime_types={
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/vnd.ms-excel",
            "text/csv",
            "text/comma-separated-values",
        },
        parser="parse_excel",
    ),
    FileTypeDef(
        key="pdf",
        label="PDF 文档",
        extensions={".pdf"},
        mime_types={
            "application/pdf",
            "application/x-pdf",
        },
        parser="parse_pdf_text",
    ),
    FileTypeDef(
        key="image",
        label="图片",
        extensions={".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"},
        mime_types={
            "image/png", "image/jpeg", "image/gif",
            "image/bmp", "image/webp",
        },
        max_size_override=20 * 1024 * 1024,  # images: 20 MiB
        parser="parse_image_for_vision",
    ),
    FileTypeDef(
        key="gerber",
        label="Gerber PCB 制板文件",
        extensions={".gbr", ".gbl", ".gtl", ".gts", ".gbs", ".gto", ".gbo", ".gko", ".gpt", ".gpb", ".drl"},
        mime_types={
            "application/vnd.gerber",
            "application/octet-stream",  # Gerber often reports as octet-stream
        },
        parser="parse_gerber",
    ),
    FileTypeDef(
        key="text",
        label="文本 / Markdown",
        extensions={".txt", ".md", ".markdown"},
        mime_types={
            "text/plain",
            "text/markdown",
            "text/x-markdown",
        },
    ),
    FileTypeDef(
        key="python",
        label="Python 脚本",
        extensions={".py"},
        mime_types={
            "text/x-python",
            "text/plain",
        },
    ),
    FileTypeDef(
        key="archive",
        label="压缩包",
        extensions={".zip", ".rar", ".7z", ".tar", ".gz"},
        mime_types={
            "application/zip",
            "application/x-rar-compressed",
            "application/x-7z-compressed",
            "application/x-tar",
            "application/gzip",
        },
        max_size_override=100 * 1024 * 1024,  # archives can be larger
    ),
    FileTypeDef(
        key="eda_project",
        label="EDA 工程文件",
        extensions={".json", ".lceda", ".lcpro", ".epro", ".sch", ".schdoc", ".pcb", ".pcbdoc"},
        mime_types={
            "application/json",
            "application/octet-stream",
        },
        parser="parse_eda_project",
    ),
]


# ============================================================
# Derived lookup tables (built once at import time)
# ============================================================

# extension → FileTypeDef (canonical lowercased)
EXT_TO_TYPE: dict = {}
MIME_TO_TYPES: dict = {}  # one mime can map to multiple type keys (e.g. text/plain)

for _ft in SUPPORTED_TYPES:
    for _ext in _ft.extensions:
        EXT_TO_TYPE[_ext.lower()] = _ft
    for _mime in _ft.mime_types:
        MIME_TO_TYPES.setdefault(_mime, []).append(_ft.key)


def detect_file_type(filename: str, mime_type: str = "") -> str:
    """
    Detect file-type key from filename and/or MIME type.
    Returns the canonical key (e.g. "excel", "pdf").
    Falls back to "other" when nothing matches.
    """
    # 1. Try extension first (most reliable)
    ext = Path(filename).suffix.lower() if filename else ""
    if ext in EXT_TO_TYPE:
        return EXT_TO_TYPE[ext].key

    # 2. Try MIME type
    mime = (mime_type or "").lower()
    if mime in MIME_TO_TYPES:
        return MIME_TO_TYPES[mime][0]  # first match

    # 3. Unknown
    return "other"


def get_type_def(key: str) -> Optional[FileTypeDef]:
    """Get the FileTypeDef for a canonical key."""
    for ft in SUPPORTED_TYPES:
        if ft.key == key:
            return ft
    return None


def is_extension_supported(ext: str) -> bool:
    """Check if a file extension (including the dot) is recognised."""
    return ext.lower() in EXT_TO_TYPE


def is_mime_supported(mime: str) -> bool:
    """Check if a MIME type is recognised."""
    return mime.lower() in MIME_TO_TYPES


def get_max_size_for_type(key: str) -> int:
    """Get the max upload size for a given file-type key."""
    ft = get_type_def(key)
    if ft and ft.max_size_override is not None:
        return ft.max_size_override
    return UPLOAD_MAX_SIZE_BYTES


def allowed_extensions() -> Set[str]:
    """Flattened set of every supported extension (for UI accept attributes)."""
    result: Set[str] = set()
    for ft in SUPPORTED_TYPES:
        result |= ft.extensions
    return result


def allowed_mime_types() -> List[str]:
    """Flat list of every supported MIME (for HTML accept attribute)."""
    return sorted(MIME_TO_TYPES.keys())


def validate_upload(
    filename: str,
    file_size: int,
    mime_type: str = "",
    category: str = "general",  # "general" | "knowledge"
) -> Optional[str]:
    """
    Validate an upload before saving.
    Returns None if valid, or an error message string if rejected.
    """
    # 1. Filename length
    if not filename or len(filename) > MAX_FILENAME_LENGTH:
        return f"文件名无效或过长(最大{MAX_FILENAME_LENGTH}字符)"

    # 2. Extension recognised?
    file_type = detect_file_type(filename, mime_type)
    if file_type == "other":
        return f"不支持的文件类型: {Path(filename).suffix or '未知'}"

    # 3. Size check
    max_size = get_max_size_for_type(file_type)
    cap = KNOWLEDGE_MAX_SIZE_BYTES if category == "knowledge" else max_size
    # knowledge cap is the tighter of the two
    if category == "knowledge":
        cap = min(max_size, KNOWLEDGE_MAX_SIZE_BYTES)

    if file_size > cap:
        size_mb = round(cap / (1024 * 1024), 1)
        return f"文件过大(最大{size_mb}MB): {filename}"

    return None  # OK
