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
# the entity, never its rank — filtering never repaints a city). Hues come
# from a colour-blind-validated categorical order. Heatmap uses a single-hue
# sequential ramp (light = low, dark = high) because it encodes magnitude.
# ---------------------------------------------------------------------------
CITY_ORDER = ["Boston", "Seattle", "Denver", "Phoenix", "Miami"]
CITY_COLORS = {
    "Boston": "#257de0",   # blue
    "Seattle": "#00b894",  # aqua
    "Denver": "#6a4ce2",   # violet
    "Phoenix": "#f47230",  # orange
    "Miami": "#ee7fac",    # magenta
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
# TODO(me): check the intro matches what the real data shows
st.title("Five Cities, Five Climates")
st.markdown(
    "#### How different is everyday weather across the United States?\n"
    "Boston, Seattle, Denver, Phoenix and Miami are all large American cities, "
    "but they sit in five very different climate zones — humid continental, "
    "marine, semi-arid highland, hot desert and tropical. This app uses "
    f"**{len(raw):,} days of observations** to show *how* they differ: not just "
    "which city is hottest, but how much the weather swings, when the rain "
    "falls, and how predictable each place is. Use the sidebar to filter "
    "cities, zoom into a time window, and switch metrics."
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

k1, k2, k3, k4 = st.columns(4)
k1.metric("Warmest (avg high)", summary["high"].idxmax(),
          f"{summary['high'].max():.0f}{t_unit}", delta_color="off", delta_arrow="off", border=True)
k2.metric("Coolest (avg high)", summary["high"].idxmin(),
          f"{summary['high'].min():.0f}{t_unit}", delta_color="off", delta_arrow="off", border=True)
k3.metric("Wettest (per year)", summary["precip"].idxmax(),
          f"{summary['precip'].max() / years:.0f} {p_unit}/yr", delta_color="off", delta_arrow="off", border=True)
k4.metric("Biggest day–night swing", summary["swing"].idxmax(),
          f"{summary['swing'].max():.0f}{t_unit}", delta_color="off", delta_arrow="off", border=True)
st.caption(f"Based on {n_days:,} days, {date_range[0]:%b %Y} – {date_range[1]:%b %Y}.")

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
    # TODO(me): rewrite this note in my own words after checking it against the REAL data
    st.markdown(
        "**Read it:** Miami's line is nearly flat — its coldest month is warmer "
        "than Boston's spring. Boston and Denver trace the steepest seasonal "
        "arcs, while Seattle's marine climate keeps it in a narrow, mild band."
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

    # TODO(me): rewrite this note in my own words after checking it against the REAL data
    st.markdown(
        "**Read it:** Phoenix is the outlier on both — driest and sunniest. "
        "Seattle's reputation is about *frequency* more than volume: check the "
        "share of wet days below."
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
        text_auto=".0f" if heat.abs().max().max() >= 10 else ".1f",
        labels=dict(color=unit, x="", y=""),
    )
    fig.update_traces(
        hovertemplate="%{y}, %{x}: %{z:.1f} " + unit + "<extra></extra>",
        xgap=2, ygap=2,
    )
    st.plotly_chart(style(fig, 380), width="stretch")
    # TODO(me): rewrite this note in my own words after checking it against the REAL data
    st.markdown(
        "**Read it:** switch the metric to *Precipitation* — Seattle's rain is "
        "concentrated in Nov–Mar while its summers are nearly dry; Miami flips "
        "that pattern with a June–October wet season; Phoenix's only bump is "
        "the late-summer monsoon."
    )

# ---------------------------------------------------------------------------
# Takeaway
# ---------------------------------------------------------------------------
st.divider()
# TODO(me): rewrite the takeaway in my own words based on the REAL data
st.header("Takeaway")
st.markdown(
    "Averages hide most of the story. **Miami and Phoenix** are both \"warm\", but "
    "Miami is warm *and wet and steady* while Phoenix is hot, dry, and swings "
    "widely between day and night. **Boston and Denver** have similar average "
    "temperatures yet Denver's thin, dry air produces far bigger daily swings. "
    "And **Seattle** isn't the rainiest city here by volume — it simply rains "
    "*often*, in a predictable winter season. If you're choosing where to live, "
    "ask not just *how warm?* but *how variable?* and *when does it rain?*"
)

with st.expander("About this app & methodology"):
    st.markdown(
        f"""
- **Source:** Open-Meteo Historical Weather API (ERA5 reanalysis), daily
  values for {", ".join(CITY_ORDER)}, 2023-01-01 to 2024-12-31
  ({len(raw):,} rows, under 1 MB).
- **Pipeline:** `fetch_and_upload.py` pulls the data once and uploads a CSV to
  S3. This app reads `s3://…/{KEY}` with boto3 at startup and caches it with
  `@st.cache_data` (24 h TTL), so filtering never re-downloads.
- **Wet day:** ≥ 1 mm (0.04 in) of precipitation.
- **Colour:** a fixed colour per city only in the line chart, where it is
  needed to tell the five series apart; one neutral colour for single-series
  bars and box/violin plots (the city is already on the axis); sequential
  single-hue blue for the heatmap.
- **Built with** Streamlit, pandas, Plotly, boto3 · deployed on Render.
"""
    )
