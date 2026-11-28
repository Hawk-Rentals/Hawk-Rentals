"use client";

/**
 * REP-2A: Vehicle Condition Inspection (staff only).
 *
 * Staff record mileage, fuel level, overall condition and any damage at
 * pickup, return or a routine check. Damage is sent to REP-2B as an open
 * defect, and inspections also appear on /staff/maintenance.
 * Styling reuses the REP-2B "maintenance-*" classes from globals.css.
 */
import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type Vehicle = { id: number; make: string; model: string; archived: boolean };

type Inspection = {
  id: number;
  vehicle_id: number;
  reservation_id: number | null;
  inspection_type: "pickup" | "return" | "routine";
  mileage: number;
  fuel_level: number;
  condition: "excellent" | "good" | "fair" | "poor";
  damage_found: boolean;
  damage_description: string | null;
  notes: string | null;
  defect_id: number | null;
  inspected_at: string;
};

async function parseResponse(response: Response) {
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    let reason = "Request failed";
    if (data && typeof data === "object" && "detail" in data) {
      const detail = (data as { detail: unknown }).detail;
      reason = typeof detail === "string" ? detail : JSON.stringify(detail);
    }
    throw new Error(reason);
  }
  return data;
}

function formatDateTime(value: string) {
  const parsed = new Date(value.endsWith("Z") || value.includes("+") ? value : value + "Z");
  return Number.isNaN(parsed.valueOf()) ? value : parsed.toLocaleString("en-CA", {
    year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  });
}

