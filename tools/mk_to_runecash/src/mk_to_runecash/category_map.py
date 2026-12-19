"""Category extraction and strict 2-level category map validation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mk_to_runecash.errors import MigrationError
from mk_to_runecash.xlsx_parser import parse_workbook

VALID_CATEGORY_KINDS = frozenset({"expense", "income", "both"})
_FORBIDDEN_DEPTH_KEYS = frozenset({"subchild", "grandparent", "level_3", "level3", "children"})


@dataclass(frozen=True)
class TargetCategorySpec:
    parent: str
    child: str | None
    kind: str
    parent_kind: str
    color: str | None
    icon: str | None


@dataclass(frozen=True)
class ResolvedCategoryTree:
    # (source_parent, source_category) -> TargetCategorySpec
    mapping: dict[tuple[str, str], TargetCategorySpec]
    # parent_name -> (kind, color, icon)
    roots: dict[str, tuple[str, str | None, str | None]]
    # (parent_name, child_name) -> (kind, color, icon)
    children: dict[tuple[str, str], tuple[str, str | None, str | None]]


def extract_category_draft(xlsx_paths: list[Path]) -> dict[str, Any]:
    """Scan one or more Money Keeper `.xlsx` exports and emit an editable category map draft."""
    observed: dict[tuple[str, str], set[str]] = {}
    for path in xlsx_paths:
        sheets = parse_workbook(path, tz=None, require_balances=False)
        for sheet in sheets:
            for row in sheet.rows:
                # Transfers MUST have category_id = null and are excluded from category mapping.
                if row.tx_type in ("transfer_out", "transfer_in"):
                    continue
                pair = (row.parent_category, row.category)
                observed.setdefault(pair, set()).add(row.tx_type)

    # First compute per-pair suggested kind and target parent/child.
    prelim: list[dict[str, Any]] = []
    parent_kinds_seen: dict[str, set[str]] = {}

    for (src_parent, src_cat), types in sorted(observed.items()):
        sorted_types = sorted(types)
        if types == {"expense"}:
            kind = "expense"
        elif types == {"income"}:
            kind = "income"
        else:
            kind = "both"

        if not src_parent or src_parent == src_cat:
            target_parent = src_cat or src_parent
            target_child: str | None = None
        else:
            target_parent = src_parent
            target_child = src_cat or None

        parent_kinds_seen.setdefault(target_parent, set()).add(kind)
        prelim.append(
            {
                "source_parent": src_parent,
                "source_category": src_cat,
                "observed_types": sorted_types,
                "parent": target_parent,
                "child": target_child,
                "kind": kind,
                "color": None,
                "icon": None,
            }
        )

    mappings: list[dict[str, Any]] = []
    for entry in prelim:
        p_kinds = parent_kinds_seen[entry["parent"]]
        parent_kind = next(iter(p_kinds)) if len(p_kinds) == 1 else "both"
        mappings.append(
            {
                "source_parent": entry["source_parent"],
                "source_category": entry["source_category"],
                "observed_types": entry["observed_types"],
                "parent": entry["parent"],
                "child": entry["child"],
                "kind": entry["kind"],
                "parent_kind": parent_kind,
                "color": entry["color"],
                "icon": entry["icon"],
            }
        )

    return {
        "version": 1,
        "mappings": mappings,
    }


def _validate_name(value: object, field_name: str, *, map_path: Path, idx: int) -> str:
    if not isinstance(value, str):
        raise MigrationError(
            f"Mapping[{idx}].{field_name} must be a string, got {type(value).__name__}",
            code="invalid_field",
            file_path=map_path,
        )
    trimmed = value.strip()
    if not (1 <= len(trimmed) <= 120):
        raise MigrationError(
            f"Mapping[{idx}].{field_name} trimmed length must be 1..=120, got {trimmed!r}",
            code="invalid_field",
            file_path=map_path,
        )
    return trimmed


def _validate_opt_str(
    value: object, field_name: str, max_len: int, *, map_path: Path, idx: int
) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise MigrationError(
            f"Mapping[{idx}].{field_name} must be a string or null",
            code="invalid_field",
            file_path=map_path,
        )
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) > max_len:
        raise MigrationError(
            f"Mapping[{idx}].{field_name} exceeds {max_len} characters",
            code="invalid_field",
            file_path=map_path,
        )
    return trimmed


def load_category_map(map_path: Path) -> ResolvedCategoryTree:
    """Load and strictly validate a user-approved 2-level category map JSON."""
    if not map_path.is_file():
        raise MigrationError(
            f"Category map file not found: {map_path}",
            code="file_not_found",
            file_path=map_path,
        )
    try:
        data = json.loads(map_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise MigrationError(
            f"Invalid JSON in category map: {exc}",
            code="invalid_category_map",
            file_path=map_path,
        ) from exc

    version = data.get("version") if isinstance(data, dict) else None
    if (
        not isinstance(data, dict)
        or not isinstance(version, int)
        or isinstance(version, bool)
        or version != 1
    ):
        raise MigrationError(
            "Category map must be a JSON object with 'version': 1",
            code="invalid_category_map",
            file_path=map_path,
        )
    raw_mappings = data.get("mappings")
    if not isinstance(raw_mappings, list):
        raise MigrationError(
            "Category map 'mappings' must be a JSON array",
            code="invalid_category_map",
            file_path=map_path,
        )

    parsed_entries: list[
        tuple[tuple[str, str], str, str | None, str, str | None, str | None, str | None]
    ] = []
    seen_sources: set[tuple[str, str]] = set()
    explicit_parent_kinds: dict[str, set[str]] = {}
    root_visuals: dict[str, tuple[str | None, str | None]] = {}
    children_by_parent: dict[str, dict[str, tuple[str, str | None, str | None]]] = {}

    for idx, entry in enumerate(raw_mappings):
        if not isinstance(entry, dict):
            raise MigrationError(
                f"Mapping[{idx}] must be a JSON object",
                code="invalid_category_map",
                file_path=map_path,
            )

        forbidden_present = _FORBIDDEN_DEPTH_KEYS.intersection(entry.keys())
        if forbidden_present:
            raise MigrationError(
                f"Mapping[{idx}] attempts >2 category levels via {sorted(forbidden_present)}",
                code="category_depth_exceeded",
                file_path=map_path,
            )

        src_parent_raw = entry.get("source_parent", "")
        src_cat_raw = entry.get("source_category", "")
        if not isinstance(src_parent_raw, str) or not isinstance(src_cat_raw, str):
            raise MigrationError(
                f"Mapping[{idx}] source_parent and source_category must be strings",
                code="invalid_field",
                file_path=map_path,
            )
        src_pair = (src_parent_raw.strip(), src_cat_raw.strip())
        if src_pair in seen_sources:
            raise MigrationError(
                f"Duplicate mapping for source pair {src_pair!r}",
                code="duplicate_category_mapping",
                file_path=map_path,
            )
        seen_sources.add(src_pair)

        parent_name = _validate_name(entry.get("parent"), "parent", map_path=map_path, idx=idx)
        raw_child = entry.get("child")
        if raw_child is None or (isinstance(raw_child, str) and not raw_child.strip()):
            child_name: str | None = None
        else:
            if not isinstance(raw_child, str):
                raise MigrationError(
                    f"Mapping[{idx}].child must be a string or null (strictly 2 levels max)",
                    code="category_depth_exceeded",
                    file_path=map_path,
                )
            child_name = _validate_name(raw_child, "child", map_path=map_path, idx=idx)

        if child_name is not None and child_name == parent_name:
            raise MigrationError(
                f"Mapping[{idx}] sets child == parent ({parent_name!r}); "
                "self-parenting is forbidden",
                code="category_self_parent",
                file_path=map_path,
            )

        kind = entry.get("kind")
        if not isinstance(kind, str) or kind not in VALID_CATEGORY_KINDS:
            raise MigrationError(
                f"Mapping[{idx}].kind must be one of expense|income|both, got {kind!r}",
                code="invalid_field",
                file_path=map_path,
            )

        parent_kind_raw = entry.get("parent_kind")
        parent_kind_explicit: str | None = None
        if parent_kind_raw is not None:
            if not isinstance(parent_kind_raw, str) or parent_kind_raw not in VALID_CATEGORY_KINDS:
                raise MigrationError(
                    f"Mapping[{idx}].parent_kind must be one of expense|income|both, "
                    f"got {parent_kind_raw!r}",
                    code="invalid_field",
                    file_path=map_path,
                )
            parent_kind_explicit = parent_kind_raw
            explicit_parent_kinds.setdefault(parent_name, set()).add(parent_kind_explicit)

        color = _validate_opt_str(entry.get("color"), "color", 32, map_path=map_path, idx=idx)
        icon = _validate_opt_str(entry.get("icon"), "icon", 64, map_path=map_path, idx=idx)

        if child_name is None:
            if parent_kind_explicit is not None:
                # The map explicitly declares the root's kind; a root used directly
                # with a differently-kinded child legitimately resolves to 'both'.
                explicit_parent_kinds.setdefault(parent_name, set()).add(parent_kind_explicit)
                if parent_kind_explicit != "both" and kind != parent_kind_explicit:
                    raise MigrationError(
                        f"Mapping[{idx}] uses root category {parent_name!r} directly with "
                        f"kind={kind!r}, which conflicts with declared parent_kind="
                        f"{parent_kind_explicit!r}",
                        code="category_kind_mismatch",
                        file_path=map_path,
                    )
            else:
                explicit_parent_kinds.setdefault(parent_name, set()).add(kind)
            root_visuals.setdefault(parent_name, (color, icon))
        else:
            child_bucket = children_by_parent.setdefault(parent_name, {})
            if child_name in child_bucket and child_bucket[child_name][0] != kind:
                raise MigrationError(
                    f"Conflicting kinds for category ({parent_name!r} -> {child_name!r}): "
                    f"{child_bucket[child_name][0]!r} vs {kind!r}",
                    code="category_kind_mismatch",
                    file_path=map_path,
                )
            child_bucket.setdefault(child_name, (kind, color, icon))

        parsed_entries.append(
            (src_pair, parent_name, child_name, kind, parent_kind_explicit, color, icon)
        )

    # Resolve every root category's kind and verify parent-child kind compatibility.
    # Depth is enforced structurally (root keyed by parent_name, child keyed by
    # (parent_name, child_name)) and verified on parent_id links during snapshot validation.
    all_parents = sorted({p for _, p, _, _, _, _, _ in parsed_entries})
    roots: dict[str, tuple[str, str | None, str | None]] = {}
    for parent_name in all_parents:
        declared = explicit_parent_kinds.get(parent_name, set())
        if len(declared) > 1:
            raise MigrationError(
                f"Conflicting kinds declared for root category {parent_name!r}: {sorted(declared)}",
                code="category_kind_mismatch",
                file_path=map_path,
            )
        if len(declared) == 1:
            p_kind = next(iter(declared))
        else:
            c_kinds = {spec[0] for spec in children_by_parent.get(parent_name, {}).values()}
            p_kind = next(iter(c_kinds)) if len(c_kinds) == 1 else "both"

        for child_name, (c_kind, _, _) in children_by_parent.get(parent_name, {}).items():
            if p_kind != "both" and c_kind != p_kind:
                raise MigrationError(
                    f"Child category {child_name!r} (kind={c_kind!r}) is incompatible with "
                    f"parent category {parent_name!r} (kind={p_kind!r})",
                    code="category_kind_mismatch",
                    file_path=map_path,
                )

        r_color, r_icon = root_visuals.get(parent_name, (None, None))
        roots[parent_name] = (p_kind, r_color, r_icon)

    # Build final lookup tables.
    children_flat: dict[tuple[str, str], tuple[str, str | None, str | None]] = {}
    for parent_name, child_dict in children_by_parent.items():
        for child_name, spec in child_dict.items():
            children_flat[(parent_name, child_name)] = spec

    mapping: dict[tuple[str, str], TargetCategorySpec] = {}
    for src_pair, parent_name, child_name, kind, _, color, icon in parsed_entries:
        p_kind = roots[parent_name][0]
        mapping[src_pair] = TargetCategorySpec(
            parent=parent_name,
            child=child_name,
            kind=kind,
            parent_kind=p_kind,
            color=color,
            icon=icon,
        )

    return ResolvedCategoryTree(
        mapping=mapping,
        roots=roots,
        children=children_flat,
    )
