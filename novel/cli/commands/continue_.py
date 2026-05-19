from __future__ import annotations

import asyncio
import json as _json
import time
from datetime import datetime
from pathlib import Path

from agent.core.retry import RetryConfig

from novel.cli.factory import (
    CONTINUE_RATE_LIMIT,
    InputError,
    build_novel_tools,
    create_light_llm,
    create_llm_client,
    load_novel_title,
    setup_rate_limiter,
    validate_continue_args,
)
from novel.config.models import NovelConfig
from novel.services import (
    create_next_chapter,
    gather_continue_context_parallel,
    post_process_chapter,
)
from novel.utils.progress import create_simple_progress
from novel.utils.summary import (
    collect_output_files,
    summarize_novel,
    summarize_quality,
    sync_chapter_markdown,
)


async def run_continue(
    config_path: str,
    workspace: str | None,
    prompt: str | None,
) -> None:
    config = NovelConfig.from_yaml(config_path)
    workspace_dir = workspace or config.agent.workspace_dir

    try:
        validate_continue_args(config_path, workspace, workspace_dir)
    except InputError as e:
        print(f"[ERROR] {e}")
        return

    rate_limiter = setup_rate_limiter(CONTINUE_RATE_LIMIT)
    ws_path = Path(workspace_dir)
    logs_dir = ws_path / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    ndd = config.agent.novel_data_dir

    progress = create_simple_progress()
    diag_log: list[str] = []
    log_path: Path | None = None
    title = load_novel_title(workspace_dir, ndd)
    ctx = None

    try:
        llm_client = create_llm_client(
            config,
            rate_limiter,
            retry_config=RetryConfig(max_retries=2, initial_delay=30.0, max_delay=120.0),
        )

        image_api_key = config.llm.image_api_key or config.llm.api_key
        light_llm = create_light_llm(config, rate_limiter)
        tools = build_novel_tools(
            workspace_dir,
            ndd,
            api_key=image_api_key,
            api_base=config.llm.api_base,
            light_llm=light_llm,
        )

        progress.start(title, report_interval=30)

        ctx = await gather_continue_context_parallel(tools, workspace_dir)

        if ctx.remaining is not None and ctx.remaining == 0:
            summary = summarize_novel(workspace_dir, ndd)
            print(summary)
            return

        await asyncio.sleep(60.0)

        stale_response = Path(workspace_dir) / "_agent_last_response.txt"
        if stale_response.exists():
            stale_response.unlink()

        success, method, detail = await create_next_chapter(
            llm_client,
            tools,
            ctx,
            title,
            ndd,
            workspace_dir,
            logs_dir,
            config.agent.max_steps,
        )

        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        diag_log.append(f"Continue Run Log - {ts}")
        diag_log.append(f"Novel: {title}")
        diag_log.append(f"Chapter: {ctx.next_chapter_num}")
        diag_log.append(f"Method: {method}")
        diag_log.append("=" * 70)
        diag_log.append(f"[Context size] {len(ctx.full_text)} chars")
        diag_log.append("")

        diag_log.append("[User Message]")
        user_msg = ctx.build_user_message(title)
        diag_log.append(user_msg)
        diag_log.append("=" * 70)

        agent_response_file = Path(workspace_dir) / "_agent_last_response.txt"
        if agent_response_file.exists():
            diag_log.append("")
            diag_log.append("[Agent Last Response]")
            diag_log.append(agent_response_file.read_text(encoding="utf-8")[:3000])
            diag_log.append("=" * 70)

        if success:
            progress.complete_one()
            diag_log.append(f"[Result] SUCCESS via {method}")
            if method == "direct":
                diag_log.append(f"[Direct Detail] {detail[:2000]}")
            diag_log.append("")

            try:
                pp_result = await post_process_chapter(tools, ctx, workspace_dir, ndd)
                diag_log.append("[PostProcess]")
                diag_log.append(f"  score: {pp_result['score']}")
                diag_log.append(f"  memory: {pp_result['memory']}")
                diag_log.append(f"  outline: {pp_result['outline']}")
            except Exception as pp_err:
                diag_log.append(f"[PostProcess] FAILED - {pp_err}")

            await asyncio.to_thread(sync_chapter_markdown, workspace_dir, ndd)
            files = collect_output_files(workspace_dir)
            progress.stop(files)
        else:
            diag_log.append(f"[Result] FAILED ({method}) - {detail[:1000]}")
            progress.stop(success=False)

        elapsed = time.time() - progress.start_time
        mins, secs = divmod(int(elapsed), 60)

        summary = summarize_novel(workspace_dir, ndd)

        log_path = logs_dir / f"continue_run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

        print()
        print("=" * 50)
        if success:
            print(f"  [OK] 《{title}》继续创作完成!")
            print(f"  路径: {ws_path.resolve()}")
            print()
            print(summary)
            quality_summary = summarize_quality(workspace_dir, ndd)
            if quality_summary:
                print()
                print(quality_summary)
            print(f"  总耗时: {mins} 分 {secs} 秒")
            print(f"  日志: {log_path.name}")
            print("=" * 50)
        else:
            print(f"  [WARN] 《{title}》续写失败，未创建新章节")
            print(f"  路径: {ws_path.resolve()}")
            print()
            print(summary)
            print(f"  总耗时: {mins} 分 {secs} 秒")
            print(f"  日志: {log_path.name}")
            print("=" * 50)

    except Exception as e:
        import traceback

        progress.fail_one()

        if ctx is not None:
            diag_log.append("[User Message]")
            try:
                user_msg = ctx.build_user_message(title)
                diag_log.append(user_msg[:3000])
            except Exception:
                diag_log.append("[unavailable]")
            diag_log.append("=" * 70)

        agent_response_file = Path(workspace_dir) / "_agent_last_response.txt"
        if agent_response_file.exists():
            diag_log.append("")
            diag_log.append("[Agent Last Response]")
            diag_log.append(agent_response_file.read_text(encoding="utf-8")[:3000])
            diag_log.append("=" * 70)

        diag_log.append(f"[ERROR] {e}")
        diag_log.append(f"[Traceback]\n{traceback.format_exc()}")
        log_path = logs_dir / f"continue_run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        print(f"\n[ERROR] {e}")
        progress.stop(success=False)

    finally:
        if log_path:
            log_path.write_text("\n".join(diag_log), encoding="utf-8")