// Charts built on Recharts. One measure per chart (no dual axes).
import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'

const AXIS = { stroke: 'var(--text-muted)', fontSize: 11, tickLine: false }
const GRID = { stroke: 'var(--border)', strokeDasharray: '0', vertical: false }

function ChartTip({ active, payload, label, unit = '', labelPrefix = '' }) {
  if (!active || !payload?.length) return null
  const rows = payload.filter((p) => p.value != null)
  if (!rows.length) return null
  return (
    <div className="chart-tip">
      <div className="t">{labelPrefix}{label}</div>
      {rows.map((p) => (
        <div key={p.dataKey} className="row" style={{ gap: 6 }}>
          <span className="dot" style={{ background: p.color }} />
          {p.name}: <strong className="num">{p.value}{unit}</strong>
        </div>
      ))}
    </div>
  )
}

const legendFmt = (v) => <span style={{ color: 'var(--text-secondary)', fontSize: 12 }}>{v}</span>

/** Bar per cycle (time between scoring attempts), colored by period. */
export function CycleChart({ cycles }) {
  if (!cycles?.length) return <div className="small muted">Needs at least two scoring attempts in a period.</div>
  const data = cycles.map((c, i) => ({
    n: i + 1,
    auto: c.period === 'auto' ? c.duration : null,
    teleop: c.period === 'teleop' ? c.duration : null,
  }))
  const hasAuto = data.some((d) => d.auto != null)
  return (
    <ResponsiveContainer width="100%" height={220}>
      <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -12 }} barCategoryGap={2}>
        <CartesianGrid {...GRID} />
        <XAxis dataKey="n" {...AXIS} />
        <YAxis {...AXIS} unit="s" allowDecimals={false} />
        <Tooltip content={<ChartTip unit="s" labelPrefix="Cycle " />} cursor={{ fill: 'var(--surface-3)', opacity: 0.4 }} />
        {hasAuto && <Legend formatter={legendFmt} iconType="circle" iconSize={8} />}
        {hasAuto && <Bar dataKey="auto" name="Autonomous" stackId="c" fill="var(--series-2)" radius={[4, 4, 0, 0]} maxBarSize={28} isAnimationActive={false} />}
        <Bar dataKey="teleop" name="TeleOp" stackId="c" fill="var(--series-1)" radius={[4, 4, 0, 0]} maxBarSize={28} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  )
}

/** Match-by-match trend lines for one team. */
export function TrendChart({ data, series, unit = '', height = 220 }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: -12 }}>
        <CartesianGrid {...GRID} />
        <XAxis dataKey="label" {...AXIS} />
        <YAxis {...AXIS} unit={unit} allowDecimals={false} />
        <Tooltip content={<ChartTip unit={unit} />} cursor={{ stroke: 'var(--border-strong)' }} />
        {series.length > 1 && <Legend formatter={legendFmt} iconType="circle" iconSize={8} />}
        {series.map((s) => (
          <Line key={s.key} dataKey={s.key} name={s.name} stroke={s.color} strokeWidth={2}
            dot={{ r: 4, strokeWidth: 2, stroke: 'var(--surface-1)', fill: s.color }}
            activeDot={{ r: 5, strokeWidth: 2, stroke: 'var(--surface-1)' }} connectNulls isAnimationActive={false} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  )
}


/** One metric across the season, one point per match, with a 3-match moving average and event dividers. */
export function SeasonChart({ rows, metric, unit = '', compare = null }) {
  const pts = rows.map((r, i) => ({ i: i + 1, label: `${r.match}`, event: r.event_code, v: r.metrics[metric] ?? null,
    c: compare ? r.metrics[compare.key] ?? null : null }))
  pts.forEach((p, i) => {
    const win = pts.slice(Math.max(0, i - 2), i + 1).map((q) => q.v).filter((v) => v != null)
    p.avg = win.length >= 2 ? Math.round((win.reduce((a, b) => a + b, 0) / win.length) * 10) / 10 : null
  })
  const dividers = pts.filter((p, i) => i > 0 && p.event !== pts[i - 1].event).map((p) => p.i)
  if (!pts.some((p) => p.v != null)) return <div className="small muted">No data for this yet.</div>
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={pts} margin={{ top: 8, right: 12, bottom: 0, left: -8 }}>
        <CartesianGrid {...GRID} />
        <XAxis dataKey="i" {...AXIS} tickFormatter={(i) => pts[i - 1]?.label ?? ''} interval="preserveStartEnd" />
        <YAxis {...AXIS} />
        <Tooltip content={<ChartTip unit={unit} />} labelFormatter={(i) => pts[i - 1]?.label} />
        {dividers.map((x) => <ReferenceLine key={x} x={x} stroke="var(--border-strong)" strokeDasharray="4 4" />)}
        <Line type="monotone" dataKey="v" name="Match" stroke="var(--accent)" strokeWidth={2} dot={{ r: 3 }} connectNulls isAnimationActive={false} />
        <Line type="monotone" dataKey="avg" name="3-match average" stroke="var(--good)" strokeWidth={2} dot={false} strokeDasharray="5 3" connectNulls isAnimationActive={false} />
        {compare && <Line type="monotone" dataKey="c" name={compare.label} stroke="var(--text-muted)" strokeWidth={1.5} dot={false} connectNulls isAnimationActive={false} />}
        <Legend formatter={legendFmt} />
      </LineChart>
    </ResponsiveContainer>
  )
}
