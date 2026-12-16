import { apiErrorMessage } from "./api";
import { ValidatedForm } from "./ValidatedForm";
import { AgentEvidence } from "./AgentEvidence";
import { CultivationOverview, type EvidenceTarget } from "./CultivationOverview";
import { useEffect, useRef, useState } from "react";

type AgentAction = {
  kind: "open_portrait" | "open_group_profile" | "open_page";
  label: string;
  student_id?: number;
  group_id?: number | null;
  page?: string;
};

type ModelStatus = { available: boolean; message: string };
type AlertFacts = { filters?: {student_id:number}; evidence_actions?: (Omit<EvidenceTarget,"student"> & {label:string})[] };
type PlanScope = { tool: string; college?: string; major?: string };
type Turn = {
  request?: {question:string; student_number?:string};
  stale?: boolean;
  question: string;
  result?: {
    answer: string;
    plan?: PlanScope;
    plans?: PlanScope[];
    needs_student_number?: boolean;
    ui_actions?: AgentAction[];
    evidence_links: { label: string; url: string }[];
    tool_result: unknown;
  };
  error?: string;
};

const MODEL_CREDENTIAL_HINT =
  "如需启用云端大模型，请运行 .\\Start-Aqp.ps1 -SaveBailianKey 配置百炼 API Key。";

function needsModelKeyHint(message?: string): boolean {
  return Boolean(message && /未启用|凭证未配置|凭证尚未配置|未配置/.test(message));
}

