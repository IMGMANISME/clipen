"""Internal blocking entry point used by the first-run bootstrap."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from clipen.asr_release import NOTICE_VERSION, PROGRESS_RECORD_PREFIX
from clipen.i18n import speaking, system_language, tr

from .setup import ASRSetupError, ASRSetupManager, ASRSetupState, ASRSetupStatus


def _format_bytes(value: int) -> str:
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f} GB"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f} MB"
    if value >= 1_000:
        return f"{value / 1_000:.1f} KB"
    return f"{value} B"


def _progress_line(status: ASRSetupStatus, elapsed: int) -> str:
    percent = max(0, min(100, status.progress_percent))
    width = 24
    filled = min(width, percent * width // 100)
    bar = "━" * filled + "─" * (width - filled)
    detail = ""
    if status.detail_total_bytes > 0:
        detail = f" · {_format_bytes(status.detail_completed_bytes)} / {_format_bytes(status.detail_total_bytes)}"
    return tr(
        f"{bar} {percent:3d}%  {status.message}{detail} · {elapsed // 60} 分 {elapsed % 60} 秒",
        f"{bar} {percent:3d}%  {tr(status.message)}{detail} · {elapsed // 60}m {elapsed % 60}s",
    )


def main(arguments: list[str] | None = None) -> int:
    # The installer runs this in its own process; it speaks the same language.
    with speaking(system_language()):
        return _main(arguments)


def _main(arguments: list[str] | None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--data-root", required=True)
    parser.add_argument("--requirements", required=True)
    try:
        options = parser.parse_args(arguments)
        manager = ASRSetupManager(
            Path(options.data_root),
            Path(options.requirements),
        )
    except (OSError, ValueError, ASRSetupError) as error:
        print(
            tr(f"無法準備本機語音辨識：{error}", f"Cannot prepare local speech recognition: {error}"),
            file=sys.stderr,
            flush=True,
        )
        return 1

    try:
        state = manager.status().state
        if state is ASRSetupState.READY:
            print(
                tr(
                    "正在確認語音辨識環境使用 Clipen 自己的 Python…",
                    "Checking speech recognition runs on Clipen's own Python…",
                ),
                flush=True,
            )
            if manager.reseat_runtime():
                print(
                    tr(
                        "✓ 已改用 Clipen 自己的 Python 重建語音辨識環境（模型沿用）",
                        "✓ Rebuilt speech recognition on Clipen's own Python (model kept)",
                    ),
                    flush=True,
                )
            print(tr("✓ 本機語音辨識已準備完成", "✓ Local speech recognition is ready"), flush=True)
            return 0
        if state is ASRSetupState.FAILED:
            removed = manager.remove()
            if removed.state is not ASRSetupState.SETUP_REQUIRED:
                print(
                    tr(
                        "無法安全清除不完整的語音辨識安裝",
                        "Cannot safely clear the incomplete speech recognition install",
                    ),
                    file=sys.stderr,
                    flush=True,
                )
                return 1
        manager.start_install(NOTICE_VERSION)
        last_phase = None
        last_percent = -1
        started_at = time.monotonic()
        last_reported_at = 0.0
        while True:
            status = manager.status()
            now = time.monotonic()
            should_report_progress = status.progress_percent != last_percent and now - last_reported_at >= 0.5
            if status.state is ASRSetupState.INSTALLING and (
                status.phase != last_phase or should_report_progress or now - last_reported_at >= 5
            ):
                elapsed = max(0, int(now - started_at))
                print(
                    f"{PROGRESS_RECORD_PREFIX}{_progress_line(status, elapsed)}",
                    flush=True,
                )
                last_phase = status.phase
                last_percent = status.progress_percent
                last_reported_at = now
            if status.state is ASRSetupState.READY:
                print(
                    tr(
                        "✓ 本機語音辨識與固定模型安裝完成",
                        "✓ Local speech recognition and its pinned model are installed",
                    ),
                    flush=True,
                )
                if manager.gpu_fallback_reason:
                    print(
                        tr(
                            f"  顯示卡無法執行語音辨識，已改用處理器：{manager.gpu_fallback_reason}",
                            f"  The graphics card could not run speech recognition, so it uses the processor: "
                            f"{manager.gpu_fallback_reason}",
                        ),
                        flush=True,
                    )
                    print(
                        tr(
                            "  更新顯示卡驅動後，輸入 npx @clipen/clipen-cli speech auto 可以再試一次顯示卡",
                            "  After updating the graphics driver, type npx @clipen/clipen-cli speech auto to try the card again",
                        ),
                        flush=True,
                    )
                return 0
            if status.state is not ASRSetupState.INSTALLING:
                diagnostics = manager.diagnostic_lines()
                if diagnostics:
                    print(tr("安裝器最後訊息：", "Last installer output:"), file=sys.stderr, flush=True)
                    for line in diagnostics:
                        print(f"  {line}", file=sys.stderr, flush=True)
                print(
                    tr(
                        f"本機語音辨識設定失敗：{status.error_code or status.phase}",
                        f"Setting up local speech recognition failed: {status.error_code or status.phase}",
                    ),
                    file=sys.stderr,
                    flush=True,
                )
                return 1
            time.sleep(0.1)
    except KeyboardInterrupt:
        print(tr("正在取消本機語音辨識設定…", "Cancelling the speech recognition setup…"), flush=True)
        return 130
    except ASRSetupError as error:
        print(
            tr(f"本機語音辨識設定失敗：{error.code}", f"Setting up local speech recognition failed: {error.code}"),
            file=sys.stderr,
            flush=True,
        )
        return 1
    finally:
        manager.close(timeout=10)


if __name__ == "__main__":
    raise SystemExit(main())
