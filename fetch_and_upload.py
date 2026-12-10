"""
One-time data pipeline: pull two years of daily weather for five U.S. cities
from the free Open-Meteo Historical API, save a small CSV, and upload it to S3.

Run this ONCE from your laptop (not on Render). The Streamlit app only reads.

    # 1) Dry run: fetch + save locally, inspect the file, no S3 call
    python fetch_and_upload.py --local-only

    # 2) Happy with it? Upload once
    python fetch_and_upload.py

Credentials come from the standard AWS chain (env vars AWS_ACCESS_KEY_ID /
AWS_SECRET_ACCESS_KEY, or ~/.aws/credentials from `aws configure`).
Nothing secret lives in this file.
"""

import argparse
import os
import time

import boto3
import pandas as pd
import requests

CITIES = {
    "Boston": (42.3601, -71.0589),
    "Seattle": (47.6062, -122.3321),
    "Denver": (39.7392, -104.9903),
    "Phoenix": (33.4484, -112.0740),
    "Miami": (25.7617, -80.1918),
}

START_DATE = "2023-01-01"
END_DATE = "2024-12-31"

DAILY_VARS = [
    "temperature_2m_max",
    "temperature_2m_min",
    "temperature_2m_mean",
    "precipitation_sum",
    "wind_speed_10m_max",
    "sunshine_duration",
]

API_URL = "https://archive-api.open-meteo.com/v1/archive"
MAX_TRIES = 4

BUCKET = os.environ.get("S3_BUCKET", "your-bucket-name")
KEY = os.environ.get("S3_KEY", "project2/daily_weather_5_cities.csv")
LOCAL_PATH = "daily_weather_5_cities.csv"  # git-ignored


def fetch_city(name: str, lat: float, lon: float) -> pd.DataFrame:
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": START_DATE,
        "end_date": END_DATE,
        "daily": ",".join(DAILY_VARS),
        "timezone": "auto",
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "precipitation_unit": "mm",
    }
    # The free API is sometimes slow: wait up to 90 s, and retry a few times
    # with a growing pause before giving up.
    for attempt in range(1, MAX_TRIES + 1):
        try:
            resp = requests.get(API_URL, params=params, timeout=90)
            resp.raise_for_status()
            break
        except (requests.Timeout, requests.ConnectionError) as exc:
            if attempt == MAX_TRIES:
                raise
            wait = 10 * attempt
            print(f"  {name}: {type(exc).__name__}, retrying in {wait}s "
                  f"(attempt {attempt}/{MAX_TRIES})")
            time.sleep(wait)
    daily = resp.json()["daily"]
    df = pd.DataFrame(daily).rename(columns={"time": "date"})
    df.insert(0, "city", name)
    return df


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-only", action="store_true",
                        help="Fetch and save locally; do not upload to S3.")
    args = parser.parse_args()

    frames = []
    for name, (lat, lon) in CITIES.items():
        print(f"Fetching {name} ...")
        frames.append(fetch_city(name, lat, lon))
        time.sleep(3)  # be polite to the free API

    df = pd.concat(frames, ignore_index=True)
    df["sunshine_hours"] = (df.pop("sunshine_duration") / 3600).round(2)
    df.to_csv(LOCAL_PATH, index=False)

    size_kb = os.path.getsize(LOCAL_PATH) / 1024
    print(f"\nSaved {len(df):,} rows x {df.shape[1]} cols -> {LOCAL_PATH} ({size_kb:.0f} KB)")
    print(df.head())

    if args.local_only:
        print("\n--local-only: skipping S3 upload.")
        return

    s3 = boto3.client("s3")
    s3.upload_file(LOCAL_PATH, BUCKET, KEY)  # a single PUT request
    print(f"\nUploaded to s3://{BUCKET}/{KEY}")


if __name__ == "__main__":
    main()
