"""REP-2A: staff-only vehicle condition inspections.

Staff record the condition of a vehicle at pickup, at return, or during a
routine check (mileage, fuel level, overall condition and notes). When an
inspection finds damage, an open defect is created automatically in the
REP-2B maintenance history so it can be tracked and resolved there.
"""
from datetime import datetime, timezone
from typing import Callable, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from pydantic import ConfigDict, field_validator, model_validator
from sqlmodel import Field, Session, SQLModel, select

from models import Reservation, Vehicle
from vehicle_maintenance import VehicleMaintenance

InspectionType = Literal["pickup", "return", "routine"]
Condition = Literal["excellent", "good", "fair", "poor"]


class VehicleInspection(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    vehicle_id: int = Field(foreign_key="vehicle.id", index=True)
    reservation_id: int | None = Field(default=None, foreign_key="reservation.id")
    inspection_type: str
    mileage: int
    fuel_level: int
    condition: str
    damage_found: bool = False
    damage_description: str | None = None
    notes: str | None = None
    defect_id: int | None = None
    inspected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class InspectionCreate(SQLModel):
    model_config = ConfigDict(extra="forbid")

    inspection_type: InspectionType
    reservation_id: int | None = None
    mileage: int = Field(ge=0, le=2_000_000)
    fuel_level: int = Field(ge=0, le=100, description="Fuel or charge level in percent")
    condition: Condition
    damage_found: bool = False
    damage_description: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("damage_description", "notes")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        return _clean(value)

    @model_validator(mode="after")
    def damage_needs_description(self):
        if self.damage_found and (not self.damage_description or len(self.damage_description) < 3):
            raise ValueError("Describe the damage in at least three characters")
        if not self.damage_found:
            self.damage_description = None
        return self


class InspectionRead(SQLModel):
    id: int
    vehicle_id: int
    reservation_id: int | None
    inspection_type: InspectionType
    mileage: int
    fuel_level: int
    condition: Condition
    damage_found: bool
    damage_description: str | None
    notes: str | None
    defect_id: int | None
    inspected_at: datetime


def register_inspection_routes(
    app: FastAPI, get_engine: Callable, require_staff: Callable
) -> None:
    router = APIRouter(prefix="/staff", tags=["Vehicle inspections"])

    def vehicle_or_404(session: Session, vehicle_id: int) -> Vehicle:
        vehicle = session.get(Vehicle, vehicle_id)
        if vehicle is None:
            raise HTTPException(status_code=404, detail="Vehicle not found")
        return vehicle

    @router.get("/vehicles/{vehicle_id}/inspections",
                response_model=list[InspectionRead], dependencies=[Depends(require_staff)])
    def get_vehicle_inspections(vehicle_id: int):
        with Session(get_engine()) as session:
            vehicle_or_404(session, vehicle_id)
            return session.exec(
                select(VehicleInspection)
                .where(VehicleInspection.vehicle_id == vehicle_id)
                .order_by(VehicleInspection.inspected_at.desc(), VehicleInspection.id.desc())
            ).all()

    @router.post("/vehicles/{vehicle_id}/inspections",
                 response_model=InspectionRead, status_code=201,
                 dependencies=[Depends(require_staff)])
    def create_vehicle_inspection(vehicle_id: int, payload: InspectionCreate):
        with Session(get_engine()) as session:
            vehicle = vehicle_or_404(session, vehicle_id)
            if vehicle.archived:
                raise HTTPException(status_code=409, detail="Archived vehicles cannot be inspected")

            if payload.reservation_id is not None:
                reservation = session.get(Reservation, payload.reservation_id)
                if reservation is None or reservation.vehicle_id != vehicle_id:
                    raise HTTPException(status_code=404,
                                        detail="Reservation not found for this vehicle")
                if getattr(reservation, "status", "confirmed") == "cancelled":
                    raise HTTPException(status_code=409,
                                        detail="Cannot inspect against a cancelled reservation")

            latest = session.exec(
                select(VehicleInspection)
                .where(VehicleInspection.vehicle_id == vehicle_id)
                .order_by(VehicleInspection.inspected_at.desc(), VehicleInspection.id.desc())
            ).first()
            if latest is not None and payload.mileage < latest.mileage:
                raise HTTPException(
                    status_code=422,
                    detail=f"Mileage cannot be lower than the last inspection ({latest.mileage} km)",
                )

            inspection = VehicleInspection(vehicle_id=vehicle_id, **payload.model_dump())
            if payload.damage_found:
                # Integration with REP-2B: damage becomes an open defect to resolve later.
                defect = VehicleMaintenance(
                    vehicle_id=vehicle_id,
                    entry_type="defect",
                    description=f"Found at {payload.inspection_type} inspection: "
                                f"{payload.damage_description}",
                    status="open",
                )
                session.add(defect)
                session.flush()
                inspection.defect_id = defect.id

            session.add(inspection)
            session.commit()
            session.refresh(inspection)
            return inspection

    app.include_router(router)
