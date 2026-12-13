"""How generators write into the tree (site/, clients/, app/schemas/examples/), so a regeneration
never erases someone's uncommitted work (PM, 13 Dec 2026: a regenerated site/index.html copied
into the shared working tree erased a peer's hunks; AV-17's schema block was lost the same way on
11 Dec).

- In a git working tree, a target whose working copy differs from HEAD (someone's uncommitted
  edits) is refused, unless --allow-dirty is given: then the generator writes it knowingly (a
  read-modify-write generator such as sync_site_shell keeps the rest of the page).
- --out DIR writes every target at the same relative path under DIR instead, for landing with
  scripts/gate/land_generated.sh (a 3-way merge) or as PATH=SRC lines of commit_stage.sh.
- Every target is checked before any is written: a refusal writes nothing.
- A tree that is not a git working tree (a clean export from git archive) is written as before.

Never copy generated files into the shared tree by hand: docs/operations.md, "Generated files".
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def add_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument(
        "--out", type=Path, default=None,
        help="write the generated files under this folder, at their repo paths",
    )  # fmt: skip
    ap.add_argument(
        "--allow-dirty", action="store_true",
        help="overwrite a target that has uncommitted changes (knowingly)",
    )  # fmt: skip


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def _work_tree(root: Path) -> bool:
    r = _git(root, "rev-parse", "--show-toplevel")
    return r.returncode == 0 and Path(r.stdout.strip()).resolve() == root.resolve()


def _dirty(root: Path, path: Path) -> bool:
    """The working copy differs from HEAD: modified, or a new file git does not track."""
    rel = str(path.resolve().relative_to(root.resolve()))
    if not path.exists():
        return False
    if _git(root, "ls-files", "--error-unmatch", "--", rel).returncode != 0:
        return True  # untracked: someone's new file
    return _git(root, "diff", "--quiet", "HEAD", "--", rel).returncode != 0


class Writer:
    def __init__(self, root: Path, out: Path | None = None, allow_dirty: bool = False) -> None:
        self.root, self.out, self.allow_dirty = root, out, allow_dirty

    @classmethod
    def from_args(cls, root: Path, args: argparse.Namespace) -> Writer:
        return cls(root, getattr(args, "out", None), getattr(args, "allow_dirty", False))

    def target(self, path: Path) -> Path:
        if self.out is None:
            return path
        return self.out / path.resolve().relative_to(self.root.resolve())

    def write_all(self, files: dict[Path, str | bytes]) -> list[Path]:
        """Write every file, or none: a dirty target in a git working tree stops all of them."""
        if self.out is None and not self.allow_dirty and _work_tree(self.root):
            dirty = [p for p in files if _dirty(self.root, p)]
            if dirty:
                rels = ", ".join(str(p.resolve().relative_to(self.root.resolve())) for p in dirty)
                print(f"refusing: uncommitted changes in {rels}. Write to --out DIR and land with "
                      "scripts/gate/land_generated.sh, or pass --allow-dirty knowingly.",
                      file=sys.stderr)  # fmt: skip
                raise SystemExit(3)
        written = []
        for path, data in files.items():
            t = self.target(path)
            t.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, bytes):
                t.write_bytes(data)
            else:
                t.write_text(data)
            written.append(t)
        return written
