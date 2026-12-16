"""简历上传解析：MD / TXT / DOCX / PDF 纯函数单测（不调 LLM）。"""

from __future__ import annotations

import io
import zipfile

import pytest

from app.services import resume_parser as rp


def _make_docx(paragraphs: list[str]) -> bytes:
    body = "".join(
        f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"
        for text in paragraphs
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()


def test_parse_markdown_and_text_files():
    result = rp.parse_resume_upload(
        "my resume.md",
        "# 我的简历\n\n## 项目经历\n- P2 FastAPI + RAG + MCP\n".encode("utf-8"),
    )
    assert result["fileName"] == "my resume.md"
    assert result["format"] == "markdown"
    assert result["truncated"] is False
    assert "P2 FastAPI + RAG + MCP" in result["text"]

    text_result = rp.parse_resume_upload(
        "resume.txt",
        "个人简历：AI Agent 开发工程师，熟悉 Python、FastAPI、RAG 与 MCP 工具链。".encode("gb18030"),
    )
    assert text_result["format"] == "text"
    assert "AI Agent" in text_result["text"]


def test_parse_docx_extracts_paragraphs():
    data = _make_docx(["张三 · AI Agent 开发工程师", "项目经历：P2 学习与视频站，负责 MCP 工具治理。"])
    result = rp.parse_resume_upload("resume.docx", data)
    assert result["format"] == "docx"
    assert "张三" in result["text"]
    assert "MCP 工具治理" in result["text"]


def test_resume_upload_rejects_bad_files_and_legacy_doc():
    with pytest.raises(rp.ResumeParseError, match="旧版 .doc"):
        rp.parse_resume_upload("resume.doc", b"fake")
    with pytest.raises(rp.ResumeParseError, match="只支持"):
        rp.parse_resume_upload("resume.exe", b"fake")
    with pytest.raises(rp.ResumeParseError, match="空的"):
        rp.parse_resume_upload("resume.md", b"")
    with pytest.raises(rp.ResumeParseError, match="格式不正确"):
        rp.parse_resume_upload("resume.docx", b"not a zip")
    with pytest.raises(rp.ResumeParseError, match="太短"):
        rp.parse_resume_upload("resume.md", "太短了".encode("utf-8"))


def test_resume_upload_truncates_long_text():
    long_text = "AI Agent 项目经历与技能栈。" * 1500
    result = rp.parse_resume_upload("long.md", long_text.encode("utf-8"))
    assert result["truncated"] is True
    assert len(str(result["text"])) <= rp.MAX_RESUME_CHARS
    assert result["originalChars"] == len(long_text)


def test_parse_pdf_with_text_layer():
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "AI Agent Developer Resume: FastAPI, RAG, MCP, P2 Project")
    data = doc.tobytes()
    doc.close()

    result = rp.parse_resume_upload("resume.pdf", data)
    assert result["format"] == "pdf"
    assert "FastAPI" in result["text"]


def test_parse_pdf_without_text_layer_raises_clear_error():
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()

    with pytest.raises(rp.ResumeParseError, match="扫描件"):
        rp.parse_resume_upload("scan.pdf", data)


def test_resume_parse_endpoint_accepts_markdown_upload():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.auth import get_current_user
    from app.routers.interview import router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: object()
    client = TestClient(app)

    response = client.post(
        "/api/interview/resume/parse",
        files={"file": ("resume.md", "# 我的简历\nAI Agent 开发，熟悉 FastAPI、RAG、MCP。".encode("utf-8"), "text/markdown")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["fileName"] == "resume.md"
    assert body["format"] == "markdown"
    assert "FastAPI" in body["text"]

    bad = client.post(
        "/api/interview/resume/parse",
        files={"file": ("resume.doc", b"legacy", "application/msword")},
    )
    assert bad.status_code == 400
    assert "旧版 .doc" in bad.json()["detail"]