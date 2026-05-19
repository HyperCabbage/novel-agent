"""小说创作 TUI — 异步工作协程。

每个公开函数接收 NovelTuiApp 实例作为第一个参数，
通过 app._set_state() 向界面推送进度消息。
"""

from __future__ import annotations

import asyncio
import json
import time
import traceback
from pathlib import Path
from typing import TYPE_CHECKING

from agent.core.retry import RetryConfig

from novel.cli.factory import (
    CREATE_RATE_LIMIT,
    CONTINUE_RATE_LIMIT,
    REVISE_RATE_LIMIT,
    build_agent,
    build_novel_tools,
    create_light_llm,
    create_llm_client,
    is_valid_novel_workspace,
    load_novel_meta,
    setup_rate_limiter,
)
from novel.cli.prompts import build_create_user_message, build_revise_user_message
from novel.config.models import NovelConfig
from novel.services import (
    create_next_chapter,
    gather_continue_context_parallel,
    post_process_chapter,
)
from novel.services.context_gatherer import load_system_prompt
from novel.utils import RateLimitConfig
from novel.utils.summary import (
    sync_chapter_markdown,
    summarize_novel,
    summarize_quality,
    collect_output_files,
)

if TYPE_CHECKING:
    from novel.tui.app import NovelTuiApp


async def do_create(app: NovelTuiApp, title: str, genre: str, prompt: str) -> None:
    from agent.agent import Agent
    from agent.log import StructuredLogger

    rate_limiter = setup_rate_limiter(CREATE_RATE_LIMIT)
    config = NovelConfig.from_yaml(app.config_path)
    if genre:
        config.agent.genre = genre

    safe_title = "".join(c if c not in r'\<>:"/\|?*' else "_" for c in title)
    novels_root = Path("novels")
    workspace_dir = str(novels_root / safe_title)
    ws_path = Path(workspace_dir)
    ws_path.mkdir(parents=True, exist_ok=True)
    config.agent.workspace_dir = workspace_dir
    app.config = config
    app.workspace_dir = ws_path

    try:
        llm_client = create_llm_client(config, rate_limiter)
        image_api_key = config.llm.image_api_key or config.llm.api_key
        system_prompt = load_system_prompt()
        light_llm = create_light_llm(config, rate_limiter)
        tools = build_novel_tools(
            workspace_dir, config.agent.novel_data_dir,
            api_key=image_api_key, api_base=config.llm.api_base,
            light_llm=light_llm,
        )
        agent = build_agent(
            llm_client, system_prompt, tools, workspace_dir,
            config.agent.max_steps, logs_dir=ws_path / "logs",
        )
        has_scorer = any(t.name == "quality_scorer" for t in tools)

        user_message = build_create_user_message(
            title=title,
            genre=config.agent.genre,
            target_word_count=config.agent.target_word_count,
            chapter_target=config.agent.chapter_target,
            user_prompt=prompt,
            has_scorer=has_scorer,
        )
        agent.add_user_message(user_message)

        app._set_phase("Agent 创作中")
        app._set_state("Agent 开始创作...（可能需要几分钟）")
        t0 = time.time()
        await agent.run()

        history = agent.get_history()
        last_text = ""
        for msg in reversed(history):
            if msg.role == "assistant" and msg.content:
                last_text = msg.content[:2000]
                break
        if last_text:
            (ws_path / "_agent_last_response.txt").write_text(last_text, encoding="utf-8")

        app._set_phase("同步 Markdown")
        await asyncio.to_thread(sync_chapter_markdown, workspace_dir, config.agent.novel_data_dir)

        elapsed = time.time() - t0
        mins, secs = divmod(int(elapsed), 60)

        app._set_phase("创作完成")
        app._set_state(f"\u2713 创作完成！《{title}》")
        app._set_state(f"路径: {ws_path.resolve()}")
        app._set_state(f"耗时: {mins} 分 {secs} 秒")
        app._set_state(summarize_novel(workspace_dir, config.agent.novel_data_dir))
        quality_summary = summarize_quality(workspace_dir, config.agent.novel_data_dir)
        if quality_summary:
            app._set_state(quality_summary)
        app._task_done()

    except Exception as e:
        app._set_state(f"[ERROR] {e}")
        app._set_state(traceback.format_exc())
        app._task_done()


