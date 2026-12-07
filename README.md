# AI 资讯日报

每天抓取过去 24 小时内的 AI 资讯，生成中文标题和摘要，经完整性校验后推送到飞书，并保留只增不覆盖的月度 JSON 归档。

## 定时策略

- 每日北京时间 **07:13**（UTC `13 23 * * *`），错峰避开 GitHub Actions 整点调度拥堵。
- 定时任务异常失败时通过飞书发送失败兜底告警，并在 Actions `$GITHUB_STEP_SUMMARY` 输出数据源健康度与延迟报告。

## 数据源

1. AIHOT (`https://aihot.news/`) 官方 API 每日精选
2. Hacker News 热门榜和 Algolia 近期索引
3. Reddit 的 `r/artificial`、`r/MachineLearning`、`r/LocalLLaMA`、`r/singularity`（多级容错：Reddit JSON → Arctic Shift API → Reddit RSS → Google News RSS）
4. `config/feeds.json` 中配置的官方博客、科技媒体和 arXiv RSS

所有来源统一执行发布时间过滤和 URL 规范化去重。缺少发布时间的内容不会进入日报。

## 质量控制

1. 严格限制在滚动 24 小时窗口内
2. 移除跟踪参数后进行跨来源去重
3. DeepSeek 批量生成失败时自动重试缺失条目，少量无法补全的条目支持受控跳过
4. 中文标题或摘要缺失时停止推送
5. 推送前复核时间、重复项、中文内容和实际条数
6. 飞书 HTTP 与业务返回码均成功才视为推送完成

## 月度归档

每次成功运行后，`python -m scripts.archive_run` 会按 `Asia/Shanghai` 日期生成只增不覆盖归档包：

`archive_bundle/ai-news-daily/YYYY-MM/YYYY-MM-DD/<HHMM>_run-<run_id>/{result.json, run-meta.json, delivery.json}`

- 工作流自动上传 **90 天 GitHub Actions Artifact**。
- 当配置了 `ARCHIVE_REPO_DEPLOY_KEY`（推荐，仅限 `SuperAvenger/ops-data-archive` 单仓读写 SSH Deploy Key）或 `ARCHIVE_REPO_TOKEN`（细粒度 PAT）时，自动追加同步至集中私有归档仓。

## GitHub Secrets

1. `FEISHU_WEBHOOK`：飞书群机器人 Webhook（必填）
2. `DEEPSEEK_API_KEY`：DeepSeek API Key（必填）
3. `ARCHIVE_REPO_DEPLOY_KEY` / `ARCHIVE_REPO_TOKEN`：私有归档仓库 `SuperAvenger/ops-data-archive` 写入凭据（可选，优先使用 Deploy Key）

## 可选环境变量

1. `DEEPSEEK_MODEL`，默认 `deepseek-v4-flash`
2. `APP_TIMEZONE`，默认 `Asia/Shanghai`
3. `LOOKBACK_HOURS`，默认 `24`
4. `MAX_TOTAL_ITEMS`，默认 `20`
5. `OUTPUT_DIR`，默认 `./output`

## 本地验证

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
# 需要真实凭据时再运行主流程：
python -m scripts.fetch_and_push
```
