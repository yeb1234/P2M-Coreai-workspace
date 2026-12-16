"""面试简历上传解析：把 MD / TXT / DOCX / PDF 转成可编辑的纯文本。

只做文本抽取，不落盘、不调用 LLM：
- 限制上传大小与解压后体积，防压缩炸弹；
- 旧版二进制 .doc 不支持，提示另存为 .docx 或 PDF；
- 扫描版 PDF（没有文字层）返回可读错误，前端让用户改贴文字或换文件。
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

MAX_RESUME_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_RESUME_CHARS = 12_000
MAX_DOCX_XML_BYTES = 8 * 1024 * 1024
MAX_DOCX_UNCOMPRESSED_BYTES = 24 * 1024 * 1024
_MAX_FILENAME_CHARS = 180

_MARKDOWN_EXTS = {".md", ".markdown"}
_TEXT_EXTS = {".txt"}
_WORD_EXTS = {".docx"}
_PDF_EXTS = {".pdf"}
_LEGACY_DOC_EXTS = {".doc"}


class ResumeParseError(ValueError):
    """简历文件无法解析时抛出的用户可读错误。"""


def _normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    lines = [line.rstrip() for line in text.splitlines()]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ResumeParseError("文本文件编码无法识别，请转成 UTF-8 的 .md 或 .txt 后再上传")


def _parse_plain_text(data: bytes) -> str:
    return _normalize_text(_decode_text(data))


def _docx_paragraph_text(paragraph: ET.Element) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag == "t":
            parts.append(node.text or "")
        elif tag == "tab":
            parts.append("\t")
        elif tag in {"br", "cr"}:
            parts.append("\n")
    return "".join(parts)


def _parse_docx(data: bytes) -> str:
    """用标准库读 DOCX 的 word/document.xml，避免额外引入 python-docx。"""
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise ResumeParseError("这个 .docx 文件格式不正确或已损坏，无法读取")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > 2000:
                raise ResumeParseError("Word 文件内部文件过多，已拒绝解析")
            if sum(info.file_size for info in infos) > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise ResumeParseError("Word 文件解压后体积过大，请精简后再上传")
            try:
                info = archive.getinfo("word/document.xml")
            except KeyError as exc:
                raise ResumeParseError("不是有效的 Word .docx 文档") from exc
            if info.file_size > MAX_DOCX_XML_BYTES:
                raise ResumeParseError("Word 文档正文过大，请精简后再上传")
            xml_bytes = archive.read(info)
    except zipfile.BadZipFile as exc:
        raise ResumeParseError("这个 .docx 文件格式不正确或已损坏，无法读取") from exc

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ResumeParseError("Word 文档内容解析失败，请另存为 PDF 或复制文字后再试") from exc

    paragraphs: list[str] = []
    for paragraph in root.iter():
        if paragraph.tag.rsplit("}", 1)[-1] != "p":
            continue
        line = _docx_paragraph_text(paragraph).strip()
        if line:
            paragraphs.append(line)
    return _normalize_text("\n".join(paragraphs))


def _parse_pdf(data: bytes) -> str:
    try:
        import pymupdf  # type: ignore[import-not-found]
    except ImportError as exc:  # pragma: no cover - 依赖缺失时给出明确提示
        raise ResumeParseError("服务器未安装 PDF 解析组件，请先上传 .md / .docx，或把 PDF 文字复制到文本框") from exc

    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if getattr(doc, "needs_pass", False):
                raise ResumeParseError("PDF 有密码保护，请先解除密码后再上传")
            if doc.page_count > 40:
                raise ResumeParseError("PDF 超过 40 页，请截取简历部分或上传精简版")
            pages = [page.get_text("text", sort=True) for page in doc]
    except ResumeParseError:
        raise
    except Exception as exc:  # noqa: BLE001 - 三方库异常类型不稳定，统一转可读错误
        raise ResumeParseError("PDF 解析失败，请确认文件未损坏或另存为 .docx 后重试") from exc

    text = _normalize_text("\n\n".join(pages))
    if not text:
        raise ResumeParseError("这份 PDF 没有可抽取的文字（可能是扫描件/图片版），请上传文字版 PDF 或直接粘贴简历文字")
    return text


def _truncate(text: str) -> tuple[str, bool, int]:
    original_chars = len(text)
    if original_chars <= MAX_RESUME_CHARS:
        return text, False, original_chars
    suffix = "\n\n…（内容过长，已截断）"
    keep = max(0, MAX_RESUME_CHARS - len(suffix))
    return text[:keep].rstrip() + suffix, True, original_chars


def parse_resume_upload(filename: str, data: bytes) -> dict[str, object]:
    """解析上传的简历文件，返回前端可直接放进文本框的结果。"""
    if not filename or not filename.strip():
        raise ResumeParseError("请选择要上传的简历文件")
    safe_name = Path(filename.replace("\\", "/")).name.strip()[:_MAX_FILENAME_CHARS]
    suffix = Path(safe_name).suffix.lower()
    if not data:
        raise ResumeParseError("上传的文件是空的")
    if len(data) > MAX_RESUME_UPLOAD_BYTES:
        raise ResumeParseError("文件超过 5MB，请压缩或精简后再上传")
    if suffix in _LEGACY_DOC_EXTS:
        raise ResumeParseError("暂不支持旧版 .doc，请用 Word 另存为 .docx 或导出 PDF 后上传")
    if suffix in _MARKDOWN_EXTS:
        extracted = _parse_plain_text(data)
        file_format = "markdown"
    elif suffix in _TEXT_EXTS:
        extracted = _parse_plain_text(data)
        file_format = "text"
    elif suffix in _WORD_EXTS:
        extracted = _parse_docx(data)
        file_format = "docx"
    elif suffix in _PDF_EXTS:
        extracted = _parse_pdf(data)
        file_format = "pdf"
    else:
        raise ResumeParseError("只支持 .md、.txt、.docx、.pdf 文件；旧版 .doc 请另存为 .docx 或 PDF")

    text, truncated, original_chars = _truncate(_normalize_text(extracted))
    if len(text) < 20:
        raise ResumeParseError("简历正文太短（至少 20 字），请确认上传的是完整简历")
    return {
        "fileName": safe_name,
        "format": file_format,
        "text": text,
        "chars": len(text),
        "originalChars": original_chars,
        "truncated": truncated,
    }