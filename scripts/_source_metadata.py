from __future__ import annotations

from pathlib import Path
import re


SOURCE_NODE_RE = re.compile(
    r"\\begin\{(?P<kind>theorem|lemma|corollary|definition|proposition)\*?\}"
    r".*?"
    r"\\end\{(?P=kind)\*?\}",
    re.DOTALL,
)
TEX_COMMENT_RE = re.compile(r"(?<!\\)%.*$")
TEX_LABEL_RE = re.compile(r"\\label\{([^{}]*)\}")
TEX_LEAN_RE = re.compile(r"\\lean\{([^{}]*)\}")


def strip_tex_comments(text: str) -> str:
    return "\n".join(TEX_COMMENT_RE.sub("", line) for line in text.splitlines())


def split_csv_values(text: str) -> list[str]:
    return [item.strip() for item in text.split(",") if item.strip()]


def source_lean_label_aliases(
    project_root: Path,
    source_glob: str,
    source_label_aliases: tuple[tuple[str, str], ...] = (),
) -> dict[str, set[str]]:
    """Resolve source label spellings and Lean names to authored Blueprint labels."""
    aliases: dict[str, set[str]] = {}
    replacements = dict(source_label_aliases)
    source_labels: set[str] = set()
    paths = sorted(
        candidate for candidate in project_root.glob(source_glob) if candidate.is_file()
    )
    for path in paths:
        source = strip_tex_comments(path.read_text(encoding="utf-8"))
        if replacements:
            for label_group in TEX_LABEL_RE.findall(source):
                source_labels.update(split_csv_values(label_group))
        for match in SOURCE_NODE_RE.finditer(source):
            node = match.group(0)
            labels: list[str] = []
            for label_match in TEX_LABEL_RE.finditer(node):
                labels.extend(split_csv_values(label_match.group(1)))
            labels = [replacements.get(label, label) for label in labels]
            declarations: list[str] = []
            for lean_match in TEX_LEAN_RE.finditer(node):
                declarations.extend(split_csv_values(lean_match.group(1)))
            # Parallel multi-value metadata names corresponding label/declaration
            # pairs; other shapes retain the conservative all-label aliasing.
            if len(labels) == len(declarations) and len(labels) > 1:
                for declaration, label in zip(declarations, labels, strict=True):
                    aliases.setdefault(declaration, set()).add(label)
            else:
                for declaration in declarations:
                    aliases.setdefault(declaration, set()).update(labels)
    unknown = sorted(replacements.keys() - source_labels)
    if unknown:
        raise SystemExit(
            f"lt.source_label_aliases names labels absent from the TeX source: {unknown}"
        )
    aliases.update((source, {target}) for source, target in source_label_aliases)
    return aliases


def source_lean_targets(project_root: Path, source_glob: str) -> set[str]:
    """Collect declaration names from current maintained TeX source metadata."""
    targets: set[str] = set()
    paths = sorted(
        candidate for candidate in project_root.glob(source_glob) if candidate.is_file()
    )
    for path in paths:
        source = strip_tex_comments(path.read_text(encoding="utf-8"))
        for match in TEX_LEAN_RE.finditer(source):
            targets.update(split_csv_values(match.group(1)))
    return targets


def resolve_source_targets(
    source_targets: set[str],
    local_targets: set[str],
    aliases: dict[str, set[str]],
) -> set[str]:
    """Resolve source declaration references to their authoritative Blueprint labels."""
    resolved: set[str] = set()
    for target in source_targets:
        target_aliases = aliases.get(target, set())
        matching_aliases = target_aliases & local_targets
        if matching_aliases:
            resolved.update(matching_aliases)
        elif len(target_aliases) == 1:
            resolved.update(target_aliases)
        else:
            resolved.add(target)
    return resolved
