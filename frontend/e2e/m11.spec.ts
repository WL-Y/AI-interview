import { test, expect } from "@playwright/test";

test("M11 style, turn label and grouped quote navigation with a simulated model response", async ({page}) => {
  await page.setViewportSize({width:390,height:844});
  await page.goto("/");
  await page.getByRole("button", {name:"模拟面试",exact:true}).click();
  const dialog = page.getByRole("dialog");
  const picker = dialog.getByRole("group", {name:"面试官风格"});
  await expect(picker.getByRole("button", {name:"专业型"})).toHaveAttribute("aria-pressed","true");
  await picker.getByRole("button", {name:"引导型"}).press("Space");
  await expect(dialog.getByRole("button", {name:"标准",exact:true})).toHaveAttribute("aria-pressed","true");
  await dialog.getByRole("button", {name:"前端开发"}).click();
  await page.locator("input[type=file]").setInputFiles({
    name:"sample.txt",mimeType:"text/plain",buffer:Buffer.from("前端开发 React 项目优化。".repeat(12)),
  });
  for (const width of [390,768,1280]) {
    await page.setViewportSize({width,height:844});
    await picker.scrollIntoViewIfNeeded();
    expect(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
    if (process.env.CAPTURE_UI) await page.screenshot({path:"../backend/.venv/m11-setup-"+width+".png"});
  }
  const created = page.waitForResponse(r=>r.url().endsWith("/interview/create"));
  await dialog.getByRole("button", {name:"进入面试现场"}).click();
  expect((await (await created).json()).interviewer_style).toBe("guided");
  await expect(page.getByLabel("输入回答")).toBeVisible();
  const send = async (text:string) => {
    await page.getByLabel("输入回答").fill(text);
    await page.getByLabel("发送回答").click();
    await expect(page.getByLabel("输入回答")).toBeEnabled();
  };
  for (let i=0;i<3;i++) await send("我负责首页性能优化，使用 React 和 TypeScript。");
  await expect(page.getByRole("heading",{name:"项目深挖"})).toBeVisible();
  const probe = "你本人具体做了哪项决定？";
  // The test server never sends data to a model. Supply the two model-dependent UI payloads.
  await page.route("**/send", async route=>{
    const response = await route.fetch();
    const json = await response.json();
    json.progress.follow_up_index = 1;
    json.progress.main_question_number = 4;
    json.transcript.at(-1).content = probe;
    await route.fulfill({response,json});
  });
  await page.setViewportSize({width:390,height:844});
  await send("🧭我用性能轨迹定位了瓶颈。");
  await expect(page.locator(".room-title")).toContainText("第 4 题 · 追问 1");
  await expect(page.getByRole("log").getByText(probe)).toBeVisible();
  await expect(page.getByRole("log").getByText(probe)).toBeInViewport();
  if (process.env.CAPTURE_UI) await page.screenshot({path:"../backend/.venv/m11-turn.png"});
  await page.unroute("**/send");
  await send("我决定推迟加载非首屏图片。");
  await page.route("**/finish",async route=>{
    const response = await route.fetch();
    const json = await response.json();
    const child = json.answer_records.pop();
    const root = json.answer_records.at(-1);
    root.mastery = {score:3.5,confirmed:1,state:"supplemented"};
    root.evidence_spans = [{start:3,end:7}];
    root.follow_ups = [{...child,question_text:probe,follow_up_index:1,evidence_spans:[{start:3,end:7}]}];
    const row = json.scorecard.dimension_scores.find((r:{dimension:string})=>r.dimension===root.dimension);
    Object.assign(row,{question_id:root.question_id,span:root.evidence_spans[0],quote:"性能轨迹"});
    await route.fulfill({response,json});
  });
  await page.getByLabel("结束面试").click();
  await page.getByRole("button",{name:"结束并生成报告"}).click();
  await expect(page.locator(".review-item")).toHaveCount(4);
  await page.getByRole("button",{name:"查看第 4 题依据"}).click();
  await expect(page.locator("mark:focus")).toHaveText("性能轨迹");
  await expect(page.locator(".follow-up mark")).toHaveText("推迟加载");
  await expect(page.locator(".review-item[open] .criteria")).toHaveCount(1);
  await expect(page.locator(".review-item[open] summary")).toContainText("首答评分");
  await expect(page.getByText("综合掌握度 · 3.5 / 5")).toBeVisible();
  await expect(page.getByText(/正式成绩和错题收录仍以首答为准/)).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  if (process.env.CAPTURE_UI) await page.screenshot({path:"../backend/.venv/m11-report.png"});
});

test("the full interview remains available with interviewer styles disabled", async ({page})=>{
  await page.route("**/api/interview/options", route=>route.fulfill({json:{styles_enabled:false}}));
  await page.goto("/");
  const options = page.waitForResponse(r=>r.url().endsWith("/interview/options"));
  await page.getByRole("button",{name:"模拟面试",exact:true}).click();
  await options;
  await expect(page.getByRole("dialog").getByText("面试难度")).toBeVisible();
  await expect(page.getByRole("group",{name:"面试官风格"})).toHaveCount(0);
});
