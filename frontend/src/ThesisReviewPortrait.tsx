export type ThesisEvidence = {
  page: number;
  section: string;
  quote: string;
};

export type ThesisItem = {
  key: string;
  name: string;
  weight: number;
  score: number | null;
  comment: string;
  status: string;
  reason: string;
  evidence: ThesisEvidence | null;
};

export type ThesisPaper = {
  version_id: number;
  version: number;
  title: string;
  status: string;
  year: string;
  page_count: number | null;
};

export type ThesisPortraitBlock = {
  thesis_status: string;
  thesis_score: number | null;
  thesis_weight: number;
  thesis_version: string | null;
  thesis_source: string | null;
  thesis_model: string | null;
  thesis_summary: string;
  thesis_items: ThesisItem[];
  thesis_paper: ThesisPaper | null;
  thesis_restricted: boolean;
  thesis_review_id: number | null;
  thesis_expert_notice: string;
};

function ThesisItemsTable({ items }: { items: ThesisItem[] }) {
  return (
    <div className="evaluation-table">
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {["评阅维度", "得分", "权重", "核验状态", "评语", "原文位置依据"].map((label) => (
                <th key={label}>{label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.key}>
                <td>{item.name}</td>
                <td>{item.score ?? "待核"}</td>
                <td>{item.weight}%</td>
                <td>{item.status}</td>
                <td>{item.comment}</td>
                <td>
                  {item.evidence ? (
                    <>
                      第 {item.evidence.page} 页
                      {item.evidence.section ? ` · ${item.evidence.section}` : ""}
                      <div>原文摘录：“{item.evidence.quote}”</div>
                    </>
                  ) : (
                    item.reason || "原因待核"
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function ThesisReviewPortrait({ portrait }: { portrait: ThesisPortraitBlock }) {
  return (
    <div className="portrait-section-card" aria-label="学位论文评阅">
      <h4>学位论文评阅 · 模拟口径</h4>
      <p>{portrait.thesis_expert_notice}</p>
      {portrait.thesis_status === "本阶段不适用" ? (
        <>
          <p>
            学位论文评阅状态：<strong>本阶段不适用</strong>（权重 {portrait.thesis_weight}%）
          </p>
          <p>{portrait.thesis_summary}</p>
        </>
      ) : portrait.thesis_restricted ? (
        <>
          <p>
            学位论文评阅状态：<strong>{portrait.thesis_status}</strong>
          </p>
          <p>{portrait.thesis_summary}</p>
        </>
      ) : portrait.thesis_status === "已计分" ? (
        <>
          <p>
            评阅状态：<strong>已计分</strong> · 评阅得分 <strong>{portrait.thesis_score}</strong>
            （权重 {portrait.thesis_weight}%） · 标准版本 {portrait.thesis_version}
          </p>
          {portrait.thesis_source ? <p>评分来源：{portrait.thesis_source}</p> : null}
          {portrait.thesis_paper ? (
            <p>
              评阅论文：{portrait.thesis_paper.title}（第 {portrait.thesis_paper.version} 版
              {portrait.thesis_paper.page_count ? ` · 共 ${portrait.thesis_paper.page_count} 页` : ""}）
            </p>
          ) : null}
          <p>综合评语：{portrait.thesis_summary}</p>
          {portrait.thesis_items.length > 0 ? <ThesisItemsTable items={portrait.thesis_items} /> : null}
        </>
      ) : (
        <>
          <p>
            评阅状态：<strong>必需材料待补</strong>（权重 {portrait.thesis_weight}% · 暂缓阶段总分）
          </p>
          {portrait.thesis_source ? <p>评分来源：{portrait.thesis_source}</p> : null}
          {portrait.thesis_paper ? (
            <p>
              关联论文：{portrait.thesis_paper.title}（第 {portrait.thesis_paper.version} 版 · 解析状态{" "}
              {portrait.thesis_paper.status}）
            </p>
          ) : null}
          <p>{portrait.thesis_summary}</p>
          {portrait.thesis_items.length > 0 ? <ThesisItemsTable items={portrait.thesis_items} /> : null}
        </>
      )}
    </div>
  );
}
