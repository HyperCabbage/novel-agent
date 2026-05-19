from __future__ import annotations

import asyncio
import time
from pathlib import Path

from novel.cli.factory import (
    CREATE_RATE_LIMIT,
    InputError,
    build_agent,
    build_novel_tools,
    create_light_llm,
    create_llm_client,
    ensure_workspace,
    save_agent_response,
    setup_rate_limiter,
    validate_create_args,
)
from novel.cli.prompts import build_create_user_message
from novel.config.models import NovelConfig
from novel.services.context_gatherer import load_system_prompt
from novel.utils.progress import create_simple_progress
from novel.utils.summary import (
    collect_output_files,
    summarize_novel,
    summarize_quality,
    sync_chapter_markdown,
)


async def run_create(
    config_path: str,
    genre: str | None,
    title: str | None,
    prompt: str | None,
    prompt_file: str | None,
) -> None:
    try:
        validate_create_args(config_path, title, prompt_file)
    except InputError as e:
        print(f"[ERROR] {e}")
        return

    rate_limiter = setup_rate_limiter(CREATE_RATE_LIMIT)

    config = NovelConfig.from_yaml(config_path)
    if genre:
        config.agent.genre = genre

    title_text = title or "未命名小说"
    workspace_dir, ws_path = ensure_workspace(title_text)
    config.agent.workspace_dir = workspace_dir

    progress = create_simple_progress()

    try:
        llm_client = create_llm_client(config, rate_limiter)

        image_api_key = config.llm.image_api_key or config.llm.api_key
        system_prompt = load_system_prompt()
        light_llm = create_light_llm(config, rate_limiter)
        tools = build_novel_tools(
            workspace_dir,
            config.agent.novel_data_dir,
            api_key=image_api_key,
            api_base=config.llm.api_base,
            light_llm=light_llm,
        )

        agent = build_agent(
            llm_client,
            system_prompt,
            tools,
            workspace_dir,
            config.agent.max_steps,
            logs_dir=ws_path / "logs",
        )

        has_scorer = any(tool.name == "quality_scorer" for tool in tools)

        user_initial_prompt = ""
        if prompt_file:
            pp = Path(prompt_file)
            if pp.exists():
                user_initial_prompt = pp.read_text(encoding="utf-8")
        elif prompt:
            user_initial_prompt = prompt

        user_message = build_create_user_message(
            title=title_text,
            genre=config.agent.genre,
            target_word_count=config.agent.target_word_count,
            chapter_target=config.agent.chapter_target,
            user_prompt=user_initial_prompt,
            has_scorer=has_scorer,
        )

        agent.add_user_message(user_message)

        progress.start(title_text, report_interval=30)
        await agent.run()
        progress.complete_one()

        save_agent_response(workspace_dir, agent)

        await asyncio.to_thread(sync_chapter_markdown, workspace_dir, config.agent.novel_data_dir)
        files = collect_output_files(workspace_dir)
        progress.stop(files)

        elapsed = time.time() - progress.start_time
        mins, secs = divmod(int(elapsed), 60)

        print()
        print("=" * 50)
        print(f"  [OK] 《{title_text}》创作完成!")
        print(f"  路径: {ws_path.resolve()}")
        print()
        print(summarize_novel(workspace_dir, config.agent.novel_data_dir))
        quality_summary = summarize_quality(workspace_dir, config.agent.novel_data_dir)
        if quality_summary:
            print()
            print(quality_summary)
        print(f"  总耗时: {mins} 分 {secs} 秒")
        print(f"  生成文件: {len(files)} 个")
        print("=" * 50)

    except Exception as e:
        progress.fail_one()
        print(f"\n[ERROR] {e}")
        progress.stop(success=False)
