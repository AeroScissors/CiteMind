"use client";
import { Bar, BarChart, CartesianGrid, ErrorBar, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

export const SERIES = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)"];
const axis = { stroke: "var(--muted)", fontSize: 11 };
const tooltipStyle = {
  contentStyle: { background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12, color: "var(--foreground)" },
  labelStyle: { color: "var(--muted)" },
};
const pctFmt = (v: unknown) => (typeof v === "number" ? `${Math.round(v * 100)}%` : "n/a");

export function TrendChart({ data, series }: { data: Record<string, unknown>[]; series: { key: string; label: string }[] }) {
  return (
    <div className="h-64 w-full" role="img" aria-label={`Trend of ${series.map((s) => s.label).join(", ")} across runs`}>
      <ResponsiveContainer>
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: -12 }}>
          <CartesianGrid stroke="var(--grid)" vertical={false} />
          <XAxis dataKey="label" tick={axis} tickLine={false} axisLine={false} />
          <YAxis domain={[0, 1]} tickFormatter={pctFmt} tick={axis} tickLine={false} axisLine={false} />
          <Tooltip formatter={(v) => pctFmt(v)} {...tooltipStyle} />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          {series.map((s, i) => (
            <Line key={s.key} dataKey={s.key} name={s.label} stroke={SERIES[i % SERIES.length]} strokeWidth={2} dot={{ r: 3 }} connectNulls isAnimationActive={false} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function RateBars({ data, label }: { data: { name: string; value: number | null; err?: [number, number] }[]; label: string }) {
  const rows = data.map((d) => ({ ...d, value: d.value ?? 0, errRange: d.err && d.value !== null ? [d.value - d.err[0], d.err[1] - d.value] : undefined }));
  return (
    <div className="w-full" style={{ height: Math.max(120, rows.length * 36 + 30) }} role="img" aria-label={label}>
      <ResponsiveContainer>
        <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 24, bottom: 4, left: 8 }}>
          <CartesianGrid stroke="var(--grid)" horizontal={false} />
          <XAxis type="number" domain={[0, 1]} tickFormatter={pctFmt} tick={axis} tickLine={false} axisLine={false} />
          <YAxis type="category" dataKey="name" width={150} tick={axis} tickLine={false} axisLine={false} />
          <Tooltip formatter={(v) => pctFmt(v)} cursor={{ fill: "var(--surface-2)" }} {...tooltipStyle} />
          <Bar dataKey="value" name={label} fill="var(--chart-1)" radius={[0, 4, 4, 0]} isAnimationActive={false}>
            <ErrorBar dataKey="errRange" width={4} stroke="var(--muted)" direction="x" />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
