# CoinMarketCap Data Sync

利用 GitHub Actions 海外网络定时拉取 CoinMarketCap 原始 JSON 数据，并通过 **HTTP（gzip 压缩）** 或 **SSH/SCP** 推送至国内服务器，作为 `super-performance` 在国内环境直连 CoinMarketCap 失败时的自动降级数据源。

同步脚本 `scripts/sync_cmc_data.py` 基于纯 Python 标准库实现，零外部依赖，自带指数退避重试与接口节流。

## 同步数据清单

默认每次同步共拉取 **13 个** 快照文件（默认币种 ID：`1` BTC、`1027` ETH、`5426` SOL、`1975` LINK）：

| 序号 | 快照文件 | 用途说明 |
| ---- | -------- | -------- |
| 1 | `fear_greed.json` | 加密货币恐惧与贪婪指数全历史曲线（2013-04-29 至今） |
| 2 | `puell_multiple_ALL.json` | Puell Multiple 矿工收益周期指标（全历史 `ALL`） |
| 3 | `puell_multiple_1y.json` | Puell Multiple 矿工收益周期指标（近 1 年 `1y`） |
| 4 | `market_cycles_latest.json` | 加密市场周期最新综合状态 |
| 5 | `market_cycles_indicator.json` | 加密市场周期多指标一览表 |
| 6 | `pi_cycle_top_ALL.json` | Pi Cycle Top 逃顶指标（全历史 `ALL`） |
| 7 | `pi_cycle_top_1y.json` | Pi Cycle Top 逃顶指标（近 1 年 `1y`） |
| 8 | `rainbow_ALL.json` | 比特币彩虹图数据（全历史 `ALL`） |
| 9 | `rainbow_1y.json` | 比特币彩虹图数据（近 1 年 `1y`） |
| 10 | `cryptocurrency_detail_1.json` | **BTC**（ID `1`）全历史日线行情 |
| 11 | `cryptocurrency_detail_1027.json` | **ETH**（ID `1027`）全历史日线行情 |
| 12 | `cryptocurrency_detail_5426.json` | **SOL**（ID `5426`）全历史日线行情 |
| 13 | `cryptocurrency_detail_1975.json` | **LINK**（ID `1975`）全历史日线行情 |

> 说明：写入目录时还会自动生成 `_meta.json` 记录最近同步时间与各文件元数据，状态接口中的 `file_count` 仅统计上述数据快照文件。

## 快速配置

### 1. 服务端配置（`super-performance`）

首先生成一个随机鉴权 Token：

```bash
openssl rand -hex 32
```

在国内服务器的运行环境（如 `.env`、Docker Compose 或 systemd 配置）中设置以下环境变量：

| 环境变量 | 是否必填 | 默认值 | 说明 |
| -------- | -------- | ------ | ---- |
| `CMC_SYNC_TOKEN` | HTTP 模式必填 | 无 | 接收 `/api/cmc-sync/upload` 推送的鉴权 Token（与 GitHub Secret 保持一致） |
| `CMC_DATA_SOURCE` | 可选 | `remote_first` | 数据读取模式：`remote_first`（优先直连，失败自动降级本地快照）、`cache_first`（优先读本地快照）、`cache_only`（仅读本地快照）、`remote_only`（仅直连） |
| `CMC_CACHE_DIR` | 可选 | `<项目根目录>/data/cmc_cache` | 本地快照存储目录（请勿设置在部署时会被清空的目录） |
| `CMC_CACHE_MAX_AGE_HOURS` | 可选 | `72` | 本地快照被视为“新鲜”的最大时长（小时） |

### 2. GitHub Actions Secrets 配置

进入本仓库的 **Settings → Secrets and variables → Actions → New repository secret**，按需选择以下**任意一种**推送方式（若同时配置，优先走方式 A）：

#### 方式 A：HTTP 推送（推荐）

通过 gzip 压缩一次性推送至服务端接口，推送完成后服务端会自动清理 CRYPTO 相关内存缓存，新数据立即生效。

| Secret 名称 | 是否必填 | 说明 |
| ----------- | -------- | ---- |
| `CMC_PUSH_URL` | 必填 | 服务端接收接口完整 URL，例如 `https://your-domain.example.com/api/cmc-sync/upload` |
| `CMC_SYNC_TOKEN` | 必填 | 与服务端 `CMC_SYNC_TOKEN` 一致的鉴权 Token |

#### 方式 B：SSH/SCP 推送

适用于服务器未暴露 HTTP 上传接口的场景，工作流会将拉取的 JSON 文件通过 SCP 直接拷贝到服务器快照目录。

| Secret 名称 | 是否必填 | 说明 |
| ----------- | -------- | ---- |
| `SSH_HOST` | 必填 | 服务器 IP 或域名 |
| `SSH_USER` | 必填 | SSH 登录用户名 |
| `SSH_PRIVATE_KEY` | 必填 | SSH 私钥全文 |
| `SSH_TARGET_DIR` | 必填 | 服务器上的目标快照目录（如 `/path/to/super-performance/data/cmc_cache`） |
| `SSH_PORT` | 可选 | SSH 端口，默认 `22` |

## 运行与验证

### 自动定时计划

工作流 `.github/workflows/sync-cmc-data.yml` 默认每天自动执行两次：

- **UTC `00:15` / `12:15`**（对应 **北京时间 `08:15` / `20:15`**）

### 手动触发

1. 打开仓库页面的 **Actions** 标签页。
2. 在左侧选择 **Sync CoinMarketCap Data**。
3. 点击右上角 **Run workflow**，可保持默认或自定义 `coin_ids`（逗号分隔的 CMC 币种 ID，默认 `1,1027,5426,1975`）。

### 验证同步状态

推送完成后，可请求服务端状态接口检查快照数量与文件年龄：

```bash
curl -s https://your-domain.example.com/api/cmc-sync/status | python3 -m json.tool
```

正常情况下返回 JSON 中 `data.file_count` 应为 `13`，并包含 `last_synced_at` 与各快照文件的 `size_bytes`、`mtime`、`age_hours` 等信息：

```json
{
  "code": 0,
  "msg": "success",
  "data": {
    "data_source_mode": "remote_first",
    "file_count": 13,
    "last_synced_at": "2026-12-14T00:15:30Z",
    "files": { "...": "..." }
  }
}
```

## 本地测试示例

在可访问 `api.coinmarketcap.com` 的环境中，可直接运行脚本进行本地验证：

```bash
# 1. 仅拉取并落盘到本地目录
python3 scripts/sync_cmc_data.py --output-dir cmc_out

# 2. 自定义币种并落盘
python3 scripts/sync_cmc_data.py --output-dir cmc_out --coin-ids 1,1027,5426,1975

# 3. 拉取并通过 HTTP（gzip）推送到目标服务器
python3 scripts/sync_cmc_data.py \
  --push-url https://your-domain.example.com/api/cmc-sync/upload \
  --token "$CMC_SYNC_TOKEN"
```