async def do_create_all(app: NovelTuiApp, title: str, genre: str, prompt: str, chapter_count: int) -> None:
    from agent.agent import Agent
    from agent.log import StructuredLogger

    ws_path: Path | None = None
    workspace_dir = ""

    try:
        rate_limiter = setup_rate_limiter(CREATE_RATE_LIMIT)
        config = NovelConfig.from_yaml(app.config_path)
        if genre:
            config.agent.genre = genre

        safe_title = "".join(c if c not in r'\<>:"/\|?*' else "_" for c in title)
        novels_root = Path("novels")
        workspace_dir = str(novels_root / safe_title)
        ws_path = Path(workspace_dir)
        ws_path.mkdir(parents=True, exist_ok=True)
        config.agent.workspace_dir = workspace_dir
        app.config = config
        app.workspace_dir = ws_path

        llm_client = create_llm_client(config, rate_limiter)
        image_api_key = config.llm.image_api_key or config.llm.api_key
        system_prompt = load_system_prompt()
        light_llm = create_light_llm(config, rate_limiter)
        tools = build_novel_tools(
            workspace_dir, config.agent.novel_data_dir,
            api_key=image_api_key, api_base=config.llm.api_base,
            light_llm=light_llm,
        )
        agent = build_agent(
            llm_client, system_prompt, tools, workspace_dir,
            config.agent.max_steps, logs_dir=ws_path / "logs",
        )
        has_scorer = any(t.name == "quality_scorer" for t in tools)

        user_message = build_create_user_message(
            title=title,
            genre=config.agent.genre,
            target_word_count=config.agent.target_word_count,
            chapter_target=chapter_count,
            user_prompt=prompt,
            has_scorer=has_scorer,
        )
        agent.add_user_message(user_message)

        t0 = time.time()
        app._set_phase("创作第1章")
        app._set_state(f"Agent 开始创作第 1/{chapter_count} 章...（可能需要几分钟）")
        await agent.run()

        history = agent.get_history()
        last_text = ""
        for msg in reversed(history):
            if msg.role == "assistant" and msg.content:
                last_text = msg.content[:2000]
                break
        if last_text:
            (ws_path / "_agent_last_response.txt").write_text(last_text, encoding="utf-8")

        await asyncio.to_thread(sync_chapter_markdown, workspace_dir, config.agent.novel_data_dir)
        app._set_state(f"\u2713 第 1/{chapter_count} 章完成！")

        if chapter_count <= 1:
            elapsed = time.time() - t0
            mins, secs = divmod(int(elapsed), 60)
            app._set_state(f"\u2713 一键创作完成！《{title}》")
            app._set_state(f"路径: {ws_path.resolve()}")
            app._set_state(f"耗时: {mins} 分 {secs} 秒")
            app._set_state(summarize_novel(workspace_dir, config.agent.novel_data_dir))
            app._task_done()
            return

        ndd = config.agent.novel_data_dir
        llm_config = config.to_llm_config()

        for ch_num in range(2, chapter_count + 1):
            app._set_phase(f"收集第{ch_num}章上下文")
            app._set_state(f"正在收集第 {ch_num}/{chapter_count} 章上下文...")

            rate_limiter_continue = setup_rate_limiter(CONTINUE_RATE_LIMIT)
            llm_continue = create_llm_client(
                config, rate_limiter_continue,
                retry_config=RetryConfig(max_retries=2, initial_delay=30.0, max_delay=120.0),
            )
            tools_reload = build_novel_tools(
                workspace_dir, ndd,
                api_key=image_api_key, api_base=config.llm.api_base,
                light_llm=light_llm,
            )
            try:
                ctx = await gather_continue_context_parallel(tools_reload, workspace_dir)
            except Exception as exc:
                app._set_state(f"上下文收集失败: {exc}")
                app._task_done()
                return

            plan = ctx.chapter_plan_title or f"第{ch_num}章"
            app._set_state(f"上下文收集完成，下一章: 《{plan}》")

            if ctx.remaining is not None and ctx.remaining == 0:
                app._set_state("所有章节已完成！")
                break

            for remaining in range(60, 0, -1):
                app._set_phase(f"冷却中 ({remaining} 秒)")
                await asyncio.sleep(1.0)

            app._set_phase(f"创作第{ch_num}章")
            app._set_state(f"Agent 正在创作第 {ch_num}/{chapter_count} 章《{plan}》...")
            chapter_t0 = time.time()

            try:
                success, method, detail = await create_next_chapter(
                    llm_continue, tools_reload, ctx, title, ndd, workspace_dir,
                    str(ws_path / "logs"), config.agent.max_steps,
                )
            except Exception as exc:
                app._set_state(f"第{ch_num}章创作失败: {exc}")
                app._set_state(traceback.format_exc())
                app._task_done()
                return

            if success:
                chapter_elapsed = time.time() - chapter_t0
                cm, cs = divmod(int(chapter_elapsed), 60)
                app._set_state(f"\u2713 第 {ch_num}/{chapter_count} 章《{plan}》完成！(方式: {method}, 耗时: {cm}分{cs}秒)")
                try:
                    pp_result = await post_process_chapter(tools_reload, ctx, workspace_dir, ndd)
                    app._set_state(f"后处理: 评分={pp_result['score']}")
                except Exception as pp_err:
                    app._set_state(f"后处理失败: {pp_err}")
                await asyncio.to_thread(sync_chapter_markdown, workspace_dir, ndd)
            else:
                app._set_state(f"\u2717 第{ch_num}章创作失败 ({method}): {detail[:300]}")
                app._task_done()
                return

        app._set_phase("一键创作完成")
        elapsed_total = time.time() - t0
        tm, ts = divmod(int(elapsed_total), 60)
        app._set_state(f"\u2713 一键创作完成！《{title}》(共{chapter_count}章)")
        app._set_state(f"路径: {ws_path.resolve()}")
        app._set_state(f"总耗时: {tm} 分 {ts} 秒")
        app._set_state(summarize_novel(workspace_dir, ndd))
        quality_summary = summarize_quality(workspace_dir, ndd)
        if quality_summary:
            app._set_state(quality_summary)
        app._task_done()

    except Exception as e:
        app._set_state(f"[ERROR] {e}")
        app._set_state(traceback.format_exc())
        app._task_done()


