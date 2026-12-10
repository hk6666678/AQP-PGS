type PerClassMetric = {
  label: string;
  support: number;
  precision: number;
  recall: number;
  f1: number;
};

export type PredictionRow = {
  group_id?: number;
  group_name?: string;
  research_id?: string;
  feature_attributions?: { feature: string; label: string; value: number; contribution: number; share: number; direction: string }[];
  tree_inputs?: { label: string; value: number; used: boolean }[];
  decision_path?: { text: string }[];
  llm_result?: LlmResult | null;
  student_id: number;
  student_number: string;
  name: string;
  major: string;
  stage: string;
  total: number | null;
  rule_label: string;
  model_label: string;
  disagreement: boolean;
  probs: Record<string, number>;
};

export type TrainResult = {
  model_id?: number;
  version?: number;
  train_ratio?: number;
  trained_at?: number;
  params_version?: number;
  params_stale?: boolean;
  persisted?: boolean;
  training_summary?: {
    loss_history?: { epoch: number; loss: number }[];
    weights_matrix?: ({feature: string; label: string} & Record<string, string | number>)[];
    rules?: string[];
  };
  algorithm: string;
  sample_size: number;
  train_size: number;
  test_size: number;
  metrics: {
    accuracy: number;
    confusion_matrix: number[][];
    per_class: PerClassMetric[];
  };
  feature_importance?: { key: string; label: string; importance: number }[];
  predictions?: PredictionRow[];
  notice?: string;
  calibration?: {
    brier_score: number | null;
    ece: number | null;
    bins: { range: string; count: number; avg_confidence: number; empirical_accuracy: number }[];
  };
  temporal_validation?: {
    available: boolean;
    reason?: string;
    train_grades?: string[];
    test_grade?: string;
    train_size?: number;
    test_size?: number;
    metrics?: { accuracy: number };
    calibration?: { brier_score: number | null; ece: number | null };
  };
  group_cross_validation?: TrainResult['group_validation'];
  group_validation?: {
    group_name: string;
    group_id?: number | null;
    method?: "leave_one_group_out";
    train_size?: number;
    support: number;
    accuracy: number | null;
    brier_score: number | null;
    ece: number | null;
  }[];
  governance_notice?: string;
};

export function temporalStatus(result: TrainResult) {
  return result.temporal_validation?.reason ??
    (result.temporal_validation ? "暂不可用" : "接口缺少跨届验证数据");
}

export type LlmResult = {
  student_id: number;
  name: string;
  rule_label: string;
  llm_label: string;
  confidence: string;
  reason: string;
  rag_refs: { ref: string; title: string; content: string }[];
};

export const LABELS = ["预警学生", "一般学生", "拔尖学生"];

export function badgeTone(label: string) {
  if (label === "拔尖学生") return "sr-badge sr-badge--ok";
  if (label === "预警学生") return "sr-badge sr-badge--warn";
  return "sr-badge sr-badge--muted";
}

export const ALGORITHMS = {
  softmax_logistic: "Softmax 逻辑回归",
  decision_tree: "三分类浅层决策树",
  mlp: "小型神经网络（5→10→3）",
};
export type Algorithm = keyof typeof ALGORITHMS;
export function algorithmName(key: string) {
  return ALGORITHMS[key as Algorithm] ?? key;
}
export function trainingTime(timestamp?: number) {
  return timestamp ? new Date(timestamp * 1000).toLocaleString() : "—";
}
