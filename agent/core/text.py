"""文本处理工具。

这里放与具体工具无关的通用文本能力。文件读取工具和上下文管理逻辑都可以复用
词元截断逻辑，而不需要各自维护一份实现。
"""

import tiktoken


def truncate_text_by_tokens(text: str, max_tokens: int) -> str:
    """按词元数截断长文本，保留开头和结尾。

    这种策略适合文件读取：开头通常包含上下文，结尾通常包含最近变更或错误位置。
    """
    encoding = tiktoken.get_encoding("cl100k_base")
    token_count = len(encoding.encode(text))

    if token_count <= max_tokens:
        return text

    char_count = len(text)
    ratio = token_count / char_count if char_count else 1
    chars_per_half = int((max_tokens / 2) / ratio * 0.95)

    head_part = text[:chars_per_half]
    last_newline_head = head_part.rfind("\n")
    if last_newline_head > 0:
        head_part = head_part[:last_newline_head]

    tail_part = text[-chars_per_half:]
    first_newline_tail = tail_part.find("\n")
    if first_newline_tail > 0:
        tail_part = tail_part[first_newline_tail + 1 :]

    truncation_note = f"\n\n... [Content truncated: {token_count} tokens -> ~{max_tokens} tokens limit] ...\n\n"
    return head_part + truncation_note + tail_part
