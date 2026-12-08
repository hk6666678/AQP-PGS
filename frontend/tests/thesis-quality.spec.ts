import { test, expect } from "@playwright/test";
import { execFileSync } from "node:child_process";

const college = "论文评阅合成学院";
const major = "论文评阅合成专业";

test("thesis workbench names the thesis owner, splits scored and reference roles, and opens the portrait", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByLabel("学号 / 工号 / 管理员账号", { exact: true }).fill("synthetic-admin");
  await page.getByLabel("密码", { exact: true }).fill("Synthetic-password-123!");
  await page.getByRole("button", { name: "登录平台" }).click();
  await expect(page.getByRole("heading", { name: "拔尖人才评价", exact: true })).toBeVisible();
  const session = await (await page.request.get("/api/me")).json();
  const headers = { "X-CSRF-Token": session.csrf_token };
  const original = (await (await page.request.get(`/api/users/${session.user.id}/grants`)).json())
    .grants;
  async function grants(values: unknown) {
    const me = await (await page.request.get("/api/me")).json();
    return page.request.put(`/api/users/${session.user.id}/grants`, {
      headers,
      data: { expected_version: me.user.version, request_id: crypto.randomUUID(), grants: values },
    });
  }
  try {
    const all = ["basic", "papers"].flatMap((category) =>
      ["maintain", "view", "identity", "download", "analyze"].map((operation) => ({
        category,
        operation,
        college,
        major,
      })),
    );
    expect((await grants(all)).status()).toBe(200);
    const workbook = execFileSync(
      "../.venv/Scripts/python.exe",
      [
        "-c",
        "import sys,io; from openpyxl import Workbook; w=Workbook();s=w.active;s.append(['AQP-PGS','basic','1']);s.append(['学号','姓名','所属学院','专业','培养层次','入学年份']);s.append(['THESIS-SYN-21','论文评阅合成学生','论文评阅合成学院','论文评阅合成专业','硕士','2025']);o=io.BytesIO();w.save(o);sys.stdout.buffer.write(o.getvalue())",
      ],
      { env: { ...process.env, PYTHONUTF8: "1" } },
    );
    const preview = await page.request.post("/api/imports/basic/preview", {
      headers,
      multipart: {
        source_department: "论文评阅合成来源",
        file: {
          name: "synthetic.xlsx",
          mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          buffer: workbook,
        },
      },
    });
    expect(preview.status()).toBe(200);
    const batch = await preview.json();
    expect((await page.request.post(`/api/imports/${batch.id}/confirm`, { headers })).status()).toBe(
      200,
    );
    const students = await (await page.request.get("/api/students")).json();
    const student = students.items.find(
      (s: { student_number: string }) => s.student_number === "THESIS-SYN-21",
    );
    expect(student).toBeTruthy();
    const upload = await page.request.post("/api/papers", {
      headers,
      multipart: {
        student_id: student.id,
        expected_version: 0,
        covered_student_ids: JSON.stringify([student.id]),
        title: "合成学位论文",
        file: {
          name: "synthetic.pdf",
          mimeType: "application/pdf",
          buffer: Buffer.from("synthetic damaged PDF"),
        },
      },
    });
    expect(upload.status()).toBe(200);

    await page.route("**/api/thesis-insights/mentor-groups", route => route.fulfill({
      json: { items: [{ group_id: 19, group_name: "合成键盘测试组", rank: 1, college, major,
        student_count: 1, reviewed_count: 0, ability_index: 80, students: [] }] },
    }));
    await page.getByRole("button", { name: "学位论文质量", exact: true }).click();
    const groupRow = page.getByRole("row").filter({ hasText: "合成键盘测试组" });
    const expand = groupRow.getByRole("button", { name: "合成键盘测试组" });
    await expand.press("Enter");
    await expect(expand).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByText(/合成键盘测试组 · 组内学生分布/)).toBeVisible();
    const owner = page
      .getByRole("combobox", { name: "待评学位论文", exact: true })
      .locator("option")
      .filter({ selected: true });
    await expect(owner).toContainText("论文评阅合成学生（THESIS-SYN-21）");
    await expect(owner).toContainText("合成学位论文 · 版本 1 · 论文评阅合成专业");
    await expect(page.getByRole("link", { name: "查看论文 PDF 原文" })).toHaveAttribute(
      "href",
      /\/api\/papers\/\d+\/download\?inline=true$/,
    );

    // Scope hint and the two scoring groups are always visible, not hidden inside the select.
    await expect(
      page.getByText(
        "此处对论文正文做双盲评阅；如需结合学生课程、中期与科研成果综合评价，请前往学生个人画像。",
        { exact: true },
      ),
    ).toBeVisible();
    const groups = page.locator(".tq-role-group");
    await expect(groups).toHaveCount(2);
    await expect(groups.nth(0)).toContainText("双盲评阅（计入论文分）");
    await expect(groups.nth(0)).toContainText("标准盲审专家");
    await expect(groups.nth(1)).toContainText("参考意见（不计分）");
    await expect(groups.nth(1)).toContainText("严格外审专家 / 导师预审指导");

    // The main button follows the selected role.
    const roleSelect = page.getByRole("combobox", { name: "大模型评审角色", exact: true });
    await expect(roleSelect.locator("optgroup")).toHaveCount(2);
    const runBlindReview = page.getByRole("button", { name: "开始双盲评阅（计入论文分）" });
    await expect(runBlindReview).toBeEnabled();
    await roleSelect.selectOption("strict");
    await expect(page.getByRole("button", { name: "生成严格外审意见（仅供参考）" })).toBeEnabled();
    await expect(groups.nth(1)).toHaveClass(/is-active/);
    await roleSelect.selectOption("mentor");
    await expect(page.getByRole("button", { name: "生成导师预审建议（仅供参考）" })).toBeEnabled();
    await roleSelect.selectOption("standard");
    await expect(runBlindReview).toBeEnabled();
    await expect(groups.nth(0)).toHaveClass(/is-active/);

    // One click opens that student's portrait on the evaluation page.
    await page.getByRole("button", { name: "查看该生「学生个人画像」：论文评阅合成学生" }).click();
    await expect(page.getByRole("heading", { name: "拔尖人才评价", exact: true })).toBeVisible();
    await expect(page.getByRole("combobox", { name: "学生研究编号", exact: true })).toHaveValue(
      String(student.id),
    );
    await expect(page.locator("#student-portrait-card h3").first()).toHaveText("学生个人画像");
    await expect
      .poll(
        async () => {
          const box = await page.locator("#student-portrait-card").boundingBox();
          const viewport = page.viewportSize();
          return !!box && !!viewport && box.y >= 0 && box.y < viewport.height / 2;
        },
        { timeout: 5000 },
      )
      .toBe(true);

    // Without the identity grant the owner and title are hidden and so is the portrait shortcut.
    await grants(all.filter((grant) => grant.operation !== "identity"));
    await page.getByRole("button", { name: "学位论文质量", exact: true }).click();
    await expect(owner).toContainText("论文 #");
    await expect(owner).toContainText("论文评阅合成专业");
    await expect(owner).not.toContainText("THESIS-SYN-21");
    await expect(owner).not.toContainText("论文评阅合成学生");
    await expect(owner).not.toContainText("合成学位论文");
    await expect(page.getByRole("button", { name: /学生个人画像/ })).toHaveCount(0);
    await expect(page.getByText(/当前账号缺少论文涉及学生的身份授权/)).toBeVisible();
  } finally {
    if (original) await grants(original);
  }
});
