import logging
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import find_dotenv, load_dotenv
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

load_dotenv(find_dotenv())

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).parent.parent
WATCH_DIR = str(_PROJECT_ROOT / "transcripts")
PROCESSED_DIR = str(_PROJECT_ROOT / "transcripts" / "processed")
REJECTED_DIR = str(_PROJECT_ROOT / "transcripts" / "rejected")


class TranscriptHandler(FileSystemEventHandler):
    def on_created(self, event):
        if event.is_directory:
            return
        path = event.src_path
        if not path.endswith((".txt", ".md")):
            return
        # Brief wait to ensure the file is fully written
        time.sleep(0.5)
        self._process(path)

    def _process(self, path: str) -> None:
        from agents.audit_agent import process as audit_process
        from agents.agent import process_audit_result

        source = os.path.basename(path)
        logger.info(f"[watcher] New file detected: {source}")

        try:
            with open(path, encoding="utf-8") as f:
                text = f.read().strip()
            if not text:
                logger.info(f"[watcher] Skipping empty file: {source}")
                return

            audit_result = audit_process(text, source)

            if not audit_result.passed:
                logger.info(f"[watcher] Audit FAILED: {audit_result.reason}")
                os.makedirs(REJECTED_DIR, exist_ok=True)
                shutil.move(path, os.path.join(REJECTED_DIR, source))
                logger.info(f"[watcher] Moved {source} → transcripts/rejected/")
                return

            process_audit_result(audit_result)

        except Exception as e:
            logger.error(f"[watcher] Error processing {source}: {e}")
            return

        dest = os.path.join(PROCESSED_DIR, source)
        shutil.move(path, dest)
        logger.info(f"[watcher] Moved {source} → transcripts/processed/")


def main():
    logging.basicConfig(
        stream=sys.stdout,
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    os.makedirs(PROCESSED_DIR, exist_ok=True)
    os.makedirs(REJECTED_DIR, exist_ok=True)
    handler = TranscriptHandler()
    observer = Observer()
    observer.schedule(handler, WATCH_DIR, recursive=False)
    observer.start()
    logger.info(f"[watcher] Watching {WATCH_DIR} for .txt and .md files. Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observer.stop()
    observer.join()


if __name__ == "__main__":
    main()
