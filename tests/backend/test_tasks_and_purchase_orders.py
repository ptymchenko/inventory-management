"""
Tests for task and purchase order API endpoints.
"""
import pytest

import mock_data


@pytest.fixture(autouse=True)
def reset_in_memory_data():
    """Tasks and new purchase orders live in memory, so restore them to keep tests independent."""
    original_purchase_orders = list(mock_data.purchase_orders)
    mock_data.tasks.clear()
    yield
    mock_data.tasks.clear()
    mock_data.purchase_orders[:] = original_purchase_orders


def valid_task():
    return {"title": "Check stock", "priority": "high", "dueDate": "2025-10-08"}


def valid_po(backlog_item_id="1"):
    return {
        "backlog_item_id": backlog_item_id,
        "supplier_name": "Acme Supply",
        "quantity": 350,
        "unit_cost": 12.5,
        "expected_delivery_date": "2025-11-01",
        "notes": "Rush",
    }


class TestTaskEndpoints:
    """Test suite for task endpoints."""

    def test_get_tasks_empty(self, client):
        response = client.get("/api/tasks")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_task(self, client):
        response = client.post("/api/tasks", json=valid_task())
        assert response.status_code == 201
        task = response.json()
        assert task["title"] == "Check stock"
        assert task["status"] == "pending"
        # API ids start high so they never collide with the client's sample task ids
        assert task["id"] >= 1000

    def test_create_task_ids_are_unique_and_newest_first(self, client):
        first = client.post("/api/tasks", json=valid_task()).json()
        second = client.post("/api/tasks", json=valid_task()).json()
        assert first["id"] != second["id"]
        assert [t["id"] for t in client.get("/api/tasks").json()] == [second["id"], first["id"]]

    def test_create_task_trims_title(self, client):
        task = client.post("/api/tasks", json={**valid_task(), "title": "  Check stock  "}).json()
        assert task["title"] == "Check stock"

    @pytest.mark.parametrize("override", [
        {"title": "   "},
        {"priority": "urgent"},
        {"dueDate": "08/10/2025"},
    ])
    def test_create_task_rejects_invalid_input(self, client, override):
        response = client.post("/api/tasks", json={**valid_task(), **override})
        assert response.status_code == 400
        assert mock_data.tasks == []

    def test_toggle_task(self, client):
        task_id = client.post("/api/tasks", json=valid_task()).json()["id"]
        assert client.patch(f"/api/tasks/{task_id}").json()["status"] == "completed"
        assert client.patch(f"/api/tasks/{task_id}").json()["status"] == "pending"

    def test_delete_task(self, client):
        task_id = client.post("/api/tasks", json=valid_task()).json()["id"]
        assert client.delete(f"/api/tasks/{task_id}").status_code == 204
        assert client.get("/api/tasks").json() == []

    def test_toggle_and_delete_unknown_task_return_404(self, client):
        assert client.patch("/api/tasks/99999").status_code == 404
        assert client.delete("/api/tasks/99999").status_code == 404

    def test_ids_are_not_reused_after_delete(self, client):
        first = client.post("/api/tasks", json=valid_task()).json()["id"]
        second = client.post("/api/tasks", json=valid_task()).json()["id"]
        client.delete(f"/api/tasks/{first}")
        third = client.post("/api/tasks", json=valid_task()).json()["id"]
        assert third not in (first, second)


class TestPurchaseOrderEndpoints:
    """Test suite for purchase order endpoints."""

    def test_create_purchase_order(self, client):
        response = client.post("/api/purchase-orders", json=valid_po())
        assert response.status_code == 201
        po = response.json()
        assert po["backlog_item_id"] == "1"
        assert po["status"] == "Pending"
        assert po["supplier_name"] == "Acme Supply"

    def test_created_purchase_order_can_be_fetched_and_flags_backlog(self, client):
        po = client.post("/api/purchase-orders", json=valid_po("2")).json()
        assert client.get("/api/purchase-orders/2").json()["id"] == po["id"]
        backlog = {b["id"]: b for b in client.get("/api/backlog").json()}
        assert backlog["2"]["has_purchase_order"] is True

    def test_second_purchase_order_for_same_item_is_rejected(self, client):
        assert client.post("/api/purchase-orders", json=valid_po()).status_code == 201
        assert client.post("/api/purchase-orders", json=valid_po()).status_code == 409

    def test_purchase_order_ids_are_unique(self, client):
        first = client.post("/api/purchase-orders", json=valid_po("1")).json()
        second = client.post("/api/purchase-orders", json=valid_po("2")).json()
        assert first["id"] != second["id"]

    def test_unknown_backlog_item_returns_404(self, client):
        assert client.post("/api/purchase-orders", json=valid_po("does-not-exist")).status_code == 404

    @pytest.mark.parametrize("override", [
        {"supplier_name": "  "},
        {"quantity": 0},
        {"quantity": -5},
        {"unit_cost": 0},
        {"unit_cost": -1},
        {"expected_delivery_date": "next week"},
    ])
    def test_create_purchase_order_rejects_invalid_input(self, client, override):
        response = client.post("/api/purchase-orders", json={**valid_po(), **override})
        assert response.status_code == 400
        assert client.get("/api/purchase-orders/1").status_code == 404

    def test_get_purchase_order_without_one_returns_404(self, client):
        assert client.get("/api/purchase-orders/1").status_code == 404
