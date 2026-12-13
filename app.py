"""
Five Cities, Five Climates — a Streamlit data story.

Data: two years (2023–2024) of daily weather for five U.S. cities, pulled once
from the Open-Meteo Historical API and stored in AWS S3. This app reads the CSV
from S3 at runtime (cached with @st.cache_data) — no data is bundled in the repo.

Credentials: never in code. boto3 reads AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY
/ AWS_DEFAULT_REGION from environment variables (set them in Render's dashboard),
or, for local runs, from .streamlit/secrets.toml (git-ignored).
"""

import io
import os

import boto3
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# ---------------------------------------------------------------------------
# Page setup
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Five Cities, Five Climates",
    page_icon="🌦️",
    layout="wide",
)

# ---------------------------------------------------------------------------
# Design decisions: one qualitative palette, fixed per city (colour follows
# the entity, never its rank — filtering never repaints a city). Hues are the
# Okabe-Ito palette, designed to stay distinguishable with color-vision deficiency. Heatmap uses a single-hue
# sequential ramp (light = low, dark = high) because it encodes magnitude.
# ---------------------------------------------------------------------------
CITY_ORDER = ["Boston", "Seattle", "Denver", "Phoenix", "Miami"]
CITY_COLORS = {          # Okabe-Ito colorblind-safe palette
    "Boston": "#0072B2",   # blue
    "Seattle": "#009E73",  # bluish green
    "Denver": "#CC79A7",   # reddish purple
    "Phoenix": "#D55E00",  # vermillion
    "Miami": "#E69F00",    # orange
}
SEQUENTIAL_BLUE = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
TEXT = "#191919"
TEXT_MUTED = "#666666"
GRID = "#e6e6e6"
# One neutral color for single-series charts (bars, box/violin): the city is
# already on the axis, so per-city colors would add noise, not information.
# City colors are kept only where they are needed to tell series apart (line chart).
BAR_COLOR = "#3d5a80"

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# ---------------------------------------------------------------------------
# Data access — S3, cached
# ---------------------------------------------------------------------------
def _luminance(hex_color: str) -> float:
    """WCAG relative luminance of a #rrggbb color."""
    rgb = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _readable_text(bg: str) -> str:
    """Dark or white text, whichever contrasts more with the background."""
    l_bg = _luminance(bg)
    dark = (max(l_bg, _luminance(TEXT)) + 0.05) / (min(l_bg, _luminance(TEXT)) + 0.05)
    white = (1.05) / (l_bg + 0.05)
    return TEXT if dark >= white else "#ffffff"


