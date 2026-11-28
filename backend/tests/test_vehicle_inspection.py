"""REP-2A: vehicle condition inspection tests."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import create_engine

import main

KEY = "rep2a-secret"


@pytest.fixture
def client(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'inspection.db'}",
        connect_args={"check_same_thread": False},
    )
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setenv("STAFF_API_KEY", KEY)
    with TestClient(main.app) as test_client:
        yield test_client
    engine.dispose()


def headers():
    return {"X-Staff-Key": KEY}


def first_vehicle(client):
    return client.get("/staff/maintenance/vehicles", headers=headers()).json()[0]["id"]


def inspect(client, vid, **overrides):
    payload = {"inspection_type": "routine", "mileage": 42000, "fuel_level": 75,
               "condition": "good", "notes": "Interior clean"}
    payload.update(overrides)
    return client.post(f"/staff/vehicles/{vid}/inspections", headers=headers(), json=payload)


def book(client, vid):
    start = date.today() + timedelta(days=3)
    response = client.post("/reservations", json={
        "vehicle_id": vid,
        "customer_name": "Inspection Test",
        "driver_license_number": "D1234567",
        "driver_license_expiry": (start + timedelta(days=400)).isoformat(),
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=2)).isoformat(),
    })
    assert response.status_code == 201, response.text
    return response.json()


def test_staff_key_required(client):
    vid = client.get("/vehicles").json()[0]["id"]
    assert client.get(f"/staff/vehicles/{vid}/inspections").status_code == 401
    assert client.post(f"/staff/vehicles/{vid}/inspections", json={
        "inspection_type": "routine", "mileage": 1, "fuel_level": 50, "condition": "good",
    }).status_code == 401
    assert client.get(f"/staff/vehicles/{vid}/inspections",
                      headers={"X-Staff-Key": "wrong"}).status_code == 401


def test_record_and_view_inspection_history_newest_first(client):
    vid = first_vehicle(client)
    first = inspect(client, vid, mileage=40000)
    assert first.status_code == 201, first.text
    second = inspect(client, vid, mileage=40500, inspection_type="return", condition="fair")
    assert second.status_code == 201, second.text
    body = second.json()
    assert body["condition"] == "fair"
    assert body["damage_found"] is False
    assert body["defect_id"] is None
    history = client.get(f"/staff/vehicles/{vid}/inspections", headers=headers()).json()
    assert [item["id"] for item in history] == [body["id"], first.json()["id"]]


def test_damage_creates_open_defect_in_maintenance_history(client):
    vid = first_vehicle(client)
    response = inspect(client, vid, damage_found=True,
                       damage_description="Scratch on rear bumper", condition="fair")
    assert response.status_code == 201, response.text
    defect_id = response.json()["defect_id"]
    assert defect_id is not None
    maintenance = client.get(f"/staff/vehicles/{vid}/maintenance", headers=headers()).json()
    defect = next(item for item in maintenance if item["id"] == defect_id)
    assert defect["entry_type"] == "defect"
    assert defect["status"] == "open"
    assert "Scratch on rear bumper" in defect["description"]
    # The defect can be resolved through REP-2B as normal.
    resolved = client.patch(f"/staff/vehicles/{vid}/maintenance/{defect_id}/resolve",
                            headers=headers(), json={"resolution_notes": "Bumper repainted"})
    assert resolved.status_code == 200


def test_damage_requires_description(client):
    vid = first_vehicle(client)
    assert inspect(client, vid, damage_found=True).status_code == 422
    assert inspect(client, vid, damage_found=True, damage_description="  ").status_code == 422


def test_mileage_cannot_go_backwards(client):
    vid = first_vehicle(client)
    assert inspect(client, vid, mileage=50000).status_code == 201
    response = inspect(client, vid, mileage=49000)
    assert response.status_code == 422
    assert "50000" in response.json()["detail"]


@pytest.mark.parametrize("overrides", [
    {"fuel_level": 101},
    {"fuel_level": -1},
    {"mileage": -5},
    {"condition": "broken"},
    {"inspection_type": "weekly"},
    {"unexpected": True},
])
def test_invalid_inspection_rejected(client, overrides):
    assert inspect(client, first_vehicle(client), **overrides).status_code == 422


def test_unknown_vehicle_returns_404(client):
    assert client.get("/staff/vehicles/99999/inspections", headers=headers()).status_code == 404
    assert inspect(client, 99999).status_code == 404


def test_pickup_inspection_linked_to_reservation(client):
    vid = first_vehicle(client)
    reservation = book(client, vid)
    response = inspect(client, vid, inspection_type="pickup", reservation_id=reservation["id"])
    assert response.status_code == 201, response.text
    assert response.json()["reservation_id"] == reservation["id"]


def test_reservation_must_belong_to_vehicle_and_be_active(client):
    ids = [v["id"] for v in client.get("/staff/maintenance/vehicles", headers=headers()).json()]
    reservation = book(client, ids[0])
    assert inspect(client, ids[1], inspection_type="pickup",
                   reservation_id=reservation["id"]).status_code == 404
    token = {"X-Booking-Token": reservation["management_token"]}
    assert client.post(f"/reservations/{reservation['id']}/cancel", headers=token).status_code == 200
    assert inspect(client, ids[0], inspection_type="pickup",
                   reservation_id=reservation["id"]).status_code == 409


def test_archived_vehicle_history_kept_but_no_new_inspections(client):
    vid = first_vehicle(client)
    assert inspect(client, vid).status_code == 201
    assert client.patch(f"/vehicles/{vid}/archive", headers=headers()).status_code == 200
    assert inspect(client, vid, mileage=43000).status_code == 409
    history = client.get(f"/staff/vehicles/{vid}/inspections", headers=headers())
    assert history.status_code == 200
    assert len(history.json()) == 1
