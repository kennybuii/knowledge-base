"""
TC-WATCHER: File handler behavior.

Spec requirements tested:
  - Only .txt and .md files trigger processing
  - Directory events are ignored
  - Empty files are skipped
  - Failed audit → file moved to transcripts/rejected/
  - Passed audit → file moved to transcripts/processed/
"""
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents.watcher import TranscriptHandler
from agents.audit_agent import AuditResult


class FakeEvent:
    def __init__(self, path: str, is_directory: bool = False):
        self.src_path = path
        self.is_directory = is_directory


class TestFileTypeFiltering:
    def setup_method(self):
        self.handler = TranscriptHandler()

    def test_directory_event_ignored(self):
        event = FakeEvent("/transcripts/some_dir/", is_directory=True)
        with patch.object(self.handler, "_process") as mock_proc:
            self.handler.on_created(event)
        mock_proc.assert_not_called()

    def test_pdf_file_ignored(self):
        with patch.object(self.handler, "_process") as mock_proc, patch("time.sleep"):
            self.handler.on_created(FakeEvent("/transcripts/file.pdf"))
        mock_proc.assert_not_called()

    def test_docx_file_ignored(self):
        with patch.object(self.handler, "_process") as mock_proc, patch("time.sleep"):
            self.handler.on_created(FakeEvent("/transcripts/notes.docx"))
        mock_proc.assert_not_called()

    def test_py_file_ignored(self):
        with patch.object(self.handler, "_process") as mock_proc, patch("time.sleep"):
            self.handler.on_created(FakeEvent("/transcripts/script.py"))
        mock_proc.assert_not_called()

    def test_csv_file_ignored(self):
        with patch.object(self.handler, "_process") as mock_proc, patch("time.sleep"):
            self.handler.on_created(FakeEvent("/transcripts/data.csv"))
        mock_proc.assert_not_called()

    def test_txt_file_triggers_process(self):
        with patch.object(self.handler, "_process") as mock_proc, patch("time.sleep"):
            self.handler.on_created(FakeEvent("/transcripts/call.txt"))
        mock_proc.assert_called_once_with("/transcripts/call.txt")

    def test_md_file_triggers_process(self):
        with patch.object(self.handler, "_process") as mock_proc, patch("time.sleep"):
            self.handler.on_created(FakeEvent("/transcripts/notes.md"))
        mock_proc.assert_called_once_with("/transcripts/notes.md")


class TestEmptyFileSkip:
    def setup_method(self):
        self.handler = TranscriptHandler()

    def test_empty_file_skipped(self, tmp_path):
        empty = tmp_path / "empty.txt"
        empty.write_text("")

        with patch("agents.audit_agent.process") as mock_audit, \
             patch("time.sleep"):
            self.handler._process(str(empty))

        mock_audit.assert_not_called()

    def test_whitespace_only_file_skipped(self, tmp_path):
        ws_file = tmp_path / "whitespace.txt"
        ws_file.write_text("   \n\t  \n")

        with patch("agents.audit_agent.process") as mock_audit, \
             patch("time.sleep"):
            self.handler._process(str(ws_file))

        mock_audit.assert_not_called()


class TestAuditFailurePath:
    def setup_method(self):
        self.handler = TranscriptHandler()

    def test_failed_audit_moves_to_rejected_dir(self, tmp_path):
        transcript = tmp_path / "bad_quality.txt"
        transcript.write_text("uh um yeah so anyway...")

        rejected_dir = tmp_path / "rejected"
        rejected_dir.mkdir()
        processed_dir = tmp_path / "processed"
        processed_dir.mkdir()

        failed = AuditResult(passed=False, source="bad_quality.txt", reason="Quality too low (0.10)")

        with patch("agents.audit_agent.process", return_value=failed), \
             patch("agents.agent.process_audit_result") as mock_agent, \
             patch("agents.watcher.REJECTED_DIR", str(rejected_dir)), \
             patch("agents.watcher.PROCESSED_DIR", str(processed_dir)), \
             patch("time.sleep"):
            self.handler._process(str(transcript))

        assert (rejected_dir / "bad_quality.txt").exists()
        assert not transcript.exists()  # moved, not copied
        mock_agent.assert_not_called()

    def test_failed_audit_does_not_move_to_processed(self, tmp_path):
        transcript = tmp_path / "bad.txt"
        transcript.write_text("poor content")

        rejected_dir = tmp_path / "rejected"
        rejected_dir.mkdir()
        processed_dir = tmp_path / "processed"
        processed_dir.mkdir()

        failed = AuditResult(passed=False, source="bad.txt", reason="too short")

        with patch("agents.audit_agent.process", return_value=failed), \
             patch("agents.watcher.REJECTED_DIR", str(rejected_dir)), \
             patch("agents.watcher.PROCESSED_DIR", str(processed_dir)), \
             patch("time.sleep"):
            self.handler._process(str(transcript))

        assert not (processed_dir / "bad.txt").exists()


class TestAuditSuccessPath:
    def setup_method(self):
        self.handler = TranscriptHandler()

    def test_passed_audit_moves_to_processed_dir(self, tmp_path):
        transcript = tmp_path / "good_call.txt"
        transcript.write_text("Alice: We confirmed the EDI adapter is timing out after 30 seconds.")

        processed_dir = tmp_path / "processed"
        processed_dir.mkdir()
        rejected_dir = tmp_path / "rejected"
        rejected_dir.mkdir()

        passed = AuditResult(
            passed=True,
            source="good_call.txt",
            cleaned_transcript="Alice: We confirmed the EDI adapter is timing out after 30 seconds.",
            candidate_facts=[{"content": "EDI adapter times out after 30 seconds", "project": "general", "type": "operational"}],
        )

        with patch("agents.audit_agent.process", return_value=passed), \
             patch("agents.agent.process_audit_result", return_value={"new": 1}), \
             patch("agents.watcher.PROCESSED_DIR", str(processed_dir)), \
             patch("agents.watcher.REJECTED_DIR", str(rejected_dir)), \
             patch("time.sleep"):
            self.handler._process(str(transcript))

        assert (processed_dir / "good_call.txt").exists()
        assert not transcript.exists()

    def test_passed_audit_calls_agent_with_audit_result(self, tmp_path):
        transcript = tmp_path / "call.txt"
        transcript.write_text("Good transcript content")

        passed = AuditResult(
            passed=True,
            source="call.txt",
            cleaned_transcript="Good transcript content",
            candidate_facts=[],
        )

        with patch("agents.audit_agent.process", return_value=passed), \
             patch("agents.agent.process_audit_result") as mock_agent, \
             patch("agents.watcher.PROCESSED_DIR", str(tmp_path / "processed")), \
             patch("agents.watcher.REJECTED_DIR", str(tmp_path / "rejected")), \
             patch("os.makedirs"), \
             patch("shutil.move"), \
             patch("time.sleep"):
            self.handler._process(str(transcript))

        mock_agent.assert_called_once_with(passed)
