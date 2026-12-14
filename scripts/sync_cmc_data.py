#!/usr/bin/env python3
"""
CoinMarketCap 数据同步脚本（纯 Python 标准库，零外部依赖）

运行环境：GitHub Actions（海外网络，无需科学上网）或任意可访问 api.coinmarketcap.com 的机器。
支持两种推送方式：
  1. HTTP 推送模式：通过 --push-url / CMC_PUSH_URL 将 gzip 压缩后的全部快照一次性 POST 到
     国内服务器的 /api/cmc-sync/upload 接口。
  2. 本地落盘模式：通过 --output-dir 将所有 JSON 写入本地目录（可配合 GitHub Actions SCP 推送到
     服务器的 data/cmc_cache/ 目录，或在本地开发测试）。

示例：
  # 推送到国内服务器接口
  python3 scripts/sync_cmc_data.py \
      --push-url https://your-server.example.com/api/cmc-sync/upload \
      --token "$CMC_SYNC_TOKEN"

  # 仅落盘到本地目录（用于 SCP 或本地测试）
  python3 scripts/sync_cmc_data.py --output-dir data/cmc_cache
"""

import argparse
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

DEFAULT_COIN_IDS = ["1", "1027", "5426", "1975"]  # BTC, ETH, SOL, LINK
FEAR_GREED_START_TS = 1367193600  # 2013-04-29
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def build_endpoints(coin_ids: List[str], now_ts: int) -> List[Tuple[str, str]]:
    """构造需要同步的全部 CMC 接口清单"""
    endpoints: List[Tuple[str, str]] = [
        (
            "fear_greed",
            f"https://api.coinmarketcap.com/data-api/v3/fear-greed/chart"
            f"?start={FEAR_GREED_START_TS}&end={now_ts}&convertId=2781",
        ),
        (
            "puell_multiple_ALL",
            "https://api.coinmarketcap.com/data-api/v3/market-cycles/puell-multiple?range=ALL&convertId=2781",
        ),
        (
            "puell_multiple_1y",
            "https://api.coinmarketcap.com/data-api/v3/market-cycles/puell-multiple?range=1y&convertId=2781",
        ),
        (
            "market_cycles_latest",
            "https://api.coinmarketcap.com/data-api/v3/market-cycles/latest?convertId=2781",
        ),
        (
            "market_cycles_indicator",
            "https://api.coinmarketcap.com/data-api/v3/market-cycles/indicators"
            "?convertId=2781&sortBy=index&sortType=asc",
        ),
        (
            "pi_cycle_top_ALL",
            "https://api.coinmarketcap.com/data-api/v3/market-cycles/pi-cycle-top?range=ALL&convertId=2781",
        ),
        (
            "pi_cycle_top_1y",
            "https://api.coinmarketcap.com/data-api/v3/market-cycles/pi-cycle-top?range=1y&convertId=2781",
        ),
        (
            "rainbow_ALL",
            "https://api.coinmarketcap.com/data-api/v3/market-cycles/rainbow?range=ALL&convertId=2781",
        ),
        (
            "rainbow_1y",
            "https://api.coinmarketcap.com/data-api/v3/market-cycles/rainbow?range=1y&convertId=2781",
        ),
    ]
    for cid in coin_ids:
        cid = cid.strip()
        if cid:
            endpoints.append((
                f"cryptocurrency_detail_{cid}",
                f"https://api.coinmarketcap.com/data-api/v3.3/cryptocurrency/detail/chart"
                f"?id={cid}&interval=1d&convertId=2781&range=ALL",
            ))
    return endpoints


def fetch_json_with_retry(url: str, retries: int = 3, timeout: float = 20.0) -> Dict[str, Any]:
    """带指数退避重试的 JSON GET 请求"""
    last_err: Exception = RuntimeError("unknown error")
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict) or not data.get("data"):
                    raise ValueError(f"empty or malformed data field: {str(data)[:160]}")
                status = data.get("status")
                if isinstance(status, dict):
                    err_code = str(status.get("error_code", "0"))
                    if err_code not in ("0", ""):
                        raise ValueError(f"CMC error_code={err_code}: {status.get('error_message')}")
                return data
        except Exception as e:
            last_err = e
            if attempt < retries:
                sleep_s = 2 ** attempt
                print(f"  [retry {attempt}/{retries}] {e} -> sleep {sleep_s}s", file=sys.stderr)
                time.sleep(sleep_s)
    raise last_err


