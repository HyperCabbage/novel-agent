"""终端显示宽度工具。

这些函数是通用底层工具，当前由 Agent 主循环打印步骤框时使用。
未来 TUI 层也可以复用它们来处理 ANSI、Emoji 和东亚宽字符的对齐。
"""

import re
import unicodedata

# 正则在模块加载时编译一次，避免频繁渲染终端文本时重复创建。
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")

EMOJI_START = 0x1F300
EMOJI_END = 0x1FAFF


def calculate_display_width(text: str) -> int:
    """计算字符串在终端中的可见列宽。"""
    clean_text = ANSI_ESCAPE_RE.sub("", text)

    width = 0
    for char in clean_text:
        if unicodedata.combining(char):
            continue

        code_point = ord(char)
        if EMOJI_START <= code_point <= EMOJI_END:
            width += 2
            continue

        eaw = unicodedata.east_asian_width(char)
        width += 2 if eaw in ("W", "F") else 1

    return width


def truncate_with_ellipsis(text: str, max_width: int, ellipsis: str = "…") -> str:
    """按终端可见宽度截断字符串，并在需要时追加省略号。"""
    if max_width <= 0:
        return ""

    current_width = calculate_display_width(text)
    if current_width <= max_width:
        return text

    # 截断时丢弃 ANSI 颜色，避免截断后留下不完整控制码。
    plain_text = ANSI_ESCAPE_RE.sub("", text)

    ellipsis_width = calculate_display_width(ellipsis)
    if max_width <= ellipsis_width:
        return plain_text[:max_width]

    available_width = max_width - ellipsis_width
    truncated = ""
    current_width = 0

    for char in plain_text:
        char_width = calculate_display_width(char)
        if current_width + char_width > available_width:
            break
        truncated += char
        current_width += char_width

    return truncated + ellipsis


def pad_to_width(text: str, target_width: int, align: str = "left", fill_char: str = " ") -> str:
    """按可见列宽补齐字符串。"""
    current_width = calculate_display_width(text)

    if current_width >= target_width:
        return text

    padding_needed = target_width - current_width

    if align == "left":
        return text + (fill_char * padding_needed)
    if align == "right":
        return (fill_char * padding_needed) + text
    if align == "center":
        left_padding = padding_needed // 2
        right_padding = padding_needed - left_padding
        return (fill_char * left_padding) + text + (fill_char * right_padding)
    raise ValueError(f"Invalid align value: {align}. Must be 'left', 'right', or 'center'")
