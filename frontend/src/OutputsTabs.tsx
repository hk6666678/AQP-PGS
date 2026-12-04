import { useState } from "react";
import { ResearchOutputs } from "./ResearchOutputs";
const CATEGORIES: [string, string][] = [
  ["research_outputs", "科研论文"],
  ["patents", "专利"],
  ["awards", "获奖项目"],
  ["conferences", "会议"],
];
export function OutputsTabs({ csrf }: { csrf: string }) {
  const [category, setCategory] = useState("research_outputs");
  return (
    <>
      <div className="outputs-tabs" role="tablist" aria-label="成果类别">
        {CATEGORIES.map(([key, label]) => (
          <button
            key={key}
            role="tab"
            aria-selected={category === key}
            className={category === key ? "active" : ""}
            onClick={() => setCategory(key)}
          >
            {label}
          </button>
        ))}
      </div>
      <Results key={category} category={category} csrf={csrf} />
    </>
  );
}

function Results({ category, csrf }: { category: string; csrf: string }) {
  const [voided, setVoided] = useState(false);
  const [search, setSearch] = useState("");
  const filters = new URLSearchParams({ category, voided: String(voided), q: search.trim() });
  return <>
    <a className="diagnosis-export-btn" href={`/api/research-outputs/export.xlsx?${filters}`} download>导出 Excel</a>
    <ResearchOutputs category={category} csrf={csrf} voided={voided} setVoided={setVoided}
      search={search} setSearch={setSearch} />
  </>;
}
