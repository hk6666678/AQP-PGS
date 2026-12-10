import { useState } from "react";
import { ALGORITHMS, LABELS, algorithmName, trainingTime, type Algorithm, type TrainResult } from "./triclassTypes";
import { ReliabilityDiagram } from "./TriclassReliabilityDiagram";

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
  const maxEpoch = losses.at(-1)?.epoch ?? 1;

  return <>
    <div className="sr-two-col">
      <form className="sr-card" onSubmit={event => { event.preventDefault(); onTrain(algorithm, ratio, seed); }}>
        <fieldset className="triclass-train-config" disabled={busy}>
          <legend>训练配置</legend>
          <div className="triclass-algorithms">
          {(Object.keys(ALGORITHMS) as Algorithm[]).map(key => <label className="sr-pill" key={key}>
            <input type="radio" name="triclass-algorithm" checked={algorithm === key} onChange={() => setAlgorithm(key)} />
            {ALGORITHMS[key]}
          </label>)}
          </div>
          <label className="tq-field">
            <span>训练集比例（{Math.round(ratio * 100)}%）</span>
            <input type="range" min={0.5} max={0.85} step={0.05} value={ratio} onChange={e => setRatio(Number(e.target.value))} />
          </label>
          {result && <p className="hint">预计训练 {Math.round(result.sample_size * ratio)} 人，测试 {result.sample_size - Math.round(result.sample_size * ratio)} 人</p>}
          <label className="tq-field">
            <span>随机种子</span>
            <input required type="number" min={1} max={9999} value={seed || ""} onChange={e => setSeed(Number(e.target.value))} />
          </label>
          <button type="submit">{busy ? "正在计算…" : "训练并保存模型版本"}</button>
        </fieldset>
      </form>
      <section className="sr-card">
        <h4>五维输入与标签口径</h4>
        <dl>
          <dt>导师组实力</dt><dd>来自导师与课题组平台条件评价，缺失时取 75 分。</dd>
          <dt>课程均分</dt><dd>来自课程成绩记录，缺失时取培养进展分。</dd>
          <dt>培养进展分</dt><dd>来自课程与培养节点的阶段评价，缺失时取 75 分。</dd>
          <dt>科研成果分</dt><dd>来自计入阶段评价的科研成果，缺失时取 70 分。</dd>
          <dt>学位论文分</dt><dd>来自对应阶段的论文质量评价，缺失时取培养进展分。</dd>
        </dl>
        <p className="hint">预警、一般和拔尖标签依据当前评价参数与阶段规则生成。</p>
      </section>
    </div>
    {result && <>
      <div className="sr-two-col">
        <section className="sr-card">
          <h4>训练过程与参数</h4>
          {!!losses.length && <>
            <svg viewBox="0 0 320 120" width="320" style={{ maxWidth: "100%" }} role="img" aria-label="训练损失下降曲线">
              <path d="M20 10 V105 H310" stroke="currentColor" fill="none" />
              <polyline fill="none" stroke="#0f766e" strokeWidth="2" points={losses.map(p => (20 + 290 * p.epoch / maxEpoch) + "," + (105 - 95 * p.loss / maxLoss)).join(" ")} />
            </svg>
            <p className="hint">第 {maxEpoch} 轮损失 {losses.at(-1)?.loss.toFixed(4)}</p>
          </>}
          {training?.weights_matrix && <div className="table-wrap"><table>
            <thead><tr><th>特征权重系数</th>{LABELS.map(label => <th key={label}>{label}</th>)}</tr></thead>
            <tbody>{training.weights_matrix.map(row => <tr key={row.feature}>
              <th>{row.label}</th>{LABELS.map(label => <td key={label} className={Number(row[label]) >= 0 ? "cm-diag" : "cm-off"}>{Number(row[label]).toFixed(3)}</td>)}
            </tr>)}</tbody>
          </table></div>}
          {training?.rules && <ul>{training.rules.map(rule => <li key={rule}>{rule}</li>)}</ul>}
          {!!result.feature_importance?.length && <h4>特征重要性排序</h4>}
          {result.feature_importance?.map(item => <div className="cw-imp-row" key={item.key}>
            <span className="cw-imp-label">{item.label}</span>
            <span className="cw-imp-track"><span className="cw-imp-fill" style={{width: item.importance * 100 + "%"}} /></span>
            <span>{Math.round(item.importance * 100)}%</span>
          </div>)}
        </section>
        <section className="sr-card">
          <h4>训练后校准速览</h4>
          <p>测试集准确率 <strong>{(result.metrics.accuracy * 100).toFixed(1)}%</strong></p>
          <p>Brier {result.calibration?.brier_score ?? "—"} · ECE {result.calibration?.ece ?? "—"}</p>
          <ReliabilityDiagram bins={result.calibration?.bins ?? []} />
          <button type="button" onClick={onValidate}>进入验证测试</button>{" "}
          <button type="button" className="secondary" onClick={onAnalyze}>进入使用分析</button>
        </section>
      </div>
      <p className="hint">{result.governance_notice}</p>
    </>}
    <section className="sr-card">
      <h4>已保存模型版本</h4>
      {history.length ? <div className="table-wrap"><table>
        <thead><tr><th>版本</th><th>算法</th><th>训练比例</th><th>样本</th><th>准确率</th><th>Brier</th><th>参数版本</th><th>训练时间</th><th>状态</th></tr></thead>
        <tbody>{history.map(run => <tr key={run.model_id}>
          <th>v{run.version}</th><td>{algorithmName(run.algorithm)}</td><td>{Math.round((run.train_ratio ?? 0) * 100)}%</td><td>{run.sample_size}</td>
          <td>{(run.metrics.accuracy * 100).toFixed(1)}%</td><td>{run.calibration?.brier_score ?? "—"}</td>
          <td>{run.params_version}</td><td>{trainingTime(run.trained_at)}</td>
          <td>{run.model_id === result?.model_id ? "当前生效" : <button type="button" className="secondary" disabled={busy} onClick={() => run.model_id && onActivate(run.model_id)}>切换为生效模型</button>}</td>
        </tr>)}</tbody>
      </table></div> : <p className="hint">暂无已保存模型版本。</p>}
    </section>
  </>;
}

