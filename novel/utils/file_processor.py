"""多线程文件处理模块。"""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, TypeVar

T = TypeVar("T")


@dataclass
class FileTask:
    path: Path
    operation: str
    content: Any | None = None
    encoding: str = "utf-8"


@dataclass
class FileResult:
    path: Path
    success: bool
    content: Any | None = None
    error: str | None = None


class FileProcessor:
    def __init__(self, max_workers: int = 4):
        self.executor = ThreadPoolExecutor(max_workers=max_workers)
        self._loop: asyncio.AbstractEventLoop | None = None

    def _get_loop(self) -> asyncio.AbstractEventLoop:
        try:
            return asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.get_event_loop()

    async def read_file(self, path: Path, encoding: str = "utf-8") -> FileResult:
        loop = self._get_loop()
        try:
            content = await loop.run_in_executor(
                self.executor,
                self._read_file_sync,
                path,
                encoding,
            )
            return FileResult(path=path, success=True, content=content)
        except Exception as e:
            return FileResult(path=path, success=False, error=str(e))

    def _read_file_sync(self, path: Path, encoding: str) -> str:
        return path.read_text(encoding=encoding)

    async def write_file(
        self, path: Path, content: str, encoding: str = "utf-8"
    ) -> FileResult:
        loop = self._get_loop()
        try:
            await loop.run_in_executor(
                self.executor,
                self._write_file_sync,
                path,
                content,
                encoding,
            )
            return FileResult(path=path, success=True)
        except Exception as e:
            return FileResult(path=path, success=False, error=str(e))

    def _write_file_sync(self, path: Path, content: str, encoding: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding=encoding)

    async def read_json(self, path: Path) -> FileResult:
        result = await self.read_file(path)
        if result.success and result.content:
            try:
                result.content = json.loads(result.content)
            except json.JSONDecodeError as e:
                result.success = False
                result.error = str(e)
        return result

    async def write_json(
        self, path: Path, data: dict | list, indent: int = 2
    ) -> FileResult:
        try:
            content = json.dumps(data, indent=indent, ensure_ascii=False)
            return await self.write_file(path, content)
        except Exception as e:
            return FileResult(path=path, success=False, error=str(e))

    async def batch_read(self, paths: list[Path]) -> list[FileResult]:
        tasks = [self.read_file(p) for p in paths]
        return await asyncio.gather(*tasks)

    async def batch_write(
        self, tasks: list[tuple[Path, str]]
    ) -> list[FileResult]:
        results = await asyncio.gather(
            *[self.write_file(p, c) for p, c in tasks]
        )
        return list(results)

    async def batch_read_json(self, paths: list[Path]) -> list[FileResult]:
        results = await asyncio.gather(*[self.read_json(p) for p in paths])
        return list(results)

    async def batch_write_json(
        self, tasks: list[tuple[Path, dict | list]]
    ) -> list[FileResult]:
        results = await asyncio.gather(
            *[self.write_json(p, d) for p, d in tasks]
        )
        return list(results)

    async def list_files(
        self, directory: Path, pattern: str = "*"
    ) -> list[Path]:
        loop = self._get_loop()
        paths = await loop.run_in_executor(
            self.executor,
            self._list_files_sync,
            directory,
            pattern,
        )
        return paths

    def _list_files_sync(self, directory: Path, pattern: str) -> list[Path]:
        if not directory.exists():
            return []
        return sorted(directory.glob(pattern))

    async def delete_files(self, paths: list[Path]) -> list[FileResult]:
        loop = self._get_loop()
        results = []
        for path in paths:
            try:
                await loop.run_in_executor(
                    self.executor,
                    self._delete_file_sync,
                    path,
                )
                results.append(FileResult(path=path, success=True))
            except Exception as e:
                results.append(FileResult(path=path, success=False, error=str(e)))
        return results

    def _delete_file_sync(self, path: Path) -> None:
        if path.exists():
            path.unlink()

    def shutdown(self) -> None:
        self.executor.shutdown(wait=True)


_global_processor: FileProcessor | None = None


def get_file_processor(max_workers: int = 4) -> FileProcessor:
    global _global_processor
    if _global_processor is None:
        _global_processor = FileProcessor(max_workers=max_workers)
    return _global_processor
