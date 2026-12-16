import type { Role } from "./api";

export const HOME_PAGE = "evaluation";
export const HOME_LABEL = "拔尖人才评价";
export const STUDENT_HOME = { page: "student_portal", label: "我的培养档案" };
export const MENTOR_HOME = { page: "evaluation", label: "拔尖人才评价" };

export const MENTOR_TITLES: Record<string, string> = {
  evaluation: "拔尖人才评价",
  reports: "课题组与学生报告",
  analysis: "单生过程监测与归因",
};

export const PAGE_TITLES: Record<string, string> = {
  maintenance: "数据纠错与维护",
  import_wizard: "多表向导式导入",
  triclass: "三分类模型与三方比对",
  knowledge_base: "评价知识库（RAG）",
  journal_knowledge: "期刊知识库与引用量",
  overview: "Agent 智能问答",
  feedback: "培养事实反馈",
  accounts: "个人账号管理",
  audit: "审计查询",
  milestones: "选题与中期导入",
  assessments: "盲审与答辩",
  outputs: "科研成果导入",
  thesis_upload: "学位论文上传",
  mentor_groups: "导师与课题组数据",
  thesis_quality: "学位论文质量",
  rules: "业务规则管理",
  eval_params: "评价参数设置",
  evaluation: "拔尖人才评价",
  reports: "三级报告",
  analysis: "培养过程分析",
  factors: "培养影响因素",
  courses: "课程导入与待关联",
  students: "基础导入与学生档案",
  student_portal: "我的培养档案",
};

export const roleNames: Record<Role, string> = {
  student: "学生",
  platform_admin: "平台管理员",
  school_data_admin: "校级数据管理员",
  school_analyst: "校级分析人员",
  mentor: "导师",
  college_data_admin: "学院数据管理员",
  college_analyst: "学院分析人员",
};

export function isMentorNav(roles: Role[]): boolean {
  return (
    roles.includes("mentor") &&
    !roles.some((role) => role !== "mentor" && role !== "student")
  );
}

export function isStaffNav(roles: Role[]): boolean {
  return !isMentorNav(roles) && roles.some((role) => role !== "student");
}

export function homeFor(roles: Role[]): { page: string; label: string } {
  if (roles.includes("student")) return STUDENT_HOME;
  if (isMentorNav(roles)) return MENTOR_HOME;
  return { page: HOME_PAGE, label: HOME_LABEL };
}

export type NavGroup = { label: string; items: string[][] };

export function buildPrimaryNavGroups(roles: Role[]): NavGroup[] {
  const admin = roles.includes("platform_admin");
  const studentNav = roles.includes("student");
  const mentorNav = isMentorNav(roles);
  const groups: NavGroup[] = [];
  if (studentNav) {
    groups.push({
      label: "我的培养",
      items: [["student_portal", "我的培养档案"]],
    });
  }
  if (mentorNav) {
    groups.push({
      label: "培养评价与监测",
      items: [
        ["evaluation", MENTOR_HOME.label],
        ["feedback", "培养事实反馈"],
        ["thesis_quality", "学位论文质量"],
        ["reports", MENTOR_TITLES.reports],
        ["analysis", MENTOR_TITLES.analysis],
      ],
    });
    return groups;
  }
  if (isStaffNav(roles)) {
    groups.push(
      {
        label: "培养评价",
        items: [
          ["evaluation", "拔尖人才评价"],
          ...(!admin && roles.includes("mentor") ? [["feedback", "培养事实反馈"]] : []),
          ["reports", "三级报告"],
          ["thesis_quality", "学位论文质量"],
        ],
      },
      {
        label: "专题分析",
        items: [
          ["analysis", "培养过程分析"],
          ["factors", "培养影响因素"],
          ["triclass", "三分类模型与三方比对"],
          ["overview", "Agent 智能问答"],
        ],
      },
      {
        label: "数据与知识底座",
        items: [
          ...(admin
            ? [
                ["import_wizard", "多表向导式导入"],
                ["eval_params", "评价参数设置"],
              ]
            : []),
          ["knowledge_base", "评价知识库（RAG）"],
          ["journal_knowledge", "期刊知识库与引用量"],
        ],
      },
    );
  }
  return groups;
}

export function buildSecondaryNavGroups(admin: boolean): NavGroup[] {
  return [
    {
      label: "数据管理",
      items: [
        ["students", "基础导入与学生档案"],
        ["courses", "课程导入与待关联"],
        ["milestones", "选题与中期导入"],
        ["assessments", "盲审与答辩"],
        ["outputs", "科研成果导入"],
        ["thesis_upload", "学位论文上传"],
        ["mentor_groups", "导师与课题组数据"],
        ["maintenance", "数据纠错与维护"],
      ],
    },
    {
      label: "系统管理",
      items: [
        ...(admin
          ? [
              ["accounts", "个人账号管理"],
              ["feedback", "培养事实反馈"],
              ["audit", "审计查询"],
            ]
          : []),
        ["rules", "业务规则管理"],
      ],
    },
  ];
}

export function resolveTitle(page: string, roles: Role[], fallback: string): string {
  if (isMentorNav(roles) && MENTOR_TITLES[page]) {
    return MENTOR_TITLES[page];
  }
  return PAGE_TITLES[page] ?? fallback;
}

export function allowedPagesFor(roles: Role[]): Set<string> {
  const admin = roles.includes("platform_admin");
  const pages = new Set<string>();
  for (const group of buildPrimaryNavGroups(roles)) {
    for (const [key] of group.items) pages.add(key);
  }
  if (isStaffNav(roles)) {
    for (const group of buildSecondaryNavGroups(admin)) {
      for (const [key] of group.items) pages.add(key);
    }
  }
  return pages;
}

export function readHashPage(): string {
  const hash = window.location.hash.replace(/^#\/?/, "").trim();
  const raw = /^triclass\/(?:train|validate|analyze)$/.test(hash) ? "triclass" : hash;
  return raw;
}

export function initialRouteFor(roles: Role[]): { page: string; label: string } {
  const hashPage = readHashPage();
  const allowed = allowedPagesFor(roles);
  if (hashPage && allowed.has(hashPage)) {
    return { page: hashPage, label: resolveTitle(hashPage, roles, hashPage) };
  }
  return homeFor(roles);
}
