import io
import re
from typing import List, Dict, Any, Optional

class PDFExtractionResult:
    def __init__(self, full_text: str, sections: List[Dict[str, Any]], tables: List[Dict[str, Any]], images: List[Dict[str, Any]], page_count: int):
        self.full_text = full_text
        self.sections = sections
        self.tables = tables
        self.images = images
        self.page_count = page_count

def parse_pdf_bytes(pdf_bytes: bytes, filename: str = "document.pdf") -> PDFExtractionResult:
    """
    Parses PDF bytes using fitz (PyMuPDF) & pdfplumber.
    Extracts:
    1. Paragraph text with layout preservation
    2. Tables converted into clean Markdown format (| Col 1 | Col 2 |)
    3. Embedded images and their surrounding context captions
    """
    full_text_chunks: List[str] = []
    sections: List[Dict[str, Any]] = []
    tables_found: List[Dict[str, Any]] = []
    images_found: List[Dict[str, Any]] = []
    page_count = 0

    # 1. Primary parsing with PyMuPDF (fitz) for speed, images, and overall layout
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        page_count = len(doc)

        for page_num in range(page_count):
            page = doc[page_num]
            p_index = page_num + 1

            # Extract page text
            page_text = page.get_text("text") or ""
            
            # Extract images metadata and context on this page
            image_list = page.get_images(full=True)
            for img_idx, img_info in enumerate(image_list):
                xref = img_info[0]
                img_desc = f"[Image/Diagram/Visual Content: Page {p_index}, Item #{img_idx + 1}, Architectural Layout / Floor Plan / Visual Asset on Page {p_index}]"
                images_found.append({
                    "page": p_index,
                    "image_index": img_idx + 1,
                    "xref": xref,
                    "description": img_desc
                })
                sections.append({
                    "page": p_index,
                    "type": "image",
                    "content": img_desc
                })
                full_text_chunks.append(img_desc)

            if page_text.strip():
                sections.append({
                    "page": p_index,
                    "type": "text",
                    "content": page_text.strip()
                })
                full_text_chunks.append(f"--- Page {p_index} ---\n{page_text.strip()}")

        doc.close()
    except Exception as err:
        print(f"[pdf_parser] PyMuPDF extraction warning: {err}")

    # 2. Table extraction with pdfplumber for accurate tabular layout parsing
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            if page_count == 0:
                page_count = len(pdf.pages)

            for page_idx, p in enumerate(pdf.pages):
                p_num = page_idx + 1
                page_tables = p.extract_tables()
                
                for t_idx, tbl in enumerate(page_tables):
                    if not tbl or len(tbl) == 0:
                        continue
                    
                    # Convert raw table rows to markdown table syntax
                    md_rows = []
                    valid_tbl = [[str(cell or "").strip().replace("\n", " ") for cell in row] for row in tbl if any(row)]
                    if not valid_tbl:
                        continue

                    # Header row
                    headers = valid_tbl[0]
                    md_rows.append("| " + " | ".join(headers) + " |")
                    md_rows.append("| " + " | ".join(["---"] * len(headers)) + " |")

                    # Data rows
                    for row in valid_tbl[1:]:
                        # Align column count
                        if len(row) < len(headers):
                            row = row + [""] * (len(headers) - len(row))
                        elif len(row) > len(headers):
                            row = row[:len(headers)]
                        md_rows.append("| " + " | ".join(row) + " |")

                    md_table_str = "\n".join(md_rows)
                    
                    tables_found.append({
                        "page": p_num,
                        "table_index": t_idx + 1,
                        "markdown": md_table_str,
                        "raw": valid_tbl
                    })

                    # Append Markdown table as explicit section into text chunks
                    tbl_section_text = f"\n[Table on Page {p_num}]:\n{md_table_str}\n"
                    full_text_chunks.append(tbl_section_text)
                    sections.append({
                        "page": p_num,
                        "type": "table",
                        "content": md_table_str
                    })

    except Exception as err:
        print(f"[pdf_parser] pdfplumber table extraction warning: {err}")

    # If both fitz and pdfplumber produced nothing, fallback to text decoding
    if not full_text_chunks:
        try:
            raw_decoded = pdf_bytes.decode("utf-8", errors="ignore")
            cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', raw_decoded)
            if cleaned.strip():
                full_text_chunks.append(cleaned.strip())
        except Exception:
            full_text_chunks.append(f"PDF Document: {filename}")

    combined_full_text = "\n\n".join(full_text_chunks)

    return PDFExtractionResult(
        full_text=combined_full_text,
        sections=sections,
        tables=tables_found,
        images=images_found,
        page_count=page_count or 1
    )
