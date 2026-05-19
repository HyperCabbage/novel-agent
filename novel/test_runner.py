from __future__ import annotations

import asyncio
import json
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Callable


class TestStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    ERROR = "error"


@dataclass
class TestStep:
    name: str
    status: TestStatus = TestStatus.PENDING
    start_time: float | None = None
    end_time: float | None = None
    duration_ms: float = 0.0
    error: str | None = None
    error_traceback: str | None = None
    output: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class TestReport:
    run_id: str
    started_at: str
    finished_at: str | None = None
    total_duration_ms: float = 0.0
    total_steps: int = 0
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    steps: list[TestStep] = field(default_factory=list)
    performance_metrics: dict[str, Any] = field(default_factory=dict)
    llm_summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "total_duration_ms": self.total_duration_ms,
            "total_steps": self.total_steps,
            "passed": self.passed,
            "failed": self.failed,
            "errors": self.errors,
            "skipped": self.skipped,
            "steps": [
                {
                    "name": s.name,
                    "status": s.status.value,
                    "duration_ms": s.duration_ms,
                    "error": s.error,
                    "output": s.output[:500] if s.output else None,
                    "metadata": s.metadata,
                }
                for s in self.steps
            ],
            "performance_metrics": self.performance_metrics,
            "llm_summary": self.llm_summary,
        }


