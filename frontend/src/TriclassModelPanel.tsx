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

  async function runTrain(algo = algorithm, ratio = trainRatio) {
    setBusy(true);
    setError("");
    try {
      const res = await fetch("/api/triclass/train", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ algorithm: algo, train_ratio: ratio, seed: 42 }),
      });
      const data = await res.json();
      if (!res.ok) throw Error(typeof data.detail === "string" ? data.detail : "训练失败");
      setResult(data as TrainResult);
    } catch (err) {
      setError(err instanceof Error ? err.message : "训练失败");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void runTrain("softmax_logistic", 0.7);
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
    setLlmBusyId(studentId);
    setError("");
    try {
      const res = await fetch(`/api/triclass/llm-classify/${studentId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ custom_prompt: customPrompt }),
      });
      const data = await res.json();
      if (!res.ok) throw Error(typeof data.detail === "string" ? data.detail : "大模型识别失败");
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
            <h4>科研验证与校准报告（TRIPOD+AI 透明评估）</h4>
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
                    <li>跨届时间外验证：{result.temporal_validation?.reason || "暂不可用"}</li>
                  )}
                </ul>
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
                          disabled={llmBusyId === row.student_id}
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
