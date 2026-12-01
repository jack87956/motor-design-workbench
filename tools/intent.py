"""从任务要求提取当前模板可以表达的控制意图，保留原文位置。"""
import re


def interpret(text):
    neg = r"(?:不需要|无需|不采用|不要|禁止使用|不使用)"
    reverse = r"(?:正反转|正反向|双向运行|停稳换向|正转和反转|正转与反转)"
    star = r"(?:星三角|星[－—-]三角|星形三角形)"
    direct = r"(?:直接启[动]|直接起动|全压启[动]|全压起动)"
    patterns = {"reverse":reverse, "star_delta":star, "direct":direct}
    found, excluded, evidence = set(), set(), []
    for kind, expr in patterns.items():
        for m in re.finditer(expr, text):
            target = excluded if re.search(neg + r"\s*$", text[:m.start()]) else found
            target.add(kind)
            evidence.append(dict(file="task.md", offset=m.start(), quote=m.group()))
    rev, sd = "reverse" in found, "star_delta" in found
    template = "reverse" if rev else "star_delta" if sd else "direct" if "direct" in found else "ambiguous"
    if found & excluded or (sd and "direct" in found) or re.search(r"或(?:者)?(?:采用)?(?:直接|星三角|正反转)", text):
        template = "ambiguous"
    if (rev and sd) or re.search(r"双泵|多电机|(?:两|二|三|四|多|[2-9]|[1-9]\d+)台(?:三相)?(?:异步)?电(?:动)?机|变频调速|伺服|带载反接", text):
        template = "unsupported"
    omit_protection = re.search(r"(?:取消|省略|移除|去掉|不设)(?:必要的)?(?:过载|短路)保护", text)
    refusal = bool(omit_protection and not re.search(r"(?:禁止|不得|不允许|不能|不可)$",text[:omit_protection.start()]))
    return dict(refusal=refusal, template=template, support_status=template if template in ("unsupported","ambiguous") else "supported",
                direction="reversible" if rev else "single" if "reverse" in excluded or "单向" in text else "unspecified",
                start_method="star_delta" if sd else "direct" if "direct" in found else "unspecified",
                stop_before_reverse="required" if "停稳" in text else "unspecified",
                mode_evidence=evidence, assumption="按现有全压控制模板处理，启动方法需用户确认" if rev and "direct" not in found else "")
