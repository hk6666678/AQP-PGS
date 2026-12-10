import { useEffect, useState, type KeyboardEvent } from "react";
import { responseError } from "./api";
import { TriclassTrainView } from "./TriclassTrainView";
import { TriclassUseAnalysisView } from "./TriclassUseAnalysisView";
import { TriclassValidateView } from "./TriclassValidateView";
import { algorithmName, trainingTime, type Algorithm, type LlmResult, type PredictionRow, type TrainResult } from "./triclassTypes";

const STAGES = ["train", "validate", "analyze"] as const;
type Stage = typeof STAGES[number];
const STAGE_LABELS = { train: "① 模型训练", validate: "② 验证测试", analyze: "③ 使用分析" };

const STAGE_DESCRIPTIONS = {
  train: "选算法、切分样本并固化版本",
  validate: "混淆矩阵、校准图与跨届/留组检验",
  analyze: "全院预测、单生归因与三方复核",
};

function hashStage(): Stage {
  const stage = window.location.hash.split("/").at(-1);
  return STAGES.find(key => key === stage) ?? "train";
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch("/api/triclass/" + path, init);
  if (!response.ok) throw await responseError(response, "三分类请求失败");
  return response.json();
}

export function TriclassModelPanel({ csrf, onOpenPortrait }: { csrf: string; onOpenPortrait?: (id: number) => void }) {
  const [stage, setStage] = useState(hashStage);
  const [result, setResult] = useState<TrainResult | null>(null);
  const [history, setHistory] = useState<TrainResult[]>([]);
  const [rows, setRows] = useState<PredictionRow[]>([]);
  const [llm, setLlm] = useState<Record<number, LlmResult>>({});
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  async function train(algorithm: Algorithm, ratio: number, seed: number, persist: boolean) {
    const data = await request<TrainResult>("train", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: JSON.stringify({ algorithm, train_ratio: ratio, seed, persist }),
    });
    if (!data.calibration || typeof data.temporal_validation?.available !== "boolean"
      || !Array.isArray(data.group_validation) || !data.governance_notice) {
      throw Error("训练接口缺少验证字段，无法展示或导出完整报告。");
    }
    return data;
  }

  async function applyModel(model: TrainResult) {
    const predictions = model.model_id
      ? (await request<{ predictions: PredictionRow[] }>("predict?model_id=" + model.model_id)).predictions
      : model.predictions ?? [];
    setRows(predictions);
    setResult(model);
  }

  async function refresh() {
    const [{ model }, versions] = await Promise.all([
      request<{ model: TrainResult | null }>("models/latest"),
      request<{ items: TrainResult[] }>("models"),
    ]);
    setHistory(versions.items);
    await applyModel(model ?? await train("softmax_logistic", 0.7, 42, false));
  }

  async function perform(operation: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await operation();
    } catch (err) {
      setError(err instanceof Error ? err.message : "三分类请求失败");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void perform(async () => {
      const [model, llmResults] = await Promise.allSettled([refresh(), request<{ items: Record<number, LlmResult> }>("llm-results")]);
      if (llmResults.status === "fulfilled") setLlm(llmResults.value.items ?? {});
      if (model.status === "rejected") throw model.reason;
      if (llmResults.status === "rejected") throw llmResults.reason;
    });
    function onHashChange() { setStage(hashStage()); }
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, [csrf]);

  function updateLlmResult(review: LlmResult) {
    setLlm(previous => ({ ...previous, [review.student_id]: review }));
    setRows(previous => previous.map(row => row.student_id === review.student_id ? { ...row, llm_result: review } : row));
  }

  function open(next: Stage) {
    setStage(next);
    window.location.hash = "/triclass/" + next;
  }

  function onTabKey(event: KeyboardEvent<HTMLButtonElement>, key: Stage) {
    const index = STAGES.indexOf(key);
    const next = { ArrowLeft: STAGES[(index + 2) % 3], ArrowRight: STAGES[(index + 1) % 3], Home: STAGES[0], End: STAGES[2] }[event.key];
    if (next) {
      event.preventDefault();
      open(next);
      document.getElementById("triclass-tab-" + next)?.focus();
    }
  }

  return <section className="card cockpit-stage-enter triclass-workbench" aria-label="三分类自训练小模型与大模型RAG三方比对">
    <header className="triclass-header">
      <div>
        <h3>三分类模型与三方比对</h3>
        <p>五维特征建模 → 校准与外推体检 → 全院预测与三方分歧复核</p>
      </div>
      {result?.persisted ? <div className="triclass-status is-active">
        <strong>当前生效模型 v{result.version} · {algorithmName(result.algorithm)}</strong>
        <span>训练 {result.train_size} / 测试 {result.test_size} · {trainingTime(result.trained_at)} · 已持久化</span>
      </div> : result && <div className="triclass-status">
        <strong>默认预览试算</strong><span>训练并保存后可在全系统复用</span>
      </div>}
    </header>
    {result?.params_stale && <p role="status" className="triclass-stale">评价参数已变更，当前模型已过期，建议重新训练。</p>}
    <div className="triclass-tabs" role="tablist" aria-label="三分类模型三阶段">
      {STAGES.map((key, index) => <button type="button" key={key} id={"triclass-tab-" + key} role="tab"
        aria-label={STAGE_LABELS[key]} aria-selected={stage === key} tabIndex={stage === key ? 0 : -1} aria-controls="triclass-stage"
        onClick={() => open(key)} onKeyDown={event => onTabKey(event, key)}>
        <span className="triclass-step" aria-hidden="true">0{index + 1}</span>
        <span><strong>{STAGE_LABELS[key].slice(2)}</strong><small>{STAGE_DESCRIPTIONS[key]}</small></span>
      </button>)}
    </div>
    {error && <p role="alert" className="error">{error}</p>}
    {busy && !result && <p role="status">正在加载模型与验证数据…</p>}
    <div role="tabpanel" id="triclass-stage" aria-labelledby={"triclass-tab-" + stage}>
      {stage === "train" && <TriclassTrainView result={result} history={history} busy={busy}
        onTrain={(algorithm, ratio, seed) => void perform(async () => {
          await train(algorithm, ratio, seed, true);
          await refresh();
        })}
        onActivate={id => void perform(async () => {
          await request("models/" + id + "/activate", { method: "POST", headers: { "X-CSRF-Token": csrf } });
          await refresh();
        })}
        onValidate={() => open("validate")} onAnalyze={() => open("analyze")} />}
      {stage === "validate" && result && <TriclassValidateView result={result} onAnalyze={() => open("analyze")} />}
      {stage === "analyze" && result && <TriclassUseAnalysisView key={result.model_id ?? "preview"} csrf={csrf} result={result} rows={rows} previewLlm={llm} onLlmResult={updateLlmResult} onOpenPortrait={onOpenPortrait} />}
    </div>
  </section>;
}
