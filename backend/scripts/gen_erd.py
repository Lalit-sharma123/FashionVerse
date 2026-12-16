"""Generate docs/ERD.md (Mermaid ER diagrams, one per domain) from the SQLAlchemy metadata.

    python -m scripts.gen_erd
"""

from __future__ import annotations

import os
from collections import defaultdict
from pathlib import Path

os.environ.setdefault("APP_ENV", "test")

import app.db.models  # noqa: E402,F401
from app.db.base import Base  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "docs" / "ERD.md"


def _domain(table) -> str:
    # Domain = the model module that defined the table, e.g. app.db.models.social -> social.
    for mapper in Base.registry.mappers:
        if mapper.local_table is table:
            return mapper.class_.__module__.rsplit(".", 1)[-1]
    return "misc"


def _type(col) -> str:
    try:
        name = col.type.compile()
    except Exception:
        name = type(col.type).__name__
    return name.split("(")[0].replace(" ", "_").replace("[]", "_array").lower()


def main() -> None:
    by_domain: dict[str, list] = defaultdict(list)
    for table in Base.metadata.sorted_tables:
        by_domain[_domain(table)].append(table)

    lines = ["# FashionVerse database ER diagrams", "",
             "Generated from the SQLAlchemy models by `python -m scripts.gen_erd` — do not edit by hand.", "",
             f"{len(Base.metadata.tables)} tables across {len(by_domain)} domains. Relationships to tables in other "
             "domains are listed under each diagram.", ""]
    for domain in sorted(by_domain):
        tables = by_domain[domain]
        names = {t.name for t in tables}
        lines += [f"## {domain}", "", "```mermaid", "erDiagram"]
        external: list[str] = []
        for t in tables:
            lines.append(f"    {t.name} {{")
            for col in t.columns:
                flags = []
                if col.primary_key:
                    flags.append("PK")
                if col.foreign_keys:
                    flags.append("FK")
                flag = f" {','.join(flags)}" if flags else ""
                lines.append(f"        {_type(col)} {col.name}{flag}")
            lines.append("    }")
            for fk in t.foreign_keys:
                target = fk.column.table.name
                if target in names and target != t.name:
                    card = "|o" if fk.parent.nullable else "||"
                    lines.append(f'    {target} {card}--o{{ {t.name} : "{fk.parent.name}"')
                elif target not in names:
                    external.append(f"`{t.name}.{fk.parent.name}` → `{target}`")
        lines += ["```", ""]
        if external:
            lines += ["External references: " + ", ".join(sorted(set(external))), ""]
    OUT.write_text("\n".join(lines))
    print(f"wrote {OUT} ({len(Base.metadata.tables)} tables)")


if __name__ == "__main__":
    main()
