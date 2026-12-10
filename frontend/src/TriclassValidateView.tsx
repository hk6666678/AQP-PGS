import { LABELS, temporalStatus, trainingTime, type TrainResult } from "./triclassTypes";
import { ReliabilityDiagram } from "./TriclassReliabilityDiagram";

function downloadResearchValidationMarkdown(result: TrainResult) {
  const lines: string[] = [
    "# AQP-PGS 三分类模型科研验证与校准报告（TRIPOD+AI 透明评估）",
    "",
    `- **模型版本**：${result.version ? "v" + result.version : "预览试算"}`,
    `- **训练时间**：${trainingTime(result.trained_at)}`,
    `- **评价参数版本**：${result.params_version ?? "—"}`,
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
    "## 2. 3×3 混淆矩阵（测试集）",
    "| 真实 / 预测 | " + LABELS.join(" | ") + " |",
    "| --- | ---: | ---: | ---: |",
    ...result.metrics.confusion_matrix.map((row, index) => "| " + LABELS[index] + " | " + row.join(" | ") + " |"),
    "",
    "## 3. 概率校准分箱表（Reliability Bins）",
    "| 置信度区间 | 样本数 | 平均置信度 | 实测准确率 |",
    "| --- | ---: | ---: | ---: |",
    ...(result.calibration?.bins ?? []).map(
      (b) => `| ${b.range} | ${b.count} | ${b.avg_confidence} | ${b.empirical_accuracy} |`,
    ),
    "",
    "## 4. 跨届时间外验证（Out-of-Time Validation）",
    result.temporal_validation?.available
      ? `- 训练集年级：${result.temporal_validation.train_grades?.join(" / ")}（${result.temporal_validation.train_size} 人）\n- 验证集年级：${result.temporal_validation.test_grade}（${result.temporal_validation.test_size} 人）\n- 时间外准确率：${Math.round((result.temporal_validation.metrics?.accuracy ?? 0) * 100)}% · Brier：${result.temporal_validation.calibration?.brier_score ?? "—"}`
      : `- 暂不可用：${temporalStatus(result)}`,
    "",
    "## 5. 按导师课题组验证",
    "| 导师组 | 样本数 | 准确率 | Brier Score | ECE |",
    "| --- | ---: | ---: | ---: | ---: |",
    ...(result.group_cross_validation ?? result.group_validation ?? []).map(
      (g) => `| ${g.group_name} | ${g.support} | ${g.accuracy == null ? "—" : Math.round(g.accuracy * 100) + "%"} | ${g.brier_score ?? "—"} | ${g.ece ?? "—"} |`,
    ),
    "",
    "## 6. 特征重要性排序",
    "| 特征 | 权重占比 |",
    "| --- | ---: |",
    ...(result.feature_importance ?? []).map((f) => `| ${f.label} | ${Math.round(f.importance * 100)}% |`),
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

export function TriclassValidateView({ result, onAnalyze }: { result: TrainResult; onAnalyze: () => void }) {
  return <>
    <h4>当前评估模型 {result.version ? "v" + result.version : "预览试算"}</h4>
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
                      title={LABELS[ri] + " → " + LABELS[ci] + "：" + val + " 人"}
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
        <h4>各类别验证指标</h4>
        <div className="table-wrap"><table>
          <thead><tr><th>类别</th><th>Support</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead>
          <tbody>{result.metrics.per_class.map(m => <tr key={m.label}>
            <th>{m.label}</th><td>{m.support}</td><td>{m.precision}</td><td>{m.recall}</td><td>{m.f1}</td>
          </tr>)}</tbody>
        </table></div>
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
                <strong>{result.temporal_validation.calibration?.brier_score ?? "—"}</strong> · ECE <strong>{result.temporal_validation.calibration?.ece ?? "—"}</strong>
              </li>
            ) : (
              <li>跨届时间外验证：{temporalStatus(result)}</li>
            )}
          </ul>
          <ReliabilityDiagram bins={result.calibration?.bins ?? []} />
          {!!result.calibration?.bins.length && <div className="table-wrap"><table>
            <thead><tr><th>区间</th><th>样本</th><th>平均置信度</th><th>实测准确率</th><th>偏差</th></tr></thead>
            <tbody>{result.calibration.bins.map(bin => <tr key={bin.range}>
              <td>{bin.range}</td><td>{bin.count}</td><td>{bin.avg_confidence}</td>
              <td>{bin.empirical_accuracy}</td><td>{Math.abs(bin.empirical_accuracy - bin.avg_confidence).toFixed(3)}</td>
            </tr>)}</tbody>
          </table></div>}
        </div>
        <div>
          <strong>按导师课题组分组验证</strong>
          <p className="hint">{result.group_cross_validation != null ? "逐组留出整组学生，使用其余学生重新训练。请结合各组样本数解读差异。" : "此版本展示原测试集的分组表现。重新训练可查看留组交叉验证。"}</p>
          <div className="table-wrap" style={{ marginTop: 6 }}>
            <table>
              <thead>
                <tr>
                  <th>导师组</th>
                  <th>样本</th>
                  <th>准确率</th>
                  <th>Brier</th><th>ECE</th>
                </tr>
              </thead>
              <tbody>
                {(result.group_cross_validation ?? result.group_validation ?? []).map((g) => (
                  <tr key={g.group_id ?? g.group_name}>
                    <td>{g.group_name}</td>
                    <td>{g.support}</td>
                    <td>{g.accuracy == null ? "—" : Math.round(g.accuracy * 100) + "%"}</td>
                    <td>{g.brier_score ?? "—"}</td><td>{g.ece ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>

    <button type="button" onClick={onAnalyze}>进入阶段 3 · 使用分析</button>
  </>;
}
