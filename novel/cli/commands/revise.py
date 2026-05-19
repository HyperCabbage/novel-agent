from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

from novel.cli.factory import (
    REVISE_RATE_LIMIT,
    InputError,
    build_agent,
    build_novel_tools,
    create_llm_client,
    setup_rate_limiter,
    validate_revise_args,
)
from novel.cli.prompts import build_revise_user_message
from novel.config.models import NovelConfig
from novel.services.context_gatherer import load_system_prompt
from novel.utils.progress import create_simple_progress
from novel.utils.summary import (
    collect_output_files,
    sync_chapter_markdown,
)


async def run_revise(
    config_path: str,
    workspace: str | None,
    chapter: int | None,
) -> None:
    config = NovelConfig.from_yaml(config_path)
    workspace_dir = workspace or config.agent.workspace_dir

    try:
        validate_revise_args(config_path, workspace, workspace_dir, chapter)
    except InputError as e:
        print(f"[ERROR] {e}")
        return

    rate_limiter = setup_rate_limiter(REVISE_RATE_LIMIT)
    ndd = config.agent.novel_data_dir
    ws_path = Path(workspace_dir)
    logs_dir = ws_path / "logs"

    progress = create_simple_progress()
    diag_log: list[str] = []
    log_path: Path | None = None

    try:
        llm_client = create_llm_client(config, rate_limiter)

        image_api_key = config.llm.image_api_key or config.llm.api_key
        system_prompt = load_system_prompt()
        tools = build_novel_tools(
            workspace_dir,
            ndd,
            api_key=image_api_key,
            api_base=config.llm.api_base,
        )

        agent = build_agent(
            llm_client,
            system_prompt,
            tools,
            workspace_dir,
            config.agent.max_steps,
        )

        chapter_text = f"第 {chapter} 章" if chapter else "最近的章节"
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        diag_log.append(f"Revise Run Log - {ts}")
        diag_log.append(f"Target: {chapter_text}")
        diag_log.append(f"Workspace: {workspace_dir}")

        user_message = build_revise_user_message(workspace_dir, chapter)

        agent.add_user_message(user_message)
        diag_log.append("=" * 70)
        diag_log.append("[User Message]")
        diag_log.append(user_message)
        diag_log.append("=" * 70)

        progress.start("修订", report_interval=30)
        await agent.run()

        ts2 = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        diag_log.append(f"[Result] Revise completed at {ts2}")

        await asyncio.to_thread(sync_chapter_markdown, workspace_dir, ndd)
        files = collect_output_files(workspace_dir)
        progress.stop(files)

        log_path = logs_dir / f"revise_run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

        print()
        print("=" * 50)
        print(f"  [OK] 修订完成!")
        print(f"  路径: {ws_path.resolve()}")
        print(f"  日志: {log_path.name}")
        print("=" * 50)

    except Exception as e:
        import traceback

        progress.fail_one()

        diag_log.append("=" * 70)
        diag_log.append(f"[ERROR] {e}")
        diag_log.append(f"[Traceback]\n{traceback.format_exc()}")
        log_path = logs_dir / f"revise_run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        print(f"\n[ERROR] {e}")
        progress.stop(success=False)

    finally:
        if log_path:
            log_path.write_text("\n".join(diag_log), encoding="utf-8")