export function ReliabilityDiagram({
  bins,
}: {
  bins: { range: string; count: number; avg_confidence: number; empirical_accuracy: number }[];
}) {
  if (!bins.length) return null;
  const clamp = (value: number) => Math.max(0, Math.min(1, value));
  const x = (value: number) => 53 + 287 * clamp(value);
  const y = (value: number) => 178 - 151 * clamp(value);
  const sorted = [...bins].sort((a, b) => a.avg_confidence - b.avg_confidence);
  const maxCount = Math.max(1, ...bins.map(bin => bin.count));

  return <figure className="triclass-reliability">
    <svg viewBox="0 0 360 230" role="img" aria-label="概率校准可靠性曲线图（Reliability Diagram）">
      <rect x={x(0)} y={y(1)} width={x(1) - x(0)} height={y(0) - y(1)} fill="#f6f8fb" />
      <polygon points={[[0, 0], [0, .1], [.9, 1], [1, 1], [1, .9], [.1, 0]].map(([a, b]) => x(a) + "," + y(b)).join(" ")} fill="#e4f1eb" />
      {[0, .25, .5, .75, 1].map(tick => {
        const label = Number.isInteger(tick) ? tick.toFixed(1) : String(tick);
        return <g key={tick}>
          <line className="triclass-gridline" x1={x(0)} x2={x(1)} y1={y(tick)} y2={y(tick)} />
          <line className="triclass-gridline" x1={x(tick)} x2={x(tick)} y1={y(0)} y2={y(1)} />
          <text x="45" y={y(tick) + 4} textAnchor="end">{label}</text>
          <text x={x(tick)} y="196" textAnchor="middle">{label}</text>
        </g>;
      })}
      <path className="triclass-axis" d="M53 27 V178 H340" />
      <line x1={x(0)} y1={y(0)} x2={x(1)} y2={y(1)} stroke="#5b6b82" strokeDasharray="5 4" />
      <polyline className="triclass-chart-line" points={sorted.map(bin => x(bin.avg_confidence) + "," + y(bin.empirical_accuracy)).join(" ")} />
      {sorted.map(bin =>
        <circle key={bin.range} className="triclass-chart-dot" cx={x(bin.avg_confidence)} cy={y(bin.empirical_accuracy)} r={3 + 3 * Math.sqrt(bin.count / maxCount)}>
          <title>{`区间 ${bin.range}：样本 ${bin.count}，平均置信度 ${bin.avg_confidence}，实测准确率 ${bin.empirical_accuracy}`}</title>
        </circle>
      )}
      <text x="53" y="17">实测准确率</text>
      <text x="197" y="219" textAnchor="middle">模型预测置信度</text>
    </svg>
    <figcaption className="triclass-chart-legend">
      <span className="is-ideal">理想校准 y=x</span><span className="is-observed">实测校准曲线</span><span className="is-band">±0.10 容差</span>
    </figcaption>
  </figure>;
}
