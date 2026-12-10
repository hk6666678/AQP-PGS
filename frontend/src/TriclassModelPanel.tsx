import { responseError } from "./api";
import { useEffect, useRef, useState } from "react";

type PerClassMetric = {
  label: string;
  support: number;
  precision: number;
  recall: number;
  f1: number;
};

type PredictionRow = {
  student_id: number;
  student_number: string;
  name: string;
  major: string;
  stage: string;
  total: number | null;
  rule_label: string;
  model_label: string;
  disagreement: boolean;
  probs: Record<string, number>;
};

type TrainResult = {
  algorithm: string;
  sample_size: number;
  train_size: number;
  test_size: number;
  metrics: {
    accuracy: number;
    confusion_matrix: number[][];
    per_class: PerClassMetric[];
  };
  feature_importance: { key: string; label: string; importance: number }[];
  predictions: PredictionRow[];
  notice: string;
  calibration?: {
    brier_score: number | null;
    ece: number | null;
    bins: { range: string; count: number; avg_confidence: number; empirical_accuracy: number }[];
  };
  temporal_validation?: {
    available: boolean;
    reason?: string;
    train_grades?: string[];
    test_grade?: string;
    train_size?: number;
    test_size?: number;
    metrics?: { accuracy: number };
    calibration?: { brier_score: number | null; ece: number | null };
  };
  group_validation?: {
    group_name: string;
    support: number;
    accuracy: number;
    brier_score: number | null;
    ece: number | null;
  }[];
  governance_notice?: string;
};

function temporalStatus(result: TrainResult) {
  return result.temporal_validation?.reason ??
    (result.temporal_validation ? "暂不可用" : "接口缺少跨届验证数据");
}

type LlmResult = {
  student_id: number;
  name: string;
  rule_label: string;
  llm_label: string;
  confidence: string;
  reason: string;
  rag_refs: { ref: string; title: string; content: string }[];
};

const LABELS = ["预警学生", "一般学生", "拔尖学生"];

function badgeTone(label: string) {
  if (label === "拔尖学生") return "sr-badge sr-badge--ok";
  if (label === "预警学生") return "sr-badge sr-badge--warn";
  return "sr-badge sr-badge--muted";
}

