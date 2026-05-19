"""
小说创作 Agent 测试脚本示例

运行方式:
    python -m novel.tests.test_novel_flow

测试报告将保存到 ./test_runs/reports/ 目录
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from novel.test_runner import NovelTestRunner, create_test_runner
from novel.tools.chapter import ChapterTool
from novel.tools.character import CharacterTool
from novel.tools.outline import OutlineTool
from novel.tools.world import WorldBuildingTool
from novel.tools.novel_memory import NovelMemoryTool


async def test_character_creation(runner: NovelTestRunner, workspace: str) -> None:
    tool = CharacterTool(workspace_dir=workspace)

    result = await tool.execute(action="set_novel_title", novel_title="星之旅途")
    await runner.run_step("设置作品名称", lambda: result)
    assert result.success

    result = await tool.execute(
        action="create",
        name="苏小棠",
        role="protagonist",
        description="身高165cm，黑长直发，皮肤白皙，左眼有泪痣。走姿略微外八（曾是男子的残留）。",
        backstory="三个月前因TS事件变为少女外表，现以女性身份在咖啡店打工。",
        traits=["温柔", "细腻", "内心敏感", "外表柔弱但意志坚定"],
        motivations=["被当作真正的女孩", "找到能接受她身份的爱人"],
        novel_title="星之旅途",
    )
    await runner.run_step("创建主角苏小棠", lambda: result)

    assert result.success, f"创建角色失败: {result.error}"

    import re
    cid_match = re.search(r"id=([a-f0-9\-]+)", result.content)
    assert cid_match, "无法从输出中提取角色ID"
    character_id = cid_match.group(1)

    result = await tool.execute(action="read_sheet", character_id=character_id)
    await runner.run_step("读取人物形象文档", lambda: result)

    assert result.success, f"读取形象文档失败: {result.error}"
    assert "苏小棠" in result.content, "形象文档中缺少角色名"
    assert "外貌特征" in result.content, "形象文档中缺少外貌特征章节"

    runner.record_metric("character_count", 1)


async def test_outline_creation(runner: NovelTestRunner, workspace: str) -> None:
    tool = OutlineTool(workspace_dir=workspace)

    result = await tool.execute(
        action="update",
        genre="百合+TS+都市成长",
        premise="主角因TS事件变为少女，在女性身份下与百合对象相遇，经历身份认同与情感确认",
        ending_goal="主角接纳TS身份，与百合恋人双向奔赴",
    )
    await runner.run_step("创建大纲基础信息", lambda: result)

    result = await tool.execute(action="add_act", act_name="第一幕：初遇", act_synopsis="铺垫TS身份焦虑，埋下百合初遇伏笔")
    await runner.run_step("添加第一幕", lambda: result)

    result = await tool.execute(action="add_act", act_name="第二幕：暴露", act_synopsis="TS身份暴露，百合情感面临考验")
    await runner.run_step("添加第二幕", lambda: result)

    result = await tool.execute(action="add_act", act_name="第三幕：接纳", act_synopsis="主角接纳TS身份，百合情感双向确认")
    await runner.run_step("添加第三幕", lambda: result)

    result = await tool.execute(action="read")
    await runner.run_step("读取完整大纲", lambda: result)

    assert result.success, f"读取大纲失败: {result.error}"
    assert "Genre" in result.content or "genre" in result.content.lower(), "大纲中缺少类型信息"

    runner.record_metric("act_count", 3)


async def test_chapter_creation(runner: NovelTestRunner, workspace: str) -> None:
    tool = ChapterTool(workspace_dir=workspace)

    result = await tool.execute(
        action="create",
        title="第一章：镜中的陌生人",
        content="清晨的阳光透过窗帘缝隙洒进房间，苏小棠站在镜子前，看着镜中那张陌生的脸——白皙的皮肤，柔和的轮廓，还有左眼角下方那颗小小的泪痣。她伸手触碰镜面，指尖的冰凉让她确认这不是梦。三个月了，她依然无法习惯这张脸。楼下咖啡店的开业铃声响起，新的一天开始了，她深吸一口气，推开房门走了出去。\n\n（第一章正文，内容待续）",
        chapter_number=1,
    )
    await runner.run_step("创建第一章", lambda: result)

    assert result.success, f"创建章节失败: {result.error}"

    import re
    cid_match = re.search(r"id=([a-f0-9\-]+)", result.content)
    assert cid_match, "无法从输出中提取章节ID"

    result = await tool.execute(action="list")
    await runner.run_step("列出所有章节", lambda: result)

    assert result.success, f"列出章节失败: {result.error}"
    assert "第一章" in result.content, "章节列表中缺少第一章"

    runner.record_metric("chapter_count", 1)


async def test_world_building(runner: NovelTestRunner, workspace: str) -> None:
    tool = WorldBuildingTool(workspace_dir=workspace)

    result = await tool.execute(
        action="add_setting",
        category="magic_system",
        name="TS触发机制",
        content="主角因接触神秘宝石而触发TS事件，变为少女外表。该宝石具有性别转换能力，但不可逆。",
    )
    await runner.run_step("添加魔法系统设定", lambda: result)

    result = await tool.execute(
        action="add_setting",
        category="location",
        name="星月咖啡店",
        content="主角打工的咖啡店，位于市中心，是主角与百合对象初遇的地点。",
    )
    await runner.run_step("添加地点设定", lambda: result)

    result = await tool.execute(action="list_category", category="location")
    await runner.run_step("列出地点设定", lambda: result)

    assert result.success, f"列出设定失败: {result.error}"

    runner.record_metric("world_setting_count", 2)


async def test_plot_memory(runner: NovelTestRunner, workspace: str) -> None:
    tool = NovelMemoryTool(workspace_dir=workspace)

    result = await tool.execute(
        action="record_plot",
        thread_name="TS身份认同线",
        content="主角从自我否定到尝试接纳的心路历程",
        related_chapters=["ch1"],
        related_characters=["protagonist"],
    )
    await runner.run_step("记录TS身份主线", lambda: result)

    result = await tool.execute(
        action="record_plot",
        thread_name="百合情感线",
        content="主角与百合对象从初遇到情感确认的过程",
        related_chapters=["ch1"],
        related_characters=["protagonist", "love_interest"],
    )
    await runner.run_step("记录百合情感线", lambda: result)

    result = await tool.execute(
        action="add_foreshadow",
        chapter_id="ch1",
        hint="主角在浴室镜子前犹豫许久，似乎在隐藏什么",
    )
    await runner.run_step("添加伏笔", lambda: result)

    result = await tool.execute(action="list_threads")
    await runner.run_step("列出所有情节线", lambda: result)

    assert result.success, f"列出情节线失败: {result.error}"
    assert "TS身份认同线" in result.content, "情节线列表中缺少TS主线"

    runner.record_metric("plot_thread_count", 2)
    runner.record_metric("foreshadow_count", 1)


async def main() -> None:
    workspace = "./test_novel_workspace"
    import shutil
    shutil.rmtree(workspace, ignore_errors=True)
    Path(workspace).mkdir(parents=True, exist_ok=True)

    runner = create_test_runner(workspace_dir=workspace, verbose=True)
    runner.start_run("小说创作流程完整测试")

    try:
        await test_character_creation(runner, workspace)
        await test_outline_creation(runner, workspace)
        await test_chapter_creation(runner, workspace)
        await test_world_building(runner, workspace)
        await test_plot_memory(runner, workspace)

    except Exception as e:
        runner._log(f"测试过程中发生未捕获异常: {e}", level="ERROR")
        raise
    finally:
        report = runner.end_run()
        runner.save_report(report)
        runner.save_markdown_report(report)

    print("\n" + "=" * 50)
    print("测试完成！报告已保存到:")
    print(f"  - JSON: {runner.report_dir / report.run_id}.json")
    print(f"  - Markdown: {runner.report_dir / report.run_id}.md")
    print("=" * 50)


if __name__ == "__main__":
    asyncio.run(main())
