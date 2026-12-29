# 估值监测自动工作流

工作流每天收盘后更新十个指数的 PE-TTM、PB、R、GI，重放各自的最高收益历史规则，计算当前区间位置，并生成 HTML 邮件。

每只指数的卡片在原有主策略判断之外，还包含 **GI 与 R 两项补充评估**：使用与日报同一估值源的历史回测中，各指标总利润最高规则，显示现值、买卖线、当前区域、规则状态、区间位置及同源回测年化/回撤/盈利笔数。红利使用其最佳扩展历史分位规则。规则保存在 `config/gi_r_assessments.json`，仅作历史刻度展示，不改变主策略状态与新信号提醒。

## 国家队公开披露持仓

每只 A 股指数还显示核心、宽口径两套国家队持仓：报告期直接持有成分股的金额、估算自由流通市值占比、2015年以来直接持股代理峰值及当前距峰值的百分点。港股通科技、标普500、纳指100标记“不适用”。数据从 `data/national_team/report.json` 读取；完整口径、ETF明细、来源和误差见 `reports/national_team/report.md`。

这里的“国家队”是公开披露可识别下限，不是官方全量账户。直接股合计来自公开定期报告的第三方汇总；ETF 只在基金年报逐名披露，三季报没有具名余额，故 ETF 只能展示 2025-12-31 的具名历史值并标注已过时，不计入当前合计。自由流通市值历史分母用中证/国证官方当前值按指数点位缩放估算，历史成分按最新名单回看。不要将这份历史代理序列用于判断国家队每日买卖。

每次联网运行日报时，程序从 `data/national_team/direct_positions.csv` 读取最近报告期的成分股级披露股数，批量取得最新价，逐只重估核心、宽口径金额；同时实时读取中证/国证官网当日自由流通市值作分母，算出当日占比及与季度披露峰值的差距。结果单独标为“每日收盘重估”，并注明价格覆盖数；它与“最近一期定期报告披露值”同时显示。该数值会随行情涨跌，不代表当日真实买卖。行情或官网暂时失败时，沿用上次成功发信后保存在 `state/monitor_state.json` 的重估结果并标记“沿用上次重估”，不会把旧值写成当日值，也不会阻断其余日报发信。

日度重估不改变持仓数量。新季度报告发布以后，需要先用 `analysis/fetch_national_stats.py`、`analysis/fetch_index_official.py` 和 `analysis/build_direct_positions.py` 更新披露股数及基准日期，再运行 `build_national_team_artifact.py`；ETF具名余额仍只在基金年报发布后人工核验。

## 当前监测对象

创业板指、沪深300、科创50、中证港股通科技、中证红利低波动、中证消费龙头、中证全指医药、中证煤炭、标普500、纳斯达克100。阈值是各自可得历史样本内优化结果，存在过拟合风险；消费龙头估值历史约5.1年，其余多数约10年。中证煤炭最优指标为GI原始阈值，只有4次往返，报告另做时间留出检查。

## 先做一次不发信的测试

```powershell
powershell -ExecutionPolicy Bypass -File scripts/run_monitor.ps1 -DryRun -Offline
```

查看 `reports/monitor/daily_YYYY-MM-DD.html` 和 `reports/monitor/latest.json`。去掉 `-Offline` 会联网刷新。

## 配置邮箱

云端正式配置已写入 `.github/workflows/daily-valuation-monitor.yml`：Gmail `smtp.gmail.com:587`、STARTTLS。收件地址放在 GitHub Secret 中，不写进仓库，避免仓库公开时泄露个人邮箱。

在 GitHub 仓库 `Settings → Secrets and variables → Actions → Repository secrets` 添加三个 Secret：

- `GMAIL_USERNAME`：完整的 Gmail 发件地址。
- `GMAIL_APP_PASSWORD`：Google 账号开启两步验证后生成的16位应用专用密码，不是 Google 登录密码。
- `MONITOR_RECIPIENTS`：收件邮箱；多个地址用英文逗号分隔。

工作流把这两个 Secret 映射到程序读取的 `SMTP_USERNAME` 和 `SMTP_PASSWORD`。Secret 内容不会出现在日志中。

本地调试可复制 `config/email.example.env` 为项目根目录的 `.env.monitor`。该文件已被 `.gitignore` 忽略；Gmail 对应 `SMTP_HOST=smtp.gmail.com`、`SMTP_PORT=587`、`SMTP_SECURITY=starttls`、`SMTP_SENDER` 为完整 Gmail 地址、`MONITOR_RECIPIENTS` 为你的收件地址。

## 手动正式发送

```powershell
powershell -ExecutionPolicy Bypass -File scripts/run_monitor.ps1
```

脚本默认只在最新估值日为当天时发送；节假日或数据源尚未更新时跳过，避免把旧数据写成今天。`-ForceSend` 可强制发送最新快照，仅用于测试。

