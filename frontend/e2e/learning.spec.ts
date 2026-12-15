import { test, expect, type Page } from "@playwright/test";

const password = "local-e2e-password";
const button = (page: Page, name: string) => page.getByRole("button", {name,exact:true});
async function capture(page: Page,name:string){
  if (process.env.CAPTURE_UI) await page.screenshot({
    path:"../backend/.venv/"+name+".png", fullPage:true, animations:"disabled",
  });
}
async function signIn(page:Page,name:string,create=true) {
  await page.goto("/");
  await button(page,"个人中心").click();
  if (create) await button(page,"注册").click();
  await page.getByLabel("用户名").fill(name);
  await page.getByLabel("密码").fill(password);
  await button(page,create ? "创建账号" : "登录个人中心").click();
  await expect(page.getByRole("heading",{name:"练习记录"})).toBeVisible();
}
async function send(page:Page,answer:string) {
  await page.getByLabel("输入回答").fill(answer);
  await page.getByLabel("发送回答").click();
  await button(page,"生成复盘报告").click();
  await expect(page.getByText("报告已保存到个人中心")).toBeVisible();
}
async function fits(page:Page) {
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width);
}

test("account, practice archive, notebook, chart and re-login", async ({page})=>{
  await page.setViewportSize({width:1366,height:880});
  const username = "practice"+Date.now();
  await signIn(page,username);
  await button(page,"编辑资料").click();
  await page.getByLabel("昵称").fill("林雨");
  await page.getByLabel("目标岗位").selectOption("前端工程师");
  await button(page,"保存资料").click();
  await expect(page.getByRole("heading",{name:"林雨"})).toBeVisible();
  await button(page,"去题库练习").click();
  await page.locator(".question").first().click();
  await button(page,"练习这道题").click();
  await send(page,"函数可以记住外层变量。");
  await page.reload();
  await button(page,"加入错题本").click();
  await expect(page.getByRole("button",{name:/已在错题本/})).toBeVisible();
  await button(page,"查看练习记录").click();
  await expect(page.locator(".attempt")).toHaveCount(1);
  await page.locator(".study-nav button").filter({hasText:"错题本"}).click();
  await page.locator(".open-attempt").first().click();
  await expect(page.locator(".answer-text")).toHaveText("函数可以记住外层变量。");
  await button(page,"返回个人中心").click();
  await button(page,"重练此题").click();
  await send(page,"闭包是函数与其词法环境的组合，函数返回后仍然可以访问外层作用域。例如计数器用闭包隔离状态，避免共享全局变量。");
  await expect(page.getByText("同题对比")).toBeVisible();
  await expect(page.locator("blockquote.answer-text")).toHaveText("函数可以记住外层变量。");
  await capture(page,"compare");
  await button(page,"查看练习记录").click();
  await expect(page.locator(".attempt")).toHaveCount(2);
  await button(page,"能力成长").click();
  await expect(page.locator(".sample button")).toHaveCount(2);
  await page.locator(".sample button").first().click();
  await page.locator(".selected-practice").click();
  await expect(page.locator(".answer-text")).toHaveText("函数可以记住外层变量。");
  await button(page,"返回个人中心").click();
  await button(page,"退出登录").click();
  await expect(page.getByRole("heading",{name:"个人中心"})).toBeVisible();
  await capture(page,"login");
  await signIn(page,username,false);
  await expect(page.locator(".attempt")).toHaveCount(2);
  await page.locator(".study-nav button").filter({hasText:"错题本"}).click();
  await button(page,"标为掌握").click();
  await page.getByRole("button",{name:"已掌握 1"}).click();
  await button(page,"移回待复习").click();
  await page.getByRole("button",{name:"待复习 1"}).click();
  await page.reload();
  await expect(page.locator(".notebook-row")).toHaveCount(1);
  await button(page,"移出").click();
  await expect(page.locator(".notebook-row")).toHaveCount(0);
  await button(page,"练习记录").click();
  await page.locator(".remove-record").first().click();
  await button(page,"确认删除").click();
  await expect(page.locator(".attempt")).toHaveCount(1);
});