def _setting(name: str, default: str | None = None) -> str | None:
    """Env var first (Render), then st.secrets (local), then default."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        return st.secrets[name]
    except Exception:
        return default


@st.cache_data(ttl=60 * 60 * 24, show_spinner="Loading weather data from S3…")
def load_data(bucket: str, key: str) -> pd.DataFrame:
    """Download the CSV from S3 once and cache it for 24h.

    Widget interactions re-run the script but hit this cache, not S3.
    """
    session = boto3.session.Session(
        aws_access_key_id=_setting("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=_setting("AWS_SECRET_ACCESS_KEY"),
        region_name=_setting("AWS_DEFAULT_REGION", "us-east-1"),
    )
    s3 = session.client("s3")
    obj = s3.get_object(Bucket=bucket, Key=key)
    df = pd.read_csv(io.BytesIO(obj["Body"].read()), parse_dates=["date"])
    df["city"] = pd.Categorical(df["city"], categories=CITY_ORDER, ordered=True)
    df["month"] = df["date"].dt.month
    return df


BUCKET = _setting("S3_BUCKET")
KEY = _setting("S3_KEY", "project2/daily_weather_5_cities.csv")

if not BUCKET:
    st.error("S3_BUCKET is not configured. Set it as an environment variable "
             "(Render) or in .streamlit/secrets.toml (local).")
    st.stop()

try:
    raw = load_data(BUCKET, KEY)
except Exception as exc:  # show a friendly message, not a stack trace
    st.error(f"Could not read s3://{BUCKET}/{KEY} — check credentials and "
             f"bucket settings. ({type(exc).__name__})")
    st.stop()


# ---------------------------------------------------------------------------
# Unit handling
# ---------------------------------------------------------------------------
def to_units(df: pd.DataFrame, imperial: bool) -> pd.DataFrame:
    out = df.copy()
    if imperial:
        for c in ["temperature_2m_max", "temperature_2m_min", "temperature_2m_mean"]:
            out[c] = out[c] * 9 / 5 + 32
        out["precipitation_sum"] = out["precipitation_sum"] / 25.4
        out["wind_speed_10m_max"] = out["wind_speed_10m_max"] / 1.609
    return out


def metric_defs(imperial: bool) -> dict:
    t, p, w = ("°F", "in", "mph") if imperial else ("°C", "mm", "km/h")
    return {
        "Daily high temperature": ("temperature_2m_max", t, "mean"),
        "Daily low temperature": ("temperature_2m_min", t, "mean"),
        "Precipitation": ("precipitation_sum", p, "sum"),
        "Max wind speed": ("wind_speed_10m_max", w, "mean"),
        "Sunshine": ("sunshine_hours", "hours", "mean"),
    }


def style(fig: go.Figure, height: int = 420) -> go.Figure:
    """Shared, recessive chart chrome: light grid, no chart junk."""
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=10, t=40, b=10),
        plot_bgcolor="white",
        paper_bgcolor="white",
        font=dict(color=TEXT, size=13),
        legend=dict(title=None, orientation="h", y=1.08, x=0),
        hoverlabel=dict(bgcolor="white", font_color=TEXT),
    )
    fig.update_xaxes(showgrid=False, linecolor=GRID, ticks="outside", tickcolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, linecolor=GRID)
    return fig


# ---------------------------------------------------------------------------
# Sidebar — global filters (overview first, then zoom & filter)
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("Explore")
    cities = st.multiselect(
        "Cities", CITY_ORDER, default=CITY_ORDER,
        help="Every chart updates. Each city keeps its colour.",
    )
    min_d, max_d = raw["date"].min().date(), raw["date"].max().date()
    date_range = st.slider(
        "Date range", min_value=min_d, max_value=max_d,
        value=(min_d, max_d), format="MMM YYYY",
    )
    imperial = st.toggle("U.S. units (°F, in, mph)", value=True)
    defs = metric_defs(imperial)
    metric_label = st.selectbox(
        "Metric for distribution & seasonality", list(defs.keys()), index=0,
    )
    st.divider()
    st.caption(
        "Data: [Open-Meteo Historical Weather API](https://open-meteo.com/) "
        "(ERA5 reanalysis), daily, Jan 2023 – Dec 2024. Stored in AWS S3 and "
        "read at runtime."
    )

if not cities:
    st.warning("Pick at least one city in the sidebar.")
    st.stop()

df = to_units(raw, imperial)
df = df[df["city"].isin(cities)
        & (df["date"].dt.date >= date_range[0])
        & (df["date"].dt.date <= date_range[1])].copy()
df["city"] = df["city"].cat.remove_unused_categories()

if df.empty:
    st.warning("No data in that range.")
    st.stop()

col, unit, _agg = defs[metric_label]
t_unit = defs["Daily high temperature"][1]
p_unit = defs["Precipitation"][1]
n_days = df["date"].nunique()

# ---------------------------------------------------------------------------
# Introduction
# ---------------------------------------------------------------------------
st.title("Five Cities, Five Climates")
st.markdown(
    "#### How different is everyday weather in five U.S. cities?\n"
    "Boston, Seattle, Denver, Phoenix, and Miami are all big U.S. cities, yet their "
    "weather feels very different. This app looks at two years of daily weather data "
    "(2023–2024) for all five places. Instead of only asking which city is hottest, it "
    "explores three questions: How much does the temperature shift? When does it rain? "
    "How predictable is the weather in each city?\n\n"
    "Start with the summary cards for a quick look. Next, use the sidebar to pick "
    "cities, narrow the dates, or switch the metric. You can also hover over any chart "
    "to see exact numbers. Each tab focuses on one question and includes a short "
    "**Read it** note to help you read the view."
)

# ---------------------------------------------------------------------------
# KPI row — overview at a glance
# ---------------------------------------------------------------------------
summary = df.groupby("city", observed=True).agg(
    high=("temperature_2m_max", "mean"),
    low=("temperature_2m_min", "mean"),
    precip=("precipitation_sum", "sum"),
    wet_days=("precipitation_sum", lambda s: (s >= (0.04 if imperial else 1.0)).sum()),
    sun=("sunshine_hours", "mean"),
)
summary["swing"] = summary["high"] - summary["low"]
years = n_days / 365.25

# Each KPI is shown next to the average of the selected cities, so the number
# has a comparison point instead of standing alone.
k1, k2, k3, k4 = st.columns(4)
avg_precip = summary["precip"].mean() / years
k1.metric("Warmest (avg high)", summary["high"].idxmax(),
          f"{summary['high'].max():.0f}{t_unit} · avg {summary['high'].mean():.0f}{t_unit}",
          delta_color="off", delta_arrow="off", border=True)
k2.metric("Coolest (avg high)", summary["high"].idxmin(),
          f"{summary['high'].min():.0f}{t_unit} · avg {summary['high'].mean():.0f}{t_unit}",
          delta_color="off", delta_arrow="off", border=True)
k3.metric("Wettest (per year)", summary["precip"].idxmax(),
          f"{summary['precip'].max() / years:.0f} {p_unit}/yr · avg {avg_precip:.0f}",
          delta_color="off", delta_arrow="off", border=True)
k4.metric("Biggest day–night swing", summary["swing"].idxmax(),
          f"{summary['swing'].max():.0f}{t_unit} · avg {summary['swing'].mean():.0f}{t_unit}",
          delta_color="off", delta_arrow="off", border=True)
st.caption(f"Based on {n_days:,} days, {date_range[0]:%b %Y} – {date_range[1]:%b %Y}. "
           "“avg” = average of the cities currently selected.")

# ---------------------------------------------------------------------------
# Tabs — one question per tab
# ---------------------------------------------------------------------------
tab_trend, tab_dist, tab_comp, tab_season = st.tabs([
    "📈 Trend over time", "📊 Distribution", "🌧️ Rain & sun compared", "🗓️ Seasonality",
])

# --- 1. Trend over time (line chart) ---------------------------------------
with tab_trend:
    st.subheader("Temperature through the year")
    smooth = st.radio(
        "Smoothing", ["Daily", "7-day average", "30-day average"],
        index=1, horizontal=True,
        help="Daily values are noisy; a rolling average reveals the seasonal shape.",
    )
    window = {"Daily": 1, "7-day average": 7, "30-day average": 30}[smooth]
    trend = df.sort_values("date").copy()
    trend["value"] = (trend.groupby("city", observed=True)["temperature_2m_mean"]
                      .transform(lambda s: s.rolling(window, min_periods=1).mean()))
    fig = px.line(
        trend, x="date", y="value", color="city",
        color_discrete_map=CITY_COLORS, category_orders={"city": CITY_ORDER},
        labels={"value": f"Mean daily temperature ({t_unit})", "date": "", "city": "City"},
    )
    fig.update_traces(line=dict(width=2),
                      hovertemplate="%{x|%b %d, %Y}<br>%{y:.1f}" + t_unit)
    fig.update_layout(hovermode="x unified")
    st.plotly_chart(style(fig), width="stretch")
    st.markdown(
        "**Read it:** Miami's line is almost flat, and even its coldest month "
        "(around 70°F) is warmer than a typical May in Boston, Denver, or Seattle. "
        "Denver and Phoenix see the biggest swing from winter to summer, changing "
        "by about 50°F. Seattle's temperature changes less during the year and "
        "stays mild. Try the 30-day average if you want to see the seasonal "
        "pattern more clearly."
    )

# --- 2. Distribution (box or violin plot) ----------------------------------
with tab_dist:
    st.subheader(f"How spread out is {metric_label.lower()}?")
    shape = st.radio(
        "Chart type", ["Box plot", "Violin plot"], horizontal=True,
        help="A box plot shows only five numbers (median, quartiles, whiskers). "
             "A violin plot also shows the full shape of the distribution, "
             "so two peaks or a long tail become visible.",
    )
    common = dict(
        x="city", y=col, color_discrete_sequence=[BAR_COLOR],
        category_orders={"city": CITY_ORDER},
        labels={col: f"{metric_label} ({unit})", "city": ""},
    )
    if shape == "Box plot":
        st.caption("Each box spans the middle 50% of days; the line is the median; "
                   "dots are unusual days. Taller box = less predictable weather.")
        fig = px.box(df, points="outliers", **common)
        fig.update_traces(marker=dict(size=4, opacity=0.6), line=dict(width=1.5))
    else:
        st.caption("Width shows how many days fall at each value (wider = more "
                   "common). The small box inside is the same box plot. Look "
                   "for two bulges (bimodal) or a long thin tail (skew).")
        fig = px.violin(df, box=True, points=False, **common)
        fig.update_traces(line=dict(width=1.5), meanline_visible=False)
    fig.update_layout(showlegend=False)
    st.plotly_chart(style(fig), width="stretch")

    med = df.groupby("city", observed=True)[col].median()
    iqr = (df.groupby("city", observed=True)[col].quantile(0.75)
           - df.groupby("city", observed=True)[col].quantile(0.25))
    c1, c2 = st.columns(2)
    c1.markdown(f"**Highest median:** {med.idxmax()} ({med.max():.1f} {unit})")
    c2.markdown(f"**Most variable (IQR):** {iqr.idxmax()} ({iqr.max():.1f} {unit})")
    st.markdown(
        "**Read it:** With *Daily high temperature* selected, Miami has the shortest "
        "box, so its daily high is the most predictable here. The few dots below "
        "Miami's box are unusually cool winter days, with highs of about 61–67°F in "
        "January and late December. Denver has the tallest box, making it the least "
        "predictable. Its long lower tail comes from a few very cold winter days: "
        "during the cold snaps of January 2023 and January 2024, Denver's daily high "
        "stayed close to 0°F. Try switching to the violin plot next. On the violin "
        "plot, Phoenix shows two bulges. One is for mild winter days, and the other is "
        "for very hot summer days. A box plot cannot show this, which is why the app offers both "
        "views."
    )

# --- 3. Comparison (bar charts) --------------------------------------------
with tab_comp:
    st.subheader("Rain versus sunshine")
    st.caption("Two different measures, so two charts on their own axes rather "
               "than one confusing dual-axis chart. Bars start at zero.")
    per_year = summary.assign(
        precip_yr=summary["precip"] / years,
        wet_share=summary["wet_days"] / n_days * 100,
    ).reset_index()

    left, right = st.columns(2)
    with left:
        d = per_year.sort_values("precip_yr")
        fig = px.bar(
            d, x="precip_yr", y="city", orientation="h",
            color_discrete_sequence=[BAR_COLOR],
            labels={"precip_yr": f"Precipitation ({p_unit} per year)", "city": ""},
            text=d["precip_yr"].map(lambda v: f"{v:.0f}" if not imperial else f"{v:.1f}"),
        )
        fig.update_traces(textposition="outside", cliponaxis=False,
                          hovertemplate="%{y}: %{x:.1f} " + p_unit + "/yr<extra></extra>")
        fig.update_layout(showlegend=False, title="Total precipitation, annualized")
        st.plotly_chart(style(fig, 360), width="stretch")
    with right:
        d = per_year.sort_values("sun")
        fig = px.bar(
            d, x="sun", y="city", orientation="h",
            color_discrete_sequence=[BAR_COLOR],
            labels={"sun": "Average sunshine (hours per day)", "city": ""},
            text=d["sun"].map(lambda v: f"{v:.1f}"),
        )
        fig.update_traces(textposition="outside", cliponaxis=False,
                          hovertemplate="%{y}: %{x:.1f} h/day<extra></extra>")
        fig.update_layout(showlegend=False, title="Average daily sunshine")
        st.plotly_chart(style(fig, 360), width="stretch")

    st.markdown(
        "**Read it:** Phoenix is the driest and sunniest city in the group. Seattle "
        "gets less total rain each year than Boston, so you might expect it to be "
        "sunnier. It is not. Seattle gets less sunshine than Boston (7.8 vs. 8.5 "
        "hours a day) and has more rainy days. That means Seattle's rainy reputation "
        "comes from how *often* it rains, not how *much*. Miami is the wettest city "
        "by both measures, yet it still gets plenty of sunshine."
    )
    wet = per_year.sort_values("wet_share", ascending=False)[["city", "wet_share", "precip_yr"]]
    wet.columns = ["City", "% of days with rain", f"Precip ({p_unit}/yr)"]
    st.dataframe(
        wet.style.format({"% of days with rain": "{:.0f}%", f"Precip ({p_unit}/yr)": "{:.1f}"}),
        hide_index=True, width="stretch",
    )

# --- 4. Seasonality (heatmap) ----------------------------------------------
with tab_season:
    st.subheader(f"{metric_label} by month")
    st.caption("Darker = higher. A single-hue sequential scale, because this "
               "encodes magnitude, not categories.")
    agg = "sum" if _agg == "sum" else "mean"
    month_tbl = df.groupby(["city", "month"], observed=True)[col].agg(agg)
    if agg == "sum":  # average monthly total across the years shown
        n_years = df.groupby(["city", "month"], observed=True)["date"] \
                    .apply(lambda s: s.dt.year.nunique())
        month_tbl = month_tbl / n_years
    heat = month_tbl.unstack("month").reindex(columns=range(1, 13))
    heat.columns = MONTHS
    fig = px.imshow(
        heat, color_continuous_scale=SEQUENTIAL_BLUE, aspect="auto",
        labels=dict(color=unit, x="", y=""),
    )
    fig.update_traces(
        hovertemplate="%{y}, %{x}: %{z:.1f} " + unit + "<extra></extra>",
        xgap=2, ygap=2,
    )
    # Cell labels: pick dark or white text per cell, whichever has the higher
    # WCAG contrast against that cell's color (dark text fails on dark blue).
    fmt = "{:.0f}" if heat.abs().max().max() >= 10 else "{:.1f}"
    lo, hi = heat.min().min(), heat.max().max()
    for city in heat.index:
        for m in heat.columns:
            v = heat.loc[city, m]
            if pd.isna(v):
                continue
            t = 0 if hi == lo else (v - lo) / (hi - lo)
            cell = SEQUENTIAL_BLUE[round(t * (len(SEQUENTIAL_BLUE) - 1))]
            fig.add_annotation(
                x=m, y=city, text=fmt.format(v), showarrow=False,
                font=dict(size=12, color=_readable_text(cell)),
            )
    st.plotly_chart(style(fig, 380), width="stretch")
    st.markdown(
        "**Read it:** For temperature, all five cities peak around July, and Phoenix in "
        "July is the darkest cell on the chart. Now switch the metric to "
        "*Precipitation*. Most of Seattle's rain falls from November to January, "
        "while July is nearly dry. Miami is rainy in most months and peaks in June. "
        "Phoenix gets very little rain across the year, and in 2023–2024 most of it "
        "fell in winter."
    )

# ---------------------------------------------------------------------------
# Takeaway
# ---------------------------------------------------------------------------
st.divider()
st.header("Takeaway")
st.markdown(
    "**An average temperature does not tell you what a city's weather really feels "
    "like.** Miami and Phoenix are both warm, yet Miami is warm, wet, and steady, while "
    "Phoenix is hot, dry, and shifts a lot between day and night. Boston and Denver have "
    "nearly the same average temperature (around 52°F and 50°F), but Denver's day–night "
    "swing is much wider (about 28°F vs. 17°F). Seattle does not get the most rain by "
    "volume here; it just rains more often than Boston and gets the least sun. So "
    "less sunshine does not always mean more rain.\n\n"
    "In my view, a city that is warm or cool overall is not necessarily hard to live "
    "in. Big temperature changes within a day or between seasons can be more "
    "uncomfortable. By that measure, Denver and Phoenix may be harder to live in "
    "than their average temperatures make them look, while Miami and Seattle are "
    "the steadiest. For "
    "rain, I would look for a moderate amount: enough rain, but not so much that "
    "sunny days become rare. That means looking at rainfall and sunshine together, "
    "not just one of them.\n\n"
    "When comparing places to live, it helps to ask three questions instead of one: "
    "*How warm is it? How much does it change? When does it rain?*\n\n"
    "*These patterns come from just two years of data (2023–2024), so they show recent "
    "weather rather than long-term climate.*"
)

with st.expander("About this app & methodology"):
    st.markdown(
        f"""
