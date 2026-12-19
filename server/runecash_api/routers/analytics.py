"""Deterministic per-currency SQL analytics endpoints (never sums across currencies)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from runecash_api.auth import require_agent_read
from runecash_api.config import TokenRecord
from runecash_api.db import get_conn
from runecash_api.domain import (
    TX_STATUSES,
    parse_filter_timestamp,
    validate_origin,
    validate_uuidv7,
)
from runecash_api.errors import ApiError

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])

VALID_GROUP_BY = frozenset({"parent_category", "category", "account", "day", "month"})


@router.get("/summary")
def analytics_summary(
    from_ts: str | None = Query(default=None, alias="from"),
    to_ts: str | None = Query(default=None, alias="to"),
    group_by: str = "parent_category",
    account_id: str | None = None,
    status: str = "confirmed",
    origin: str | None = None,
    auth: TokenRecord = Depends(require_agent_read),
) -> dict[str, Any]:
    _ = auth
    if group_by not in VALID_GROUP_BY:
        raise ApiError(
            "invalid_field",
            f"Query parameter 'group_by' must be one of: {', '.join(sorted(VALID_GROUP_BY))}",
            status_code=400,
            details={"group_by": group_by},
        )
    if status not in TX_STATUSES:
        raise ApiError(
            "invalid_field",
            "Query parameter 'status' must be 'confirmed' or 'draft'",
            status_code=400,
        )

    conditions = [
        "t.deleted_at IS NULL",
        "a.deleted_at IS NULL",
        "t.type IN ('expense', 'income')",
        "t.status = %s",
    ]
    params: list[Any] = [status]

    if from_ts is not None:
        conditions.append("t.occurred_at >= %s")
        params.append(parse_filter_timestamp(from_ts, "from", end_of_day=False))

    if to_ts is not None:
        conditions.append("t.occurred_at <= %s")
        params.append(parse_filter_timestamp(to_ts, "to", end_of_day=True))

    if account_id is not None:
        validate_uuidv7(account_id, "account_id")
        conditions.append("t.account_id = %s")
        params.append(account_id)

    if origin is not None:
        if origin == "agent:":
            conditions.append("t.origin LIKE %s")
            params.append("agent:%")
        else:
            validate_origin(origin)
            conditions.append("t.origin = %s")
            params.append(origin)

    where_sql = " AND ".join(conditions)

    if group_by == "parent_category":
        joins_sql = (
            "LEFT JOIN categories c ON c.id = t.category_id "
            "LEFT JOIN categories p ON p.id = c.parent_id"
        )
        key_expr = "COALESCE(p.id::TEXT, c.id::TEXT, 'uncategorized')"
        label_expr = "COALESCE(p.name, c.name, 'Uncategorized')"
    elif group_by == "category":
        joins_sql = "LEFT JOIN categories c ON c.id = t.category_id"
        key_expr = "COALESCE(c.id::TEXT, 'uncategorized')"
        label_expr = "COALESCE(c.name, 'Uncategorized')"
    elif group_by == "account":
        joins_sql = ""
        key_expr = "a.id::TEXT"
        label_expr = "a.name"
    elif group_by == "day":
        joins_sql = ""
        key_expr = "to_char(t.occurred_at AT TIME ZONE 'UTC', 'YYYY-MM-DD')"
        label_expr = key_expr
    else:  # month
        joins_sql = ""
        key_expr = "to_char(t.occurred_at AT TIME ZONE 'UTC', 'YYYY-MM')"
        label_expr = key_expr

    with get_conn() as conn:
        currency_rows = conn.execute(
            f"""
            SELECT
                a.currency,
                COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount_minor ELSE 0 END), 0)::BIGINT
                    AS income_minor,
                COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount_minor ELSE 0 END), 0)::BIGINT
                    AS expense_minor,
                (
                    COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount_minor ELSE 0 END), 0)
                    - COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount_minor ELSE 0 END), 0)
                )::BIGINT AS net_minor,
                COUNT(*)::BIGINT AS transaction_count
            FROM transactions t
            JOIN accounts a ON a.id = t.account_id
            WHERE {where_sql}
            GROUP BY a.currency
            ORDER BY a.currency ASC
            """,
            params,
        ).fetchall()

        group_rows = conn.execute(
            f"""
            SELECT
                a.currency,
                {key_expr} AS group_key,
                {label_expr} AS group_label,
                COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount_minor ELSE 0 END), 0)::BIGINT
                    AS income_minor,
                COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount_minor ELSE 0 END), 0)::BIGINT
                    AS expense_minor,
                (
                    COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount_minor ELSE 0 END), 0)
                    - COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount_minor ELSE 0 END), 0)
                )::BIGINT AS net_minor,
                COUNT(*)::BIGINT AS transaction_count
            FROM transactions t
            JOIN accounts a ON a.id = t.account_id
            {joins_sql}
            WHERE {where_sql}
            GROUP BY a.currency, {key_expr}, {label_expr}
            ORDER BY a.currency ASC, expense_minor DESC, income_minor DESC, group_key ASC
            """,
            params,
        ).fetchall()

    groups_by_currency: dict[str, list[dict[str, Any]]] = {}
    for row in group_rows:
        cur = str(row["currency"])
        groups_by_currency.setdefault(cur, []).append(
            {
                "key": str(row["group_key"]),
                "label": str(row["group_label"]),
                "income_minor": int(row["income_minor"]),
                "expense_minor": int(row["expense_minor"]),
                "net_minor": int(row["net_minor"]),
                "transaction_count": int(row["transaction_count"]),
            }
        )

    currencies: list[dict[str, Any]] = []
    by_currency: dict[str, dict[str, int]] = {}
    for row in currency_rows:
        cur = str(row["currency"])
        income_minor = int(row["income_minor"])
        expense_minor = int(row["expense_minor"])
        net_minor = int(row["net_minor"])
        currencies.append(
            {
                "currency": cur,
                "income_minor": income_minor,
                "expense_minor": expense_minor,
                "net_minor": net_minor,
                "transaction_count": int(row["transaction_count"]),
                "groups": groups_by_currency.get(cur, []),
            }
        )
        by_currency[cur] = {
            "income_minor": income_minor,
            "expense_minor": expense_minor,
            "net_minor": net_minor,
        }

    return {
        "from": from_ts,
        "to": to_ts,
        "group_by": group_by,
        "status": status,
        "currencies": currencies,
        "by_currency": by_currency,
    }
