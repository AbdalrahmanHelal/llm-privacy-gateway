"""Planted mistakes: prove the tests would catch a real bug.

Each entry below is one small, plausible bug (a dropped check, an off-by-one,
a guard turned off). The harness copies the project, plants exactly one bug,
runs the test suite, and requires it to FAIL. A bug the suite does not notice
is a hole in the tests, and the harness exits non-zero.

    python mutation/mutate.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

MUTANTS = [
    # codes
    ("gateway/codes.py", "digest[:HEX]", "digest[:HEX - 1]", "code is one hex digit short"),
    ("gateway/codes.py", "(?![A-Za-z0-9])\")", "\")", "code regex ignores what follows it"),
    ("gateway/codes.py", "return text[:-k], tail", "return text, \"\"", "stream hold-back disabled"),
    ("gateway/codes.py", "            if code in self._values:\n                return\n",
     "            if False:\n                return\n", "vault overwrites the first spelling"),
    # detectors
    ("gateway/detectors.py", "return born <= (today or date.today()) and", "return", "national ID birth date not checked"),
    ("gateway/detectors.py", "and int(nid[7:9]) in _GOVERNORATES", "", "governorate code not checked"),
    ("gateway/detectors.py", "% 97 == 1", "% 97 in (0, 1)", "IBAN checksum too lenient"),
    ("gateway/detectors.py", "if IBAN_LENGTHS.get(iban[:2]) != len(iban):", "if False:", "IBAN length not checked"),
    ("gateway/detectors.py", "d = d * 2 - 9 if d > 4 else d * 2", "d = d * 2", "Luhn doubling wrong"),
    ("gateway/detectors.py", "and len(set(digits)) > 1", "", "all-zero card numbers accepted"),
    ("gateway/detectors.py", "national = \"0\" + digits[-10:]", "national = digits", "phone formats not unified"),
    ("gateway/detectors.py", "if addr in allow or NEVER_CODE_EMAIL.match(addr):", "if addr in allow:",
     "no-reply addresses coded"),
    ("gateway/detectors.py", "return text.translate(_DIGITS)", "return text", "Arabic-Indic digits not read"),
    # names
    ("gateway/names.py", "if len(words) < 2:", "if len(words) < 1:", "single given names coded"),
    ("gateway/names.py", "if j > i and not _GAP.fullmatch", "if False and not _GAP.fullmatch",
     "names cross commas and newlines"),
    ("gateway/names.py", "for skip in (0, 1):", "for skip in (0,):", "و/ب/ل prefix not handled"),
    ("gateway/names.py", "if w.startswith(\"ال\") and len(w) > 4:", "if False:", "article ال not handled"),
    ("gateway/names.py", "\"ة\": \"ه\", ", "", "ta marbuta not folded"),
    # coder
    ("gateway/coder.py", "if any(hit.start < e and s < hit.end for s, e in protected):", "if False:",
     "codes get coded again"),
    ("gateway/coder.py", "while e < len(text) and text[e].isascii()", "while False and text[e].isascii()",
     "glued ASCII not widened"),
    ("gateway/coder.py", "if session.record:", "if True:", "measure mode keeps values"),
    ("gateway/coder.py", "session.unknown += 1", "pass", "invented codes not counted"),
    ("gateway/coder.py", "if len(key) < 32:", "if len(key) < 3:", "weak keys accepted"),
    # providers
    ("gateway/providers.py", "self.tool_json[index] = self.tool_json.get(index, \"\") + delta[\"partial_json\"]\n"
     "                return b\"\"", "delta[\"partial_json\"] = self.fn(delta[\"partial_json\"])\n"
     "                return sse.make(data, name)", "tool JSON restored chunk by chunk"),
    ("gateway/providers.py", "out = b\"\".join(self._flush(i) for i in sorted(set(self.held) | set(self.tool_json)))",
     "out = b\"\"", "cut stream drops held text"),
    ("gateway/providers.py", "            block[\"content\"] = fn(content)\n", "            pass\n",
     "tool_result text not coded"),
    ("gateway/providers.py", "f[\"arguments\"] = \"\"", "f[\"arguments\"] = self.fn(f[\"arguments\"])",
     "OpenAI tool arguments restored in pieces"),
    # app
    ("gateway/app.py", "return _refusal(api, \"it could not be coded\")", "pass", "fail-open when coding fails"),
    ("gateway/app.py", "if coded_route and mode == \"enforce\":\n            try:",
     "if coded_route and mode == \"measure\":\n            try:", "modes swapped"),
    ("gateway/app.py", "if not AGENT_RE.match(agent) or api not in settings.upstreams:",
     "if api not in settings.upstreams:", "any agent name accepted"),
]


def run_suite(cwd: Path) -> bool:
    """True if the suite passes."""
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
                            cwd=cwd, capture_output=True, text=True, timeout=300)
    return result.returncode == 0


def main() -> int:
    if not run_suite(ROOT):
        print("the suite fails without any planted mistake; fix that first")
        return 2
    survived = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, (rel, old, new, what) in enumerate(MUTANTS, 1):
            work = Path(tmp) / f"m{i}"
            shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
            target = work / rel
            source = target.read_text(encoding="utf-8")
            if source.count(old) != 1:
                print(f"  ?  #{i:<2} {what}: anchor not found exactly once in {rel}")
                survived.append(what)
                continue
            target.write_text(source.replace(old, new), encoding="utf-8")
            caught = not run_suite(work)
            print(f"  {'✔' if caught else '✘'}  #{i:<2} {what}")
            if not caught:
                survived.append(what)
            shutil.rmtree(work)
    print(f"\n{len(MUTANTS) - len(survived)} of {len(MUTANTS)} planted mistakes caught by the tests")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
