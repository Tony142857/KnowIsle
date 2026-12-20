"""文档解析器分发入口（模块 A1）：按 file_type 选择解析器。"""

from pathlib import Path

from app.core.parser.base import BaseParser, ParsedBlock, ParseError
from app.core.parser.md_parser import MarkdownParser
from app.core.parser.pdf_parser import PdfParser
from app.core.parser.ppt_parser import PptParser
from app.core.parser.word_parser import WordParser

_PARSERS: dict[str, BaseParser] = {
    p.file_type: p for p in (PdfParser(), PptParser(), WordParser(), MarkdownParser())
}


def _apply_document_chapter(
    file_type: str, file_name: str | None, blocks: list[ParsedBlock]
) -> list[ParsedBlock]:
    """PPT 课件按「一个课件一个章」组织：页标题降为小节，避免一页一章造成章节爆炸。"""
    if file_type != "ppt" or file_name is None or not blocks:
        return blocks
    title = Path(file_name).stem.strip() or "PPT 课件"
    for block in blocks:
        if block.level >= 1:
            block.level = 2
    return [ParsedBlock(title=title, content="", level=1), *blocks]


def parse_by_file_type(
    file_type: str, data: bytes, file_name: str | None = None
) -> list[ParsedBlock]:
    """按 documents.file_type 分发解析（pdf_textbook/ppt/word/markdown），同步实现。

    file_name 用于 PPT：整份课件作为一个章，幻灯片标题作为章内小节。
    """
    parser = _PARSERS.get(file_type)
    if parser is None:
        raise ParseError(f"不支持的文件类型: {file_type}")
    return _apply_document_chapter(file_type, file_name, parser.parse(data))


__all__ = [
    "BaseParser",
    "MarkdownParser",
    "ParseError",
    "ParsedBlock",
    "PdfParser",
    "PptParser",
    "WordParser",
    "parse_by_file_type",
]
