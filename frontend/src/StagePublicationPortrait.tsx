import { useState } from "react";

export type PublicationRecord = {
  id: number;
  version: number;
  is_current: boolean;
  mode: string;
  caliber: string;
  rule_version: string;
  total: number | null;
  research_weighted_total: number | null;
  published_by: string;
  published_at: string;
  correction_reason: string;
  corrected_by: string;
  corrected_at: string;
  diff_summary: {
    before_total?: number | null;
    after_total?: number | null;
    before_research_weighted_total?: number | null;
    after_research_weighted_total?: number | null;
  };
};

export type StagePublicationBlock = {
  publication_caliber: string;
  publication_missing_rules: string[];
  publication_can_publish_formal: boolean;
  publication_current: PublicationRecord | null;
  publication_history: PublicationRecord[];
};

export function StagePublicationPortrait({
  portrait,
  studentId,
  csrf,
  onPublished,
}: {
  portrait: StagePublicationBlock;
  studentId: number;
  csrf: string;
  onPublished: (next: StagePublicationBlock) => void;
}) {
  const [reason, setReason] = useState("");
  const [progressScore, setProgressScore] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const current = portrait.publication_current;

  async function submitPublish(mode: "formal" | "simulation") {
    setBusy(true);
    setMessage("");
    try {
      const payload: Record<string, unknown> = { mode, reason };
      if (progressScore.trim() !== "") {
        payload.corrected_progress_score = Number(progressScore);
      }
      const response = await fetch(`/api/students/${studentId}/stage-evaluation/publications`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "x-csrf-token": csrf,
        },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!response.ok) {
        const detail: unknown = data.detail;
        const error = Array.isArray(detail)
          ? detail.map((entry) => typeof entry?.msg === "string" ? entry.msg : "").filter(Boolean).join("；")
          : typeof detail === "string" ? detail : "";
        setMessage(error || "发布失败");
        return;
      }
      onPublished(data);
      setReason("");
      setProgressScore("");
      setMessage(current ? "已发布修订版并保留历史版本" : "已发布模拟口径评价");
    } catch {
      setMessage("发布请求失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="portrait-section-card" aria-label="评价发布与更正">
      <h4>评价发布与更正 · {portrait.publication_caliber}</h4>
      {!portrait.publication_can_publish_formal ? (
        <p>
          正式发布校验：缺少已批准的正式规则版本（{portrait.publication_missing_rules.join("、")}），当前仅可模拟试算。
        </p>
      ) : null}
      {current ? (
        <p>
          当前有效版本：v{current.version}（{current.caliber}）· 发布人 {current.published_by} · {current.published_at}
        </p>
      ) : (
        <p>当前尚未发布有效版本（仅试算）</p>
      )}
      {csrf ? (
        <div className="evaluation-actions">
          <button type="button" disabled={busy} onClick={() => void submitPublish("formal")}>
            正式发布
          </button>
          <button type="button" disabled={busy} onClick={() => void submitPublish("simulation")}>
            {current ? "发布修订版（模拟口径）" : "模拟发布（模拟口径）"}
          </button>
          {current ? (
            <>
              <input
                aria-label="更正原因"
                placeholder="填写更正原因"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
              <input
                aria-label="修正培养进展分"
                placeholder="可选：修正培养进展分"
                value={progressScore}
                onChange={(e) => setProgressScore(e.target.value)}
              />
            </>
          ) : null}
        </div>
      ) : null}
      {message ? <p role="status">{message}</p> : null}
      {portrait.publication_history.length > 0 ? (
        <div className="evaluation-table">
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  {["版本", "状态", "口径", "阶段总分", "更正原因", "更正人/时间", "前后差异"].map((label) => (
                    <th key={label}>{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {portrait.publication_history.map((item) => (
                  <tr key={item.id}>
                    <td>v{item.version}</td>
                    <td>{item.is_current ? "当前有效" : "历史原版"}</td>
                    <td>{item.caliber}</td>
                    <td>{item.total ?? "暂缓"}</td>
                    <td>{item.correction_reason || "—"}</td>
                    <td>{item.corrected_by ? `${item.corrected_by} · ${item.corrected_at}` : "—"}</td>
                    <td>
                      {item.diff_summary && item.diff_summary.before_total !== undefined
                        ? `${item.diff_summary.before_total ?? "—"} → ${item.diff_summary.after_total ?? "—"}`
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </section>
  );
}