- **Source:** Open-Meteo Historical Weather API (ERA5 reanalysis), daily
  values for {", ".join(CITY_ORDER)}, 2023-01-01 to 2024-12-31
  ({len(raw):,} rows, under 1 MB).
- **Pipeline (batch ETL):** `fetch_and_upload.py` pulls the data once from the API (JSON),
  flattens it into a **tidy** table (one row per city per day, one column per
  variable) and uploads it to S3 as a CSV — a small, widely compatible format
  that suits a dataset of this size. This app reads `s3://…/{KEY}` with boto3 at startup and caches it with
  `@st.cache_data` (24 h TTL), so filtering never re-downloads.
- **Data quality check:** the CSV was checked for the four
  common issue types: no missing values, no duplicate rows, five consistent
  city names, and exactly 731 days per city. The most extreme value (Denver,
  see below) was investigated and kept as a real event rather than deleted.
- **Data note:** ERA5 uses grid cells of about 25 km, so the numbers describe
  the wider area around each city rather than one single station. For example,
  Denver's coldest day (−36.5°C / −34°F on January 15, 2024) reflects a real cold
  snap, though mountain terrain inside the grid cell likely makes that value look
  even more extreme.
- **Uncertainty:** two years is a short sample. Averages here describe
  2023–2024 only; monthly rainfall in particular can differ from long-term
  (30-year) climate normals, so seasonal patterns should be read as indicative.
- **Wet day:** ≥ 1 mm (0.04 in) of precipitation.
- **Colour:** a fixed colour per city only in the line chart, where it is
  needed to tell the five series apart (Okabe-Ito palette, which stays
  distinguishable for common types of colour blindness); one neutral colour for single-series
  bars and box/violin plots (the city is already on the axis); sequential
  single-hue blue for the heatmap.
- **Built with** Streamlit, pandas, Plotly, boto3 · deployed on Render.
"""
    )
