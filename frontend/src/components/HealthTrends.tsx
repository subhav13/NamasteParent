"use client";

import { useCallback, useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "@/lib/api";
import type { TrendPoint } from "@/lib/types";
import { ErrorNote, Loading } from "./ui/Feedback";
import { styles } from "./ui/styles";

type Series = { key: keyof Omit<TrendPoint, "date">; name: string; color: string };

interface ChartProps {
  title: string;
  description: string;
  data: TrendPoint[];
  series: Series[];
  domain: [number, number | "auto"];
  lines?: boolean;
}

// Dates arrive as YYYY-MM-DD; formatting in UTC keeps the calendar day unchanged.
const shortDate = (value: string) =>
  new Date(value).toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });

function Chart({ title, description, data, series, domain, lines }: ChartProps) {
  const Container = lines ? LineChart : BarChart;
  return (
    <figure className={styles.card}>
      <figcaption className="mb-3">
        <h3 className="font-extrabold text-brand-navy">{title}</h3>
        <p className="text-xs text-slate-500">{description}</p>
      </figcaption>
      <div className="h-48">
        <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 300, height: 192 }}>
          <Container data={data} margin={{ top: 8, right: 8, left: -24, bottom: 0 }} accessibilityLayer>
            <CartesianGrid strokeDasharray="3 3" vertical={false} />
            <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 11 }} />
            <YAxis domain={domain} allowDecimals={false} tick={{ fontSize: 11 }} />
            <Tooltip labelFormatter={(label) => shortDate(String(label))} />
            {series.length > 1 && <Legend />}
            {series.map(({ key, name, color }) =>
              lines ? (
                <Line key={key} dataKey={key} name={name} stroke={color} strokeWidth={3} connectNulls />
              ) : (
                <Bar key={key} dataKey={key} name={name} fill={color} radius={[4, 4, 0, 0]} maxBarSize={32} />
              ),
            )}
          </Container>
        </ResponsiveContainer>
      </div>
    </figure>
  );
}

export function HealthTrends({ parentId, takesMedicines }: { parentId: string; takesMedicines: boolean }) {
  const [data, setData] = useState<TrendPoint[] | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () =>
      api.getTrends(parentId).then(
        (points) => {
          setData(points);
          setError("");
        },
        (cause: Error) => setError(cause.message),
      ),
    [parentId],
  );

  useEffect(() => {
    void load();
  }, [load]);

  if (error) return <ErrorNote message={error} onRetry={load} />;
  if (!data) return <Loading label="Loading trends…" />;
  if (data.length === 0) {
    return <p className={`${styles.card} text-center text-sm text-slate-600`}>Trends appear after completed check-ins.</p>;
  }

  return (
    <div className="space-y-4">
      <Chart title="Mood and sleep" description="From 1 (poor) to 5 (very good), as mentioned in calls." data={data} domain={[1, 5]} lines series={[{ key: "mood_score", name: "Mood", color: "#002045" }, { key: "sleep_score", name: "Sleep", color: "#b8792d" }]} />
      <Chart title="Meals" description="Meals they said they had, out of 3." data={data} domain={[0, 3]} series={[{ key: "nutrition_score", name: "Meals", color: "#047857" }]} />
      {(takesMedicines || data.some((point) => point.medication_score !== null)) && (
        <Chart title="Medicines" description="0 means missed. Older, unverified reports used 1 for taken and 0.5 for partly taken. New calls cannot verify a dose." data={data} domain={[0, 1]} series={[{ key: "medication_score", name: "Medicines", color: "#1d4ed8" }]} />
      )}
      <Chart title="Concerns" description="Worries or symptoms mentioned." data={data} domain={[0, "auto"]} series={[{ key: "concerns_count", name: "Concerns", color: "#c2410c" }]} />
    </div>
  );
}
