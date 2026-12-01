from functools import lru_cache
import re
from tools.design import ROOT


def chunks(lines):
    current = ""
    for line in lines:
        for sentence in re.findall(r"[^。！？]+[。！？]?|[。！？]",line):
            if current and len(current) + len(sentence) > 300:
                yield current
                current = ""
            current += sentence.strip()
    if current:
        yield current


def tokens(text):
    import jieba
    return [token.lower() for token in jieba.cut(text) if token.strip() and re.search(r"\w",token)]


@lru_cache
def index():
    from rank_bm25 import BM25Okapi
    docs = []
    for path in sorted((ROOT/"knowledge").glob("*.md")):
        title, lines = "未分章", []
        for line in [*path.read_text(encoding="utf8").splitlines(), "# "]:
            heading = re.match(r"^#{1,6}\s+(.*)$",line)
            if heading:
                for chunk in chunks(lines):
                    page = re.search(r"第[\d、－—-]+(?:页|张幻灯片)",chunk)
                    docs.append({"来源":path.name,"章节":title,"页码":page[0] if page else "页码未知","段落":chunk})
                title, lines = heading[1], []
            elif line.strip():
                lines.append(line)
    return docs, BM25Okapi([tokens(d["章节"] + " " + d["段落"]) for d in docs]) if docs else None


def retrieve(query):
    docs, bm = index()
    if not bm:
        return []
    scores = bm.get_scores(tokens(query))
    return [docs[i] for i in sorted(range(len(docs)),key=lambda j:-scores[j]) if scores[i] > 0][:3]