export default function VehicleInspectionPage() {
  const [staffKey, setStaffKey] = useState("");
  const [vehicles, setVehicles] = useState<Vehicle[]>([]);
  const [vehicleId, setVehicleId] = useState("");
  const [inspections, setInspections] = useState<Inspection[]>([]);
  const [inspectionType, setInspectionType] = useState<Inspection["inspection_type"]>("routine");
  const [reservationId, setReservationId] = useState("");
  const [mileage, setMileage] = useState("");
  const [fuelLevel, setFuelLevel] = useState("100");
  const [condition, setCondition] = useState<Inspection["condition"]>("good");
  const [damageFound, setDamageFound] = useState(false);
  const [damageDescription, setDamageDescription] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  const auth = { "X-Staff-Key": staffKey };
  const vehicle = vehicles.find((item) => String(item.id) === vehicleId);

  async function loadVehicles() {
    if (!staffKey.trim()) {
      setError("Enter your staff API key first.");
      return;
    }
    setError("");
    try {
      const result = await parseResponse(await fetch(`${API_URL}/staff/maintenance/vehicles`, {
        headers: auth, cache: "no-store",
      }));
      if (!Array.isArray(result)) throw new Error("Invalid vehicle response");
      setVehicles(result as Vehicle[]);
      if (!vehicleId && result.length > 0) setVehicleId(String(result[0].id));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not load fleet");
    }
  }

  async function loadInspections(id: string) {
    if (!staffKey.trim() || !id) return;
    try {
      const result = await parseResponse(await fetch(`${API_URL}/staff/vehicles/${id}/inspections`, {
        headers: auth, cache: "no-store",
      }));
      setInspections(Array.isArray(result) ? (result as Inspection[]) : []);
    } catch (reason) {
      setInspections([]);
      setError(reason instanceof Error ? reason.message : "Could not load inspections");
    }
  }

  useEffect(() => {
    setInspections([]);
    setNotice("");
    if (vehicleId) void loadInspections(vehicleId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [vehicleId]);

  async function submitInspection(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!vehicleId) return;
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const saved = (await parseResponse(await fetch(`${API_URL}/staff/vehicles/${vehicleId}/inspections`, {
        method: "POST",
        headers: { ...auth, "Content-Type": "application/json" },
        body: JSON.stringify({
          inspection_type: inspectionType,
          reservation_id: reservationId ? Number(reservationId) : null,
          mileage: Number(mileage),
          fuel_level: Number(fuelLevel),
          condition,
          damage_found: damageFound,
          damage_description: damageFound ? damageDescription : null,
          notes: notes || null,
        }),
      }))) as Inspection;
      setNotice(saved.defect_id
        ? `Inspection saved. Damage logged as open defect #${saved.defect_id} in maintenance history.`
        : "Inspection saved.");
      setReservationId("");
      setDamageFound(false);
      setDamageDescription("");
      setNotes("");
      await loadInspections(vehicleId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not save inspection");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="maintenance-page">
      <p><Link className="text-link" href="/staff">← Back to fleet management</Link></p>
      <p className="eyebrow">STAFF OPERATIONS · REP-2A</p>
      <h1>Vehicle condition inspection.</h1>
      <p className="muted">Record a vehicle&apos;s condition at pickup, return or a routine check. Damage is added to <Link className="text-link" href="/staff/maintenance">maintenance history</Link> as an open defect.</p>

      <section className="maintenance-panel">
        <h2>Staff access and vehicle</h2>
        <div className="maintenance-grid">
          <label>Staff API key
            <input type="password" autoComplete="off" value={staffKey}
              onChange={(event) => setStaffKey(event.target.value)}
              placeholder="Same key as fleet management" />
          </label>
          <label>Vehicle
            <select value={vehicleId} onChange={(event) => setVehicleId(event.target.value)}>
              <option value="">Select a vehicle</option>
              {vehicles.map((item) => (
                <option key={item.id} value={String(item.id)}>
                  #{item.id} · {item.make} {item.model}{item.archived ? " (archived)" : ""}
                </option>
              ))}
            </select>
          </label>
        </div>
        <button type="button" onClick={loadVehicles}>Load fleet</button>
        {error && <p role="alert" className="error-text">{error}</p>}
        {notice && <p className="muted">{notice}</p>}
      </section>

      {vehicle && (
        <>
          <section className="maintenance-panel">
            <h2>New inspection · {vehicle.make} {vehicle.model}</h2>
            {vehicle.archived
              ? <p className="muted">Archived vehicles keep their inspection history but cannot be inspected.</p>
              : (
              <form onSubmit={submitInspection} className="maintenance-grid">
                <label>Inspection type
                  <select value={inspectionType}
                    onChange={(event) => setInspectionType(event.target.value as Inspection["inspection_type"])}>
                    <option value="pickup">Pickup</option>
                    <option value="return">Return</option>
                    <option value="routine">Routine</option>
                  </select>
                </label>
                <label>Reservation # (optional)
                  <input type="number" min="1" value={reservationId}
                    onChange={(event) => setReservationId(event.target.value)} />
                </label>
                <label>Mileage (km)
                  <input type="number" min="0" required value={mileage}
                    onChange={(event) => setMileage(event.target.value)} />
                </label>
                <label>Fuel / charge level: {fuelLevel}%
                  <input type="range" min="0" max="100" step="5" value={fuelLevel}
                    onChange={(event) => setFuelLevel(event.target.value)} />
                </label>
                <label>Overall condition
                  <select value={condition}
                    onChange={(event) => setCondition(event.target.value as Inspection["condition"])}>
                    <option value="excellent">Excellent</option>
                    <option value="good">Good</option>
                    <option value="fair">Fair</option>
                    <option value="poor">Poor</option>
                  </select>
                </label>
                <label>
                  <input type="checkbox" checked={damageFound}
                    onChange={(event) => setDamageFound(event.target.checked)} /> Damage found
                </label>
                {damageFound && (
                  <label>Damage description
                    <textarea required minLength={3} maxLength={500} value={damageDescription}
                      onChange={(event) => setDamageDescription(event.target.value)} />
                  </label>
                )}
                <label>Notes (optional)
                  <textarea maxLength={500} value={notes}
                    onChange={(event) => setNotes(event.target.value)} />
                </label>
                <button type="submit" disabled={busy}>{busy ? "Saving…" : "Save inspection"}</button>
              </form>
            )}
          </section>

          <section className="maintenance-panel">
            <h2>Inspection history ({inspections.length})</h2>
            {inspections.length === 0 && <p className="muted">No inspections recorded for this vehicle yet.</p>}
            {inspections.map((item) => (
              <article key={item.id} className="maintenance-record">
                <strong>#{item.id} · {item.inspection_type} inspection · {item.condition}</strong>
                <p className="muted">{formatDateTime(item.inspected_at)}
                  {item.reservation_id ? ` · reservation #${item.reservation_id}` : ""}</p>
                <p>{item.mileage.toLocaleString("en-CA")} km · fuel {item.fuel_level}%</p>
                {item.damage_found && <p>Damage: {item.damage_description} (defect #{item.defect_id})</p>}
                {item.notes && <p>{item.notes}</p>}
              </article>
            ))}
          </section>
        </>
      )}
    </main>
  );
}
