export const importTypes = {
  mentors: { label: "导师名录" },
  groups: { label: "课题组" },
  relations: { label: "学生指导关系" },
};

export type ImportKind = keyof typeof importTypes;
export type MaintainScope = { college: string; major: string };
export type Directory = {
  id: number;
  name?: string;
  mentor_number?: string;
  group_number?: string;
  college: string;
  major: string;
  version: number;
  active_student_count: number;
  active_mentor_count?: number;
  group_names?: string[];
};
export type Relation = {
  id: number;
  student_id?: number;
  mentor_id: number;
  group_id: number;
  start_date: string;
  end_date: string | null;
  source_department: string;
  version: number;
};
export type Facts = {
  as_of: string;
  student_count: number;
  relation_ids: number[];
  categories: Record<
    string,
    {
      student_count: number;
      distinct_outputs: number;
      participations_per_student?: number | null;
      items: {
        id: number;
        version: number;
        business_key: string;
        title: string;
        participant_count: number;
      }[];
    }
  >;
  graduation: {
    reason: string;
    due?: number;
    completed?: number;
    destinations?: Record<string, number>;
  };
  delay: { reason: string; late?: number; on_time?: number; unknown?: number };
  basis: string;
  highly_cited?: {
    threshold: number;
    students: number;
    covered: number;
    matched: number;
    share: number | null;
  };
  effectiveness?: {
    rate?: number | null;
    acceleration?: number | null;
    stability?: number | null;
    scored: number;
    students: number;
    cohorts: number;
    annual_counts: Record<string, number>;
    benchmark: Record<
      string,
      { mean: number | null; count: number; rank?: number }
    >;
    matched_benchmark?: {
      reason?: string;
      profile?: { direction: string; title: string; effective_on: string };
      peer_count?: number;
      current?: {
        outputs: number | null;
        graduation: number | null;
        delay: number | null;
        due: number;
        verified: number;
      };
      peers?: Record<string, { count: number; mean: number | null }>;
    };
  };
};

export type StudentOption = {
  id: number;
  label: string;
  college: string;
  major: string;
  entry_year: string | number;
  has_active_relation: boolean;
  active_mentor_id: number | null;
  active_mentor_name: string | null;
  active_group_id: number | null;
  active_group_name: string | null;
};

export type AssignmentTarget = { mentorId?: number; groupId?: number };
export type MentorApi = <T>(
  url: string,
  method?: string,
  body?: unknown,
) => Promise<T>;

export type MatchItem = {
  student_id: number;
  student_number: string;
  student_name: string;
  mentor_id: number;
  group_id: number;
  start_date: string;
};

export type MatchPreview = {
  matched: MatchItem[];
  unmatched: {
    student_id: number;
    student_number: string;
    student_name: string;
    reason: string;
  }[];
  unassigned_total: number;
};

export function isCurrent(relation: Relation, date: string) {
  return (
    relation.start_date <= date &&
    (!relation.end_date || date <= relation.end_date)
  );
}
