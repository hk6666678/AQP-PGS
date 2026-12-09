import { expect, test, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";

for (const mixed of [false, true]) {
test(mixed ? "one account respects different grants in two majors" : "the same student's results respect basic and course view-only access", async ({ page, browser, baseURL }) => {
  test.setTimeout(120000);
  const college = mixed ? "混合授权验收学院" : "可见范围验收学院", major = "可见范围验收专业";
  const number = mixed ? "SCOPE-003" : "SCOPE-001", name = "许清和", patent = mixed ? "混合验收受限专利" : "受限专利样本甲";
  const secondMajor = "混合授权甲专业";
  const secondPatent = "可见专利样本甲";
  const password = "Synthetic-password-123!";
  async function login(p: Page, username: string) {
    await p.goto("/");
    await p.getByLabel("学号 / 工号 / 管理员账号",{exact:true}).fill(username);
    await p.getByLabel("密码",{exact:true}).fill(password);
    await p.getByRole("button",{name:"登录平台"}).click();
    await expect(p.getByRole("heading",{name:"拔尖人才评价"})).toBeVisible();
  }
  await login(page,"synthetic-admin");
  const me = await (await page.request.get("/api/me")).json();
  const headers = {"X-CSRF-Token":me.csrf_token};
  const readerResponse = await page.request.post("/api/users",{headers,data:{
    username:mixed ? "mixed-reader" : "scope-reader",password,roles:["college_analyst"],request_id:crypto.randomUUID(),
  }});
  expect(readerResponse.ok()).toBeTruthy();
  const reader = await readerResponse.json();
  async function grants(user: {id:number;version:number}, categories:string[], operations:string[]) {
    const scoped = categories.flatMap(category=>operations.map(operation=>({category,operation,college,major})));
    if (mixed) scoped.push(...allCategories.flatMap(category =>
      (user.id === me.user.id ? ["view","identity","maintain","analyze"] : ["view","identity","analyze"])
        .map(operation => ({category,operation,college,major:secondMajor}))));
    const result = await page.request.put(`/api/users/${user.id}/grants`,{headers,data:{
      expected_version:user.version,request_id:crypto.randomUUID(),
      grants:scoped,
    }});
    expect(result.ok()).toBeTruthy();
  }
  const allCategories = ["basic","courses","topic","midterm","papers","patents","research_papers","awards","conferences","mentor_groups","talent_evaluation"];
  await grants(me.user,allCategories,["view","identity","maintain","analyze"]);
  await grants(reader,["basic","courses"],["view"]);
  async function seed(category:string, columns:string[], row:(string|number)[], preview:string, confirm:(id:string)=>string) {
    const buffer=execFileSync("../.venv/Scripts/python.exe",["-c",
      "import sys,json,io;from openpyxl import Workbook;w=Workbook();s=w.active;[s.append(row) for row in json.load(sys.stdin)];b=io.BytesIO();w.save(b);sys.stdout.buffer.write(b.getvalue())"],
      {input:JSON.stringify([["AQP-PGS",category,"1"],columns,row]),env:{...process.env,PYTHONUTF8:"1"}});
    const response=await page.request.post(preview,{headers,multipart:{source_department:"模拟培养办",file:{name:"synthetic.xlsx",mimeType:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",buffer}}});
    expect(response.ok()).toBeTruthy();
    const batch=await response.json();
    const saved=await page.request.post(confirm(batch.id),{headers,data:{accept_changes:false}});
    expect(saved.ok()).toBeTruthy();
  }
  async function seedStudent(number:string, name:string, major:string, patent:string, suffix:string) {
  await seed("basic",["学号","姓名","所属学院","专业","培养层次","入学年份"],[number,name,college,major,"硕士","2025"],"/api/imports/basic/preview",id=>`/api/imports/${id}/confirm`);
  await seed("courses",["学号","姓名","课程编号","课程名称","修读学期","考核次数","评分制度","原始成绩","业务通过结果","所属学院","专业"],[number,name,"SC01","验收数学","2025秋",1,"百分制",85,"通过",college,major],"/api/imports/courses/preview",id=>`/api/imports/courses/${id}/confirm`);
  await seed("patents",["申请号","专利名称","学号","姓名","作者次序","参与角色","所属学院","专业","专利类型","申请日期"],["SC-PAT"+suffix,patent,number,name,1,"第一作者",college,major,"发明","2026-03-01"],"/api/patents/preview",id=>`/api/patents/previews/${id}/confirm`);
  }
  await seedStudent(number,name,major,patent,mixed ? "02" : "01");
  if (mixed) await seedStudent("SCOPE-002","沈嘉宁",secondMajor,secondPatent,"03");
  const [student]=(await (await page.request.get("/api/students?q="+number)).json()).items;
  const secondStudent = mixed ? (await (await page.request.get("/api/students?q=SCOPE-002")).json()).items[0] : undefined;
  const context=await browser.newContext({baseURL});
  const restricted=await context.newPage();
  for(const p of [page,restricted]){
    const full=p===page;
    if(!full) await login(p,mixed ? "mixed-reader" : "scope-reader");
    const click=(label:string)=>p.getByRole("button",{name:label,exact:true}).click();
    await click("基础导入与学生档案");
    await expect(p.getByRole("row").filter({hasText:student.research_id})).toBeVisible();
    await p.getByRole("row").filter({hasText:student.research_id}).getByRole("button",{name:"查看来源"}).click();
    await expect(p.locator(".timeline")).toContainText("2025秋");
    await click("培养过程分析");
    await p.getByLabel("研究生",{exact:true}).selectOption(String(student.id));
    await click("查看培养过程");
    await expect(p.getByRole("heading",{name:"个人培养过程"})).toBeVisible();
    if(full) await expect(p.locator(".student-brief")).toContainText("1 条考核记录");
    else {
      await expect(p.locator(".student-brief")).toContainText("此范围操作未授权");
      await expect(p.getByText("已分析环节暂无已确认预警")).toHaveCount(0);
    }
    if (secondStudent) {
      await p.getByLabel("研究生",{exact:true}).selectOption(String(secondStudent.id));
      await click("查看培养过程");
      await expect(p.locator(".cultivation-student")).toContainText("沈嘉宁");
      await expect(p.locator(".student-brief")).toContainText("100% 通过率");
    }
    await click("科研成果导入");
    await p.getByRole("tab",{name:"专利",exact:true}).click();
    // 无此类成果查看权限时不渲染视图切换，仅在可见时切到逐条明细。
    const detailToggle = p.getByRole("button",{name:"逐条明细",exact:true});
    try {
      await detailToggle.waitFor({ state: "visible", timeout: 3000 });
      await detailToggle.click();
    } catch { /* 无查看权限时保持默认视图 */ }
    if(full) {
      await expect(p.getByRole("cell",{name:new RegExp(patent)})).toBeVisible();
      if (mixed) {
        await expect(p.getByRole("cell",{name:new RegExp(secondPatent)})).toBeVisible();
        await expect(p.locator(".summary-pair dd").first()).toHaveText("2 项");
      }
    }
    else {
      await expect(p.getByText(patent,{exact:false})).toHaveCount(0);
      if (mixed) {
        await expect(p.getByRole("cell",{name:new RegExp(secondPatent)})).toBeVisible();
        await expect(p.locator(".summary-pair dd").first()).toHaveText("1 项");
        await expect(p.getByText("仅统计当前账号获准查看的成果。")).toBeVisible();
      } else {
        await expect(p.getByText("当前账号没有此类成果的查看权限。")).toBeVisible();
        await expect(p.locator(".summary-pair")).toHaveCount(0);
      }
    }
    await click("学位论文质量");
    await p.getByText("进阶工具：同类论文结构比较与优秀论文候选人工标注", { exact: true }).click();
    await expect(p.getByText(full || mixed ? "当前授权范围内暂无学位论文。" : "当前账号没有学位论文查看权限。")).toBeVisible();
    await expect(p.getByRole("button",{name:"生成同类比较"})).toBeDisabled();
    await click("导师与课题组数据");
    await p.getByRole("tab", { name: "指导效能与成长分析" }).click();
    await click("查询指导统计");
    await p.waitForFunction(()=>document.querySelector('[aria-label="指导统计结果"],[role="alert"]'));
    if (full || mixed) await expect(p.locator(".mentor-fact-summary")).toContainText("有效指导关系：0");
    else {
      await expect(p.getByRole("alert")).toContainText("指导关系统计需要查看和分析权限");
      await expect(p.locator(".mentor-fact-summary")).toHaveCount(0);
    }
    await click("拔尖人才评价");
    await p.getByLabel("学生研究编号",{exact:true}).selectOption(String(student.id));
    if(full) await expect(p.locator("#student-portrait-card")).toBeVisible();
    // 评分快照工具已随「移除高级工具」下线，人才评价授权边界以接口层回归保留。
    const myCsrf = (await (await p.request.get("/api/me")).json()).csrf_token;
    const score = await p.request.post("/api/evaluation-snapshots",{headers:{"X-CSRF-Token":myCsrf},data:{student_id:student.id}});
    if(full) expect(score.ok()).toBeTruthy();
    else {
      expect(score.status()).toBe(403);
      expect((await score.json()).detail).toContain("人才评价授权不足");
    }
    if (secondStudent) {
      const second = await p.request.post("/api/evaluation-snapshots",{headers:{"X-CSRF-Token":myCsrf},data:{student_id:secondStudent.id}});
      expect(second.ok()).toBeTruthy();
    }
  }
  if (mixed) {
    const url = `/api/users/${reader.id}/grants`;
    const existing = await (await page.request.get(url)).json();
    const expanded = await page.request.put(url, { headers, data: {
      expected_version: existing.version,
      request_id: crypto.randomUUID(),
      grants: [...existing.grants, ...existing.grants
        .filter((grant: { major: string; category: string; operation: string }) =>
          grant.major === secondMajor && !(
            ["basic", "courses"].includes(grant.category) && grant.operation === "view"))
        .map((grant: { major: string }) => ({ ...grant, major }))],
    } });
    expect(expanded.ok()).toBeTruthy();
    const outputs = await context.newPage();
    await outputs.goto("/");
    await outputs.getByRole("button", { name: "科研成果导入" }).click();
    await outputs.getByRole("tab", { name: "专利" }).click();
    await outputs.getByRole("button", { name: "逐条明细" }).click();
    const title = outputs.getByRole("cell", { name: new RegExp(secondPatent) });
    const historyButton = outputs.getByRole("row").filter({ has: title })
      .getByRole("button", { name: "来源与历史", exact: true });
    await expect(title).toBeVisible();
    await historyButton.click();
    const history = outputs.getByRole("region", { name: "成果来源与历史" });
    await expect(history.getByRole("heading", { name: new RegExp(secondPatent) })).toBeVisible();
    let releaseHistory!: () => void;
    let historyCaptured!: () => void;
    const captured = new Promise<void>(resolve => { historyCaptured = resolve; });
    const release = new Promise<void>(resolve => { releaseHistory = resolve; });
    await outputs.route(/\/api\/patents\/\d+\/history$/, async route => {
      const response = await route.fetch();
      historyCaptured();
      await release;
      await route.fulfill({ response });
    }, { times: 1 });
    await historyButton.click();
    await captured;
    const current = await (await page.request.get(url)).json();
    const revoked = await page.request.put(url, { headers, data: {
      expected_version: current.version,
      request_id: crypto.randomUUID(),
      grants: current.grants.filter((grant: { category: string; major: string }) =>
        grant.category !== "patents" || grant.major !== secondMajor),
    } });
    expect(revoked.ok()).toBeTruthy();
    await historyButton.click();
    await expect(outputs.locator(".summary-pair dd").first()).toHaveText("1 项");
    const late = outputs.waitForResponse(response => /\/api\/patents\/\d+\/history$/.test(response.url()) && response.ok());
    releaseHistory();
    await (await late).finished();
    await expect(outputs.getByRole("cell", { name: new RegExp(patent) })).toBeVisible();
    await expect(history).toHaveCount(0);
    await expect(title).toHaveCount(0);
    // 评分证据迟到响应防护的界面已随「移除高级工具」下线，
    // 以接口层回归保留撤权语义：撤权后按当前授权计算的仪表盘不再包含被撤范围的学生。
    // An evaluation snapshot also requires access to its patent evidence.
    // Restore that grant before testing the independent evaluation revocation.
    const afterPatentRevocation = await (await page.request.get(url)).json();
    const restored = await page.request.put(url, { headers, data: {
      expected_version: afterPatentRevocation.version, request_id: crypto.randomUUID(),
      grants: current.grants,
    } });
    expect(restored.ok()).toBeTruthy();
    const beforeDash = await restricted.request.get("/api/evaluation-snapshots/dashboard");
    expect(beforeDash.ok()).toBeTruthy();
    expect((await beforeDash.json()).items).toEqual(expect.arrayContaining([
      expect.objectContaining({ research_id: secondStudent!.research_id }),
    ]));
    const scoreGrants = await (await page.request.get(url)).json();
    const revokedScore = await page.request.put(url, { headers, data: {
      expected_version: scoreGrants.version,
      request_id: crypto.randomUUID(),
      grants: scoreGrants.grants.filter((grant: { category: string; major: string }) =>
        grant.category !== "talent_evaluation" || grant.major !== secondMajor),
    } });
    expect(revokedScore.ok()).toBeTruthy();
    const afterDash = await restricted.request.get("/api/evaluation-snapshots/dashboard");
    expect(afterDash.ok()).toBeTruthy();
    const dashPayload = JSON.stringify(await afterDash.json());
    expect(dashPayload).toContain(student.research_id);
    expect(dashPayload).not.toContain(secondStudent!.research_id);
  }
  await context.close();
});
}