function ReliabilityDiagram({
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

function downloadResearchValidationMarkdown(result: TrainResult) {
  const lines: string[] = [
    "# AQP-PGS 三分类模型科研验证与校准报告（TRIPOD+AI 透明评估）",
    "",
    `- **算法**：\`${result.algorithm}\``,
    `- **样本划分**：总样本 ${result.sample_size} 人（训练集 ${result.train_size} 人 / 测试集 ${result.test_size} 人）`,
    `- **测试集整体准确率**：${(result.metrics.accuracy * 100).toFixed(1)}%`,
    `- **多分类 Brier Score**：${result.calibration?.brier_score ?? "—"}（越低越优）`,
    `- **期望校准误差（ECE）**：${result.calibration?.ece ?? "—"}`,
    "",
    "## 1. 各类别精确率 / 召回率 / F1",
    "| 类别 | 支持数 | Precision | Recall | F1 |",
    "| --- | ---: | ---: | ---: | ---: |",
    ...result.metrics.per_class.map(
      (c) => `| ${c.label} | ${c.support} | ${c.precision} | ${c.recall} | ${c.f1} |`,
    ),
    "",
    "## 2. 概率校准分箱表（Reliability Bins）",
    "| 置信度区间 | 样本数 | 平均置信度 | 实测准确率 |",
    "| --- | ---: | ---: | ---: |",
    ...(result.calibration?.bins ?? []).map(
      (b) => `| ${b.range} | ${b.count} | ${b.avg_confidence} | ${b.empirical_accuracy} |`,
    ),
    "",
    "## 3. 跨届时间外验证（Out-of-Time Validation）",
    result.temporal_validation?.available
      ? `- 训练集年级：${result.temporal_validation.train_grades?.join(" / ")}（${result.temporal_validation.train_size} 人）\n- 验证集年级：${result.temporal_validation.test_grade}（${result.temporal_validation.test_size} 人）\n- 时间外准确率：${Math.round((result.temporal_validation.metrics?.accuracy ?? 0) * 100)}% · Brier：${result.temporal_validation.calibration?.brier_score ?? "—"}`
      : `- 暂不可用：${temporalStatus(result)}`,
    "",
    "## 4. 按导师组分组表现（Subgroup Validation）",
    "| 导师组 | 样本数 | 准确率 | Brier Score | ECE |",
    "| --- | ---: | ---: | ---: | ---: |",
    ...(result.group_validation ?? []).map(
      (g) => `| ${g.group_name} | ${g.support} | ${Math.round(g.accuracy * 100)}% | ${g.brier_score ?? "—"} | ${g.ece ?? "—"} |`,
    ),
    "",
    "## 5. 特征重要性排序",
    "| 特征 | 权重占比 |",
    "| --- | ---: |",
    ...result.feature_importance.map((f) => `| ${f.label} | ${Math.round(f.importance * 100)}% |`),
    "",
    `> **研究用途声明**：${result.governance_notice || result.notice}`,
    "",
  ];
  const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `triclass-research-validation-${result.algorithm}.md`;
  a.click();
  URL.revokeObjectURL(url);
}

export function TriclassModelPanel({ csrf }: { csrf: string }) {
  const [algorithm, setAlgorithm] = useState<"softmax_logistic" | "decision_tree" | "mlp">("softmax_logistic");
  const [trainRatio, setTrainRatio] = useState(0.7);
  const [result, setResult] = useState<TrainResult | null>(null);
  const [customPrompt, setCustomPrompt] = useState("严格结合知识库标准，对科研突出但总分接近边界的学生给出重点复核建议。");
  const [llmMap, setLlmMap] = useState<Record<number, LlmResult>>({});
  const [activeRag, setActiveRag] = useState<{ ref: string; title: string; content: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [llmBusyId, setLlmBusyId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const ragDrawerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!activeRag) return;
    const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    ragDrawerRef.current?.scrollIntoView({ block: "nearest", behavior: reduced ? "auto" : "smooth" });
  }, [activeRag]);

  async function runTrain(algo = algorithm, ratio = trainRatio, persist = true) {
    if (busy) return;
    if (!Number.isFinite(ratio) || ratio < 0.5 || ratio > 0.85) {
      setError("训练集比例须在 50%～85% 之间");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const res = await fetch("/api/triclass/train", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ algorithm: algo, train_ratio: ratio, seed: 42, persist }),
      });
      if (!res.ok) throw await responseError(res, "训练失败");
      const data = await res.json();
      if (!data.calibration || typeof data.temporal_validation?.available !== "boolean"
          || !Array.isArray(data.group_validation) || !data.governance_notice) {
        setResult(null);
        throw Error("训练接口缺少验证字段，无法展示或导出完整报告。");
      }
      setResult(data as TrainResult);
    } catch (err) {
      setError(err instanceof Error ? err.message : "训练失败");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void runTrain("softmax_logistic", 0.7, false);
    void (async () => {
      try {
        const res = await fetch("/api/triclass/llm-results");
        if (res.ok) {
          const data = await res.json();
          if (data.items) setLlmMap(data.items as Record<number, LlmResult>);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : "大模型识别记录加载失败");
      }
    })();
  }, []);

  async function runLlmClassify(studentId: number) {
    if (llmBusyId !== null) return;
    if (customPrompt.length > 1200) { setError("附加提示语最多 1200 个字符"); return; }
    setLlmBusyId(studentId);
    setError("");
    try {
      const res = await fetch(`/api/triclass/llm-classify/${studentId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ custom_prompt: customPrompt }),
      });
      if (!res.ok) throw await responseError(res, "大模型识别失败");
      const data = await res.json();
      setLlmMap((prev) => ({ ...prev, [studentId]: data as LlmResult }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "大模型识别失败");
    } finally {
      setLlmBusyId(null);
    }
  }

  return (
    <section className="card cockpit-stage-enter" aria-label="三分类自训练小模型与大模型RAG三方比对">
      <div className="sr-card-head">
        <div>
          <h3>三分类模型训练台 & 大模型 RAG 三方比对</h3>
          <p className="sr-muted-note">
            针对「预警学生 / 一般学生 / 拔尖学生」三分类任务，支持自训练小模型（Softmax 逻辑回归 / 决策树 / MLP）与「规则 + 小模型 + 大模型 RAG」三方并排比对。
          </p>
        </div>
      </div>

      <div className="tq-controls" style={{ marginBottom: 12 }}>
        <label className="tq-field">
          <span>自训练小模型算法</span>
          <select value={algorithm} onChange={(e) => setAlgorithm(e.target.value as typeof algorithm)}>
            <option value="softmax_logistic">Softmax 逻辑回归（推荐·小样本稳健）</option>
            <option value="decision_tree">三分类浅层决策树（可解释）</option>
            <option value="mlp">三分类小型神经网络（5→10→3）</option>
          </select>
        </label>
        <label className="tq-field">
          <span>训练集比例（{Math.round(trainRatio * 100)}%）</span>
          <input
            type="range"
            min={0.5}
            max={0.85}
            step={0.05}
            value={trainRatio}
            onChange={(e) => setTrainRatio(Number(e.target.value))}
          />
        </label>
        <button type="button" className="tq-run-btn" disabled={busy} onClick={() => void runTrain()}>
          {busy && <span className="btn-spinner" aria-hidden="true" />}
          {busy ? "正在训练并评估…" : "开始训练与识别"}
        </button>
      </div>

      {error && <p role="alert" className="error">{error}</p>}

      {result && (
        <>
          <p className="sr-muted-note" style={{ marginBottom: 12 }}>{result.notice}</p>
          <div className="cockpit-kpi-strip">
            <div className="cockpit-kpi-tile">
              <span className="cockpit-kpi-label">总样本 / 训练 / 测试</span>
              <strong className="cockpit-kpi-val">{result.sample_size} / {result.train_size} / {result.test_size}</strong>
            </div>
            <div className="cockpit-kpi-tile">
              <span className="cockpit-kpi-label">测试集三分类准确率</span>
              <strong className="cockpit-kpi-val">{(result.metrics.accuracy * 100).toFixed(1)}%</strong>
            </div>
            {result.metrics.per_class.map((m) => (
              <div key={m.label} className="cockpit-kpi-tile">
                <span className="cockpit-kpi-label">{m.label} F1</span>
                <strong className="cockpit-kpi-val">{(m.f1 * 100).toFixed(1)}%</strong>
                <span className="cockpit-kpi-sub">P {(m.precision * 100).toFixed(0)}% · R {(m.recall * 100).toFixed(0)}%</span>
              </div>
            ))}
          </div>

          <div className="sr-two-col" style={{ marginBottom: 16 }}>
            <div className="sr-card">
              <h4>3×3 混淆矩阵（测试集）</h4>
              <div className="table-wrap">
                <table className="cm-matrix">
                  <thead>
                    <tr>
                      <th>真实 \ 预测</th>
                      {LABELS.map((l) => <th key={l}>{l}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {result.metrics.confusion_matrix.map((row, ri) => (
                      <tr key={LABELS[ri]}>
                        <td><strong>{LABELS[ri]}</strong></td>
                        {row.map((val, ci) => (
                          <td
                            key={ci}
                            className={`cm-cell${ri === ci ? " cm-diag" : val ? " cm-off" : ""}`}
                          >
                            <strong>{val}</strong>
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="sr-card">
              <h4>特征重要性排序</h4>
              <div className="cw-imp-list" style={{ marginTop: 10 }}>
                {result.feature_importance.map((item) => (
                  <div key={item.key} className="cw-imp-row">
                    <span className="cw-imp-label">{item.label}</span>
                    <span className="cw-imp-track">
                      <span className="cw-imp-fill" style={{ width: `${Math.max(4, item.importance * 100)}%` }} />
                    </span>
                    <span className="cw-imp-val">{Math.round(item.importance * 100)}%</span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="sr-card" style={{ marginBottom: 14 }}>
            <div className="sr-card-head">
              <h4>科研验证与校准报告（TRIPOD+AI 透明评估）</h4>
              <button
                type="button"
                className="secondary"
                onClick={() => downloadResearchValidationMarkdown(result)}
              >
                导出科研验证报告（Markdown）
              </button>
            </div>
            {result.governance_notice && <p className="hint" style={{ marginTop: 4 }}>{result.governance_notice}</p>}
            <div className="sr-two-col" style={{ marginTop: 10 }}>
              <div>
                <strong>概率校准与跨届时间外验证</strong>
                <ul style={{ margin: "6px 0 0 18px", padding: 0, lineHeight: 1.7 }}>
                  <li>
                    测试集多分类 Brier Score：<strong>{result.calibration?.brier_score ?? "—"}</strong>（越低越准） · ECE 期望校准误差：<strong>{result.calibration?.ece ?? "—"}</strong>
                  </li>
                  {result.temporal_validation?.available ? (
                    <li>
                      跨届时间外验证（训练集 {result.temporal_validation.train_grades?.join("/")} 级 {result.temporal_validation.train_size} 人 → 验证集 {result.temporal_validation.test_grade} 级 {result.temporal_validation.test_size} 人）：准确率{" "}
                      <strong>{Math.round((result.temporal_validation.metrics?.accuracy ?? 0) * 100)}%</strong> · Brier{" "}
                      <strong>{result.temporal_validation.calibration?.brier_score ?? "—"}</strong>
                    </li>
                  ) : (
                    <li>跨届时间外验证：{temporalStatus(result)}</li>
                  )}
                </ul>
                <ReliabilityDiagram bins={result.calibration?.bins ?? []} />
              </div>
              <div>
                <strong>按导师组分组表现</strong>
                <div className="table-wrap" style={{ marginTop: 6 }}>
                  <table>
                    <thead>
                      <tr>
                        <th>导师组</th>
                        <th>样本</th>
                        <th>准确率</th>
                        <th>Brier</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(result.group_validation || []).slice(0, 6).map((g) => (
                        <tr key={g.group_name}>
                          <td>{g.group_name}</td>
                          <td>{g.support}</td>
                          <td>{Math.round(g.accuracy * 100)}%</td>
                          <td>{g.brier_score ?? "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          </div>

          <div className="sr-card" style={{ marginBottom: 14 }}>
            <h4>大模型 + RAG 三分类附加提示语（可自定义）</h4>
            <textarea
              rows={2}
              maxLength={1200}
              value={customPrompt}
              onChange={(e) => setCustomPrompt(e.target.value)}
              style={{ width: "100%", marginTop: 6 }}
            />
          </div>

          <div className="sr-card-head">
            <h4>规则 / 自训练小模型 / 大模型 RAG 三方并排比对</h4>
            <a
              className="diagnosis-export-btn"
              href={`/api/triclass/export.xlsx?algorithm=${algorithm}&train_ratio=${trainRatio}&seed=42`}
              target="_blank"
              rel="noreferrer"
            >
              导出三方比对表（Excel）
            </a>
          </div>
          {activeRag && (
            <div className="ev-ref-drawer" ref={ragDrawerRef} style={{ marginBottom: 10 }}>
              <div className="ev-ref-drawer-head">
                <strong><span className="ev-ref-badge">{activeRag.ref}</span>{activeRag.title}</strong>
                <button type="button" className="sr-clear-filter" onClick={() => setActiveRag(null)}>关闭</button>
              </div>
              <p className="ev-ref-detail">{activeRag.content}</p>
            </div>
          )}
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>学生</th>
                  <th>专业 / 阶段</th>
                  <th>规则分档</th>
                  <th>自训练小模型（概率）</th>
                  <th>大模型 + RAG 识别</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {result.predictions.map((row) => {
                  const llm = llmMap[row.student_id];
                  const hasDiff = row.disagreement || (llm && llm.llm_label !== row.rule_label);
                  return (
                    <tr key={row.student_id} className={hasDiff ? "is-disagreement" : undefined}>
                      <td>
                        <strong>{row.name}</strong>
                        <div className="sr-muted-note">{row.student_number}</div>
                      </td>
                      <td>{row.major} · {row.stage}</td>
                      <td>
                        <span className={badgeTone(row.rule_label)}>{row.rule_label}</span>
                        {row.total != null && <div className="sr-muted-note">{row.total} 分</div>}
                      </td>
                      <td>
                        <span className={badgeTone(row.model_label)}>{row.model_label}</span>
                        <div className="sr-muted-note">
                          预 {Math.round((row.probs["预警学生"] ?? 0) * 100)}% / 普 {Math.round((row.probs["一般学生"] ?? 0) * 100)}% / 拔 {Math.round((row.probs["拔尖学生"] ?? 0) * 100)}%
                        </div>
                      </td>
                      <td>
                        {llm ? (
                          <div>
                            <span className={badgeTone(llm.llm_label)}>{llm.llm_label}</span>{" "}
                            <span className="sr-pill">置信度 {llm.confidence}</span>
                            <div className="sr-muted-note" style={{ maxWidth: 280 }}>
                              {llm.reason.split(/(\bK\d+\b)/g).map((part, idx) => {
                                const hit = llm.rag_refs?.find((r) => r.ref === part);
                                if (!hit) return <span key={idx}>{part}</span>;
                                return (
                                  <button
                                    key={idx}
                                    type="button"
                                    className="ev-ref-chip ev-ref-chip--kb"
                                    aria-expanded={activeRag?.ref === part}
                                    onClick={() => setActiveRag(hit)}
                                  >
                                    《{hit.title}》
                                  </button>
                                );
                              })}
                            </div>
                          </div>
                        ) : (
                          <span className="sr-muted-note">点击右侧触发 RAG 识别</span>
                        )}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="sr-clear-filter"
                          disabled={llmBusyId !== null}
                          onClick={() => void runLlmClassify(row.student_id)}
                        >
                          {llmBusyId === row.student_id && <span className="btn-spinner" aria-hidden="true" />}
                          {llmBusyId === row.student_id ? "RAG 识别中…" : llm ? "重新识别" : "大模型 RAG 识别"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
