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
| `caco2_wang.receipt.json` | `d48659d53553a72a1e8df8037730d7552d1a49357546a56b9cf9977977853546` | 20 PASS / 1 FAIL / 25 NOT_VERIFIED |
| `lipophilicity_astrazeneca.receipt.json` | `b746e6487ac869b4218055272136381751c2fa223a5575bd320f53d830801014` | 同上 |
| `solubility_aqsoldb.receipt.json` | `d59e1c60702b1f856b1b60f485baf3eda42d4cd76c03ff5bdea728041a66dd29` | 同上 |

为什么这几行能算证据：`core` 里**没有**时间戳、机器路径、命令行，只有
kit 版本、条款原文引用、输入字节哈希、逐项结果。所以同一个输入在任何机器上重算，
`core` 不变，`core_sha256` 不变。改 `core` 里任何一个字符，上面这几行就会 False。

## 二级：用钉住的 kit 重跑一遍

回执要能被**重新生成**，才算被复算过。本仓 CI 就是这么做的，钉的是 sha 而不是 tag：

```bash
git init /tmp/conformance-kit && cd /tmp/conformance-kit
git remote add origin https://github.com/YIMENGLAOSHI/conformance-kit
git fetch --depth 1 origin c64241e808f46b69632b0ffff2cd571fb69cdda5   # v0.1.0
git checkout c64241e808f46b69632b0ffff2cd571fb69cdda5
```

```bash
# 回到本仓根目录
PYTHONPATH=/tmp/conformance-kit python src/gxp_card.py receipt --check
```

`--check` = 逐卡重跑检查 + 重算 `core_sha256` + 与 `compliance/receipts/` 中已提交回执比对 **`core`**
（`core_sha256` 相等，且逐字段做差异定位）。退出码 0 表示"重跑出来的 core 与提交的证据完全一致"。

它**不**比对整份回执的字节，只比 `core`——这是有意的：`core` 之外的 `generated_at`、`command`、
`cwd` 是本机运行环境的偶然属性，把它们纳入比对，只会让"证据"依赖谁在哪台机器上跑的。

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

## 两个已经踩过的坑（供接入者抄作业）

**一、catalog 的换行符。** 回执里的哈希都是**字节**哈希。Windows 上 `core.autocrlf=true` 会把 kit 的
`standards/catalog.yaml` 转成 CRLF，`catalog.sha256` 随之改变，于是"本地永远通过、CI 永远不一致"。
本仓的 `_lf_catalog_env()` 会给子进程一份 LF 归一副本；kit 侧在 v0.1.0 用 `.gitattributes` 从根上钉住了检出。

**二、本仓自己的数据与证据。** 同类问题在本仓也发生过：`data/snapshots/*.csv` 的 blob 是 LF，
Windows 检出转成 CRLF 后，`data/snapshots/manifest.json` 里记的 sha256 就对不上，
`python src/tdc_snapshot.py verify` 与卡片校验在本机失败、在 CI 通过。
现已用 [`.gitattributes`](../.gitattributes) 固定：默认文本按 LF 检出，
`data/snapshots/**`（快照与 meta）与 `compliance/**`（卡片、回执、策略、链）一律按 LF 落盘。

**三、已经清掉的遗留。** 早先 `compliance/cards/*.json` 与 `compliance/receipts/*.json` 这 7 个文件
是早期在 Windows 上生成的，**blob 本身是 CRLF 编码**。它们互为字节证据（卡片字节 → 回执
`core.input.sha256`；卡片字节 → `manifest.json` 的 `sha256`），所以统一到 LF 不是换个换行就行，
而是按序做了一遍：卡片（LF 重写）→ `manifest.json` 的 sha256 → 三份回执重新生成 → 本文档的期望值表。
改字节这件事**在链里有据可查**：`compliance/chain.jsonl` 的 `seq=11..13` 是三条 `normalize-eol` 记录，
每条都带改动前后的 sha256（例如 `caco2_wang.json`：`8a4df2a3…` → `cff67002…`）。

同时把写盘侧的漏口一并堵上：`src/gxp_card.py`、`src/audit_chain.py`、`src/tdc_snapshot.py`、
`src/canonicalize.py`、`eval/card.py`、`tools/ria_check.py` 里所有写已提交产物的 `write_text` / `open`
都显式指定 `newline="\n"`——否则在 Windows 上重新生成，又会写回 CRLF，等于把刚清掉的坑重新挖开。

所以现在**可以**拿整份回执的字节做跨平台比对：同一份提交在任何平台检出，拿到的就是同一串 LF 字节。

判据一句话：**"本地过、CI 不过"的哈希差异，先查换行符。**

