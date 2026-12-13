# Five Cities, Five Climates 🌦️

An interactive Streamlit data story comparing two years (2023–2024) of daily weather in
**Boston, Seattle, Denver, Phoenix and Miami**. The data is stored in **AWS S3**, read with
**boto3** at runtime, and the app is deployed on **Render**.

**Live app:** https://five-cities-weather-9yft.onrender.com

> **Note:** the app runs on Render's free tier, which sleeps after 15 minutes of inactivity.
> The first visit may take about 30–50 seconds to wake up; after that it loads normally.

## What it shows
| Tab | Question | Chart type (category) |
|---|---|---|
| Trend over time | How does temperature move through the seasons? | Multi-series line (trend over time) |
| Distribution | How predictable is each city's weather? | Box or violin plot (toggle) |
| Rain & sun compared | Which city is wettest / sunniest? | Sorted horizontal bars (amounts / comparison) |
| Seasonality | When in the year is each city hot or wet? | Month × city heatmap (magnitude, sequential color) |

Plus a KPI row (columns) summarising the current selection.

**Interactivity** (sidebar + in-tab): city multiselect, date-range slider, metric selector,
U.S./metric unit toggle, a smoothing control on the trend chart, and a box/violin toggle on the
distribution chart. Every widget changes
the underlying data that is plotted.

**Design choices:** a fixed, colorblind-safe (Okabe-Ito) color per city in the line chart (a city keeps its color when others
are filtered out), one neutral color for single-series bar and box/violin charts (the city is
already labeled on the axis), a single-hue sequential blue for the heatmap, bars anchored at zero, no
dual axes, recessive gridlines.

## Architecture
```
Open-Meteo API ──(fetch_and_upload.py, run once)──► S3 bucket (CSV, ~170 KB)
                                                        │  boto3 get_object
                                                        ▼
                                  app.py  @st.cache_data(ttl=24h) ──► Render
```

## Run it yourself
```bash
pip install -r requirements.txt

# 1. Get the data (once). Dry-run first, then upload.
export S3_BUCKET=your-bucket-name
python fetch_and_upload.py --local-only
python fetch_and_upload.py

# 2. Local credentials for the app
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # then edit; it's git-ignored
streamlit run app.py
```

## Deploy on Render
1. Push this repo to GitHub (no secrets — `.streamlit/secrets.toml` and `*.csv` are git-ignored).
2. Render → **New → Web Service** → connect the repo (or **New → Blueprint** to use `render.yaml`).
3. Build command: `pip install -r requirements.txt`
   Start command: `streamlit run app.py --server.port $PORT --server.address 0.0.0.0`
4. **Environment** tab: add `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`,
   `S3_BUCKET`, `S3_KEY`.
5. Open the URL in an incognito window to confirm.

**Security:** credentials are read only from environment variables / Streamlit secrets.
Use an IAM user whose policy allows only `s3:GetObject` on this one object.

## Data
[Open-Meteo Historical Weather API](https://open-meteo.com/) (ERA5 reanalysis), CC BY 4.0.
3,655 rows × 8 columns.

## AI use
Project 2 is AI-assisted under the IE 6600 AI-Use Policy. I used Claude (Anthropic) as a coding
helper to draft the data-fetching script, build parts of the Streamlit app and deployment setup,
and walk through GitHub and Render steps. I ran the pipeline myself (API → Python → S3), checked the
charts, and tested the live app. Claude ran the data-quality check (missing values, duplicates,
consistency); I reviewed the results. I also asked for design updates based on class sessions: one
color for single-series bars (Session 10), the box/violin toggle (Session 12), a colorblind-safe
palette (Session 18), and extra context on the summary cards (Session 23). I wrote the
interpretations and takeaway in my own words; Claude checked them for grammar and accuracy.