async def do_continue(app: NovelTuiApp, workspace: Path) -> None:
    ws_str = str(workspace)
    try:
        config = NovelConfig.from_yaml(app.config_path)
    except Exception as exc:
        app._set_state(f"配置加载失败: {exc}")
        app._task_done()
        return

    app.config = config
    ndd = config.agent.novel_data_dir

    if not is_valid_novel_workspace(workspace, ndd):
        app._set_state(f"[ERROR] 工作目录不是有效的小说目录: {ws_str}")
        app._set_state("请确认该目录是由 'create' 命令或 TUI 创建的小说目录。")
        app._task_done()
        return

    logs_dir = workspace / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    app._set_phase("加载小说数据")
    image_api_key = config.llm.image_api_key or config.llm.api_key
    light_llm = create_light_llm(config, None)
    tools = build_novel_tools(
        ws_str, ndd,
        api_key=image_api_key, api_base=config.llm.api_base,
        light_llm=light_llm,
    )

    app._set_phase("收集上下文")
    app._set_state("正在收集小说上下文...")
    try:
        ctx = await gather_continue_context_parallel(tools, ws_str)
    except Exception as exc:
        app._set_state(f"上下文收集失败: {exc}")
        app._task_done()
        return

    next_num = ctx.next_chapter_num
    plan = ctx.chapter_plan_title or f"第{next_num}章"
    app._set_state(f"上下文收集完成，下一章: 《{plan}》")

    if ctx.remaining is not None and ctx.remaining == 0:
        app._set_state("所有章节已完成，无需续写。")
        app._set_state(summarize_novel(ws_str, ndd))
        app._task_done()
        return

    meta = load_novel_meta(workspace, ndd)
    title = meta.get("novel_title", "未命名小说")

    app._set_phase("初始化速率限制")
    rate_limiter = setup_rate_limiter(CONTINUE_RATE_LIMIT)
    llm_client = create_llm_client(
        config, rate_limiter,
        retry_config=RetryConfig(max_retries=2, initial_delay=30.0, max_delay=120.0),
    )

    for remaining in range(60, 0, -1):
        app._set_phase(f"冷却中 ({remaining} 秒)")
        await asyncio.sleep(1.0)

    stale_response = workspace / "_agent_last_response.txt"
    if stale_response.exists():
        stale_response.unlink()

    app._set_phase("创作章节中")
    app._set_state(f"Agent 正在创作第{next_num}章《{plan}》...")
    t0 = time.time()

    try:
        success, method, detail = await create_next_chapter(
            llm_client, tools, ctx, title, ndd, ws_str, str(logs_dir), config.agent.max_steps,
        )
    except Exception as exc:
        app._set_state(f"章节创作失败: {exc}")
        app._set_state(traceback.format_exc())
        app._task_done()
        return

    if success:
        app._set_phase("后处理中")
        app._set_state(f"\u2713 第{next_num}章创作成功！(方式: {method})")
        try:
            pp_result = await post_process_chapter(tools, ctx, ws_str, ndd)
            app._set_state(f"后处理: 评分={pp_result['score']}, 记忆={pp_result['memory']}, 大纲={pp_result['outline']}")
        except Exception as pp_err:
            app._set_state(f"后处理失败: {pp_err}")

        await asyncio.to_thread(sync_chapter_markdown, ws_str, ndd)

        elapsed = time.time() - t0
        mins, secs = divmod(int(elapsed), 60)
        app._set_state(f"耗时: {mins} 分 {secs} 秒")
        app._set_state(summarize_novel(ws_str, ndd))
        quality_summary = summarize_quality(ws_str, ndd)
        if quality_summary:
            app._set_state(quality_summary)
        app._task_done()
    else:
        app._set_state(f"\u2717 第{next_num}章创作失败 ({method}): {detail[:500]}")
        app._task_done()


