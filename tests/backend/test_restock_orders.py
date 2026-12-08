"""
Tests for restocking order API endpoints.
"""
from datetime import datetime, timedelta

import pytest

import mock_data


@pytest.fixture(autouse=True)
def clear_restock_orders():
    """Restock orders live in memory, so clear them to keep tests independent."""
    mock_data.restock_orders.clear()
    yield
    mock_data.restock_orders.clear()


def forecast_by_sku(client, sku):
    forecasts = client.get("/api/demand").json()
    return next(f for f in forecasts if f["item_sku"] == sku)


class TestRestockOrderEndpoints:
    """Test suite for restocking-related endpoints."""

    def test_demand_forecasts_include_restock_fields(self, client):
        """Forecasts carry the data the restocking tab needs."""
        response = client.get("/api/demand")
        assert response.status_code == 200

        for forecast in response.json():
            assert forecast["quantity_on_hand"] >= 0
            assert forecast["unit_cost"] > 0
            assert forecast["lead_time_days"] > 0

    def test_create_restock_order(self, client):
        """A valid order is created with totals computed from server data."""
        wdg = forecast_by_sku(client, "WDG-001")
        flt = forecast_by_sku(client, "FLT-405")
        payload = {
            "budget": 10000,
            "items": [
                {"item_sku": "WDG-001", "quantity": 10},
                {"item_sku": "FLT-405", "quantity": 20},
            ],
        }

        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 201

        order = response.json()
        assert order["order_number"] == "RST-0001"
        assert order["status"] == "Submitted"
        assert order["budget"] == 10000
        assert len(order["items"]) == 2

        expected_total = round(10 * wdg["unit_cost"] + 20 * flt["unit_cost"], 2)
        assert order["total_cost"] == expected_total

        # The order arrives when its slowest line arrives.
        expected_lead_time = max(wdg["lead_time_days"], flt["lead_time_days"])
        assert order["lead_time_days"] == expected_lead_time

        created = datetime.fromisoformat(order["created_date"])
        delivery = datetime.fromisoformat(order["expected_delivery"])
        assert delivery - created == timedelta(days=expected_lead_time)

    def test_create_restock_order_ignores_client_prices(self, client):
        """Unit cost comes from the server, even if the client sends one."""
        wdg = forecast_by_sku(client, "WDG-001")
        payload = {
            "budget": 10000,
            "items": [{"item_sku": "WDG-001", "quantity": 1, "unit_cost": 0.01}],
        }

        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 201
        assert response.json()["items"][0]["unit_cost"] == wdg["unit_cost"]

    def test_create_restock_order_empty_items(self, client):
        """An order with no items is rejected."""
        response = client.post("/api/restock-orders", json={"budget": 1000, "items": []})
        assert response.status_code == 400

    def test_create_restock_order_unknown_sku(self, client):
        """An unknown SKU is rejected."""
        payload = {"budget": 1000, "items": [{"item_sku": "NOPE-000", "quantity": 1}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert "NOPE-000" in response.json()["detail"]

    def test_create_restock_order_duplicate_sku(self, client):
        """The same SKU twice is rejected."""
        payload = {
            "budget": 10000,
            "items": [
                {"item_sku": "WDG-001", "quantity": 1},
                {"item_sku": "WDG-001", "quantity": 2},
            ],
        }
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_create_restock_order_invalid_quantity(self, client, quantity):
        """Zero or negative quantity is rejected."""
        payload = {"budget": 1000, "items": [{"item_sku": "WDG-001", "quantity": quantity}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400

    def test_create_restock_order_over_budget(self, client):
        """A total above the budget is rejected and nothing is stored."""
        payload = {"budget": 1, "items": [{"item_sku": "WDG-001", "quantity": 10}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert client.get("/api/restock-orders").json() == []

    @pytest.mark.parametrize("budget", ["NaN", "Infinity", -1, 50001])
    def test_create_restock_order_invalid_budget(self, client, budget):
        """NaN would make the over-budget check pass for any total, so budgets are bounded."""
        # Raw JSON text, because the test client refuses to encode NaN itself.
        body = '{"budget": %s, "items": [{"item_sku": "WDG-001", "quantity": 1000}]}' % budget
        response = client.post(
            "/api/restock-orders", content=body, headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 400
        assert client.get("/api/restock-orders").json() == []

    def test_create_restock_order_missing_fields(self, client):
        """A malformed body fails validation."""
        response = client.post("/api/restock-orders", json={"items": []})
        assert response.status_code == 422

    def test_parallel_orders_get_unique_numbers(self, client):
        """Order numbers come from the list length, so parallel requests must not share one."""
        from concurrent.futures import ThreadPoolExecutor

        payload = {"budget": 10000, "items": [{"item_sku": "FLT-405", "quantity": 1}]}
        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda _: client.post("/api/restock-orders", json=payload), range(40)))

        assert all(r.status_code == 201 for r in responses)
        numbers = [r.json()["order_number"] for r in responses]
        assert len(set(numbers)) == 40

    def test_get_restock_orders_newest_first(self, client):
        """Submitted orders are listed, newest first."""
        assert client.get("/api/restock-orders").json() == []

        for sku in ("WDG-001", "FLT-405"):
            payload = {"budget": 10000, "items": [{"item_sku": sku, "quantity": 1}]}
            assert client.post("/api/restock-orders", json=payload).status_code == 201

        response = client.get("/api/restock-orders")
        assert response.status_code == 200
        orders = response.json()
        assert [o["order_number"] for o in orders] == ["RST-0002", "RST-0001"]
