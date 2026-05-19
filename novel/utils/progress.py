"""简洁的进度汇报模块。"""

import threading
import time
from dataclasses import dataclass, field


@dataclass
class SimpleProgress:
    """简洁进度追踪器，只计时间和最终总结。"""
    start_time: float = field(default_factory=time.time)
    completed_count: int = 0
    failed_count: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _report_thread: threading.Thread | None = None
    _stop_event: threading.Event = field(default_factory=threading.Event)
    title: str = ""

    def start(self, title: str, report_interval: float = 30.0) -> None:
        self.title = title
        self._stop_event.clear()
        self._report_thread = threading.Thread(
            target=self._report_loop, args=(report_interval,), daemon=True
        )
        self._report_thread.start()

    def _report_loop(self, interval: float) -> None:
        while not self._stop_event.wait(interval):
            elapsed = time.time() - self.start_time
            mins, secs = divmod(int(elapsed), 60)
            with self._lock:
                print(f"\n[进度] 已运行 {mins}分{secs}秒, Agent 正在创作中...")

    def complete_one(self) -> None:
        with self._lock:
            self.completed_count += 1

    def fail_one(self) -> None:
        with self._lock:
            self.failed_count += 1

    def stop(self, files: list[str] | None = None, success: bool = True) -> None:
        self._stop_event.set()
        elapsed = time.time() - self.start_time
        mins, secs = divmod(int(elapsed), 60)

        print()
        print("=" * 50)
        if success:
            print(f"  [OK] 《{self.title}》创作完成!")
        else:
            print(f"  [FAILED] 《{self.title}》执行失败!")
        print(f"  总耗时: {mins} 分 {secs} 秒")
        if files:
            print(f"  生成文件 ({len(files)} 个):")
            for f in files:
                print(f"    - {f}")
        print("=" * 50)
        print()


def create_simple_progress() -> SimpleProgress:
    return SimpleProgress()
