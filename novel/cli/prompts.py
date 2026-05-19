from __future__ import annotations


def build_create_user_message(
    title: str,
    genre: str,
    target_word_count: int,
    chapter_target: int,
    user_prompt: str = "",
    has_scorer: bool = False,
) -> str:
    msg = (
        f"请开始创作一部{genre}小说，书名：《{title}》。\n"
        f"目标字数：{target_word_count} 字，目标章节数：{chapter_target} 章。\n"
    )
    if user_prompt:
        msg += f"\n用户初始想法：\n{user_prompt}\n\n"
    msg += (
        '请严格按照以下顺序，一次性完成全部创作，不要中途停下来问\u201c是否继续\u201d。\n'
        '你必须在同一轮对话中连续调用所有工具，直到第一章写完并保存：\n\n'
        '步骤1: 调用 outline 的 update action，设置 genre/premise/ending_goal，传入 chapter_target 参数\n'
        '       outline 会自动生成3幕结构，你需要记住每幕的计划章数\n'
        '步骤2: 调用 outline 的 plan_chapters action，为每一幕规划每章内容\n'
        '       参数 act_index=0/1/2, chapter_plans_json是数组的JSON字符串\n'
        '       每章规划需包含: chapter_number, title, synopsis(本章概要20-30字), key_points(本章必须包含的2-3个关键情节)\n'
        '       示例: [{"chapter_number":1, "title":"月光下的相遇", "synopsis":"...", "key_points":["TS主角变身后第一次外出", "意外遇见百合对象", "情感萌芽被触发"], "arc_id":"arc_xxx"}]\n'
        '       要为全部3幕的所有章节都做好规划\n'
        '步骤3: 调用 character 的 create action 创建主角（TS主角），带上 novel_title 参数\n'
        '步骤4: 调用 character 的 create action 创建百合对象\n'
        '步骤5: 调用 character 的 create action 创建1-2个配角\n'
        '步骤6: 调用 character 的 add_relation action 建立人物关系\n'
        '步骤7: 调用 world_building 的 add_setting action 添加2-3个世界观设定\n'
        '步骤8: 调用 outline 的 read_progress action 查看规划，然后调用 chapter 的 create action 创建第一章\n'
        '       - 必须读取 read_progress 返回的\u201c下一章计划\u201d，按计划写第一章\n'
        '       - 必须提供 title、content、chapter_number=1 参数\n'
        '       - content 中要包含TS身份线索和百合情感铺垫\n'
    )
    if has_scorer:
        msg += (
            '步骤9: 调用 quality_scorer 的 evaluate action 对第一章评分\n'
            '       - 如果分数 < 70，根据反馈用 chapter 的 update 修改内容后重新评分\n'
        )
    msg += (
        '步骤10: 调用 novel_memory 的 record_plot action 记录本章情节线\n'
        '步骤11: 调用 outline 的 update_progress action 标记第一章完成\n'
        '步骤12: 用一句话报告\u201c全部完成\u201d\n\n'
        f"目标作品名: 《{title}》\n"
        f"类型: {genre}\n"
        '要求: 第一章必须写完整正文内容(1000-2000字)，不要只写摘要或大纲。'
    )
    return msg


def build_revise_user_message(workspace_dir: str, chapter_num: int | None = None) -> str:
    chapter_text = f"第 {chapter_num} 章" if chapter_num else "最近的章节"
    return (
        f"请修订{chapter_text}。\n"
        f"工作目录：{workspace_dir}\n"
        '你必须真实调用工具，不是用文字模拟！\n'
        '1. 先调用 chapter 的 read action 读取目标章节\n'
        '2. 调用 character 的 search action 检查人物一致性\n'
        '3. 调用 chapter 的 update action 修正内容\n'
        '4. 调用 chapter 的 set_status action 将状态设为 revised'
    )