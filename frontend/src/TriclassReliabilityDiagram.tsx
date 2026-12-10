export function ReliabilityDiagram({
  bins,
}: {
  bins: { range: string; count: number; avg_confidence: number; empirical_accuracy: number }[];
}) {
  if (!bins.length) return null;
  const W = 280;
  const H = 190;
  const padL = 36;
  const padR = 14;
  const padT = 14;
  const padB = 28;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  const xOf = (v: number) => padL + Math.max(0, Math.min(1, v)) * plotW;
  const yOf = (v: number) => padT + (1 - Math.max(0, Math.min(1, v))) * plotH;
  const sorted = [...bins].sort((a, b) => a.avg_confidence - b.avg_confidence);
  const poly = sorted.map((b) => `${xOf(b.avg_confidence).toFixed(1)},${yOf(b.empirical_accuracy).toFixed(1)}`).join(" ");

  return (
    <svg
      width={W}
      height={H}
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label="概率校准可靠性曲线图（Reliability Diagram）"
      style={{ display: "block", marginTop: 8, maxWidth: "100%" }}
    >
      <rect x={padL} y={padT} width={plotW} height={plotH} fill="#faf8f4" stroke="#d8d2c7" />
      {[0, 0.5, 1].map((t) => (
        <g key={t}>
          <line x1={padL} y1={yOf(t)} x2={W - padR} y2={yOf(t)} stroke="#ebe6dc" strokeDasharray="2 2" />
          <text x={padL - 6} y={yOf(t) + 3} fontSize="10" textAnchor="end" fill="#6b655c">
            {t.toFixed(1)}
          </text>
          <text x={xOf(t)} y={H - 10} fontSize="10" textAnchor="middle" fill="#6b655c">
            {t.toFixed(1)}
          </text>
        </g>
      ))}
      <line
        x1={xOf(0)}
        y1={yOf(0)}
        x2={xOf(1)}
        y2={yOf(1)}
        stroke="#9a9387"
        strokeDasharray="4 3"
        strokeWidth="1.2"
      />
      {sorted.length >= 2 && (
        <polyline fill="none" stroke="#0f766e" strokeWidth="2" points={poly} />
      )}
      {sorted.map((b) => (
        <g key={b.range}>
          <circle cx={xOf(b.avg_confidence)} cy={yOf(b.empirical_accuracy)} r={4} fill="#0f766e" />
          <title>{`区间 ${b.range}：样本 ${b.count}，平均置信度 ${b.avg_confidence}，实测准确率 ${b.empirical_accuracy}`}</title>
        </g>
      ))}
      <text x={padL + plotW / 2} y={H - 1} fontSize="10" textAnchor="middle" fill="#4f4a43">
        预测置信度（虚线为理想校准 y=x）
      </text>
    </svg>
  );
}