class NovelTestRunner:
    def __init__(
        self,
        workspace_dir: str = "./test_runs",
        report_dir: str | None = None,
        verbose: bool = True,
    ):
        self.workspace_dir = Path(workspace_dir)
        self.report_dir = Path(report_dir) if report_dir else self.workspace_dir / "reports"
        self.report_dir.mkdir(parents=True, exist_ok=True)
        self.verbose = verbose

        self._current_report: TestReport | None = None
        self._current_step: TestStep | None = None
        self._step_stack: list[TestStep] = []

    def _generate_run_id(self) -> str:
        from uuid import uuid4
        return f"test_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:8]}"

    def start_run(self, run_name: str = "Novel Agent Test") -> TestReport:
        run_id = self._generate_run_id()
        self._current_report = TestReport(
            run_id=run_id,
            started_at=datetime.now().isoformat(),
        )
        self._log(f"=== Test Run Started: {run_id} ===")
        self._log(f"Name: {run_name}")
        return self._current_report

    def start_step(self, name: str, metadata: dict[str, Any] | None = None) -> TestStep:
        step = TestStep(
            name=name,
            status=TestStatus.RUNNING,
            start_time=time.time(),
            metadata=metadata or {},
        )
        self._step_stack.append(step)
        self._current_step = step
        self._log(f"[START] {name}")
        return step

    def end_step(
        self,
        success: bool = True,
        output: str | None = None,
        error: str | None = None,
    ) -> TestStep:
        if not self._step_stack:
            raise RuntimeError("No active step to end")

        step = self._step_stack.pop()
        step.end_time = time.time()
        step.duration_ms = (step.end_time - (step.start_time or 0)) * 1000
        step.output = output
        step.error = error

        if error:
            step.status = TestStatus.FAILED
            step.error_traceback = traceback.format_exc()
            self._log(f"[FAILED] {step.name} - {error}", level="ERROR")
        elif success:
            step.status = TestStatus.PASSED
            self._log(f"[PASSED] {step.name} ({step.duration_ms:.2f}ms)")
        else:
            step.status = TestStatus.SKIPPED
            self._log(f"[SKIPPED] {step.name}")

        if self._current_report:
            self._current_report.steps.append(step)
            self._current_report.total_steps += 1
            if step.status == TestStatus.PASSED:
                self._current_report.passed += 1
            elif step.status == TestStatus.FAILED:
                self._current_report.failed += 1
            elif step.status == TestStatus.ERROR:
                self._current_report.errors += 1
            elif step.status == TestStatus.SKIPPED:
                self._current_report.skipped += 1

        self._current_step = self._step_stack[-1] if self._step_stack else None
        return step

    def end_run(self) -> TestReport:
        if not self._current_report:
            raise RuntimeError("No active run to end")

        self._current_report.finished_at = datetime.now().isoformat()
        start_ts = datetime.fromisoformat(self._current_report.started_at).timestamp()
        end_ts = datetime.fromisoformat(self._current_report.finished_at).timestamp()
        self._current_report.total_duration_ms = (end_ts - start_ts) * 1000

        self._log(f"\n=== Test Run Finished ===")
        self._log(f"Total: {self._current_report.total_steps} steps")
        self._log(f"Passed: {self._current_report.passed}")
        self._log(f"Failed: {self._current_report.failed}")
        self._log(f"Errors: {self._current_report.errors}")
        self._log(f"Duration: {self._current_report.total_duration_ms:.2f}ms")

        return self._current_report

    def save_report(self, report: TestReport | None = None) -> Path:
        report = report or self._current_report
        if not report:
            raise RuntimeError("No report to save")

        report_path = self.report_dir / f"{report.run_id}.json"
        report_path.write_text(
            json.dumps(report.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        self._log(f"Report saved: {report_path}")
        return report_path

    def save_markdown_report(self, report: TestReport | None = None) -> Path:
        report = report or self._current_report
        if not report:
            raise RuntimeError("No report to save")

        lines = [
            f"# Test Report: {report.run_id}",
            f"",
            f"**Started**: {report.started_at}",
            f"**Finished**: {report.finished_at}",
            f"**Duration**: {report.total_duration_ms:.2f}ms",
            f"",
            f"## Summary",
            f"",
            f"| Status | Count |",
            f"|--------|-------|",
            f"| Passed | {report.passed} |",
            f"| Failed | {report.failed} |",
            f"| Errors | {report.errors} |",
            f"| Skipped | {report.skipped} |",
            f"",
            f"## Steps",
            f"",
        ]

        for i, step in enumerate(report.steps, 1):
            status_icon = {
                TestStatus.PASSED: "✅",
                TestStatus.FAILED: "❌",
                TestStatus.ERROR: "💥",
                TestStatus.SKIPPED: "⏭️",
                TestStatus.RUNNING: "🔄",
                TestStatus.PENDING: "⏳",
            }.get(step.status, "❓")

            lines.append(f"### {i}. {step.name} {status_icon}")
            lines.append(f"")
            lines.append(f"- **Status**: {step.status.value}")
            lines.append(f"- **Duration**: {step.duration_ms:.2f}ms")

            if step.error:
                lines.append(f"- **Error**: `{step.error}`")
                if step.error_traceback:
                    lines.append(f"")
                    lines.append(f"```")
                    lines.append(step.error_traceback)
                    lines.append(f"```")

            if step.output:
                lines.append(f"")
                lines.append(f"**Output**:")
                lines.append(f"```")
                lines.append(step.output[:1000])
                lines.append(f"```")

            lines.append(f"")

        if report.performance_metrics:
            lines.append(f"## Performance Metrics")
            lines.append(f"")
            lines.append(f"```json")
            lines.append(json.dumps(report.performance_metrics, indent=2, ensure_ascii=False))
            lines.append(f"```")
            lines.append(f"")

        md_path = self.report_dir / f"{report.run_id}.md"
        md_path.write_text("\n".join(lines), encoding="utf-8")
        self._log(f"Markdown report saved: {md_path}")
        return md_path

    def record_metric(self, key: str, value: Any) -> None:
        if self._current_report:
            self._current_report.performance_metrics[key] = value

    def record_llm_summary(self, summary: dict[str, Any]) -> None:
        if self._current_report:
            self._current_report.llm_summary.update(summary)

    def _log(self, message: str, level: str = "INFO") -> None:
        if self.verbose:
            timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            print(f"[{timestamp}] [{level}] {message}")

    async def run_step(
        self,
        name: str,
        coro: Callable[[], Any],
        metadata: dict[str, Any] | None = None,
    ) -> TestStep:
        self.start_step(name, metadata)
        try:
            if asyncio.iscoroutine(coro):
                result = await coro
            elif asyncio.iscoroutinefunction(coro):
                result = await coro()
            else:
                result = coro

            output = str(result) if result is not None else None
            return self.end_step(success=True, output=output)
        except AssertionError as e:
            return self.end_step(success=False, error=f"AssertionError: {e}")
        except Exception as e:
            return self.end_step(success=False, error=f"{type(e).__name__}: {e}")


def create_test_runner(
    workspace_dir: str = "./test_runs",
    verbose: bool = True,
) -> NovelTestRunner:
    return NovelTestRunner(workspace_dir=workspace_dir, verbose=verbose)