export function AgentPanel({ csrf, onOpenPortrait, onOpenGroupProfile, onNavigatePage }: {
  csrf: string;
  onOpenPortrait?: (id: number) => void;
  onOpenGroupProfile?: (id?: number) => void;
  onNavigatePage?: (page: string) => void;
}) {
  function openAction(action: AgentAction) {
    if (action.kind === "open_portrait" && action.student_id) onOpenPortrait?.(action.student_id);
    if (action.kind === "open_group_profile") onOpenGroupProfile?.(action.group_id ?? undefined);
    if (action.kind === "open_page" && action.page) onNavigatePage?.(action.page);
  }

  const [target, setTarget] = useState<EvidenceTarget>();
  const [status, setStatus] = useState<ModelStatus>();
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [pending, setPending] = useState("");
  const [streamStatus, setStreamStatus] = useState("");
  const [streamText, setStreamText] = useState("");
  const [clarification, setClarification] = useState("");
  const latest = useRef<HTMLDivElement>(null);
  const questionField = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    void fetch("/api/model/status", { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw Error();
        return await response.json() as ModelStatus;
      })
      .then(setStatus)
      .catch(() => {
        if (!controller.signal.aborted) setStatus({ available: false, message: "暂时无法读取 Agent 状态，请刷新重试。" });
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (turns.length || pending || streamText) latest.current?.scrollIntoView({ block: "end" });
  }, [turns, pending, streamText]);

  async function ask() {
    const prompt = question.trim();
    if (!status?.available || pending || prompt.length < 2) return;
    const followUp = clarification && /^[\w-]{2,100}$/.test(prompt);
    const original = followUp ? clarification : prompt;
    if (!followUp) setClarification("");
    setPending(prompt);
    setStreamStatus("正在连接 Agent…");
    setStreamText("");
    setQuestion("");
    const request = {question:original, ...(followUp && {student_number:prompt})};
    const history = turns.filter(turn => turn.result && !turn.stale).slice(-3);
    try {
      const response = await fetch("/api/agent/query/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({
          ...request,
          previous_questions: history.map(turn => turn.request?.question ?? turn.question),
          previous_plans: history.flatMap(turn => turn.result?.plans ?? (turn.result?.plan ? [turn.result.plan] : []))
            .map(({ tool, college, major }) => ({ tool, college: college ?? "", major: major ?? "" })),
        }),
      });
      if (!response.ok) {
        const value = await response.json().catch(() => null);
        throw Error(apiErrorMessage(response.status, value?.detail, "暂时无法完成查询。"));
      }
      const contentType = response.headers.get("content-type") ?? "";
      if (!contentType.includes("text/event-stream") || !response.body) {
        const value = await response.json().catch(() => null);
        if (!value) throw Error("暂时无法解析 Agent 响应。");
        setClarification(value.needs_student_number ? original : "");
        setTurns((previous) => [...previous, { question: prompt, request, result: value }]);
        return;
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let finalResult: Turn["result"] | undefined;
      let streamError = "";

      const handleEventBlock = (block: string) => {
        const dataLines = block
          .split(/\r?\n/)
          .filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5).trimStart());
        if (!dataLines.length) return;
        const payload = JSON.parse(dataLines.join("\n")) as {
          type?: string;
          message?: string;
          content?: string;
          detail?: unknown;
          status_code?: number;
          result?: Turn["result"];
        };
        if (payload.type === "status" && payload.message) {
          setStreamStatus(payload.message);
        } else if (payload.type === "delta" && payload.content) {
          setStreamStatus("");
          setStreamText((prev) => prev + payload.content);
        } else if (payload.type === "done" && payload.result) {
          finalResult = payload.result;
        } else if (payload.type === "error") {
          streamError = apiErrorMessage(payload.status_code ?? 500, payload.detail, "暂时无法完成查询。");
        }
      };

      while (true) {
        const { done, value } = await reader.read();
        if (value) buffer += decoder.decode(value, { stream: !done });
        const parts = buffer.split(/\r?\n\r?\n/);
        buffer = parts.pop() ?? "";
        for (const part of parts) {
          if (part.trim()) handleEventBlock(part);
        }
        if (done) {
          if (buffer.trim()) handleEventBlock(buffer);
          break;
        }
      }

      if (streamError) throw Error(streamError);
      if (!finalResult) throw Error("流式响应未正常结束，请重试。");
      setClarification(finalResult.needs_student_number ? original : "");
      setTurns((previous) => [...previous, { question: prompt, request, result: finalResult }]);
    } catch (err) {
      setTurns((previous) => [...previous, { question: prompt, error: err instanceof Error ? err.message : String(err) }]);
    } finally {
      setPending("");
      setStreamStatus("");
      setStreamText("");
    }
  }

  if (target) return <section className="card">
    <button onClick={() => setTarget(undefined)}>返回首页对话</button>
    <h2>培养过程分析 · 个人趋势</h2>
    <CultivationOverview csrf={csrf} target={target} showSnapshot={() => {}} onTopicChanged={() => {
      setTurns(previous => previous.map(turn => {
        const facts = turn.result?.tool_result as AlertFacts | undefined;
        return facts?.filters?.student_id === target.student && facts.evidence_actions?.some(action =>
          action.kind === "topic" && action.record === target.record && action.actual === target.actual && action.date === target.date)
          ? {...turn, stale:true} : turn;
      }));
    }} onTopicDenied={async () => {
      // The same grant may cover several students already discussed in this conversation.
      // Deduplicate by full request payload (not student_id) so distinct questions for the same student keep their own answers.
      const queries = new Map<string, { studentId: number; request: NonNullable<Turn["request"]>; pendingTurns: Set<Turn> }>();
      const replacements = new Map<Turn, Turn>();
      for (const turn of turns) {
        const facts = turn.result?.tool_result as AlertFacts | undefined;
        const id = facts?.filters?.student_id;
        if (!id || !facts?.evidence_actions || !turn.request) continue;
        const pendingTurn: Turn = {
          ...turn,
          stale: false,
          result: {
            answer: "权限已变化，正在重新核对培养依据。",
            evidence_links: [],
            tool_result: null,
          },
        };
        replacements.set(turn, pendingTurn);
        const key = `${id}:${JSON.stringify(turn.request)}`;
        const entry = queries.get(key) ?? { studentId: id, request: turn.request, pendingTurns: new Set<Turn>() };
        entry.pendingTurns.add(pendingTurn);
        queries.set(key, entry);
      }
      setTurns(previous => previous.map(turn => replacements.get(turn) ?? turn));
      await Promise.all(Array.from(queries.values(), async ({ studentId, request, pendingTurns }) => {
        let result: Turn["result"];
        try {
          const response = await fetch("/api/agent/query", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
            body: JSON.stringify(request),
          });
          if (!response.ok) throw Error();
          const fresh = await response.json();
          if (fresh.tool_result?.filters?.student_id !== studentId) throw Error();
          result = fresh;
        } catch {
          result = { answer: "权限已变化，暂时无法重新核对培养依据，请重新查询。", evidence_links: [], tool_result: null };
        }
        setTurns(previous => previous.map(turn => pendingTurns.has(turn) ? { ...turn, result } : turn));
      }));
    }} />
  </section>;
  return (
    <section className="agent-home" aria-label="Agent 对话">
      {!turns.length && !pending ? (
        <header className="agent-home-intro">
          <img src="/tongji-emblem.png" width="82" height="82" alt="同济大学校标" />
          <h2>今天想了解什么培养问题？</h2>
          <p>查询学生档案、培养过程、科研成果与研究分析。</p>
        </header>
      ) : (
        <div className="agent-thread" aria-live="polite">
          {turns.map((turn, index) => (
            <article key={index} className="agent-turn">
              <p className="agent-question">{turn.question}</p>
              {turn.error && <p role="alert">{turn.error}</p>}
              {turn.result && (
                <div className="agent-answer">
                  <h3>Agent 回答</h3>
                  <p>{turn.stale && <strong>原选题结论已过时，请查看最新日期依据。<br /></strong>}{turn.result.answer}</p>
                  <div className="agent-evidence">
                    {(() => {
                      const facts = turn.result.tool_result as AlertFacts | null;
                      const student = facts?.filters?.student_id;
                      return student && facts?.evidence_actions?.map(action =>
                        <button type="button" key={action.record ?? action.kind} onClick={() =>
                          setTarget({...action, student})}>{action.label}{action.date && `（${action.date}）`}</button>);
                    })()}
                    {turn.result.ui_actions?.map((action, index) => (
                      <button key={index} type="button" className="secondary" onClick={() => openAction(action)}>{action.label}</button>
                    ))}
                    {turn.result.evidence_links.map((link) => <a key={link.url} href={link.url}>{link.label}</a>)}
                  </div>
                  <details>
                    <summary>查看计算依据</summary>
                    <AgentEvidence data={turn.result.tool_result} />
                  </details>
                </div>
              )}
            </article>
          ))}
          {pending && <article className="agent-turn">
            <p className="agent-question">{pending}</p>
            <div className="agent-answer">
              {streamText ? (
                <>
                  <h3>Agent 回答（流式生成中…）</h3>
                  <p style={{ whiteSpace: "pre-wrap" }}>{streamText}</p>
                </>
              ) : (
                <p role="status">{streamStatus || "正在查询…"}</p>
              )}
            </div>
          </article>}
        </div>
      )}
      <ValidatedForm className="agent-composer" onSubmit={ask}
        validate={() => question.trim().length < 2 ? "请输入至少 2 个字符的问题" : undefined}>
        <textarea ref={questionField} aria-label="问题" placeholder={clarification ? "输入学号，按回车继续查询" : "输入你想查询的问题"} rows={3} required minLength={2} maxLength={2000}
          enterKeyHint="send" aria-describedby="agent-input-hint"
          value={question} onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
            event.preventDefault();
            if (!event.repeat) event.currentTarget.form?.requestSubmit();
          }} />
        <div className="agent-composer-actions">
          <span id="agent-input-hint">Enter 发送 · Shift+Enter 换行</span>
          <button disabled={!status?.available || !!pending}>发送问题</button>
        </div>
      </ValidatedForm>
      {!turns.length && !pending && status?.available && (
        <div className="agent-suggestions" aria-label="示例提问">
          {[
            "目前系统多少学生？",
            "研究院当前拔尖、普通和预警学生总体分布如何？",
            "对比 6 个课题组的画像评价与盲审反推能力排行",
            "查看最新三分类模型的验证准确率、校准指标与三方分歧样本",
            "检索评价知识库中的拔尖学生识别与预警触发标准",
            "查询当前生效的阶段评价权重与分档阈值",
          ].map((example) => (
            <button className="secondary" key={example} type="button" onClick={() => {
              setQuestion(example);
              questionField.current?.focus();
            }}>{example}</button>
          ))}
        </div>
      )}
      {!status?.available && <div className="agent-connection" role="status">
        <span>{status?.message ?? "正在检查 Agent 连接…"}</span>
        {needsModelKeyHint(status?.message) && (
          <span className="muted" style={{ overflowWrap: "anywhere" }}>
            {" "}（{MODEL_CREDENTIAL_HINT}）
          </span>
        )}
      </div>}
      <div ref={latest} />
    </section>
  );
}
