import { useId, useState } from "react";
import { ALGORITHMS, LABELS, badgeTone, algorithmName, trainingTime, type Algorithm, type TrainResult } from "./triclassTypes";
import { ReliabilityDiagram } from "./TriclassReliabilityDiagram";

const ALGORITHM_NOTES: Record<Algorithm, string> = {
  softmax_logistic: "线性加权，便于解释每项特征，推荐默认",
  decision_tree: "逐条判断规则，命中路径直观",
  mlp: "学习非线性关系，捕捉特征协同",
};

const FEATURES = [
  ["导师组实力", "导师与课题组平台条件，缺失取 75 分"],
  ["课程均分", "课程成绩记录，缺失取培养进展分"],
  ["培养进展分", "课程与培养节点评价，缺失取 75 分"],
  ["科研成果分", "计入阶段评价的科研成果，缺失取 70 分"],
  ["学位论文分", "对应阶段论文质量，缺失取培养进展分"],
];

type Props = {
  result: TrainResult | null;
  history: TrainResult[];
  busy: boolean;
  onTrain: (algorithm: Algorithm, ratio: number, seed: number) => void;
  onActivate: (id: number) => void;
  onValidate: () => void;
  onAnalyze: () => void;
};

export function TriclassTrainView({ result, history, busy, onTrain, onActivate, onValidate, onAnalyze }: Props) {
  const [algorithm, setAlgorithm] = useState<Algorithm>("softmax_logistic");
  const [ratio, setRatio] = useState(0.7);
  const [seed, setSeed] = useState(42);
  const training = result?.training_summary;
  const losses = training?.loss_history ?? [];
  const maxLoss = Math.max(...losses.map(point => point.loss), 0.01);
  const firstLoss = losses[0];
  const lastLoss = losses.at(-1);
  const maxEpoch = lastLoss?.epoch || 1;
  const lossFill = useId();
  const lossX = (epoch: number) => 49 + 321 * epoch / maxEpoch;
  const lossY = (loss: number) => 144 - 112 * loss / maxLoss;
  const points = losses.map(p => lossX(p.epoch) + "," + lossY(p.loss)).join(" ");
  const percent = Math.round(ratio * 100);
  const sampleSize = result?.sample_size ?? 0;
  const estimate = sampleSize * ratio;
  // Match Python's round at exact half-integer boundaries.
  const rounded = estimate % 1 === 0.5 ? 2 * Math.round((estimate - 0.5) / 2) : Math.round(estimate);
  const trainSize = result ? Math.max(4, Math.min(sampleSize - 2, rounded)) : 0;

  return <>
    <div className="sr-two-col triclass-train-grid">
      <form className="sr-card" onSubmit={event => { event.preventDefault(); onTrain(algorithm, ratio, seed); }}>
        <fieldset className="triclass-train-config" disabled={busy}>
          <legend>训练配置</legend>
          <div className="triclass-algorithms">
            {(Object.keys(ALGORITHMS) as Algorithm[]).map(key => <label key={key}>
              <input type="radio" name="triclass-algorithm" aria-label={ALGORITHMS[key]} checked={algorithm === key} onChange={() => setAlgorithm(key)} />
              <strong>{ALGORITHMS[key]}</strong>
              <small>{ALGORITHM_NOTES[key]}</small>
            </label>)}
          </div>
          <label className="tq-field">
            <span>训练集比例（{percent}%）</span>
            <input type="range" min={0.5} max={0.85} step={0.05} value={ratio} onChange={e => setRatio(Number(e.target.value))} />
          </label>
          <div className="triclass-split-track" aria-hidden="true">
            <span style={{ width: percent + "%" }} /><span />
          </div>
          <div className="triclass-split-labels">
            <span>训练 {percent}%{result && " · " + trainSize + " 人"}</span>
            <span>测试 {100 - percent}%{result && " · " + (sampleSize - trainSize) + " 人"}</span>
          </div>
          <div className="triclass-seed">
            <label className="tq-field">
              <span>随机种子</span>
              <input required type="number" min={1} max={9999} value={seed || ""} onChange={e => setSeed(Number(e.target.value))} />
            </label>
            <small>固定随机种子可复现同一份样本划分。</small>
          </div>
          <button type="submit">{busy ? "正在计算…" : "训练并保存模型版本"}</button>
        </fieldset>
      </form>
      <section className="sr-card">
        <h4>五维输入与标签口径</h4>
        <ul className="triclass-features">
          {FEATURES.map(([label, description], index) => <li key={label}>
            <span>F{index + 1}</span><div><strong>{label}</strong><small>{description}</small></div>
          </li>)}
        </ul>
        <div className="triclass-labels">{LABELS.map(label => <span className={badgeTone(label)} key={label}>{label}</span>)}</div>
        <p className="hint">标签依据当前评价参数与阶段规则生成。</p>
      </section>
    </div>
    {result && <>
      <div className="sr-two-col">
        <section className="sr-card">
          <h4>训练过程与参数</h4>
          {firstLoss && lastLoss && <figure className="triclass-loss">
            <figcaption>训练损失<span className="triclass-chip">收敛状态 · {lastLoss.loss < firstLoss.loss ? "损失下降" : "终点未下降"}</span></figcaption>
            <svg viewBox="0 0 400 184" role="img" aria-label="训练损失下降曲线">
              <defs><linearGradient id={lossFill} x2="0" y2="100%">
                <stop stopColor="#0f766e" stopOpacity=".18" /><stop offset="100%" stopColor="#0f766e" stopOpacity=".02" />
              </linearGradient></defs>
              {[0, 0.5, 1].map(tick => <g key={tick}>
                <line className="triclass-gridline" x1="49" x2="370" y1={lossY(tick * maxLoss)} y2={lossY(tick * maxLoss)} />
                <text x="43" y={lossY(tick * maxLoss) + 4} textAnchor="end">{(tick * maxLoss).toFixed(2)}</text>
              </g>)}
              <path d="M49 32 V144 H370" className="triclass-axis" />
              <polygon points={lossX(firstLoss.epoch) + ",144 " + points + " " + lossX(lastLoss.epoch) + ",144"} fill={"url(#" + lossFill + ")"} />
              <polyline className="triclass-chart-line" points={points} />
              {(firstLoss === lastLoss ? [firstLoss] : [firstLoss, lastLoss]).map((point, index) => <g key={point.epoch}>
                <circle className="triclass-chart-dot" cx={lossX(point.epoch)} cy={lossY(point.loss)} r="4" />
                <text x={lossX(point.epoch) + (index ? -7 : 9)} y={lossY(point.loss) + (index ? -8 : 13)} textAnchor={index ? "end" : "start"}>{point.loss.toFixed(4)}</text>
              </g>)}
              <text x="49" y="19">Loss</text><text x="49" y="159" textAnchor="middle">0</text>
              <text x="370" y="159" textAnchor="middle">{maxEpoch}</text><text x="209" y="176" textAnchor="middle">迭代轮次</text>
            </svg>
          </figure>}
          {training?.weights_matrix && <div className="table-wrap"><table className="triclass-weights">
            <thead><tr><th>特征权重系数</th>{LABELS.map(label => <th key={label}>{label}</th>)}</tr></thead>
            <tbody>{training.weights_matrix.map(row => <tr key={row.feature}>
              <th>{row.label}</th>{LABELS.map(label => <td key={label} className={Number(row[label]) > 0 ? "is-positive" : Number(row[label]) < 0 ? "is-negative" : undefined}>{Number(row[label]).toFixed(3)}</td>)}
            </tr>)}</tbody>
          </table></div>}
          {training?.rules && <ul>{training.rules.map(rule => <li key={rule}>{rule}</li>)}</ul>}
          {!!result.feature_importance?.length && <h4 className="triclass-importance-title">特征重要性排序</h4>}
          {result.feature_importance?.map(item => <div className="cw-imp-row" key={item.key}>
            <span className="cw-imp-label">{item.label}</span>
            <span className="cw-imp-track"><span className="cw-imp-fill" style={{width: item.importance * 100 + "%"}} /></span>
            <span>{Math.round(item.importance * 100)}%</span>
          </div>)}
        </section>
        <section className="sr-card triclass-quick-calibration">
          <h4>训练后校准速览</h4>
          <div className="triclass-calibration-overview">
            <div className="triclass-accuracy"><span>测试集准确率</span><strong>{(result.metrics.accuracy * 100).toFixed(1)}%</strong></div>
            <div className="triclass-labels">
              <span className="triclass-chip">Brier <b>{result.calibration?.brier_score ?? "—"}</b></span>
              <span className="triclass-chip">ECE <b>{result.calibration?.ece ?? "—"}</b></span>
            </div>
          </div>
          <ReliabilityDiagram bins={result.calibration?.bins ?? []} />
          <div className="triclass-actions">
            <button type="button" onClick={onValidate}>进入验证测试</button>
            <button type="button" className="secondary" onClick={onAnalyze}>进入使用分析</button>
          </div>
        </section>
      </div>
      <p className="hint">{result.governance_notice}</p>
    </>}
    <section className="sr-card">
      <h4>已保存模型版本</h4>
      {history.length ? <div className="table-wrap"><table className="triclass-versions">
        <thead><tr><th>版本</th><th>算法</th><th>训练比例</th><th>样本</th><th>准确率</th><th>Brier</th><th>参数版本</th><th>训练时间</th><th>状态</th></tr></thead>
        <tbody>{history.map(run => <tr key={run.model_id} className={run.model_id === result?.model_id ? "is-current" : undefined}>
          <th scope="row">v{run.version}</th><td>{algorithmName(run.algorithm)}</td><td>{Math.round((run.train_ratio ?? 0) * 100)}%</td><td>{run.sample_size}</td>
          <td>{(run.metrics.accuracy * 100).toFixed(1)}%</td><td>{run.calibration?.brier_score ?? "—"}</td>
          <td>{run.params_version}</td><td>{trainingTime(run.trained_at)}</td>
          <td>{run.model_id === result?.model_id ? <span className="sr-badge sr-badge--ok">当前生效</span> : <button type="button" className="secondary" disabled={busy} onClick={() => run.model_id && onActivate(run.model_id)}>切换为生效模型</button>}</td>
        </tr>)}</tbody>
      </table></div> : <p className="hint">暂无已保存模型版本。</p>}
    </section>
  </>;
}

