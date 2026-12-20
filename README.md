# 企业经营风险扫描 · Enterprise Risk Scanner

用公开原文核查一家企业的经营情况，适用于供应商、客户、上市公司和发债企业。每项事实保留出处，能查到的后续进展与原事件一起展示。报告列明访问受限、未读附件和其他信息缺口，不给企业打分或评级。

**[下载 v1.7.0 安装包](https://github.com/wangcaiandcat-netizen/enterprise-risk-scanner/releases/tag/v1.7.0)**

| 下载 | 用途 |
| --- | --- |
| [WorkBuddy ZIP](https://github.com/wangcaiandcat-netizen/enterprise-risk-scanner/releases/download/v1.7.0/enterprise-risk-scanner-workbuddy-v1.7.0.zip) | 在 WorkBuddy 中导入本地技能 |
| [SkillHub ZIP](https://github.com/wangcaiandcat-netizen/enterprise-risk-scanner/releases/download/v1.7.0/enterprise-risk-scanner-skillhub-v1.7.0.zip) | 用于 SkillHub 的技能压缩包 |
| [SHA256SUMS.txt](https://github.com/wangcaiandcat-netizen/enterprise-risk-scanner/releases/download/v1.7.0/SHA256SUMS.txt) | 核对两个安装包的 SHA-256 |

两个安装包内容相同，任选其一。请使用上表中的 ZIP，解压后根目录可直接看到 `SKILL.md`。GitHub 自动生成的 Source code 压缩包多一层目录。

## 开始使用

安装后，在具备网络检索、阅读公开网页和本地文件操作能力的宿主中发起调查。将示例中的企业名称换成法定全称，必要时补充注册地或统一社会信用代码。

- **标准扫描**　“请用企业经营风险扫描核查【企业全称】，列出最近 90 天的新进展，并提供 HTML 和 Word 报告。”
- **快查**　“快查【企业全称】的经营交付、司法执行和监管许可。”
- **专项**　“核查【企业全称】最近两年披露的财报和债券公告，区分发行人本部和合并口径。”

默认关注近 12 个月，突出近 90 天。财务材料按原始披露日向前查两年。利润表和现金流量表按上年同期比较，资产负债表按上年末比较。历史重大事项可追溯到原始公告并补查后续。

## 运行和输出

宿主负责搜索、阅读和取证。Python 3.9 及以上版本可在本地生成计划、校验底稿、计算指标和排版报告。核心流程使用标准库，不需要付费接口或 API 密钥。可选的 PDF 文字提取工具包括 pdftotext、PyMuPDF、pypdf 和 pdfplumber。

| 文件 | 内容 |
| --- | --- |
| `scan.json` | 本次调查的来源、事实、财务原值和计算依据 |
| `result/report.html` | 可离线打开的独立页面，含图表和 Word 下载入口 |
| `result/report.docx` | 可编辑的 Word 报告 |
| `result/report.md` | 便于检索和留档的 Markdown 报告 |

检索范围受公开披露和宿主权限限制。未检出记录不能证明事项不存在。脚本可检查数据结构和部分计算关系，事实仍需回到原文核实。

## 使用手册

[技能入口](SKILL.md) · [检索](references/search.md) · [推荐信源](references/sources.md) · [财务](references/finance.md) · [底稿格式](references/record.md)

互联网公开信息收集整理，仅供参考，不构成风险评价和投资建议。
