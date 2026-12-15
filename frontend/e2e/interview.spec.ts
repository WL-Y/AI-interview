import { test, expect, type Page } from "@playwright/test";

async function begin(page: Page, voice = false) {
  await page.goto("/");
  await page.getByRole("button", { name: "模拟面试", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "前端开发" }).click();
  await page.locator("input[type=file]").setInputFiles({
    name: "sample.txt", mimeType: "text/plain",
    buffer: Buffer.from("前端开发 React TypeScript 渲染性能优化与浏览器缓存。".repeat(8)),
  });
  await page.getByRole("button", { name: "15 分钟" }).click();
  const rects = await page.getByRole("dialog").evaluate(dialog => {
    const button = dialog.querySelector(".primary")!;
    const hint = dialog.querySelector(".hint")!;
    return [button.getBoundingClientRect().top, hint.getBoundingClientRect().bottom];
  });
  expect(rects[0]).toBeGreaterThanOrEqual(rects[1]);
  if (process.env.CAPTURE_UI && voice) {
    const name = page.viewportSize()!.width > 900 ? "setup" : "setup-mobile";
    await page.screenshot({path:"../backend/.venv/"+name+".png"});
  }
  if (voice) await page.getByText("语音", { exact: true }).click();
  await page.getByRole("button", { name: "进入面试现场" }).click();
  await expect(page.getByLabel("输入回答")).toBeVisible();
}

test("voice draft, edit, stale callback, mixed modes, resume and finish", async ({ page }) => {
  await page.addInitScript(() => {
    class Speech {
      onresult?: (value: unknown) => void;
      onend?: () => void;
      start() {
        this.onresult?.({ results: [[{ transcript: "我使用虚拟列表" }]] });
      }
      abort() {
        setTimeout(() => this.onresult?.({ results: [[{ transcript: "过期语音" }]] }), 50);
      }
      stop() { this.onend?.(); }
    }
    Object.assign(window, { SpeechRecognition: Speech });
  });
  await begin(page, true);
  const draft = page.getByLabel("输入回答");
  if (process.env.CAPTURE_UI) await page.screenshot({ path: "../backend/.venv/desktop.png" });
  await page.getByText("开始录音").click();
  await expect(page.locator(".live-state")).toHaveText("正在听");
  await page.getByRole("button", {name:"停止录音",exact:true}).click();
  await expect(page.locator(".live-state")).toHaveText("待确认");
  await expect(draft).toHaveValue("我使用虚拟列表");
  await expect(page.getByText("我的回答", { exact: true })).toHaveCount(0);
  await draft.fill("我使用虚拟列表优化了渲染速度，控制设备和数据规模后比较掉帧率。");
  await page.getByLabel("发送回答").click();
  await expect(page.getByText("我的回答", { exact: true })).toHaveCount(1);
  await page.getByText("开始录音").click();
  await page.getByLabel("切换文字回答").click();
  await draft.fill("我主要使用 TypeScript 和 React，负责登录页面和首页渲染性能优化。");
  await page.getByLabel("发送回答").click();
  await expect(page.getByRole("heading", { name: /项目深挖/ })).toBeVisible();
  await expect(draft).toHaveValue("");
  await page.getByLabel("暂停面试").click();
  await expect(page.getByText("面试已暂停")).toBeVisible();
  await page.reload();
  await expect(page.getByText("面试已暂停")).toBeVisible();
  await page.getByRole("button", { name: "继续面试" }).last().click();
  await expect(page.getByText("我的回答", { exact: true })).toHaveCount(2);
  await page.getByLabel("切换语音回答").click();
  for (let i = 0; i < 18; i++) {
    if (await page.getByRole("button", { name: "生成复盘报告" }).isVisible()) break;
    await draft.fill("我在首页增加性能指标监控，通过相同设备上的首屏渲染耗时检验优化效果。" + i);
    const sent = page.waitForResponse(r => r.url().endsWith("/voice/send"));
    await page.getByLabel("发送回答").click();
    const response = await sent;
    expect(response.ok()).toBeTruthy();
    const result = await response.json();
    expect(result.delta).toBe(true);
    expect(result.transcript[0].role).toBe("candidate");
    expect(result.transcript.at(-1).role).toBe("interviewer");
    expect(result.answer_records).toHaveLength(1);
    if (result.is_done) break;
  }
  await page.getByRole("button", { name: "生成复盘报告" }).click();
  await expect(page.getByText("逐题复盘")).toBeVisible();
  if (process.env.CAPTURE_UI) await page.screenshot({path:"../backend/.venv/full-report.png"});
  await page.reload();
  await expect(page.getByText("逐题复盘")).toBeVisible();
  await expect(page.getByText("练习记录")).toBeVisible();
  const record = page.locator("details").first();
  if (!await record.evaluate(el => (el as HTMLDetailsElement).open)) await record.locator("summary").click();
  await expect(record).toHaveAttribute("open", "");
  if (process.env.CAPTURE_UI) await page.screenshot({path:"../backend/.venv/report.png"});
  await page.getByText("返回题库").click();
  await page.reload();
  await expect(page.getByRole("heading", {name:"面试题库"})).toBeVisible();
});

