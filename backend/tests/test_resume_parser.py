"""Regression tests for resume upload boundaries."""

import asyncio
from io import BytesIO

import pytest
from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.services.resume_parser import MAX_PDF_PAGES, parse_resume


def parse(data: bytes, filename: str) -> dict:
    return asyncio.run(parse_resume(data, filename))


def test_plain_text_resume_is_parsed_without_truncation():
    content = ("高级前端工程师，负责 React 性能优化与工程化建设。" * 8).encode("utf-8")

    result = parse(content, "resume.txt")

    assert result["format"] == "txt"
    assert result["text_truncated"] is False
    assert "React" in result["text"]


def test_spoofed_pdf_is_rejected():
    with pytest.raises(ValueError, match="PDF 格式不匹配"):
        parse(b"this is not a pdf", "resume.pdf")


def test_pdf_extracts_text_and_page_blocks_in_order():
    writer = PdfWriter()
    for line in ("Python developer", "FastAPI project"):
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({line}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = stream
    output = BytesIO()
    writer.write(output)

    result = parse(output.getvalue(), "resume.pdf")
    assert result["text"] == "Python developer\nFastAPI project"
    assert [block["text"] for block in result["blocks"]] == ["Python developer", "FastAPI project"]
    assert result["metadata"]["paragraph_count"] == 2


@pytest.mark.parametrize(("pages", "encrypted", "message"), [
    (1, True, "加密 PDF"),
    (MAX_PDF_PAGES + 1, False, "PDF 页数不能超过"),
    (1, False, "无法从文件中提取文字"),
])
def test_pdf_rejects_unreadable_or_oversized_documents(pages, encrypted, message):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    if encrypted:
        writer.encrypt("test-password")
    output = BytesIO()
    writer.write(output)
    with pytest.raises(ValueError, match=message):
        parse(output.getvalue(), "resume.pdf")


def test_docx_keeps_tables_between_paragraphs():
    document = Document()
    document.add_paragraph("项目经历")
    document.add_table(rows=1, cols=1).cell(0, 0).text = "模拟面试平台"
    document.add_paragraph("教育背景")
    output = BytesIO()
    document.save(output)

    result = parse(output.getvalue(), "resume.docx")
    assert [block["type"] for block in result["blocks"]] == ["paragraph", "table", "paragraph"]
    assert result["text"].splitlines() == ["项目经历", "模拟面试平台", "", "教育背景"]


def test_non_docx_zip_is_rejected():
    with pytest.raises(ValueError, match="DOCX|Word"):
        parse(b"PK\x03\x04not-a-real-docx", "resume.docx")


def test_unsupported_extension_is_rejected():
    with pytest.raises(ValueError, match="不支持的文件格式"):
        parse(b"hello", "resume.rtf")
