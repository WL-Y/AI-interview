# 中文面试题来源与更新

题干选自 [H5BP 前端面试问题中文版](https://github.com/h5bp/Front-end-Developer-Interview-Questions/blob/df6ff7e66a42a3e645f3511e643f42e6288b634b/src/translations/chinese/README.md)、[JavaGuide](https://github.com/Snailclimb/JavaGuide/tree/2396368b87f709950cac95fe9eea75afa9230515) 和 [guocong-bincai 的 AI Interview Guide](https://github.com/guocong-bincai/ai-interview-guide/tree/6812acd82fd4a3644f2a1aeacff2f7a5a8da53d1)。感谢原作者和贡献者。

| 原项目及固定提交 | 收录内容 | 题数 | 上游许可 |
| --- | --- | ---: | --- |
| H5BP · `df6ff7e6` | 前端开发、项目经验、网络 | 53 | [MIT](LICENSE-h5bp.txt) |
| JavaGuide · `2396368b` | Java 基础、MySQL、Redis | 78 | [Apache-2.0](LICENSE-java.txt) |
| AI Interview Guide · `6812acd8` | RAG、Transformer 等算法题 | 48 | [MIT](LICENSE-ai.txt) |
| AI Interview Guide · `6812acd8` | AI 产品评估、成本与质量 | 13 | [MIT](LICENSE-ai.txt) |

**修改说明**  本项目从 7 份原文中选取题目标题或列表项，删除 Markdown 标记、题号和星标，按需补充技术名称以便脱离原文独立阅读。岗位、技能、阶段映射和难度由本项目标注。没有导入原文答案、代码、图片或整篇教程。上游许可和版权声明随数据保留，分发时请一并保留本说明和相应许可。

[questions.json](questions.json) 的 `sources` 保存完整提交与文件路径。每道题的 `id` 由文件代号与原始行号组成，例如 `web:36` 对应 [H5BP 中文版第 36 行](https://github.com/h5bp/Front-end-Developer-Interview-Questions/blob/df6ff7e66a42a3e645f3511e643f42e6288b634b/src/translations/chinese/README.md#L36)。面试报告仅对直接采用的题干显示出处。模型只参考或改写题目时，不绑定原题链接或专属参考要点。

## 复现和更新

应用直接读取已随项目提供的 JSON。面试时不访问 GitHub，也不会向 GitHub 发送简历或回答。用户点开题源链接时，浏览器才会访问原文。

在项目根目录执行以下命令，可按固定版本重新生成题库与许可证副本。

```bash
python backend/scripts/import_questions.py
```

离线复现可附加 `--source-dir <目录>`。将原始题源与许可按 `仓库代号-路径` 保存到该目录，路径中的斜杠改为下划线，例如 `h5bp-src_translations_chinese_README.md`。保留原始字节和换行，否则 SHA-256 校验会失败。

更新版本时先检查上游许可、署名和变更，再修改 [导入脚本](../../scripts/import_questions.py) 中的提交、文件校验值和选择行。逐条确认题干能脱离原文独立提问，检查岗位与难度，重跑脚本并审阅 JSON 差异。更换提交时行号可能变化，已生成的回答记录保留当时的题干与链接。同步检查 [answer_guides.json](../answer_guides.json) 的题号与对应内容。最后在 `backend` 目录运行 `python -m pytest -q` 并重启后端以重新加载缓存。
