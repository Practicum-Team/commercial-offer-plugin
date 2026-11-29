from pathlib import Path

import pytest

from commercial_offer import storage


def test_commit_profile_idempotent(committed_profile: str):
    from sqlalchemy import select, func
    from commercial_offer.schemas import Product

    SessionLocal = storage.make_session_factory(committed_profile)
    with SessionLocal() as s:
        n1 = s.execute(select(func.count()).select_from(Product)).scalar()
    # повторный коммит того же
    res = storage.commit_profile(
        profile_name="company_a", db_url=committed_profile,
        products=[], prices=[], rules=[], cases=[],
    )
    assert res.ok
    with SessionLocal() as s:
        n2 = s.execute(select(func.count()).select_from(Product)).scalar()
    assert n1 == n2 == 2


@pytest.mark.parametrize("explicit_price_id", [True, False])
def test_reimport_updates_records_without_duplicates(tmp_path: Path, explicit_price_id):
    import json
    from sqlalchemy import select
    from commercial_offer.schemas import Case, Price, Product, Profile, Rule

    db_url = f"sqlite:///{tmp_path / 'reimport.sqlite3'}"
    products = [{"product_id": "1", "name": "Original", "description": "Old"}]
    prices = [{"product_id": "1", "amount": "700", "currency": "RUB",
               "_source_row": 2, "valid_until": "2026-12-31"}]
    if explicit_price_id:
        prices[0]["price_id"] = "price1"
    rules = [{"rule_id": "1", "applies_to": "all", "rule_type": "limit",
              "description": "Original rule"}]
    cases = [{"case_id": "1", "text": "Original case"}]
    data = dict(products=products, prices=prices, rules=rules, cases=cases)
    for profile in ("company_a", "company_b"):
        result = storage.commit_profile(profile, db_url, **data)
        assert result.ok, result.errors

    models = (Product, Price, Rule, Case)
    SessionLocal = storage.make_session_factory(db_url)
    with SessionLocal() as session:
        original_ids = {model: session.scalars(select(model.id).where(
            model.profile_id == "company_a")).one() for model in models}

    products[0].update(name="Updated", description=None)
    products.append({"product_id": "2", "name": "New product"})
    prices[0].update(amount="900", valid_until=None, price_version="2")
    rules[0]["description"] = "Updated rule"
    cases[0].update(text="Updated case", is_fictional=1)
    for _ in range(2):
        result = storage.commit_profile("company_a", db_url, **data,
                                        profile_payload={"currency": "RUB"})
        assert result.ok, result.errors
        assert result.counts == {"products": 2, "prices": 1, "rules": 1, "cases": 1}

    with SessionLocal() as session:
        for model in models:
            rows = session.scalars(select(model).where(
                model.profile_id == "company_a").order_by(model.id)).all()
            assert len(rows) == (2 if model is Product else 1)
            assert rows[0].id == original_ids[model]
            assert len(session.scalars(select(model).where(
                model.profile_id == "company_b")).all()) == 1
        product = session.get(Product, original_ids[Product])
        assert product.name == "Updated" and product.description is None
        price = session.get(Price, original_ids[Price])
        assert price.amount == "900" and price.valid_until is None
        assert price.price_version == "2"
        assert session.get(Rule, original_ids[Rule]).description == "Updated rule"
        case = session.get(Case, original_ids[Case])
        assert case.text == "Updated case" and case.is_fictional == 1
        other_price = session.scalars(select(Price).where(
            Price.profile_id == "company_b")).one()
        assert other_price.amount == "700"
        assert json.loads(session.get(Profile, "company_a").payload) == {"currency": "RUB"}


def test_failed_reimport_rolls_back_updates(committed_profile: str):
    from sqlalchemy import select
    from commercial_offer.schemas import Product

    result = storage.commit_profile(
        "company_a", committed_profile,
        products=[{"product_id": "32", "name": "Changed"},
                  {"product_id": "new", "name": "New"}],
        prices=[{"product_id": "32", "amount": "900", "_source_row": 2}],
        rules=[], cases=[],
    )
    assert not result.ok
    SessionLocal = storage.make_session_factory(committed_profile)
    with SessionLocal() as session:
        products = session.scalars(select(Product).where(
            Product.profile_id == "company_a")).all()
        assert {p.product_id for p in products} == {"32", "40"}
        assert next(p for p in products if p.product_id == "32").name == "Чистка ноутбука"


def test_commit_profile_creates_db(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'x.sqlite3'}"
    res = storage.commit_profile(
        profile_name="p", db_url=db_url,
        products=[{"product_id": "1", "name": "A"}],
        prices=[], rules=[], cases=[],
        profile_payload={"currency": "RUB"},
    )
    assert res.ok and res.counts["products"] == 1
    assert (tmp_path / "x.sqlite3").exists()

def test_commit_profile_keeps_additional_catalog_columns(tmp_path: Path):
    import json
    from sqlalchemy import select
    from commercial_offer.schemas import Product

    db_url = f"sqlite:///{tmp_path / 'payload.sqlite3'}"
    result = storage.commit_profile(
        profile_name="p", db_url=db_url,
        products=[{
            "product_id": "1",
            "name": "Маршрутизатор",
            "характеристики": "Wi-Fi 6",
            "_payload_columns": ["характеристики"],
        }],
        prices=[], rules=[], cases=[],
    )
    assert result.ok, result.errors
    SessionLocal = storage.make_session_factory(db_url)
    with SessionLocal() as session:
        product = session.execute(select(Product)).scalar_one()
    assert json.loads(product.payload) == {"характеристики": "Wi-Fi 6"}