## GitHub Actions 云端自动运行

把项目推送到 GitHub 仓库并添加上述两个 Secrets 后，在 `Actions → Daily valuation monitor` 可手动运行。第一次验证建议把 `force_send` 勾成 true，并保持 `dry_run=false`，这样即使最新数据日是周末前一交易日也会发一封测试邮件。成功后仓库会出现一次 `valuation-monitor[bot]` 的状态提交。

定时规则为 `30 10 * * 1-5`（UTC），即北京时间周一至周五18:30。GitHub 托管运行器可能排队延迟数分钟；节假日脚本检测到数据日期未更新会跳过发信。每次运行的 HTML/JSON 报告保留为30天可下载 Artifact。

### 防漏发：本机准点触发＋云端宽窗口后备

GitHub 免费 `schedule` 只承诺尽力触发。本仓库已观测到定时事件被延迟约10小时，盘前运行看到的数据仍是前一交易日，因而没有当天邮件。仅增加 GitHub cron 不能保证准点。

Windows 本机安装 `ValueInvestGitHubDispatch` 计划任务：周一至周五本地18:30、18:50、19:30、20:30调用 `scripts/dispatch_github_monitor.ps1`，用已登录的 Git 凭据向 GitHub API 发起 `workflow_dispatch`；脚本不保存或输出令牌，并由 GitHub Desktop 自带的 Git 查找凭据。每次 dispatch 后仍由 GitHub Actions 刷新数据、计算并发信。该任务要求本机开机且当前 Windows 用户已登录。重新注册可运行 `powershell -ExecutionPolicy Bypass -File scripts/install_github_dispatch_task.ps1`。

云端工作流同时保留准点带（10:30、11:45、13:15 UTC）和早盘前移带（00:20、01:45、03:15 UTC）。后者在GitHub正常准点时因A股尚未收盘而跳过，若再次出现约10小时延迟则落入北京晚间窗口，作为本机不能运行时的后备。

多个触发器可能基于同一个旧事件SHA运行，因此发信前还会绕过缓存读取 `main` 分支最新 `state/monitor_state.json`，只比较 `last_sent_as_of`；只要任一触发器已成功发过同一数据日，其余全部跳过。状态提交前先变基到最新 `main`，避免代码或报告提交造成非快进推送失败。

## 可选：本机 Windows 任务计划

```powershell
powershell -ExecutionPolicy Bypass -File scripts/install_monitor_task.ps1 -At 18:30
```

任务名 `ValueInvestDailyMonitor`，周一至周五在 Windows 当前时区运行。本机时区已确认是中国标准时间。日志写入 `logs/monitor.log`。状态文件 `state/monitor_state.json` 只在正式发送成功后更新，因此重复运行不会把持续持仓误报成新的买入信号；第一次正式运行只建立基线。云端与本地不要同时启用，避免重复邮件。

## 概率的含义

邮件使用冠军指标的扩展历史便宜度分位，把每个历史时点只按当时已知数据分为十档，取与当前同档的周度样本，观察次日收盘买入后约126和252个交易日的全收益，并扣除约0.10%双边成本。上涨/下跌是这些重叠历史样本的频率，不是未来概率保证。样本少或集中在单一牛熊阶段时置信度低；科创50、港股通科技和当前处于极端档位的红利尤其应谨慎解读。

## 数据刷新与失败保护

- A股和红利等：蛋卷公开历史 PE/PB/ROE 与最新日度快照。
- 中证煤炭399998：蛋卷`SZ399998`周度PE/PB，回报和成交使用中证官网H20596全收益；GI使用中国10年国债收益率。详见`reports/coal_index/report.md`。
- 港股通科技：公开估值页的 PE-TTM/PB 日系列，周度取样回测，最新日值用于日常提醒。
- 红利低波：蛋卷周度PE/PB；消费龙头：xushilu日度PE/PB取样到周；两者回报使用中证官方全收益H20269/H21068。
- 标普500、纳指100：蛋卷周度PE/PB；GI使用美国10年期国债收益率。公开源无总收益指数直连，回报用腾讯价格指数加当前股息率固定应计作近似，结果会与真实全收益有偏差。
- 全收益序列：中证指数公司官方接口增量更新，腾讯提供创业板R和交易日历。
- 每个响应先写临时文件再原子替换；单个源失败时保留上次缓存，日报会显示真实估值日期。

## 重新校准最佳指标

研究脚本 `analysis/*graham*.py` 可重新运行参数网格。当前自动日报只执行已审核并写入配置的规则，不会因为某个月样本内冠军变化就自动把交易阈值改成新值，以免追逐噪声。后续可增加月度只读复核邮件，再由人工决定是否升级配置。
