import { useState } from "react";
import { CandidatePanel } from "./CandidatePanel";
import { ComparisonPanel } from "./ComparisonPanel";

export function ThesisQuality({ csrf }: { csrf: string }) {
  const [fresh, setFresh] = useState<{ id: number; key: number }>({
    id: 0,
    key: 0,
  });
  return (
    <div className="cockpit-stage-enter">
      <ComparisonPanel
        csrf={csrf}
        onCreated={(id) => {
          setFresh((prev) => ({ id, key: prev.key + 1 }));
        }}
      />
      <section className="card" aria-label="优秀论文候选推荐">
        <h3>优秀论文候选推荐</h3>
        <CandidatePanel csrf={csrf} freshComparison={fresh} />
      </section>
    </div>
  );
}