test("history filters, dimensions and narrow-screen chart using completed sessions",async({page})=>{
  await page.setViewportSize({width:1366,height:900});
  await signIn(page,"interview"+Date.now());
  await button(page,"编辑资料").click();
  await page.getByLabel("昵称").fill("林雨");
  await page.getByLabel("目标岗位").selectOption("前端工程师");
  await button(page,"保存资料").click();
  await expect(page.getByRole("heading",{name:"林雨"})).toBeVisible();
  const api = page.request;
  const options = {headers:{"X-Interview-Client":"web"}};
  const base = "/api/interview/";
  const bank = await (await api.get(base+"questions")).json();
  const targets = bank.filter((q:{role:string;phase:string})=>q.role==="前端工程师" && q.phase==="tech_foundation").slice(0,6);
  for (let i=0;i<targets.length;i++){
    const response = await api.post(base+"create",{form:{focus_question_id:targets[i].id}});
    const sid = (await response.json()).session_id;
    expect((await api.post(base+sid+"/start")).ok()).toBe(true);
    const value = ["不清楚。","我的理解是需要看场景。","可以结合实际业务给出例子，对比性能和开发成本，最后通过线上监控验证优化效果。"][i%3];
    await api.post(base+sid+"/send",{data:{content:value}});
    const report = await (await api.post(base+sid+"/finish")).json();
    expect(report.archive_status).toBe("saved");
    if(i===1 || i===4){
      const qid = report.answer_records[0].question_id;
      expect((await api.put("/api/learning/reports/"+sid+"/answers/"+qid,{...options,data:{state:"pending"}})).ok()).toBe(true);
    }
  }
  await page.reload();
  await page.locator("nav button").filter({hasText:"个人中心"}).click();
  await expect(page.locator(".attempt")).toHaveCount(6);
  await capture(page,"history");
  await page.getByLabel("搜索练习记录").fill("invalid-topic");
  await expect(page.locator(".attempt")).toHaveCount(0);
  await page.getByLabel("搜索练习记录").clear();
  await page.locator(".continue-note").click();
  await expect(page.locator(".notebook-row")).toHaveCount(2);
  await capture(page,"notebook");
  await button(page,"能力成长").click();
  await expect(page.locator(".sample button")).toHaveCount(6);
  await expect(page.getByText("第 6 次",{exact:true})).toBeVisible();
  await capture(page,"growth");
  await page.getByLabel("能力维度").selectOption("role_fit");
  await expect(page.locator(".sample button")).toHaveCount(0);
  await page.getByLabel("能力维度").selectOption("tech_depth");
  await expect(page.locator(".sample button")).toHaveCount(6);
  for(const width of [768,375,320]) {
    await page.setViewportSize({width,height:812});
    await button(page,"能力成长").click();
    await fits(page);
    if(width===375) await capture(page,"growth-phone");
    if(width===768) await capture(page,"growth-tablet");
    await page.locator(".study-nav button").filter({hasText:"错题本"}).click();
    await fits(page);
    if(width===375) await capture(page,"notebook-phone");
    await button(page,"练习记录").click();
    await fits(page);
    if(width===375) await capture(page,"history-phone");
  }
});

test("signed full simulation, saved follow-up and account change in another tab",async({page,context})=>{
  await page.setViewportSize({width:375,height:812});
  await signIn(page,"full"+Date.now());
  await button(page,"模拟面试").click();
  await page.getByRole("dialog").getByRole("button",{name:"Java 后端"}).click();
  await page.locator("input[type=file]").setInputFiles({
    name:"example.txt", mimeType:"text/plain", buffer: Buffer.from("后端工程师，参与数据库索引优化和接口缓存。".repeat(8)),
  });
  await button(page,"进入面试现场").click();
  await page.getByLabel("输入回答").fill("我参与过数据导入系统的建设。");
  await page.getByLabel("发送回答").click();
  await expect(page.getByText("我的回答",{exact:true})).toBeVisible();
  await page.getByLabel("结束面试").click();
  await button(page,"结束并生成报告").click();
  await expect(page.getByText("报告已保存到个人中心")).toBeVisible();
  await button(page,"查看练习记录").click();
  await page.locator(".study-filters").getByText("模拟面试",{exact:true}).click();
  await page.locator(".open-attempt").first().click();
  await page.locator(".review-item summary").first().click();
  const title = await page.locator(".review-question strong").first().innerText();
  await fits(page);
  await button(page,"重答本题").first().click();
  await expect(page.getByRole("log").getByText(title,{exact:true})).toBeVisible();
  await send(page,"新一次练习，回答应当独立保存。");
  await expect(page.getByText("同题对比")).toBeVisible();
  await fits(page);
  await capture(page,"compare-phone");
  await button(page,"查看练习记录").click();
  await expect(page.locator(".attempt")).toHaveCount(2);
  const sibling = await context.newPage();
  await sibling.goto("/");
  await sibling.locator("nav button").filter({hasText:"个人中心"}).click();
  await expect(sibling.locator(".attempt")).toHaveCount(2);
  await button(sibling,"退出登录").click();
  await expect(page.locator(".attempt")).toHaveCount(0);
  await expect(button(page,"登录个人中心")).toBeVisible();
});

