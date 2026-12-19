"use client";

import { useEffect, useRef } from "react";
import { ColorType, createChart, type CandlestickData, type UTCTimestamp } from "lightweight-charts";

type Candle = { time: number; open: number; high: number; low: number; close: number };

function toSeries(candles: Candle[]): CandlestickData[] {
  const rows = candles
    .filter((candle) => Number.isFinite(candle.time) && candle.time > 0)
    .map((candle) => ({
      time: candle.time as UTCTimestamp,
      open: candle.open,
      high: candle.high,
      low: candle.low,
      close: candle.close,
    }))
    .sort((a, b) => Number(a.time) - Number(b.time));
  return rows.filter((row, index) => index === 0 || row.time !== rows[index - 1].time);
}

export function CandleChart({ candles }: { candles: Candle[] }) {
  const host = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const node = host.current;
    if (!node) return;
    const dark = document.documentElement.dataset.theme !== "light";
    const chart = createChart(node, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: dark ? "#121c2d" : "#ffffff" },
        textColor: dark ? "#93a0b5" : "#5c6b80",
        fontFamily: "Segoe UI, sans-serif",
      },
      grid: { vertLines: { color: "rgba(255,255,255,0.04)" }, horzLines: { color: "rgba(255,255,255,0.04)" } },
      rightPriceScale: { borderColor: "rgba(255,255,255,0.06)" },
      timeScale: { borderColor: "rgba(255,255,255,0.06)", timeVisible: true, secondsVisible: false },
      crosshair: { vertLine: { color: "rgba(57,213,255,0.35)" }, horzLine: { color: "rgba(57,213,255,0.35)" } },
      height: 440,
    });
    const candleSeries = chart.addCandlestickSeries({
      upColor: "#3dbe8b",
      downColor: "#e06a6a",
      borderVisible: false,
      wickUpColor: "#3dbe8b",
      wickDownColor: "#e06a6a",
    });
    candleSeries.setData(toSeries(candles));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [candles]);

  return <div ref={host} className="chart-host" />;
}

export function EquityChart({ points }: { points: { time: string; equity: number }[] }) {
  if (!points.length) return <p className="text-sm text-mute">No equity path yet.</p>;
  const values = points.map((point) => point.equity);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const path = values
    .map((value, index) => {
      const x = (index / Math.max(values.length - 1, 1)) * 100;
      const y = 100 - ((value - min) / span) * 100;
      return `${index === 0 ? "M" : "L"} ${x} ${y}`;
    })
    .join(" ");
  const up = values[values.length - 1] >= values[0];
  return (
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="h-40 w-full">
      <path d={path} fill="none" stroke={up ? "#3cba8b" : "#e15d5d"} strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}
