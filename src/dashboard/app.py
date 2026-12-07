import argparse
import json
import os
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.dashboard.replay import Replay, load_replay
from src.data.generate_synthetic import MARK
from src.labels.direction import MAPPING

COLORS = {"SELL_HOLD": "#f27b83", "NEUTRAL": "#8f9db8", "BUY_HOLD": "#36cfac"}
DEFAULT_MODEL = Path("artifacts/synthetic/smoke")


def stamp(milliseconds):
    return pd.to_datetime(milliseconds, unit="ms", utc=True)


def price_chart(bars):
    figure = go.Figure(
        go.Candlestick(
            x=stamp(bars.timestamp),
            open=bars.open,
            high=bars.high,
            low=bars.low,
            close=bars.close,
            increasing_line_color=COLORS["BUY_HOLD"],
            decreasing_line_color=COLORS["SELL_HOLD"],
        )
    )
    figure.update_layout(
        height=440,
        margin=dict(l=12, r=16, t=10, b=14),
        xaxis_rangeslider_visible=False,
        xaxis_title="Закрытие бара, UTC",
        yaxis_title="Цена",
    )
    return figure


def probability_chart(history):
    figure = go.Figure()
    for code, label in MAPPING.items():
        figure.add_scatter(
            x=[stamp(row["windowEndTimestamp"]) for row in history],
            y=[(row["probabilities"] or {}).get(code) for row in history],
            name=label,
            mode="lines+markers" if len(history) == 1 else "lines",
            line_color=COLORS[label],
            connectgaps=False,
        )
    figure.update_layout(
        height=330,
        margin=dict(l=12, r=16, t=16, b=14),
        yaxis_range=[0, 1],
        yaxis_tickformat=".0%",
        xaxis_title="Закрытие бара, UTC",
        legend_orientation="h",
    )
    return figure


def main():
    parser = argparse.ArgumentParser()
    for name in ("csv", "manifest", "model-dir"):
        parser.add_argument(
            f"--{name}",
            type=Path,
            default=os.getenv("MS_REPLAY_" + name.upper().replace("-", "_")),
        )
    args = parser.parse_args()
    st.set_page_config(page_title="MarketScreener · Инференс 1m", layout="wide")
    st.title("Инференс направления · 1m")
    st.caption(f"{MARK} · Локальное воспроизведение закрытых свечей")

    try:
        model_dir = args.model_dir or DEFAULT_MODEL
        if "replay_source" not in st.session_state:
            csv, manifest = args.csv, args.manifest
            if csv is None or manifest is None:
                audit_path = model_dir / "audit.json"
                if not audit_path.is_file():
                    st.error(f"Модель для replay не найдена в {model_dir}.")
                    st.info(
                        "Подготовьте smoke-датасет и модель по разделу Windows PowerShell в README."
                    )
                    return
                dataset = json.loads(audit_path.read_text(encoding="utf-8"))["dataset"]
                dataset_id = dataset["dataset_id"]
                csv = csv or Path("data/synthetic") / dataset_id / dataset["filename"]
                manifest = (
                    manifest
                    or Path("manifests/synthetic")
                    / dataset_id
                    / "dataset-manifest.json"
                )
            st.session_state.replay_source = load_replay(csv, manifest, model_dir)
        symbols, start = st.session_state.replay_source
        with st.sidebar:
            symbol = st.selectbox("Инструмент", list(symbols))
            playing = st.toggle("Автовоспроизведение")
            interval = st.select_slider(
                "Секунд на бар", options=[0.25, 0.5, 1.0, 2.0, 5.0], value=1.0
            )
            reset = st.button("С начала")
        previous = st.session_state.get("replay")
        if previous is None or symbol != st.session_state.get("replay_symbol") or reset:
            replay = Replay(symbols[symbol], model_dir, start)
            if previous is not None:
                previous.close()
            replay.advance()
            st.session_state.replay = replay
            st.session_state.replay_symbol = symbol
            initialized = True
        else:
            replay = previous
            initialized = False
    except (OSError, ValueError, KeyError) as error:
        st.error(f"Replay недоступен. {error}")
        return
    automatic = playing and not replay.finished
    if automatic and initialized:
        # A fragment rerun must start after the initial preview.
        st.rerun()

    @st.fragment(run_every=interval if automatic else None)
    def monitor():
        if st.button("Следующий бар", disabled=playing or replay.finished) or automatic:
            replay.advance()
            if automatic and replay.finished:
                st.rerun()
        current = replay.history[-1]
        bars = replay.chart_bars()
        end = stamp(current["windowEndTimestamp"])
        st.subheader(symbol)
        st.caption(
            f"{end:%d.%m.%Y %H:%M} UTC · "
            f"бар {replay.position - replay.first + 1} из {len(replay.rows) - replay.first}"
        )
        close, direction, confidence, status = st.columns(4)
        close.metric("Цена закрытия", f"{bars.close.iloc[-1]:.4f}")
        direction.metric("Состояние", current["prediction"] or "—")
        score = current["confidence"]
        confidence.metric("Уверенность", f"{score:.1%}" if score is not None else "—")
        status.metric("Статус", current["status"])
        if replay.finished:
            st.info("Воспроизведение завершено.")
        prices, probabilities, history = st.tabs(["Свечи", "Вероятности", "Журнал"])
        with prices:
            st.plotly_chart(
                price_chart(bars), width="stretch", config={"displaylogo": False}
            )
        with probabilities:
            st.plotly_chart(
                probability_chart(replay.history),
                width="stretch",
                config={"displaylogo": False},
            )
        with history:
            recent = [
                {
                    "Закрытие, UTC": stamp(row["windowEndTimestamp"]).strftime(
                        "%Y-%m-%d %H:%M"
                    ),
                    "Состояние": row["prediction"] or "—",
                    "Уверенность": row["confidence"],
                    "Статус": row["status"],
                }
                for row in reversed(replay.history)
            ]
            st.dataframe(
                recent,
                hide_index=True,
                width="stretch",
                column_config={
                    "Уверенность": st.column_config.NumberColumn(format="percent")
                },
            )
        st.caption(f"Модель {current['modelVersion']}")

    monitor()


if __name__ == "__main__":
    main()
