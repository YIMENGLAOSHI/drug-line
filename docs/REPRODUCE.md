# 外部复算：不信任本仓，也能自己把数算出来

`compliance/receipts/` 里的三份回执是**证据**，不是日志。证据的判据只有一条：
**别人拿到它，能不能不看你的代码、不问你的机器，自己算出同一个数。**

这份文件给出两级复算：一级不需要装任何东西，一级需要钉住一个 kit 版本。

## 一级：零依赖重算 `core_sha256`（8 行）

只用 Python 标准库，不需要克隆本仓之外的任何东西，也不需要 conformance-kit：

```python
import glob, hashlib, json, os

for p in sorted(glob.glob("compliance/receipts/*.receipt.json")):
    r = json.load(open(p, encoding="utf-8"))
    canon = json.dumps(r["core"], sort_keys=True, ensure_ascii=False,
                       separators=(",", ":")).encode("utf-8")
    print(os.path.basename(p), hashlib.sha256(canon).hexdigest() == r["core_sha256"])
```

在本仓根目录跑，期望**全部 True**；对应的值如下（v0.1.0 时点）：

| 回执 | `core_sha256` | 汇总 |
|---|---|---|
| `caco2_wang.receipt.json` | `3e1fcc29f09c229c7465ff91640c512cea9c8738c88a7b0f08116e2c8f873a86` | 20 PASS / 1 FAIL / 25 NOT_VERIFIED |
| `lipophilicity_astrazeneca.receipt.json` | `32839a1cdfcba4b6086dc5fdc12fbfecaea75cea2f2fe1f2657454c6a1539899` | 同上 |
| `solubility_aqsoldb.receipt.json` | `7d02146e22957d6f970b7a6123343f5d18b8373b1b0bd875366c911994917b6b` | 同上 |

为什么这几行能算证据：`core` 里**没有**时间戳、机器路径、命令行，只有
kit 版本、条款原文引用、输入字节哈希、逐项结果。所以同一个输入在任何机器上重算，
`core` 不变，`core_sha256` 不变。改 `core` 里任何一个字符，上面这几行就会 False。

## 二级：用钉住的 kit 重跑一遍

回执要能被**重新生成**，才算被复算过。本仓 CI 就是这么做的，钉的是 sha 而不是 tag：

```bash
git init /tmp/conformance-kit && cd /tmp/conformance-kit
git remote add origin https://github.com/YIMENGLAOSHI/conformance-kit
git fetch --depth 1 origin 442598d6c4574cd45b3c7701ae2dd9114ff68670   # v0.1.0
git checkout 442598d6c4574cd45b3c7701ae2dd9114ff68670
```

```bash
# 回到本仓根目录
PYTHONPATH=/tmp/conformance-kit python src/gxp_card.py receipt --check
```

`--check` = 逐卡重跑检查 + 重算 `core_sha256` + 与 `compliance/receipts/` 中已提交的回执逐字节比对。
退出码 0 表示"重跑结果与提交的证据完全一致"；否则会打印差异所在字段。

## 怎么读这三份回执（别读成"合格证"）

46 项检查 = 20 `PASS` + 1 `FAIL` + 25 `NOT_VERIFIED`。三类都值得看清楚：

- **那条 `FAIL` 是 `gxp.p11_audit_trail`**（条款 `P11-11.10e-AUDIT-TRAIL`）。
  业务卡里 `audit_trail.secure` 不为 `true` —— 因为本仓不持有 HMAC 密钥，
  也就**不声明签名**。条款要求审计轨迹"计算机生成、安全、带时间戳"，
  机器按卡面内容判，这一条就是不满足。这里不把它降级成 `NOT_VERIFIED` 来换绿灯。
- **25 项 `NOT_VERIFIED`** 是条款级正文未取得（ISO / GxP 正文不可公开引用），
  只输出观测值并标 `observed_is_not_a_verdict`。它是设计输出，不是失败。
- **20 项 `PASS`** 只说明"在这条命令、这份输入下，机器能判定的部分成立了"。

它能证明的是**可复现性**：给定输入与命令，结果与上面那串哈希必然一致。
它不能证明的是：这些数据本身可信、这套检查覆盖了 GxP 的全部要求、或本仓通过了任何审计。
`boundary` 字段在每份回执里都写死了这一条。

## 一个已经踩过的坑（供接入者抄作业）

回执里的哈希都是**字节**哈希。Windows 上 `core.autocrlf=true` 会把 kit 的
`standards/catalog.yaml` 转成 CRLF，`catalog.sha256` 随之改变，
于是"本地永远通过、CI 永远不一致"。本仓的 `_lf_catalog_env()` 会给子进程一份 LF 归一副本；
kit 侧在 v0.1.0 用 `.gitattributes` 从根上钉住了检出。判据一句话：
**"本地过、CI 不过"的哈希差异，先查换行符。**