test("mobile text fallback without speech recognition", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 720 });
  await page.addInitScript(() => Object.assign(window, {
    SpeechRecognition: undefined, webkitSpeechRecognition: undefined,
  }));
  await begin(page, true);
  await expect(page.getByText(/当前浏览器不支持录音/)).toBeVisible();
  if (process.env.CAPTURE_UI) await page.screenshot({ path: "../backend/.venv/mobile.png" });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.getByLabel("输入回答").fill("测试文字兜底");
  await page.getByLabel("发送回答").click();
  await expect(page.getByText("测试文字兜底")).toBeVisible();
});

test("browse and save a question, practise it without a resume", async ({ page }) => {
  await page.setViewportSize({width:1440,height:920});
  await page.goto("/");
  await expect(page.getByText("1150 道题", {exact:true})).toBeVisible();
  if (process.env.CAPTURE_UI) await page.screenshot({path:"../backend/.venv/library.png"});
  await page.setViewportSize({width:375,height:812});
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  if (process.env.CAPTURE_UI) await page.screenshot({path:"../backend/.venv/phone.png"});
  await page.getByRole("button", {name:"更多岗位方向"}).click();
  await expect.poll(()=>page.locator(".role-list").evaluate(el=>el.scrollLeft)).toBeGreaterThan(0);
  await page.getByRole("button", {name:"前端开发",exact:true}).click();
  await page.getByLabel("题目难度").selectOption("3");
  await page.getByLabel("搜索题目").fill("闭包");
  const row = page.locator(".questions li").first();
  await expect(row).toContainText("闭包");
  await row.getByLabel("收藏题目").click();
  await page.reload();
  await page.getByRole("button",{name:/我的收藏/}).click();
  await expect(page.locator(".questions li")).toHaveCount(1);
  const title=await row.locator("strong").innerText();
  await row.getByText(title).click();
  await page.getByText("练习这道题").click();
  await expect(page.getByRole("log").getByText(title, {exact:true})).toBeVisible();
  await page.getByLabel("输入回答").fill("内部函数可以在外部函数调用结束后继续访问词法环境中的变量。");
  await page.getByLabel("发送回答").click();
  await page.getByRole("button",{name:"生成复盘报告"}).click();
  await expect(page.getByText("逐题复盘")).toBeVisible();
  await expect(page.getByRole("listitem").filter({hasText:"计数器说明"})).toBeVisible();
  if (process.env.CAPTURE_UI) await page.screenshot({path:"../backend/.venv/single.png",fullPage:true});
  await page.getByRole("button", {name:"再练本题"}).click();
  await expect(page.getByRole("log").getByText(title, {exact:true})).toBeVisible();
  await expect(page.getByLabel("输入回答")).toHaveValue("");
  await page.getByLabel("结束面试").click();
  await page.getByText("退出练习").click();
  await expect(page.getByRole("heading", {name:"面试题库"})).toBeVisible();
});

