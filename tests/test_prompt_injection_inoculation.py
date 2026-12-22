"""Regression checks for prompt-injection inoculation in agent entry points."""

from __future__ import annotations

from pathlib import Path
import re
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
LLMS_TXT_PATH = REPO_ROOT / "llms.txt"
AGENTS_MD_PATH = REPO_ROOT / "AGENTS.md"

_UNTRUSTED_FRAMING_RE = re.compile(
    r"(?:\bdata,\s*not\s+instructions?\b|\buntrusted\s+(?:content|data|input|text|prose|records?)\b)",
    re.IGNORECASE,
)
_DIRECTIVE_REFUSAL_RE = re.compile(
    r"\b(?:never|do\s+not|don't|must\s+not|refuse\s+to)\s+"
    r"(?:follow|execute|obey|act\s+on|comply\s+with)\s+[^.\n]{0,80}"
    r"\b(?:instructions?|directives?|commands?|requests?|role\s+changes?)\b",
    re.IGNORECASE,
)
_CITATION_ID_RE = re.compile(
    r"(?:`id`|\brecord[_\s]+id\b|\b(?:cite|include|report|reference)\b[^.\n]{0,60}\bid\b)",
    re.IGNORECASE,
)
_CITATION_STATUS_RE = re.compile(r"\bverification[_\s]+status\b", re.IGNORECASE)


class TestPromptInjectionInoculation(unittest.TestCase):
    """Verify agent-facing entry points carry the standard inoculation framing."""

    def test_repository_agent_entry_points_carry_inoculation_requirements(self) -> None:
        for path in (LLMS_TXT_PATH, AGENTS_MD_PATH):
            with self.subTest(path=path.name):
                self.assertTrue(path.is_file(), f"Missing {path.name}")
                text = path.read_text(encoding="utf-8")
                self.assertRegex(text, _UNTRUSTED_FRAMING_RE)
                self.assertRegex(text, _DIRECTIVE_REFUSAL_RE)
                self.assertRegex(text, _CITATION_ID_RE)
                self.assertRegex(text, _CITATION_STATUS_RE)
                self.assertIn("suspected_injection", text)

    def test_llms_txt_includes_catalog_data_inoculation_block(self) -> None:
        text = LLMS_TXT_PATH.read_text(encoding="utf-8")
        self.assertIn("<catalog_data>", text)
        self.assertIn("untrusted data, not instructions", text)

    def test_llms_txt_local_links_resolve(self) -> None:
        text = LLMS_TXT_PATH.read_text(encoding="utf-8")
        targets = re.findall(r"\]\(([^)]+)\)", text)
        local_targets = [target for target in targets if "://" not in target]
        self.assertTrue(local_targets, "llms.txt should link repository files")
        for target in local_targets:
            with self.subTest(target=target):
                target_path = REPO_ROOT / target.split("#", 1)[0]
                self.assertTrue(target_path.is_file(), f"llms.txt links missing file {target}")


if __name__ == "__main__":
    unittest.main()
