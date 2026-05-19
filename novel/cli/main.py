from __future__ import annotations

import argparse
import asyncio


def main() -> None:
    parser = argparse.ArgumentParser(description="小说创作智能体")
    subparsers = parser.add_subparsers(dest="command", help="子命令")

    create_parser = subparsers.add_parser("create", help="创建新小说")
    create_parser.add_argument("--config", default="novel_config.yaml", help="配置文件路径")
    create_parser.add_argument("--genre", help="小说类型")
    create_parser.add_argument("--title", help="小说标题")
    create_parser.add_argument("--prompt", help="初始想法（直接写）")
    create_parser.add_argument("--prompt-file", help="初始想法（从文件读取）")

    continue_parser = subparsers.add_parser("continue", help="继续创作")
    continue_parser.add_argument("--config", default="novel_config.yaml", help="配置文件路径")
    continue_parser.add_argument("--workspace", help="工作目录")
    continue_parser.add_argument("--prompt", help="续写指示")

    revise_parser = subparsers.add_parser("revise", help="修订章节")
    revise_parser.add_argument("--config", default="novel_config.yaml", help="配置文件路径")
    revise_parser.add_argument("--workspace", help="工作目录")
    revise_parser.add_argument("--chapter", type=int, help="章节编号")

    tui_parser = subparsers.add_parser("tui", help="启动交互式 TUI 界面")

    args = parser.parse_args()

    if args.command == "create":
        from novel.cli.commands import run_create
        asyncio.run(run_create(args.config, args.genre, args.title, args.prompt, args.prompt_file))
    elif args.command == "continue":
        from novel.cli.commands import run_continue
        asyncio.run(run_continue(args.config, args.workspace, args.prompt))
    elif args.command == "revise":
        from novel.cli.commands import run_revise
        asyncio.run(run_revise(args.config, args.workspace, args.chapter))
    elif args.command == "tui":
        from novel.tui.app import main as run_tui
        run_tui()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()