async def do_revise(app: NovelTuiApp, workspace: Path, chapter: int | None) -> None:
    from agent.agent import Agent

    ws_str = str(workspace)
    try:
        config = NovelConfig.from_yaml(app.config_path)
    except Exception as exc:
        app._set_state(f"配置加载失败: {exc}")
        app._task_done()
        return

    app.config = config
    ndd = config.agent.novel_data_dir
    logs_dir = workspace / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    try:
        rate_limiter = setup_rate_limiter(REVISE_RATE_LIMIT)
        llm_client = create_llm_client(config, rate_limiter)

        app._set_phase("构建工具集")
        image_api_key = config.llm.image_api_key or config.llm.api_key
        system_prompt = load_system_prompt()
        light_llm = create_light_llm(config, None)
        tools = build_novel_tools(
            ws_str, ndd,
            api_key=image_api_key, api_base=config.llm.api_base,
            light_llm=light_llm,
        )
        agent = build_agent(
            llm_client, system_prompt, tools, ws_str, config.agent.max_steps,
        )

        chapter_text = f"第 {chapter} 章" if chapter else "最近的章节"
        user_message = build_revise_user_message(ws_str, chapter)
        agent.add_user_message(user_message)

        app._set_phase(f"修订{chapter_text}")
        app._set_state(f"Agent 正在修订{chapter_text}...")
        await agent.run()

        app._set_phase("同步结果")
        await asyncio.to_thread(sync_chapter_markdown, ws_str, ndd)
        files = collect_output_files(ws_str)

        app._set_phase("修订完成")
        app._set_state("\u2713 修订完成！")
        app._set_state(f"路径: {workspace.resolve()}")
        app._set_state(f"生成文件: {len(files)} 个")
        app._task_done()

    except Exception as e:
        app._set_state(f"[ERROR] {e}")
        app._set_state(traceback.format_exc())
        app._task_done()