test("daily plan, scheduled review and independent scenario practice",async ({page})=>{
  await page.setViewportSize({width:1366,height:900});
  await signIn(page,"daily"+Date.now());
  const nav = (name:string)=>page.locator(".study-nav button").filter({hasText:name});
  await nav("今日训练").click();
  await button(page,"设置目标岗位").click();
  await page.getByLabel("昵称").fill("林雨");
  await page.getByLabel("目标岗位").selectOption("前端工程师");
  await button(page,"保存资料").click();
  await expect(page.locator(".daily-tasks li")).toHaveCount(3);
  await button(page,"题库").click();
  await page.getByLabel("搜索题目").fill("闭包");
  await page.locator(".question").first().click();
  await button(page,"练习这道题").click();
  await send(page,"闭包会记住变量的词法环境。");
  await button(page,"加入错题本").click();
  await expect(page.getByRole("button",{name:/已在错题本/})).toBeVisible();
  await button(page,"今日训练").click();
  await expect(page.locator(".daily-tasks li")).toHaveCount(2);
  await expect(page.getByRole("progressbar",{name:"今日训练进度"})).toHaveAttribute("aria-valuenow","1");
  await expect(page.locator(".study-areas")).toContainText("手动加入");
  await expect(page.locator(".upcoming")).toContainText("明天复习");
  const title = await page.locator(".daily-tasks h3").first().innerText();
  expect(title).toContain("打印最后一个序号");
  await capture(page,"training");
  await button(page,"带入模拟").click();
  await expect(page.getByLabel("目标岗位")).toHaveValue("前端工程师");
  await expect(page.getByRole("checkbox")).toBeChecked();
  await page.getByRole("checkbox").uncheck();
  await expect(page.getByLabel("目标岗位")).toBeEditable();
  await page.keyboard.press("Escape");
  await page.reload();
  await expect(page.locator(".daily-tasks h3").first()).toHaveText(title);
  for (const width of [768,375,320]) {
    await page.setViewportSize({width,height:812});
    await fits(page);
    if(width===375) await capture(page,"training-phone");
    if(width===768) await capture(page,"training-tablet");
    await nav("错题本").click();
    await expect(button(page,"练变式")).toBeVisible();
    await fits(page);
    if(width===375) await capture(page,"scheduled-phone");
    await nav("今日训练").click();
  }
  await button(page,"开始练习").first().click();
  await expect(page.getByRole("log").getByText(title,{exact:true})).toBeVisible();
  await send(page,"所有回调共用同一绑定，使用块级声明将每次循环的值隔离。");
  await expect(page.locator(".review-body li").filter({hasText:"函数工厂隔离"})).toBeVisible();
  await expect(page.getByText("同题对比")).toHaveCount(0);
  await button(page,"今日训练").click();
  await expect(page.locator(".daily-tasks li")).toHaveCount(1);
  await button(page,"开始练习").click();
  await send(page,"我将先确认业务边界，再根据用户场景做取舍并验证。");
  await button(page,"今日训练").click();
  await expect(page.getByText("今天的训练目标已完成")).toBeVisible();
  await nav("错题本").click();
  await button(page,"标为掌握").click();
  await expect(page.getByText("已掌握 1")).toBeVisible();
  await nav("今日训练").click();
  await expect(page.locator(".upcoming li")).toHaveCount(0);
});
