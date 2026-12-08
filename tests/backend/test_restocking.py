"""
Tests for restocking order API endpoints.
"""
from datetime import datetime, timedelta

import pytest


def forecasts_by_sku(client):
    """Map SKU to demand forecast, the server's source of price and lead time."""
    return {f["item_sku"]: f for f in client.get("/api/demand").json()}


class TestRestockingOrderEndpoints:
    """Test suite for restocking order endpoints."""

    def test_get_restocking_orders_empty(self, client):
        """Test that no restocking orders exist before any are placed."""
        response = client.get("/api/restocking-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restocking_order(self, client):
        """Test placing a valid restocking order."""
        response = client.post("/api/restocking-orders", json={
            "items": [{"sku": "WDG-001", "quantity": 10}],
            "budget": 1000
        })
        assert response.status_code == 201

        order = response.json()
        for field in ["id", "order_number", "submitted_at", "items", "total_cost",
                      "budget", "lead_time_days", "expected_delivery", "status"]:
            assert field in order
        assert order["order_number"] == "RST-0001"
        assert order["status"] == "Submitted"
        assert order["budget"] == 1000

        item = order["items"][0]
        assert item["sku"] == "WDG-001"
        assert item["name"] == "Industrial Widget Type A"
        assert item["quantity"] == 10

    def test_restocking_order_total_calculation(self, client):
        """Test that line totals and the order total match server unit costs."""
        forecasts = forecasts_by_sku(client)
        response = client.post("/api/restocking-orders", json={
            "items": [{"sku": "WDG-001", "quantity": 10}, {"sku": "GSK-203", "quantity": 4}],
            "budget": 10000
        })
        order = response.json()

        expected_total = 0
        for item in order["items"]:
            unit_cost = forecasts[item["sku"]]["unit_cost"]
            assert item["unit_cost"] == unit_cost
            assert abs(item["line_total"] - item["quantity"] * unit_cost) < 0.01
            expected_total += item["line_total"]
        assert abs(order["total_cost"] - expected_total) < 0.01

    def test_restocking_order_ignores_client_prices(self, client):
        """Test that prices and lead times sent by the client are ignored."""
        forecasts = forecasts_by_sku(client)
        response = client.post("/api/restocking-orders", json={
            "items": [{"sku": "WDG-001", "quantity": 10, "unit_cost": 0.01, "lead_time_days": 1}],
            "budget": 1000
        })
        assert response.status_code == 201

        item = response.json()["items"][0]
        assert item["unit_cost"] == forecasts["WDG-001"]["unit_cost"]
        assert item["lead_time_days"] == forecasts["WDG-001"]["lead_time_days"]

    def test_restocking_order_lead_time_calculation(self, client):
        """Test that order lead time is the slowest item's and sets expected delivery."""
        forecasts = forecasts_by_sku(client)
        skus = ["WDG-001", "FLT-405", "VLV-506"]
        response = client.post("/api/restocking-orders", json={
            "items": [{"sku": sku, "quantity": 1} for sku in skus],
            "budget": 10000
        })
        order = response.json()

        slowest = max(forecasts[sku]["lead_time_days"] for sku in skus)
        assert order["lead_time_days"] == slowest

        submitted = datetime.fromisoformat(order["submitted_at"])
        expected = datetime.fromisoformat(order["expected_delivery"])
        assert expected - submitted == timedelta(days=slowest)

    def test_get_restocking_orders_newest_first(self, client):
        """Test that placed orders are listed newest first."""
        for sku in ["WDG-001", "GSK-203"]:
            client.post("/api/restocking-orders", json={
                "items": [{"sku": sku, "quantity": 1}],
                "budget": 1000
            })

        response = client.get("/api/restocking-orders")
        assert response.status_code == 200

        data = response.json()
        assert [o["order_number"] for o in data] == ["RST-0002", "RST-0001"]
        assert data[0]["items"][0]["sku"] == "GSK-203"

    def test_create_restocking_order_unknown_sku(self, client):
        """Test that an unknown SKU is rejected and nothing is stored."""
        response = client.post("/api/restocking-orders", json={
            "items": [{"sku": "NOPE-999", "quantity": 1}],
            "budget": 1000
        })
        assert response.status_code == 400
        assert "unknown sku" in response.json()["detail"].lower()
        assert client.get("/api/restocking-orders").json() == []

    def test_create_restocking_order_over_budget(self, client):
        """Test that an order costing more than its budget is rejected."""
        response = client.post("/api/restocking-orders", json={
            "items": [{"sku": "WDG-001", "quantity": 10}],
            "budget": 100
        })
        assert response.status_code == 400
        assert "exceeds budget" in response.json()["detail"].lower()
        assert client.get("/api/restocking-orders").json() == []

    def test_create_restocking_order_exactly_at_budget(self, client):
        """Test that an order totalling exactly the budget is accepted."""
        unit_cost = forecasts_by_sku(client)["WDG-001"]["unit_cost"]
        budget = round(10 * unit_cost, 2)
        response = client.post("/api/restocking-orders", json={
            "items": [{"sku": "WDG-001", "quantity": 10}],
            "budget": budget
        })
        assert response.status_code == 201
        assert response.json()["total_cost"] == budget

    def test_create_restocking_order_duplicate_sku(self, client):
        """Test that the same SKU listed twice is rejected."""
        response = client.post("/api/restocking-orders", json={
            "items": [{"sku": "WDG-001", "quantity": 1}, {"sku": "WDG-001", "quantity": 2}],
            "budget": 1000
        })
        assert response.status_code == 400
        assert "duplicate sku" in response.json()["detail"].lower()
        assert client.get("/api/restocking-orders").json() == []

    def test_create_restocking_order_quantity_above_shortfall(self, client):
        """Test that ordering more than the forecast shortfall is rejected."""
        forecast = forecasts_by_sku(client)["WDG-001"]
        shortfall = forecast["forecasted_demand"] - forecast["current_demand"]
        response = client.post("/api/restocking-orders", json={
            "items": [{"sku": "WDG-001", "quantity": shortfall + 1}],
            "budget": 1000000
        })
        assert response.status_code == 400
        assert "exceeds forecast shortfall" in response.json()["detail"].lower()

    def test_create_restocking_order_full_shortfall_accepted(self, client):
        """Test that ordering exactly the forecast shortfall is accepted."""
        forecast = forecasts_by_sku(client)["WDG-001"]
        shortfall = forecast["forecasted_demand"] - forecast["current_demand"]
        response = client.post("/api/restocking-orders", json={
            "items": [{"sku": "WDG-001", "quantity": shortfall}],
            "budget": 1000000
        })
        assert response.status_code == 201
        assert response.json()["items"][0]["quantity"] == shortfall

    def test_create_restocking_order_no_shortfall_sku(self, client):
        """Test that an item with falling demand (no shortfall) can't be ordered."""
        forecast = forecasts_by_sku(client)["MTR-304"]
        assert forecast["forecasted_demand"] <= forecast["current_demand"]
        response = client.post("/api/restocking-orders", json={
            "items": [{"sku": "MTR-304", "quantity": 1}],
            "budget": 10000
        })
        assert response.status_code == 400
        assert "shortfall 0" in response.json()["detail"].lower()

    @pytest.mark.parametrize("payload", [
        {"items": [], "budget": 1000},
        {"items": [{"sku": "WDG-001", "quantity": 0}], "budget": 1000},
        {"items": [{"sku": "WDG-001", "quantity": -5}], "budget": 1000},
        {"items": [{"sku": "WDG-001", "quantity": 1}], "budget": 0},
        {"items": [{"sku": "WDG-001"}], "budget": 1000},
    ])
    def test_create_restocking_order_invalid_payload(self, client, payload):
        """Test that malformed requests fail validation."""
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 422
