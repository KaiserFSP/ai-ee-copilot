"""
File processing tools — Excel, PDF, Gerber, and image parsers.
All parser functions are hardened against malformed / oversized inputs.
"""
import json
import subprocess
from pathlib import Path
from typing import List, Dict, Any, Optional

from core.file_config import (
    PANDAS_MAX_ROWS, PDF_MAX_PAGES,
    IMAGE_MAX_PIXELS, IMAGE_MAX_DIMENSION,
)


def parse_excel(file_path: str, header_row: int = 0) -> Dict[str, Any]:
    """Parse Excel file (.xlsx/.xls/.csv) into structured JSON."""
    import pandas as pd

    path = Path(file_path)
    if not path.exists():
        return {"error": f"文件不存在: {file_path}"}

    try:
        if path.suffix.lower() in ('.xlsx', '.xls'):
            df = pd.read_excel(file_path, header=header_row, nrows=PANDAS_MAX_ROWS)
        elif path.suffix.lower() == '.csv':
            for enc in ['utf-8', 'gbk', 'gb2312', 'gb18030']:
                try:
                    df = pd.read_csv(file_path, encoding=enc, header=header_row,
                                     nrows=PANDAS_MAX_ROWS)
                    break
                except UnicodeDecodeError:
                    continue
            else:
                df = pd.read_csv(file_path, encoding='utf-8', errors='replace',
                                 header=header_row, nrows=PANDAS_MAX_ROWS)
        else:
            return {"error": f"不支持的文件格式: {path.suffix}"}

        df = df.fillna("")
        df = df.dropna(how='all')

        return {
            "file_name": path.name,
            "columns": df.columns.tolist(),
            "row_count": len(df),
            "column_count": len(df.columns),
            "data": df.head(200).to_dict(orient="records"),
            "summary": {
                "total_rows": len(df),
                "total_columns": len(df.columns),
                "truncated": len(df) >= PANDAS_MAX_ROWS,
            },
        }
    except Exception as e:
        return {"error": f"Excel解析失败: {str(e)}"}


def parse_pdf_text(file_path: str, max_pages: int = None) -> Dict[str, Any]:
    """Extract text from PDF file — hardened against corrupt/encrypted PDFs."""
    if max_pages is None:
        max_pages = PDF_MAX_PAGES

    path = Path(file_path)
    if not path.exists():
        return {"error": f"文件不存在: {file_path}"}

    text = ""
    pages_text = []

    # ---- try fitz first, fall back to pdfplumber ----
    for engine, parse_fn in [
        ("fitz", _parse_pdf_with_fitz),
        ("pdfplumber", _parse_pdf_with_pdfplumber),
    ]:
        try:
            text, pages_text = parse_fn(file_path, max_pages)
            if text.strip():
                break
        except Exception as e:
            print(f"[file_parsers] {engine} failed for {path.name}: {e}")
            continue

    return {
        "file_name": path.name,
        "total_pages": len(pages_text),
        "pages": pages_text,
        "full_text": text,
    }


def _parse_pdf_with_fitz(file_path: str, max_pages: int):
    """Parse PDF with PyMuPDF. Raises on any error (caller catches)."""
    import fitz
    doc = fitz.open(file_path)
    pages_text = []
    try:
        for i, page in enumerate(doc):
            if i >= max_pages:
                break
            text = page.get_text("text") or ""
            pages_text.append({
                "page": i + 1,
                "text": text,
                "char_count": len(text),
            })
    finally:
        doc.close()
    full_text = "\n\n".join(p["text"] for p in pages_text)
    return full_text, pages_text


def _parse_pdf_with_pdfplumber(file_path: str, max_pages: int):
    """Parse PDF with pdfplumber. Raises on any error (caller catches)."""
    import pdfplumber
    pages_text = []
    with pdfplumber.open(file_path) as pdf:
        for i, page in enumerate(pdf.pages):
            if i >= max_pages:
                break
            text = page.extract_text() or ""
            pages_text.append({
                "page": i + 1,
                "text": text,
                "char_count": len(text),
            })
    full_text = "\n\n".join(p["text"] for p in pages_text)
    return full_text, pages_text


def parse_pdf_tables(file_path: str, max_pages: int = 30) -> Dict[str, Any]:
    """Extract tables from PDF file."""
    path = Path(file_path)
    if not path.exists():
        return {"error": f"文件不存在: {file_path}"}

    try:
        import pdfplumber
        all_tables = []

        with pdfplumber.open(file_path) as pdf:
            for i, page in enumerate(pdf.pages):
                if i >= max_pages:
                    break
                tables = page.extract_tables()
                for j, table in enumerate(tables):
                    if table and len(table) > 1:  # At least header + 1 row
                        # Clean table data
                        cleaned = []
                        for row in table:
                            cleaned_row = [str(cell or "").strip() for cell in row]
                            if any(cleaned_row):  # Skip empty rows
                                cleaned.append(cleaned_row)
                        if cleaned:
                            all_tables.append({
                                "page": i + 1,
                                "table_index": j + 1,
                                "headers": cleaned[0] if cleaned else [],
                                "rows": cleaned[1:] if len(cleaned) > 1 else [],
                                "row_count": len(cleaned) - 1,
                            })

        return {
            "file_name": path.name,
            "total_tables": len(all_tables),
            "tables": all_tables,
        }
    except Exception as e:
        return {"error": f"PDF表格提取失败: {str(e)}"}


