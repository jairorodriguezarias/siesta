"""Bounded source collection shared by tool-free pipeline reviewers."""
from pathlib import Path

from pipeline.files import source_files


SOURCE_EXTS = {"html", "css", "js", "ts", "py", "go", "rs", "json", "md",
               "sh", "jsx", "tsx", "vue", "svelte"}
GATHER_BUDGET = 120_000


def gather(proj: Path, *, budget: int = GATHER_BUDGET,
           exclude: set[str] | None = None, manifest: dict | None = None) -> str:
    """Collect bounded source and report actual included/omitted fragments.

    The optional manifest is built from file reads, never from source text that
    happens to resemble our display headers. Offsets count decoded characters.
    """
    if type(budget) is not int or budget < 0:
        raise ValueError('Source context budget must be a nonnegative integer')
    excluded = exclude or set()
    eligible = [path for path in source_files(proj) if path.suffix.lstrip('.') in SOURCE_EXTS]
    files = [path for path in eligible if path.relative_to(proj).as_posix() not in excluded]
    included = []
    omitted = [path.relative_to(proj).as_posix() for path in eligible
               if path.relative_to(proj).as_posix() in excluded]
    parts = []
    remaining = budget
    for index, path in enumerate(files):
        if remaining <= 0:
            omitted.extend(path.relative_to(proj).as_posix() for path in files[index:])
            parts.append(f"\n\n--- TRUNCATED: {len(files) - index} further "
                         f"source files not shown (context budget) ---")
            break
        with path.open(errors="replace") as stream:
            content = stream.read(remaining)
        name = path.relative_to(proj).as_posix()
        header = f"\n\n--- File: {path.relative_to(proj)} ---\n"
        if len(header) + len(content) > remaining:
            cut = "\n--- (file cut mid-way: context budget) ---"
            room = remaining - len(header) - len(cut)
            shown = len(files) - index
            if room > 0:
                parts.append(header + content[:room] + cut)
                included.append(f'{name} (characters 1-{room})')
                omitted.append(f'{name} (characters {room + 1} onward: context budget)')
                omitted.extend(path.relative_to(proj).as_posix() for path in files[index + 1:])
                shown = len(files) - index - 1
            else:
                omitted.extend(path.relative_to(proj).as_posix() for path in files[index:])
            parts.append(f"\n\n--- TRUNCATED: {shown} further source "
                         f"files not shown (context budget) ---")
            break
        parts.append(header + content)
        included.append(name)
        remaining -= len(header) + len(content)
    if manifest is not None:
        manifest.clear()
        manifest.update(included=included, omitted=omitted)
    return "".join(parts)
