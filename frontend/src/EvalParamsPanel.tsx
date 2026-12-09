import { ValidatedForm } from "./ValidatedForm";
import { useEffect, useState } from "react";

const endpoint = "/api/evaluation/params";
const labels: Record<string, string> = {
  mentor_weight: "导师组",
  progress_weight: "课程与进展",
  research_weight: "科研成果",
  thesis_weight: "学位论文",
};

type Weights = Record<string, Record<string, number>>;
type Params = {
  weights: Weights;
  top_threshold: number;
  warning_threshold: number;
};
type Version = Params & { version: number; actor: string | null; created_at: string };
type Settings = Params & { version: number; default_weights: Weights; history: Version[] };
type Draft = {
  weights: Record<string, Record<string, string>>;
  top_threshold: string;
  warning_threshold: string;
};

function draftWeights(weights: Weights): Draft["weights"] {
  return Object.fromEntries(Object.entries(weights).map(([stage, values]) => [
    stage, Object.fromEntries(Object.entries(values).map(([key, value]) => [key, String(value)])),
  ]));
}

function toDraft(settings: Settings): Draft {
  return {
    weights: draftWeights(settings.weights),
    top_threshold: String(settings.top_threshold),
    warning_threshold: String(settings.warning_threshold),
  };
}

export function EvalParamsPanel({ csrf, fetcher }: {
  csrf: string;
  fetcher: <T>(url: string, method?: string, body?: unknown, csrf?: string) => Promise<T>;
}) {
  const [settings, setSettings] = useState<Settings>();
  const [draft, setDraft] = useState<Draft>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let active = true;
    void fetcher<Settings>(endpoint).then(value => {
      if (!active) return;
      setDraft(toDraft(value));
      setSettings(value);
    }).catch(reason => {
      if (active) setError(reason instanceof Error ? reason.message : "加载评价参数失败");
    });
    return () => { active = false; };
  }, [fetcher]);

  if (!settings || !draft) {
    return error ? <p role="alert">{error}</p> : <p role="status">正在加载评价参数…</p>;
  }

  const stages = Object.entries(draft.weights).map(([stage, values]) => {
    const entries = Object.entries(values);
    const total = entries.reduce((sum, [, value]) => sum + Number(value), 0);
    const valid = total === 100 && entries.every(([, value]) =>
      value !== "" && Number.isInteger(Number(value)) && Number(value) >= 0 && Number(value) <= 100);
    return { stage, entries, total, valid };
  });
  const top = Number(draft.top_threshold);
  const warning = Number(draft.warning_threshold);
  const validThresholds = draft.top_threshold !== "" && draft.warning_threshold !== "" &&
    warning >= 0 && warning < top && top <= 100;
  const canSave = validThresholds && stages.every(stage => stage.valid);

  async function save() {
    if (!canSave || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    const body: Params = {
      weights: Object.fromEntries(stages.map(({ stage, entries }) => [
        stage, Object.fromEntries(entries.map(([key, value]) => [key, Number(value)])),
      ])),
      top_threshold: top,
      warning_threshold: warning,
    };
    try {
      const next = await fetcher<Settings>(endpoint, "PUT", body, csrf);
      setDraft(toDraft(next));
      setSettings(next);
      setNotice("已保存，学生个人画像与研究院总体画像已使用新参数。");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "保存评价参数失败");
    } finally {
      setBusy(false);
    }
  }

  return <section className="card eval-params">
    <p>当前生效版本 V{settings.version}</p>
    <ValidatedForm onSubmit={event => { event.preventDefault(); void save(); }}>
      {stages.map(({ stage, entries, total, valid }) => <fieldset key={stage} disabled={busy}>
        <legend>{stage}</legend>
        <div className="form-grid">
          {entries.map(([key, value]) => <label key={key}>
            {labels[key]}（%）
            <input type="number" min={0} max={100} step={1} required value={value}
              onChange={event => {
                const next = event.target.value;
                setDraft(prev => prev && ({
                  ...prev, weights: { ...prev.weights, [stage]: { ...prev.weights[stage], [key]: next } },
                }));
                setNotice("");
              }} />
          </label>)}
        </div>
        <p aria-live="polite" style={{ color: valid ? "#216344" : "#ac2424" }}>
          <progress aria-label={`${stage}权重合计`} max={100} value={Math.min(100, Math.max(0, total))}
            style={{ accentColor: valid ? "#216344" : "#ac2424" }} />
          {" "}合计 {total}%{valid ? " · 校验通过" : ` · 请填写 0–100 的整数${total === 100 ? "" : total < 100 ? `，距 100% 还差 ${100 - total} 个百分点` : `，超出 100% 共 ${total - 100} 个百分点`}`}
        </p>
      </fieldset>)}
      <fieldset disabled={busy}>
        <legend>分档阈值</legend>
        <div className="form-grid">
          {([["top_threshold", "拔尖线 ≥"], ["warning_threshold", "预警线 <"]] as const).map(([key, label]) =>
            <label key={key}>{label}（分）
              <input type="number" min={0} max={100} step="any" required value={draft[key]}
                onChange={event => { setDraft({ ...draft, [key]: event.target.value }); setNotice(""); }} />
            </label>)}
        </div>
        {!validThresholds && <p role="alert">须满足 0 ≤ 预警阈值 &lt; 拔尖阈值 ≤ 100。</p>}
      </fieldset>
      <div className="actions">
        <button type="submit" disabled={!canSave || busy}>{busy ? "正在保存…" : "保存并立即生效"}</button>
        <button type="button" className="secondary" disabled={busy} onClick={() => {
          setDraft({ ...draft, weights: draftWeights(settings.default_weights) });
          setNotice("已填入默认权重，保存后生效。");
          setError("");
        }}>恢复默认权重</button>
      </div>
    </ValidatedForm>
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    <h3>参数变更记录</h3>
    {settings.history.length === 0 ? <p>暂无变更记录。</p> : settings.history.map(entry =>
      <details key={entry.version}>
        <summary>V{entry.version} · {entry.actor ? `${entry.actor} · ${entry.created_at} UTC` : "初始参数"}</summary>
        {Object.entries(entry.weights).map(([stage, weights]) => <p key={stage}>
          {stage} · {Object.entries(weights).map(([key, weight]) => `${labels[key]} ${weight}%`).join(" · ")}
        </p>)}
        <p>拔尖线 ≥ {entry.top_threshold} 分 · 预警线 &lt; {entry.warning_threshold} 分</p>
      </details>)}
  </section>;
}