def parse_gerber(file_path: str) -> Dict[str, Any]:
    """Parse a Gerber file directory and extract layer information."""
    path = Path(file_path)

    if path.is_file():
        gerber_dir = path.parent
        gerber_file = path
    else:
        gerber_dir = path
        # Find the first .gbr or .gtl file
        gerber_files = list(gerber_dir.glob("*.g*"))
        if not gerber_files:
            return {"error": f"未在 {file_path} 中找到Gerber文件"}
        gerber_file = gerber_files[0]

    result = {
        "directory": str(gerber_dir),
        "files": [],
        "layers": [],
    }

    # List all Gerber-related files
    gerber_extensions = {'.gbr', '.gtl', '.gbl', '.gts', '.gbs', '.gto', '.gbo',
                         '.gko', '.gpt', '.gpb', '.drl', '.txt'}

    for f in gerber_dir.iterdir():
        if f.suffix.lower() in gerber_extensions or f.name.lower().endswith('.drl'):
            size_kb = f.stat().st_size / 1024
            result["files"].append({
                "name": f.name,
                "size_kb": round(size_kb, 1),
                "extension": f.suffix.lower(),
            })

    # Classify layers by naming convention
    layer_map = {
        'gtl': '顶层线路 (Top Copper)',
        'gbl': '底层线路 (Bottom Copper)',
        'gts': '顶层阻焊 (Top Solder Mask)',
        'gbs': '底层阻焊 (Bottom Solder Mask)',
        'gto': '顶层丝印 (Top Silkscreen)',
        'gbo': '底层丝印 (Bottom Silkscreen)',
        'gko': '禁止布线层 (Keep-Out)',
        'gpt': '顶层钢网 (Top Paste)',
        'gpb': '底层钢网 (Bottom Paste)',
        'drl': '钻孔文件 (Drill)',
    }

    for f_info in result["files"]:
        ext = f_info["extension"].lstrip('.')
        desc = layer_map.get(ext, f'其他层 ({ext.upper()})')
        result["layers"].append({
            "name": f_info["name"],
            "description": desc,
            "size_kb": f_info["size_kb"],
        })

    return result


def parse_image_for_vision(file_path: str) -> Dict[str, Any]:
    """Prepare an image for vision LLM analysis. Hardened against decompression bombs."""
    import base64
    from PIL import Image, ImageFile

    # PIL decompression bomb protection
    Image.MAX_IMAGE_PIXELS = IMAGE_MAX_PIXELS

    import io

    path = Path(file_path)
    if not path.exists():
        return {"error": f"文件不存在: {file_path}"}

    try:
        img = Image.open(file_path)

        # Early dimension guard (before resize)
        w, h = img.size
        if w > IMAGE_MAX_DIMENSION or h > IMAGE_MAX_DIMENSION:
            return {
                "error": f"图片尺寸过大({w}×{h}), 最大支持{IMAGE_MAX_DIMENSION}×{IMAGE_MAX_DIMENSION}",
                "width": w, "height": h,
            }

        # Resize large images to a reasonable size for API
        max_dim = 2048
        if max(img.size) > max_dim:
            ratio = max_dim / max(img.size)
            new_size = (int(img.size[0] * ratio), int(img.size[1] * ratio))
            # Use Image.Resampling.LANCZOS for newer PIL
            try:
                img = img.resize(new_size, Image.Resampling.LANCZOS)
            except AttributeError:
                img = img.resize(new_size, Image.LANCZOS)  # fallback for older PIL

        # Convert to JPEG
        buf = io.BytesIO()
        if img.mode in ('RGBA', 'P', 'LA', 'PA'):
            img = img.convert('RGB')
        elif img.mode not in ('RGB', 'L'):
            img = img.convert('RGB')
        img.save(buf, format='JPEG', quality=85)
        img_bytes = buf.getvalue()

        return {
            "file_name": path.name,
            "width": img.size[0],
            "height": img.size[1],
            "format": img.format,
            "mode": img.mode,
            "size_kb": round(len(img_bytes) / 1024, 1),
            "base64": base64.b64encode(img_bytes).decode('utf-8'),
        }
    except Exception as e:
        return {"error": f"图片处理失败: {str(e)}"}


def batch_parse_directory(directory: str) -> Dict[str, Any]:
    """Parse all supported files in a directory."""
    dir_path = Path(directory)
    if not dir_path.exists() or not dir_path.is_dir():
        return {"error": f"目录不存在: {directory}"}

    results = {
        "directory": str(dir_path),
        "excel_files": [],
        "pdf_files": [],
        "gerber_files": [],
        "image_files": [],
    }

    for f in dir_path.iterdir():
        if f.is_file():
            ext = f.suffix.lower()
            if ext in ('.xlsx', '.xls', '.csv'):
                results["excel_files"].append({"name": f.name, "path": str(f)})
            elif ext == '.pdf':
                results["pdf_files"].append({"name": f.name, "path": str(f)})
            elif ext in ('.png', '.jpg', '.jpeg', '.gif', '.bmp'):
                results["image_files"].append({"name": f.name, "path": str(f)})
            elif ext.startswith('.g'):
                results["gerber_files"].append({"name": f.name, "path": str(f)})

    return results