def save_to_dir(output_dir: Path, items: Dict[str, Any], synced_at: str) -> None:
    """将拉取结果原子写入本地目录（结构与服务端 data/cmc_cache/ 完全一致）"""
    output_dir.mkdir(parents=True, exist_ok=True)
    now_ts = time.time()
    files_meta = {}

    for key, payload in items.items():
        target = output_dir / f"{key}.json"
        tmp = output_dir / f"{key}.json.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, target)
        files_meta[key] = {
            "updated_at": synced_at,
            "updated_ts": round(now_ts, 3),
            "size_bytes": target.stat().st_size,
        }

    meta = {
        "last_synced_at": synced_at,
        "last_synced_ts": round(now_ts, 3),
        "last_source": "sync_cmc_data.py",
        "last_saved_count": len(items),
        "files": files_meta,
    }
    meta_tmp = output_dir / "_meta.json.tmp"
    with open(meta_tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(meta_tmp, output_dir / "_meta.json")
    print(f"[save] 已写入 {len(items)} 个快照文件到 {output_dir}")


def push_to_server(
    push_url: str,
    token: str,
    items: Dict[str, Any],
    synced_at: str,
    retries: int = 3,
    timeout: float = 30.0,
) -> Dict[str, Any]:
    """将全部快照打包为 gzip JSON POST 到服务器 /api/cmc-sync/upload"""
    body_obj = {
        "synced_at": synced_at,
        "source": os.environ.get("GITHUB_WORKFLOW", "sync_cmc_data.py"),
        "refresh_cache": True,
        "items": items,
    }
    raw_bytes = json.dumps(body_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    gz_bytes = gzip.compress(raw_bytes, compresslevel=6)
    print(
        f"[push] 准备推送 {len(items)} 项数据 "
        f"(raw={len(raw_bytes) / 1024:.1f}KB, gzip={len(gz_bytes) / 1024:.1f}KB) -> {push_url}"
    )

    last_err: Exception = RuntimeError("unknown error")
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(
            push_url,
            data=gz_bytes,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Content-Encoding": "gzip",
                "Authorization": f"Bearer {token}",
                "User-Agent": "super-performance-cmc-sync/1.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                resp_text = resp.read().decode("utf-8", errors="replace")
                print(f"[push] 服务器响应 HTTP {resp.status}: {resp_text}")
                return json.loads(resp_text)
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            last_err = RuntimeError(f"HTTP {e.code}: {err_body}")
            # 4xx 认证或参数错误不重试
            if 400 <= e.code < 500:
                raise last_err
        except Exception as e:
            last_err = e

        if attempt < retries:
            sleep_s = 2 ** attempt
            print(f"  [push retry {attempt}/{retries}] {last_err} -> sleep {sleep_s}s", file=sys.stderr)
            time.sleep(sleep_s)

    raise last_err


def main() -> int:
    parser = argparse.ArgumentParser(description="拉取 CoinMarketCap 数据并同步到国内服务器")
    parser.add_argument(
        "--push-url",
        default=os.environ.get("CMC_PUSH_URL", "").strip(),
        help="服务器接收接口 URL（如 https://your-domain/api/cmc-sync/upload），也可设环境变量 CMC_PUSH_URL",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("CMC_SYNC_TOKEN", "").strip(),
        help="服务器同步鉴权 Token，也可设环境变量 CMC_SYNC_TOKEN",
    )
    parser.add_argument(
        "--output-dir",
        default=os.environ.get("CMC_OUTPUT_DIR", "").strip(),
        help="本地落盘目录（不指定 --push-url 时默认为 data/cmc_cache）",
    )
    parser.add_argument(
        "--coin-ids",
        default=os.environ.get("CMC_COIN_IDS", ",".join(DEFAULT_COIN_IDS)),
        help=f"需要拉取日线的 CMC 币种 ID 列表，逗号分隔（默认：{','.join(DEFAULT_COIN_IDS)}）",
    )
    args = parser.parse_args()

    coin_ids = [c.strip() for c in args.coin_ids.split(",") if c.strip()]
    now_ts = int(time.time())
    synced_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    endpoints = build_endpoints(coin_ids, now_ts)

    print(f"[sync] 开始拉取 {len(endpoints)} 个 CoinMarketCap 接口 (UTC {synced_at})...")
    items: Dict[str, Any] = {}
    failed: Dict[str, str] = {}

    for key, url in endpoints:
        t0 = time.time()
        try:
            data = fetch_json_with_retry(url)
            items[key] = data
            elapsed = time.time() - t0
            size_kb = len(json.dumps(data, separators=(",", ":"))) / 1024.0
            print(f"  [OK  ] {key:28s} ({size_kb:6.1f} KB, {elapsed:.2f}s)")
        except Exception as e:
            failed[key] = str(e)
            print(f"  [FAIL] {key:28s} -> {e}", file=sys.stderr)
        # 轻微节流避免触发 CMC 频率限制
        time.sleep(0.3)

    if not items:
        print("[sync] 错误：所有 CMC 接口拉取均失败！", file=sys.stderr)
        return 1

    # 本地落盘（如果指定了 --output-dir，或者未指定 --push-url）
    output_dir = args.output_dir or ("" if args.push_url else "data/cmc_cache")
    if output_dir:
        save_to_dir(Path(output_dir), items, synced_at)

    # HTTP 推送到国内服务器
    if args.push_url:
        if not args.token:
            print("[sync] 错误：指定了 --push-url 但未提供 --token / CMC_SYNC_TOKEN", file=sys.stderr)
            return 1
        push_to_server(args.push_url, args.token, items, synced_at)

    if failed:
        print(
            f"[sync] 警告：成功 {len(items)}/{len(endpoints)}，失败 {len(failed)} 项: {list(failed.keys())}",
            file=sys.stderr,
        )
        return 2

    print(f"[sync] 全部 {len(items)} 个接口同步成功！")
    return 0


if __name__ == "__main__":
    sys.exit(main())
