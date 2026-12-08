"""
Tests for restocking API endpoints.
"""
import pytest

import main


@pytest.fixture(autouse=True)
def clear_restock_orders():
    """Restock orders live in a module-level list; reset it so tests stay independent."""
    main.restock_orders.clear()
    yield
    main.restock_orders.clear()


class TestRestockingEndpoints:
    """Test suite for restocking-related endpoints."""

    def test_demand_forecasts_have_cost_and_lead_time(self, client):
        """Test that forecasts expose the unit cost and lead time used for restocking."""
        response = client.get("/api/demand")
        assert response.status_code == 200

        for forecast in response.json():
            assert isinstance(forecast["unit_cost"], (int, float))
            assert forecast["unit_cost"] > 0
            assert isinstance(forecast["lead_time_days"], int)
            assert forecast["lead_time_days"] > 0

    def test_get_restock_orders_empty(self, client):
        """Test that no restock orders exist initially."""
        response = client.get("/api/restock-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restock_order(self, client):
        """Test submitting a restock order computes totals and lead time server-side."""
        payload = {
            "budget": 10000,
            "items": [
                {"sku": "WDG-001", "quantity": 100},  # 12.50, 7 days
                {"sku": "GSK-203", "quantity": 50},   # 4.20, 5 days
            ],
        }
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 201

        order = response.json()
        assert order["status"] == "Submitted"
        assert order["order_number"].startswith("RST-")
        assert len(order["items"]) == 2
        assert abs(order["total_cost"] - (100 * 12.50 + 50 * 4.20)) < 0.01
        # Lead time is the slowest item's lead time
        assert order["lead_time_days"] == 7
        assert "T" in order["submitted_date"]
        assert "T" in order["expected_delivery"]
        assert order["expected_delivery"] > order["submitted_date"]

        for item in order["items"]:
            assert abs(item["line_total"] - item["quantity"] * item["unit_cost"]) < 0.01

    def test_created_order_is_listed_most_recent_first(self, client):
        """Test that submitted orders appear in the list, newest first."""
        client.post("/api/restock-orders", json={"budget": 1000, "items": [{"sku": "FLT-405", "quantity": 10}]})
        client.post("/api/restock-orders", json={"budget": 1000, "items": [{"sku": "GSK-203", "quantity": 10}]})

        response = client.get("/api/restock-orders")
        assert response.status_code == 200

        data = response.json()
        assert len(data) == 2
        assert data[0]["items"][0]["sku"] == "GSK-203"
        assert data[1]["items"][0]["sku"] == "FLT-405"
        assert data[0]["id"] != data[1]["id"]

    def test_create_restock_order_over_budget(self, client):
        """Test that an order costing more than the budget is rejected."""
        payload = {"budget": 100, "items": [{"sku": "MTR-304", "quantity": 1}]}  # 425.00
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert "budget" in response.json()["detail"].lower()
        assert client.get("/api/restock-orders").json() == []

    def test_create_restock_order_unknown_sku(self, client):
        """Test that an unknown SKU is rejected."""
        payload = {"budget": 1000, "items": [{"sku": "NOPE-999", "quantity": 1}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400
        assert "unknown sku" in response.json()["detail"].lower()

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_create_restock_order_non_positive_quantity(self, client, quantity):
        """Test that zero or negative quantities are rejected."""
        payload = {"budget": 1000, "items": [{"sku": "WDG-001", "quantity": quantity}]}
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400

    def test_create_restock_order_empty_items(self, client):
        """Test that an order without items is rejected."""
        response = client.post("/api/restock-orders", json={"budget": 1000, "items": []})
        assert response.status_code == 400

    def test_create_restock_order_duplicate_sku(self, client):
        """Test that the same SKU twice in one order is rejected."""
        payload = {
            "budget": 10000,
            "items": [{"sku": "WDG-001", "quantity": 1}, {"sku": "WDG-001", "quantity": 2}],
        }
        response = client.post("/api/restock-orders", json=payload)
        assert response.status_code == 400

    def test_create_restock_order_missing_fields(self, client):
        """Test that a malformed payload fails validation."""
        response = client.post("/api/restock-orders", json={"items": []})
        assert response.status_code == 422
