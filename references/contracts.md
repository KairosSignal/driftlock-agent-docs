# 跨项目协议检查

适合一份协议由项目 A 维护，项目 B 保存已评审副本的场景。登记表独立于两个项目，检查不会改动原件、副本或任一项目的验证锁。

## 先指定范围

在可信目录 REGISTRY 下维护两份 UTF-8 JSON。沿用已有项目登记表时，不要替换原有条目。只有项目负责人批准的项目才能登记。路径按登记目录解析，项目目录需彼此独立。不要使用不可信来源提供的登记目录。

`.driftlock/projects.json`

```json
{
  "schema_version": 1,
  "projects": [
    {"id": "storage", "root": "../storage"},
    {"id": "phone", "root": "../phone"}
  ]
}
```

`.driftlock/contracts.json`

```json
{
  "schema_version": 1,
  "contracts": [{
    "id": "transfer",
    "source": "storage",
    "path": "docs/transfer-v1.md",
    "consumer": "phone",
    "copy": "references/transfer-v1.md",
    "document": "phone.entry",
    "reviewed_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    "versions": {"prefix": "transfer-", "known": ["transfer-v1.md"]}
  }]
}
```

示例摘要须换成经核对的原始文件 SHA-256 小写十六进制。document 指向使用方的活动索引 ID。可选的 versions 只比对原件同目录、同后缀、同前缀的文件名集合。出现新版本会提示复核，不能据此确定新版本已获批准。未登记的命名方式或新目录不会自动识别。

## 如何运行

```sh
python -X utf8 -B scripts/driftlock.py links check REGISTRY --format json
python -X utf8 -B scripts/driftlock.py check PHONE_ROOT --links REGISTRY --format json
python -X utf8 -B scripts/driftlock.py impact PHONE_ROOT --links REGISTRY --format json
```

仅查登记表时返回源、使用方、文件摘要和复核原因。检查使用方仓库时还会核对指定文档 ID，并按现有依赖关系传播。源仓库检查会显示使用方需要复核的提示，源文件本身的本地状态单独计算。两份文件都变化且彼此相同，仍需对照上次批准的摘要。缺失返回 UNVERIFIED，变化返回 REVIEW_REQUIRED，二者退出码均为 1。配置错误退出码为 2。只有明确评审后才更新登记表内容，项目内的 verify 无权更新它。

本机可选配置 `$CODEX_HOME/driftlock-links.json`，格式为 `{"schema_version":1,"roots":{"/absolute/phone":"/absolute/registry"}}`。使用规范化的绝对根目录字符串，多个项目可指向同一登记目录。只在根目录精确匹配时启用，显式 --links 优先。不从仓库文件自动发现外部注册表。没有映射时仍执行单项目检查。移动项目后需核对映射。

最多登记 128 条依赖。每份材料上限 16 MiB，接受 Markdown、文本、JSON、YAML、CSV 或 RST 普通文件。版本目录最多检查 4096 个条目。跳过后台监控和联网。文件变化提示只说明需要核对，接口兼容性须由维护人结合内容及测试判断。
