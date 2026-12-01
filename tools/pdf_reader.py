"""本地隔离 PDF 提取进程；父进程控制超时。"""
import sys
from pypdf import PdfReader


def extract(path, pages, chars):
    pdf = PdfReader(path)
    if len(pdf.pages) > pages:
        raise ValueError("PDF 页数超限")
    parts = []
    length = 0
    for page in pdf.pages:
        text = page.extract_text() or ""
        length += len(text) + 1
        if length > chars:
            raise ValueError("PDF 文本量超限")
        parts.append(text)
    if not any(t.strip() for t in parts):
        raise ValueError("扫描件请手工录入铭牌参数")
    return "\n".join(parts)


if __name__ == "__main__":
    try:
        result = extract(sys.argv[1],int(sys.argv[2]),int(sys.argv[3]))
    except Exception as exc:
        known = ("PDF 页数超限","PDF 文本量超限","扫描件请手工录入铭牌参数")
        result = str(exc) if str(exc) in known else "PDF 无法读取"
        sys.stdout.buffer.write(result.encode())
        sys.exit(1)
    sys.stdout.buffer.write(result.encode())