test("keyboard search, pagination, reset, role-specific setup and privacy", async ({page}) => {
  await page.goto("/");
  await expect(page.getByText("1150 道题", {exact:true})).toBeVisible();
  await page.keyboard.press("/");
  await expect(page.getByLabel("搜索题目")).toBeFocused();
  await page.getByLabel("搜索题目").fill("不存在的测试题abc");
  await page.getByText("清空筛选").click();
  await page.getByLabel("下一页").click();
  await expect(page.getByText(/第 11–20 题/)).toBeVisible();
  await page.getByRole("button",{name:/数据分析/}).filter({hasText:"189"}).first().click();
  await page.locator(".question").first().click();
  await page.getByText("模拟该岗位面试").click();
  await expect(page.getByLabel("目标岗位")).toHaveValue("数据分析师");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.setViewportSize({width:320,height:640});
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});

test("search by knowledge topic and open the supporting reference after practice", async ({page}) => {
  await page.goto("/");
  await page.getByLabel("搜索题目").fill("辛普森悖论");
  await expect(page.locator(".questions li")).toHaveCount(6);
  await page.locator(".question").filter({hasText:"合计退款率"}).click();
  const ref = page.getByRole("link", {name:"查看参考资料"});
  await expect(ref).toHaveAttribute("href", /^https:\/\/stats\.stackexchange\.com\/questions\/78255\//);
  const href = await ref.getAttribute("href");
  await page.getByText("练习这道题").click();
  await page.getByLabel("输入回答").fill("先把两个店的退款笔数相加，再除以两家店的总订单数。");
  await page.getByLabel("发送回答").click();
  await page.getByRole("button", {name:"生成复盘报告"}).click();
  await expect(page.getByText("逐题复盘")).toBeVisible();
  await expect(ref).toHaveAttribute("href", href!);
});

test("expanded catalogue shows new topics, reference links and independent exercises", async ({ page }) => {
  await page.goto("/");
  const search = page.getByLabel("搜索题目");
  for (const topic of ["概率校准与可靠性曲线", "企业客户定制与标准化", "游标分页与稳定排序",
      "增量取数与迟到记录", "网页字体加载与文本展示", "Pod中断预算与节点维护"]) {
    await search.fill(topic);
    await expect(page.locator(".questions li")).toHaveCount(5);
  }
  await page.locator(".question").filter({hasText:"Deployment"}).first().click();
  await expect(page.getByRole("link",{name:"查看参考资料"})).toHaveAttribute("href",
    "https://kubernetes.io/docs/concepts/workloads/pods/disruptions/");
  await page.getByText("练习这道题").click();
  await expect(page.getByRole("log")).toContainText("Deployment");
  await page.getByLabel("输入回答").fill("PDB 限制的是受支持的驱逐操作，滚动更新要看 Deployment 自身的更新策略。");
  await page.getByLabel("发送回答").click();
  await page.getByRole("button", {name:"生成复盘报告"}).click();
  await expect(page.getByRole("listitem").filter({hasText:"maxSurge"})).toBeVisible();
});

test("pinned GitHub source survives practice and report reload", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("搜索题目").fill("script defer");
  await page.locator(".question").filter({hasText:"<script defer>"}).first().click();
  const source = page.getByRole("link", { name: "查看题源" });
  await expect(source).toHaveAttribute("href", /^https:\/\/github\.com\/.+\/blob\/[a-f0-9]{40}\/.+#L67$/);
  const href = await source.getAttribute("href");
  await page.getByText("练习这道题").click();
  await page.getByLabel("输入回答").fill("普通脚本阻塞解析，defer 延后执行，async 下载完成后执行。");
  await page.getByLabel("发送回答").click();
  await page.getByRole("button", { name: "生成复盘报告" }).click();
  await expect(page.getByText("逐题复盘")).toBeVisible();
  await page.reload();
  const sourced = page.locator('details:has(a[href*="github.com"])').first();
  if (!await sourced.evaluate(el => (el as HTMLDetailsElement).open)) await sourced.locator("summary").click();
  await expect(sourced.getByRole("link", { name: "查看 GitHub 题源" })).toHaveAttribute("href", href!);
});
