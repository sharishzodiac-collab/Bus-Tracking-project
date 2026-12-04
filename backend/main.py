

import math
import time
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from database import get_connection


app = FastAPI(title="Bus Tracking System API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5500",
        "http://127.0.0.1:5500",
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

# Configuration
SAVE_DISTANCE_METERS = 750
HEARTBEAT_INTERVAL_SECONDS = 30

# Stores the latest position and temporary tracking state in RAM.
latest_locations = {}
tracking_state = {}


class LocationUpdate(BaseModel):
    bus_id: int = Field(gt=0)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    accuracy: float | None = Field(default=None, ge=0)
    location_timestamp: float


def utc_now():
    # MySQL DATETIME stores a timezone-naive value here.
    # All timestamps written by this backend are UTC.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def distance_meters(lat1, lon1, lat2, lon2):
    """Calculate the distance between two GPS coordinates."""
    earth_radius = 6_371_000

    lat1 = math.radians(lat1)
    lat2 = math.radians(lat2)
    difference_lat = math.radians(lat2 - lat1)
    difference_lon = math.radians(lon2 - lon1)

    a = (
        math.sin(difference_lat / 2) ** 2
        + math.cos(lat1)
        * math.cos(lat2)
        * math.sin(difference_lon / 2) ** 2
    )

    return earth_radius * 2 * math.atan2(
        math.sqrt(a),
        math.sqrt(1 - a),
    )


def find_active_trip(cursor, bus_id):
    cursor.execute(
        """
        SELECT trip_id
        FROM trips
        WHERE bus_id = %s
          AND ended_at IS NULL
        ORDER BY started_at DESC
        LIMIT 1
        """,
        (bus_id,),
    )

    result = cursor.fetchone()
    return result[0] if result else None


@app.get("/")
def home():
    return {"message": "Bus Tracking API is running"}


@app.post("/api/locations")
def update_location(location: LocationUpdate):
    bus_id = location.bus_id
    now = utc_now()
    current_time = time.monotonic()

    connection = None
    cursor = None

    try:
        connection = get_connection()
        cursor = connection.cursor()

        # A GPS history record must belong to an active trip.
        trip_id = find_active_trip(cursor, bus_id)

        if trip_id is None:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"No active trip found for bus {bus_id}. "
                    "Create a trip before sending GPS updates."
                ),
            )

        previous = tracking_state.get(bus_id)

        # Create tracking state for a bus's first update.
        if previous is None or previous["trip_id"] != trip_id:
            cursor.execute(
                """
                INSERT INTO location_history
                    (trip_id, bus_id, latitude, longitude,
                     recorded_at, accumulated_distance_m)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    trip_id,
                    bus_id,
                    location.latitude,
                    location.longitude,
                    now,
                    0,
                ),
            )

            state = {
                "trip_id": trip_id,
                "previous_latitude": location.latitude,
                "previous_longitude": location.longitude,
                "accumulated_distance": 0.0,
                "last_heartbeat": 0.0,
            }

            tracking_state[bus_id] = state
            previous = state

        else:
            # Measure each movement segment, not just distance
            # from the last saved history point.
            movement = distance_meters(
                previous["previous_latitude"],
                previous["previous_longitude"],
                location.latitude,
                location.longitude,
            )

            previous["accumulated_distance"] += movement
            previous["previous_latitude"] = location.latitude
            previous["previous_longitude"] = location.longitude

            if previous["accumulated_distance"] >= SAVE_DISTANCE_METERS:
                cursor.execute(
                    """
                    INSERT INTO location_history
                        (trip_id, bus_id, latitude, longitude,
                         recorded_at, accumulated_distance_m)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        trip_id,
                        bus_id,
                        location.latitude,
                        location.longitude,
                        now,
                        previous["accumulated_distance"],
                    ),
                )

                previous["accumulated_distance"] = 0.0

        # Save a heartbeat every 30 seconds.
        # The first update also creates a heartbeat.
        if (
            current_time - previous["last_heartbeat"]
            >= HEARTBEAT_INTERVAL_SECONDS
        ):
            cursor.execute(
                """
                INSERT INTO tracking_heartbeats
                    (trip_id, bus_id, recorded_at, latitude, longitude)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    trip_id,
                    bus_id,
                    now,
                    location.latitude,
                    location.longitude,
                ),
            )

            previous["last_heartbeat"] = current_time

        connection.commit()

        record = {
            "bus_id": bus_id,
            "trip_id": trip_id,
            "latitude": location.latitude,
            "longitude": location.longitude,
            "accuracy": location.accuracy,
            "location_timestamp": location.location_timestamp,
            "received_at": datetime.now(timezone.utc).isoformat(),
        }

        latest_locations[bus_id] = record

        return {
            "success": True,
            "message": "Location received and processed",
            "location": record,
            "distance_since_last_save_m": round(
                previous["accumulated_distance"], 2
            ),
        }

    except HTTPException:
        if connection is not None:
            connection.rollback()
        raise

    except Exception as error:
        if connection is not None:
            connection.rollback()

        raise HTTPException(
            status_code=500,
            detail=f"Could not process location: {error}",
        )

    finally:
        if cursor is not None:
            cursor.close()

        if connection is not None:
            connection.close()


@app.get("/api/locations/{bus_id}")
def get_location(bus_id: int):
    location = latest_locations.get(bus_id)

    if location is None:
        return {"message": "No location received yet"}

    return location
