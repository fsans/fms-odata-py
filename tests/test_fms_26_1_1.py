"""FileMaker Server 26.1.1 support.

Ports ``tests/unit/fms-26-1-1.test.ts`` from fms-odata-js.
"""

from __future__ import annotations

from urllib.parse import unquote

import httpx
import pytest

from fms_odata import quote_name
from fms_odata_spec import (
    ApplyFilterTransformation,
    ApplyOrderByTransformation,
    ApplyTopTransformation,
    CountAggregateExpression,
    GroupByExpression,
    OrderByClause,
)
from fms_odata_spec.query_options import GroupByTransformation

from .conftest import BASE, json_response, make_client, text_response


def _db(body=None):
    return make_client(lambda req: json_response(body or {}))


def _apply_of(url: str) -> str:
    return unquote(url.split("$apply=")[1])


@pytest.mark.parametrize("version,expected", [("26.1.0", False), ("26.1.1", True)])
def test_exact_release_gate(version, expected):
    xml = (
        '<edmx:Edmx xmlns:edmx="x"><edmx:DataServices><Schema Namespace="n">'
        f'<Annotation Term="Org.OData.Core.V1.ProductVersion" String="{version}"/>'
        "</Schema></edmx:DataServices></edmx:Edmx>"
    )
    db = make_client(lambda req: text_response(xml))
    assert db.has_feature_release("applyCount") is expected


def test_count_aggregate_has_no_field():
    db = _db()
    for expression in (
        {"function": "$count", "alias": "Total"},
        CountAggregateExpression(function="$count", alias="Total"),
    ):
        url = db.from_("orders").aggregate([expression]).to_url()
        assert "$apply=aggregate($count%20as%20Total)" in url


def test_names_with_spaces_or_non_ascii_are_quoted():
    url = (
        _db()
        .from_("orders")
        .group_by(
            ["Product ID", '"Quoted Already"', "Region"],
            [{"field": "Line Total", "function": "sum", "alias": "Total"}],
        )
        .to_url()
    )
    assert _apply_of(url) == (
        'groupby(("Product ID","Quoted Already",Region),'
        'aggregate("Line Total" with sum as Total))'
    )
    assert quote_name("位置") == '"位置"'


def test_apply_chain():
    url = (
        _db()
        .from_("orders")
        .apply_chain(
            [
                ApplyFilterTransformation(type="filter", filter="Total gt 100"),
                GroupByTransformation(
                    type="groupby",
                    expression=GroupByExpression(
                        fields=["Product ID"],
                        aggregate=[CountAggregateExpression(function="$count", alias="N")],
                    ),
                ),
                ApplyOrderByTransformation(
                    type="orderby", orderby=[OrderByClause(field="N", direction="desc")]
                ),
                ApplyTopTransformation(type="top", count=5),
            ]
        )
        .to_url()
    )
    assert _apply_of(url) == (
        'filter(Total gt 100)/groupby(("Product ID"),aggregate($count as N))'
        "/orderby(N desc)/top(5)"
    )


def test_apply_chain_rejects_empty_list():
    with pytest.raises(ValueError, match="at least one"):
        _db().from_("orders").apply_chain([])


def test_nested_expand_and_count():
    url = (
        _db()
        .from_("orders")
        .expand("Lines", lambda q: q.count().expand("Product"))
        .to_url()
    )
    assert "$expand=Lines($expand=Product;$count=true)" in url


def test_count_and_type_keys_pass_through():
    row = {"Lines@count": 3, "Lines": [], "Total@type": "Decimal"}
    assert _db({"value": [row]}).from_("orders").get().value[0] == row


def test_delete_all_webhooks_requires_confirm():
    calls = []
    db = make_client(lambda req: calls.append(req) or json_response({}))
    with pytest.raises(TypeError, match="confirm"):
        db.webhooks().delete_all()
    assert not calls


def test_delete_all_webhooks_posts_without_body():
    captured: list[httpx.Request] = []
    db = make_client(lambda req: captured.append(req) or json_response({}))
    db.delete_all_webhooks(confirm=True)
    assert str(captured[0].url) == f"{BASE}/Webhook.DeleteAll"
    assert captured[0].method == "POST"
    assert captured[0].content == b""


def test_delete_all_webhooks_accepts_empty_json_body():
    # Observed on FMS 26.1.1: 200, content-type application/json, no body
    db = make_client(
        lambda req: text_response("", headers={"content-type": "application/json"})
    )
    assert db.delete_all_webhooks(confirm=True) is None
