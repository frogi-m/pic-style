# 图片风格化 Skill 项目说明书

> 文档用途：作为 Codex 的主要实施依据，用于生成一个可被 Web 动视效 Agent 调用的图片风格化业务 Skill。
> 文档状态：V1 实施规格。
> 最后更新：2026-08-07。
> 重要说明：本文中的 Skill 是业务系统中的可调用能力，不是 Codex 自身的 `SKILL.md` 扩展格式。

## 1. Codex 执行摘要

请实现一个名为 `photo_style_transfer` 的独立图片风格化服务。服务接收一张内容图和一至三张风格参考图，异步生成尽量保留主体、布局和细节的风格化结果，并向上层 Agent 暴露稳定、与具体模型解耦的 Skill 接口。

V1 的默认真实模型候选如下；必须先通过 Milestone 0A 的目标 8GB 机器 gate，未通过则依据 ADR 切换更轻底座：

- 基础模型：Stable Diffusion XL 1.0；
- 风格条件：IP-Adapter SDXL；
- 风格注入：仅向风格相关层注入 IP-Adapter 条件；
- 内容保持：SDXL image-to-image latent；
- 结构保持：V1 默认依靠 image-to-image 的低 denoise；ControlNet Tile 仅作为 8GB 实测通过后启用的实验增强；
- 推理框架：Hugging Face Diffusers；
- 快速预览：在相同 SDXL 底座上提供可选的 LCM-LoRA 4–8 步加速路径；若兼容性或质量验证未通过，则自动回退到 12–18 步基础预览路径并记录原因；
- 服务框架：Python 3.11、FastAPI、Pydantic v2；
- 异步任务：Celery + Redis；
- 任务元数据：PostgreSQL，开发环境允许 SQLite；
- 图片存储：S3 兼容对象存储，开发环境允许 MinIO 或本地文件实现；
- 测试：pytest，默认使用 Fake Provider，不得在普通单元测试中下载或加载模型。

代码架构必须支持在 8GB gate 未通过时替换轻量底座，并支持以后增加 `USOProvider`、`StyleSSPProvider` 和 `SplitFluxProvider`，但 V1 不实现后三者的真实 Provider。

## 2. 项目目标

### 2.1 用户目标

用户应能够：

1. 上传或引用一张内容图；
2. 上传或引用一至三张风格图；
3. 可选地补充文本要求；
4. 选择内容保持程度、风格强度和质量档位；
5. 提交任务后获得 `job_id`；
6. 查询进度、取消任务并取得最终图片；
7. 获得 seed、模型版本、实际参数等可复现信息。

### 2.2 工程目标

- 模型实现与 Skill 接口解耦；
- API 服务不直接持有 GPU 模型；
- GPU Worker 启动后常驻模型，不能每个请求重新加载；
- 所有任务均具有明确状态、进度和错误码；
- 同一风格图的图像 embedding 可以缓存复用；
- 能在没有 GPU、没有模型权重、没有外网的环境中运行绝大多数测试；
- 服务具备基本的安全、隐私、可观测性和许可证合规能力；
- 模型、Adapter 和配置版本必须被记录，结果可追溯。

## 3. V1 范围

### 3.1 必须实现

- 一张内容图；
- 一至三张风格图；
- `preview`、`standard`、`high` 三种质量档位；
- `local_8gb` 本地资源配置，并为以后扩展 16GB/24GB 配置保留接口；
- `preserve_layout` 和 `recompose` 两种模式；
- 异步创建、查询、取消任务；
- 任务进度；
- Fake Provider；
- 面向 8GB 显存的 SDXL + IP-Adapter + img2img Provider；
- 可选、默认关闭的 ControlNet Tile 实验增强；
- 图片标准化、EXIF 旋转、元数据移除；
- 输入限制和图片解压炸弹防护；
- 风格 embedding 缓存；
- 结果对象存储；
- 输入和输出内容安全接口；
- 结构化日志、基础指标和健康检查；
- 单元测试、集成测试和少量 GPU 冒烟测试；
- Dockerfile 和本地开发编排；
- README、配置样例、模型准备说明和 API 文档。

### 3.2 V1 明确不实现

- 视频风格化；
- 逐帧时序一致性；
- SplitFlux 按用户训练 LoRA；
- StyleSSP 反演流程；
- USO/FLUX 推理；
- 用户训练自定义基础模型；
- 风格市场或模型市场；
- 复杂前端编辑器；
- 区域蒙版和多区域分别指定风格；
- 自动计费系统；
- 任意本地文件路径读取；
- 从未经允许的任意 URL 下载图片；
- 在生产请求期间自动从 Hugging Face 下载权重。

不要为了“顺手完善”而实现不在 V1 范围中的功能。

## 4. 关键设计原则

### 4.1 Provider 解耦

上层 Agent 和 API 不得依赖 Diffusers、SDXL、ControlNet 或具体权重名称。所有模型差异必须位于 Provider 层。

### 4.2 异步优先

真实图片生成始终通过异步任务执行。`preview` 也返回 `job_id`，不要为预览单独建立阻塞式长连接 API。

### 4.3 可复现

每个结果必须记录：

- seed；
- Provider 名称和版本；
- 基础模型 ID 与 revision；
- Adapter ID 与 revision；
- ControlNet ID 与 revision（仅在实验增强实际启用时记录，否则为 `null`）；
- Scheduler；
- 实际采样步数；
- 实际宽高；
- 归一化后的业务参数；
- 推理参数快照；
- 代码构建版本。

### 4.4 安全失败

- 任务失败必须进入终态；
- 不允许无限重试；
- 不允许任务长期停留在 `running`；
- Worker 崩溃后应能识别失联任务；
- 错误响应不得包含密钥、内部文件路径、签名 URL 或完整堆栈。

### 4.5 测试不依赖模型

除显式标记的 GPU 测试外，测试套件不得加载 SDXL、访问 Hugging Face 或要求 CUDA。

## 5. 建议的系统架构

```text
Web / Agent
    |
    v
FastAPI Skill API
    |-- 参数验证
    |-- 资产引用解析
    |-- 任务创建
    |-- 状态查询 / 取消
    |
    +--> PostgreSQL：任务和结果元数据
    +--> Redis：队列、进度、短期锁和缓存索引
    +--> S3/MinIO：输入、标准化图片、结果和可选中间产物
    |
    v
Celery GPU Worker
    |-- 预处理
    |-- 输入安全检查
    |-- Provider 路由
    |-- 模型推理
    |-- 质量检查和最多一次自动重试
    |-- 输出安全检查
    |-- 写入结果与指标
    |
    v
StyleTransferProvider
    |-- FakeProvider
    |-- SDXLIPAdapter8GBProvider
    +-- Future: USO / StyleSSP / SplitFlux
```

API 容器和 GPU Worker 应能独立扩缩容。不要在 FastAPI 进程内直接创建大型模型 Pipeline。

## 6. 建议的代码目录

Codex 可以根据现有仓库约束微调目录，但必须保持领域层、应用层、基础设施层和 Provider 层分离。

```text
.
|-- README.md
|-- pyproject.toml
|-- .env.example
|-- docker-compose.yml
|-- Dockerfile.api
|-- Dockerfile.worker
|-- alembic.ini
|-- migrations/
|-- docs/
|   |-- architecture.md
|   |-- api.md
|   |-- model-setup.md
|   |-- operations.md
|   `-- license-compliance.md
|-- src/
|   `-- photo_style_skill/
|       |-- __init__.py
|       |-- config.py
|       |-- api/
|       |   |-- app.py
|       |   |-- dependencies.py
|       |   |-- errors.py
|       |   `-- routes/
|       |-- domain/
|       |   |-- enums.py
|       |   |-- jobs.py
|       |   |-- requests.py
|       |   |-- results.py
|       |   `-- provider.py
|       |-- application/
|       |   |-- create_job.py
|       |   |-- get_job.py
|       |   |-- cancel_job.py
|       |   |-- execute_job.py
|       |   |-- routing.py
|       |   `-- parameter_mapping.py
|       |-- providers/
|       |   |-- fake.py
|       |   `-- sdxl_ip_adapter_controlnet/
|       |       |-- provider.py
|       |       |-- model_loader.py
|       |       |-- preprocessing.py
|       |       |-- embeddings.py
|       |       |-- generation.py
|       |       `-- quality.py
|       |-- infrastructure/
|       |   |-- database/
|       |   |-- queue/
|       |   |-- storage/
|       |   |-- cache/
|       |   |-- moderation/
|       |   `-- observability/
|       |-- worker/
|       |   |-- celery_app.py
|       |   `-- tasks.py
|       `-- skill/
|           |-- manifest.yaml
|           `-- adapter.py
|-- tests/
|   |-- unit/
|   |-- integration/
|   |-- contract/
|   |-- gpu/
|   `-- fixtures/
|-- scripts/
|   |-- prepare_models.py
|   |-- benchmark.py
|   |-- smoke_test.py
|   `-- recover_stale_jobs.py
`-- licenses/
    |-- THIRD_PARTY_NOTICES.md
    `-- MODEL_LICENSES.md
```

## 7. Skill Manifest

创建机器可读的 `manifest.yaml`，至少包含：

- `name`: `photo_style_transfer`；
- `version`；
- 中文和英文描述；
- 输入 schema；
- 输出 schema；
- 是否异步；
- 创建任务、查询、取消的 endpoint；
- 支持的质量档位；
- 支持的模式；
- 最大风格图数量；
- 允许的图片格式；
- 默认超时；
- 数据保留声明；
- 错误码；
- Provider 能力声明。

同时提供一个轻量 `skill/adapter.py`，供上层 Agent SDK 调用 API。该 adapter 不得导入 Diffusers 或模型代码。

## 8. API 契约

### 8.1 资产引用

API 层使用统一 `AssetRef`：

- `asset_id`：推荐，引用系统内部对象存储资产；
- `url`：仅允许 HTTPS 且必须通过安全下载器和域名策略；
- `inline_base64`：默认关闭，只能通过配置为小图片启用。

不得接受服务器本地绝对路径或相对路径。

### 8.2 创建任务

`POST /v1/skills/photo-style-transfer/jobs`

请求字段：

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---:|---|---|
| `content_image` | `AssetRef` | 是 | - | 单张 |
| `style_images` | `StyleReference[]` | 是 | - | 1–3 张 |
| `prompt` | string | 否 | 空 | 最大 1000 字符 |
| `negative_prompt` | string | 否 | 空 | 最大 1000 字符 |
| `mode` | enum | 否 | `preserve_layout` | `preserve_layout` / `recompose` |
| `quality` | enum | 否 | `standard` | `preview` / `standard` / `high` |
| `style_strength` | float | 否 | 0.70 | 0–1 |
| `content_strength` | float | 否 | 0.80 | 0–1 |
| `detail_strength` | float | 否 | 0.70 | 0–1 |
| `output_size` | object | 否 | 自动 | 指定宽高或长边 |
| `seed` | integer | 否 | 随机 | 非负整数 |
| `num_outputs` | integer | 否 | 1 | 1–4 |
| `idempotency_key` | string | 否 | 空 | 建议由 Agent 提供 |
| `metadata` | object | 否 | 空 | 只允许有限大小的 JSON |

`StyleReference` 包含：

- `image: AssetRef`；
- `weight: 0–1`，默认自动均分；
- 可选 `description`；
- 可选 `exclude_content`，用于描述不应迁移的风格图语义主体。

创建成功返回 HTTP 202，至少包含：

- `job_id`；
- `status`；
- `status_url`；
- `cancel_url`；
- `created_at`；
- `request_fingerprint`；
- 预计质量档位，不承诺精确完成时间。

### 8.3 查询任务

`GET /v1/skills/photo-style-transfer/jobs/{job_id}`

返回：

- `status`；
- `progress`，0–100；
- `stage`；
- `created_at`、`started_at`、`completed_at`；
- 脱敏后的请求摘要；
- 成功时的 `result`；
- 失败时的结构化 `error`；
- 可选警告列表。

### 8.4 取消任务

`POST /v1/skills/photo-style-transfer/jobs/{job_id}/cancel`

- `queued` 任务应立即取消；
- `running` 任务设置取消标记，Worker 在安全检查点终止；
- 已进入终态的任务返回当前终态，不重复修改；
- 取消操作必须幂等。

### 8.5 健康检查

- `/health/live`：进程存活；
- `/health/ready`：数据库、Redis、存储可用；
- Worker 提供独立存活心跳；
- 模型是否已加载应作为 Worker 指标，不应让 API readiness 依赖 GPU。

## 9. 领域模型和状态机

### 9.1 Job 状态

```text
queued
  -> preprocessing
  -> moderating_input
  -> encoding_style
  -> generating
  -> scoring
  -> moderating_output
  -> completed
```

任意非终态均可进入：

- `failed`；
- `cancelled`；
- `timed_out`。

终态不可再次改变。数据库更新必须防止并发覆盖和重复 Worker 执行。

### 9.2 Job 进度建议

| 阶段 | 进度范围 |
|---|---:|
| 排队 | 0–5 |
| 预处理 | 5–15 |
| 输入审核 | 15–20 |
| 风格编码 | 20–30 |
| 生成 | 30–80 |
| 评分/可选重试 | 80–92 |
| 输出审核 | 92–97 |
| 保存结果 | 97–100 |

进度必须单调不减，但无需伪装成精确时间预测。

## 10. Provider 抽象

定义 `StyleTransferProvider` 协议或抽象基类，至少提供：

- `name`；
- `version`；
- `capabilities()`；
- `load()`；
- `is_ready()`；
- `estimate(request)`；
- `generate(request, context)`；
- `cancel(job_id)` 或取消检查机制；
- `health()`；
- `close()`。

`capabilities()` 至少声明：

- 是否支持多风格图；
- 是否支持布局保持；
- 是否支持重新构图；
- 是否需要按请求训练；
- 支持的最大输出尺寸；
- 推荐 VRAM；
- 是否支持 embedding 缓存；
- 许可证标签；
- 可用质量档位。

Provider 返回统一 `ProviderResult`，包含图片资产、中间评分、实际推理参数、模型版本和警告。应用层不得解析 Provider 私有对象。

## 11. Fake Provider

Fake Provider 必须先于真实模型 Provider 完成，用于：

- API 和任务状态测试；
- 队列测试；
- 取消和超时测试；
- 对象存储测试；
- Agent 契约测试；
- 无 GPU 本地开发。

Fake Provider 应读取内容图并生成确定性的测试输出，例如：

- 叠加半透明颜色；
- 添加测试边框；
- 写入不包含用户敏感数据的短标记；
- 可配置延迟、失败、OOM、超时和质量门禁失败。

同一输入和 seed 必须产生相同输出。

## 12. V1 真实 Provider 默认候选

Provider 名称：`sdxl_ip_adapter_8gb_v1`

### 12.1 模型组成

默认模型配置必须通过环境变量或配置文件指定，禁止散落硬编码：

- Base：`stabilityai/stable-diffusion-xl-base-1.0`；
- IP-Adapter：`h94/IP-Adapter` 的 SDXL 权重；
- Preview accelerator：与 SDXL 兼容的 LCM-LoRA，固定文件和 revision；
- ControlNet（实验、默认不加载）：`xinsir/controlnet-tile-sdxl-1.0`；
- Scheduler：`preview` 使用与 LCM-LoRA 匹配的 scheduler；基础回退路径使用固定配置的 DPM Solver 多步调度器；
- 精度：默认 FP16；
- 水印：作为配置项明确控制；
- 模型 revision 必须固定，不允许生产环境使用浮动 `main`。

所有模型 ID、revision、文件名和许可证信息集中在一个 Model Manifest 中。

### 12.2 加载策略

- Worker 启动后加载一次；
- 加载过程记录阶段和耗时；
- 加载失败时 Worker 不接收生成任务；
- 8GB 配置默认使用 VAE tiling；
- 8GB 配置默认启用 model CPU offload，禁止默认使用极慢的 sequential CPU offload；
- 默认使用 PyTorch SDPA 或经验证的内存高效 attention；已启用 SDPA/xFormers 时不要再叠加可能显著减速的 attention slicing；
- 不应通过每次请求创建全新的完整 Pipeline；
- 需要切换 Adapter scale 时，必须在请求结束后恢复可预测状态；
- 对模型状态的修改需加进程内锁，防止并发请求污染；
- V1 默认每个 GPU Worker 并发 1 个生成任务。

### 12.3 图片预处理

内容图：

- 应用 EXIF 旋转；
- 转 RGB；
- 保留原始宽高比；
- 根据质量档位选择像素预算；
- 宽高对齐到 64；
- 超大图使用高质量缩放；
- 禁止无提示的中心裁剪。

风格图：

- 同样进行安全解码和 RGB 转换；
- 为 IP-Adapter 图像编码器生成独立的方形版本；
- 优先使用 padding，而不是直接裁掉边缘；
- padding 颜色可取边缘平均色或中性背景；
- 记录预处理策略，便于复现。

### 12.4 风格注入

- 使用 IP-Adapter 图像条件；
- 默认只在 SDXL 风格相关 block 激活 Adapter；
- 不要默认在所有层注入风格图，以减少布局污染；
- 多风格图 V1 可采用多个 Adapter 输入或加权 embedding；
- 权重先归一化；
- embedding 缓存 key 必须包括图像 SHA-256、预处理版本、编码器版本和 Adapter revision。

### 12.5 内容保持

- 内容图作为 image-to-image 初始图；
- 8GB V1 默认不加载 ControlNet，以降低峰值显存、冷启动和组件切换成本；
- `preserve_layout` 使用更低 denoise；只有在 8GB 组合基准通过且用户显式启用时，才增加 ControlNet Tile 结构条件；
- `recompose` 使用更高 denoise，并保持 ControlNet 关闭；
- V1 不默认启用 Canny/Depth，但 Provider 接口要允许以后增加。

### 12.6 参数映射

外部只暴露 0–1 的业务参数，模型参数由 `parameter_mapping.py` 统一映射。

建议初始档位：

| 质量 | 推理路径与步数 | 像素预算 | 候选策略 |
|---|---:|---:|---|
| `preview` | LCM-LoRA 4–6；基础回退 10–14 | 约 0.25–0.4 MP，长边 512–640 | 1 张，不自动重试 |
| `standard` | LCM-LoRA 6–8；质量不足时基础路径 12–18 | 约 0.4–0.6 MP，长边最高 768 | 1 张，仅质量失败时重试一次 |
| `high` | 基础路径 16–24 | 约 0.5–0.6 MP，V1 长边最高 768 | 1 张，仅质量失败时重试一次 |

快速预览属于独立、版本化的模型配置 `lcm_lora_sdxl_preview_v1`，不是简单把基础 Provider 的步数改小。实现时必须：

- 使用与 SDXL 兼容的 LCM-LoRA 和对应 scheduler；
- 首先验证 LCM-LoRA、IP-Adapter 和 img2img 同时启用时的正确性；ControlNet 组合另设实验测试，不阻塞默认 8GB 路径；
- 将加速器、scheduler、LoRA revision 和实际步数写入参数快照；
- 用 feature flag 控制启用；验证失败时回退到基础预览路径，不得返回未经验证的结果；
- 把 SDXL-Lightning 作为对照候选进行基准测试，但不在 V1 中同时维护两套加速实现；
- 不把 SDXL-Turbo 作为默认预览底座，除非许可证、512 px 偏好以及人脸和文字质量限制均已重新评估。

业务参数映射原则：

- `style_strength` 越高，IP-Adapter scale 越高；
- `content_strength` 越高，denoise 越低；仅在实验 ControlNet 已启用时才同时提高 ControlNet scale；
- `detail_strength` 在默认路径中映射到 denoise 和预处理细节保留；在实验路径中才映射 Tile 约束；
- `recompose` 应降低内容结构约束；
- 映射结果必须裁剪到经过测试的安全区间；
- 映射函数必须有单元测试；
- API 文档不承诺底层参数永远不变。

不要把上述范围写死为不可配置常量；把它们作为版本化默认配置。

### 12.7 Prompt 规划

Skill 接受以下文本：

- 用户 prompt；
- Agent 可选提供的内容图描述；
- Agent 可选提供的风格描述；
- 风格图中不应迁移的主体描述；
- 用户 negative prompt。

V1 需要一个确定性的 Prompt Planner：

- 用户 prompt 优先；
- 不自行添加具体艺术家姓名；
- 不把风格图中的人物、文字或物体默认写入正向 prompt；
- 将 `exclude_content` 合并到负向提示；
- 记录最终 prompt，但查询接口默认只返回脱敏摘要；
- Prompt 仅作为模型输入，绝不能拼接到 shell 命令或文件路径。

Agent 未提供视觉描述时，Skill 仍必须能够仅凭图像条件运行。不要让外部视觉模型成为强依赖。

## 13. 质量检查和自动重试

V1 的质量模块应采用可插拔接口。没有额外评分模型时，也必须能运行基础规则检查：

- 输出能否正常解码；
- 尺寸是否正确；
- 是否全黑、全白或方差过低；
- 是否出现 NaN；
- 感知哈希是否与错误占位图一致；
- 可选输入/输出图像相似度。

如果可用，可以增加：

- CLIP/DINO 内容相似度；
- CSD 或 CLIP 风格相似度；
- 人脸检测与身份相似度；
- 美学或瑕疵评分。

自动重试规则：

- 每个任务最多自动重试一次生成；
- 内容偏离时降低 denoise、提高内容约束；
- 风格过弱时提高 style scale；
- 重试必须记录原因和参数差异；
- OOM 不得使用相同参数盲目重试，可降低像素预算后最多重试一次；
- `preview` 默认不做质量重试；
- 用户取消后不得触发重试。

## 14. 图片和数据安全

### 14.1 输入限制

配置合理默认值，并允许部署环境覆盖：

- 格式：JPEG、PNG、WebP；
- 默认禁止 SVG、PDF、TIFF、GIF 动画和未知格式；
- 文件体积上限；
- 总像素上限；
- 最小边长；
- 最大风格图数量；
- 解码超时；
- Pillow decompression bomb 防护。

必须根据实际解码结果识别格式，不能只信扩展名或 MIME。

### 14.2 URL 安全

若允许 URL：

- 只允许 HTTPS；
- 禁止 localhost、环回、链路本地和私有网段；
- 限制重定向次数；
- 每次重定向重新校验目标；
- 限制下载大小和时间；
- 推荐只接受平台签发的对象存储 URL；
- 日志中不能记录完整签名参数。

### 14.3 隐私

- 去除 EXIF；
- 不在普通日志中记录图片字节、完整 prompt、用户 URL 或人脸 embedding；
- 输入、中间文件和输出均配置 TTL；
- 支持删除任务资产；
- 数据保留策略写入 API 文档；
- embedding 缓存需要按租户隔离或使用不可逆哈希 key；
- 不得默认使用用户图片训练模型。

## 15. 内容安全接口

定义 `ModerationService`，包含：

- `moderate_input()`；
- `moderate_output()`；
- `policy_version`；
- 结构化判定结果。

V1 提供：

- `AllowAllModerationService`，仅供本地开发；
- 一个可配置的真实实现适配层；
- 明确警告：生产环境禁止使用 AllowAll。

安全审核结果不得简单等同于 HTTP 500。使用业务错误码 `unsafe_input` 或 `unsafe_output`。

## 16. 存储设计

### 16.1 对象类型

- 原始输入；
- 标准化内容图；
- 标准化风格图；
- 最终结果；
- 可选缩略图；
- 可选调试产物，仅开发环境启用。

### 16.2 默认保留策略

默认值应可配置，例如：

- 原始输入：24 小时；
- 标准化中间文件：24 小时；
- 最终输出：7 天；
- 调试产物：默认不保存；
- embedding 缓存：按容量和最长 TTL 双重淘汰。

不要将这些天数硬编码在业务逻辑中。

### 16.3 AssetStore 接口

至少提供：

- `put()`；
- `get_stream()`；
- `head()`；
- `delete()`；
- `create_signed_url()`；
- `exists()`。

提供 S3 实现和本地开发实现，两者必须通过契约测试。

## 17. 数据库要求

至少保存：

- Job ID、租户/用户作用域；
- 请求指纹和幂等键；
- 状态、阶段、进度；
- 输入资产引用；
- 标准化参数；
- Provider 与版本；
- seed；
- 创建、开始、结束时间；
- Worker ID 和心跳；
- 重试次数；
- 结果资产；
- 脱敏错误；
- 模型参数快照；
- 数据过期时间。

数据库不得存储图片二进制。使用迁移工具管理 schema。

## 18. 队列和任务可靠性

- 创建 Job 与投递任务之间要避免丢单；
- 可以使用 outbox、补偿扫描或明确的可靠投递策略；
- Worker 处理前应以原子方式认领任务；
- 重复投递不得生成多个不可控结果；
- 生成前再次检查取消标记；
- 长阶段之间检查取消；
- 记录 Worker 心跳；
- 提供扫描和恢复 stale job 的脚本；
- 单任务设置软超时和硬超时；
- 默认最大队列重试次数有限；
- OOM、输入错误、安全拒绝和外部依赖错误采用不同重试策略。

## 19. 错误码

至少定义以下稳定错误码：

- `invalid_request`；
- `invalid_image`；
- `unsupported_image_format`；
- `image_too_large`；
- `image_too_small`；
- `asset_not_found`；
- `asset_fetch_denied`；
- `unsafe_input`；
- `unsafe_output`；
- `provider_unavailable`；
- `model_not_ready`；
- `generation_failed`；
- `generation_out_of_memory`；
- `generation_timed_out`；
- `quality_gate_failed`；
- `storage_failed`；
- `cancelled`；
- `internal_error`。

每个错误包含：

- `code`；
- 用户可理解信息；
- 是否可重试；
- 可选安全的诊断 ID；
- 不包含内部堆栈。

## 20. 可观测性

### 20.1 结构化日志

日志字段至少包含：

- `request_id`；
- `job_id`；
- `tenant_id` 的不可逆或内部标识；
- `provider`；
- `stage`；
- `duration_ms`；
- `worker_id`；
- `gpu_id`；
- `retry_count`；
- `error_code`；
- `model_revision`。

不得记录图片内容、完整签名 URL、密钥、访问 token 或人脸 embedding。

### 20.2 指标

至少暴露：

- 创建任务数；
- 各状态任务数；
- 队列等待时间；
- 各阶段耗时；
- 端到端 P50/P95；
- Provider 成功率；
- 取消率；
- 超时率；
- OOM 次数；
- 自动重试率；
- 输入和输出像素分布；
- GPU 显存、利用率和模型加载状态；
- embedding 缓存命中率。

注意指标 label 基数，禁止将 job_id、用户 prompt 或 URL 作为 Prometheus label。

## 21. 配置和密钥

使用类型安全配置对象。所有部署差异通过环境变量或配置文件控制。

至少包括：

- 数据库 URL；
- Redis URL；
- 对象存储 endpoint、bucket 和凭证；
- Provider 开关；
- 模型本地路径或模型 ID/revision；
- GPU/精度/offload 配置；
- 输入限制；
- 超时和重试；
- 数据保留期；
- Moderation 配置；
- 日志级别；
- 签名 URL 时长；
- 并发限制。

`.env.example` 只放占位符，不得提交真实密钥。

## 22. 模型准备和生产约束

- 提供显式 `prepare_models.py`；
- 下载操作只能由人工或部署阶段触发；
- 固定 revision 和文件校验值；
- 支持将权重预置到只读模型目录；
- 生产 Worker 默认禁止联网下载；
- 模型目录与用户上传目录严格分离；
- 下载脚本打印所涉及的模型许可证；
- 缺失权重时快速失败并给出安全、可操作的信息；
- 不在 Git 仓库提交大模型权重。

## 23. 许可证与合规

创建：

- `licenses/THIRD_PARTY_NOTICES.md`；
- `licenses/MODEL_LICENSES.md`；
- `docs/license-compliance.md`。

至少记录：

- SDXL 基础模型的 OpenRAIL++ 许可；
- IP-Adapter 代码与权重的 Apache-2.0；
- ControlNet Tile 权重的 Apache-2.0；
- Diffusers 及直接依赖的许可证；
- 使用限制和必要署名；
- 模型 revision；
- 商业部署前的人工复核项。

V1 不集成无仓库级许可证的 SplitFlux 或 InstantStyle-Plus 代码。若使用 Diffusers 原生的 InstantStyle 分层 scale 能力，应依照 Diffusers 自身许可证和文档实现，不复制无许可证仓库代码。

## 24. 测试策略

### 24.1 单元测试

至少覆盖：

- 请求验证；
- 业务参数映射；
- 宽高比分桶；
- 图片格式识别；
- URL 安全策略；
- 状态机合法转换；
- 进度单调性；
- 错误映射；
- 幂等键；
- embedding 缓存 key；
- 自动重试决策；
- 资产 TTL；
- Prompt Planner；
- Provider 路由。

### 24.2 集成测试

使用 Fake Provider 覆盖：

- 创建到完成完整流程；
- 查询进度；
- queued 取消；
- running 取消；
- Provider 失败；
- 超时；
- 模拟 OOM；
- 自动重试；
- 对象存储失败；
- 数据库短暂失败；
- 重复投递和幂等请求；
- stale job 恢复。

### 24.3 契约测试

- Agent adapter 与 API schema；
- S3 和本地 AssetStore；
- Provider 协议；
- ModerationService；
- JobRepository。

### 24.4 GPU 测试

使用显式 marker，例如 `gpu` 或 `slow`：

- 模型能加载；
- 单张标准测试图生成成功；
- 固定 seed 基本可复现；
- 多次请求不会污染 Adapter scale；
- 取消检查有效；
- 峰值显存被记录；
- 非正方形图像输出比例正确；
- embedding 缓存复用成功。

普通 CI 默认不运行 GPU 测试。

## 25. 质量评测与基准

提供 `scripts/benchmark.py`，输入固定 manifest，不把评测数据提交到公共仓库。

评测集至少覆盖：

- 人像；
- 动物；
- 商品；
- 建筑；
- 室内；
- 自然风景；
- 动漫；
- 宽图和竖图；
- 风格图带强语义主体的泄漏案例；
- 油画、水彩、素描、版画、像素、电影调色等风格。

记录：

- 内容相似度；
- 风格相似度；
- 图像质量；
- 人脸身份相似度（适用时）；
- 端到端耗时；
- GPU 峰值显存；
- 失败率；
- 自动重试率；
- 实际参数和版本。

如果暂时没有 DINO、CSD 或美学评分模型，先实现评测接口和 JSON/CSV 报告格式，不要让额外评分模型阻塞 V1。

## 26. 性能、资源与本地运行目标

### 26.1 结论与硬约束

V1 的真实部署目标锁定为单张约 8GB 显存的 NVIDIA GPU，不要求 16GB 或 24GB。为了让这一目标可交付，默认链路采用 SDXL + IP-Adapter + img2img，限制为 batch size 1 和最长边 768 px；LCM-LoRA 负责 4–8 步快速预览；ControlNet Tile 默认不加载。16GB/24GB 仅属于后续扩展和兼容性测试，不得成为 V1 完成的前置条件。

“8GB 显存”只定义容量，不代表固定速度。实施前必须在实际部署机器上记录 GPU 型号、驱动、CUDA、系统内存和磁盘；如果该机器不能通过第 26.6 节的 8GB gate，必须先缩小分辨率、关闭 ControlNet 或切换更轻底座，不能假设所有 8GB GPU 都有同样表现。

真正满足“快速出图”的产品路径是两阶段生成：

1. 先用 512–640 px、4–6 步的 `preview` 生成一张候选；
2. 用户确认构图、风格强度和 seed 后，再以同一参数意图执行 `standard` 或 `high`；
3. Worker 常驻模型和风格 embedding 缓存，避免每次请求重复加载与编码。

纯 CPU 真实推理不属于 V1 性能验收范围。CPU-only 环境只保证 Fake Provider、API 和测试可用；真实 SDXL 在 CPU 上可能耗时数十分钟甚至更久，不应作为交互式产品方案。

### 26.2 8GB 本地硬件档位

下表中的时间是首轮工程预算，不是 SLA。预算假设为 NVIDIA 8GB 独显、32GB 系统内存、batch size 1、模型已下载、Worker 已完成预热、单张输出、NVMe SSD 和默认关闭 ControlNet；必须用第 26.6 节的实际机器基准替换。

| 配置 | 分辨率与路径 | 暖态单张工程预算 | 产品用途 |
|---|---|---:|---|
| `local_8gb.preview` | 512–640 px，LCM 4–6 步 | 约 30–120 秒 | 交互预览和参数确认 |
| `local_8gb.standard` | 640–768 px，LCM 6–8 步或基础 12–18 步 | 约 1–4 分钟 | 默认最终结果 |
| `local_8gb.high` | 最长边 768 px，基础 16–24 步 | 约 2–8 分钟 | 用户明确愿意等待时使用 |
| `local_8gb.controlnet_experimental` | 512–640 px，额外加载一个 Tile ControlNet | 以实测为准，不给默认 ETA | 只在组合基准通过后开放 |

V1 的“快速”目标定义为暖态 `preview`：参考部署机 P50 不超过 60 秒、P95 不超过 120 秒。该目标不是对任意 8GB GPU 的承诺；如果实际机器达不到，UI 必须显示实测区间，且按第 26.6 节执行更轻底座的决策 gate。

建议的其他本地资源：

- 系统内存：最低 16GB、推荐 32GB；8GB 显存路径默认使用 model CPU offload，16GB 内存可能频繁换页并显著拖慢生成；
- 磁盘：NVMe SSD，至少预留 30–50GB 给 SDXL、IP-Adapter、ControlNet、加速 LoRA、缓存和临时文件；增加 USO、StyleSSP 或 SplitFlux 时单独扩容；
- GPU：V1 正式支持 Windows 11 或 Linux 上的 NVIDIA CUDA；AMD、Intel GPU、Apple MPS 和 DirectML 可以后续评估，但不得在未经验收时标为支持；
- 并发：单 GPU Worker 默认并发 1。多个同时请求进入队列，而不是争抢显存。

### 26.3 显存优化顺序

优化必须按对质量和时延影响从小到大的顺序启用，并记录实际启用项：

1. FP16/BF16（由硬件支持决定）、内存高效 attention、合理分辨率和 batch size 1；
2. VAE tiling，优先解决高分辨率解码峰值；
3. model CPU offload，以中等数据传输开销换取显存；
4. 降低预览分辨率；`local_8gb` 中 ControlNet 本来就默认关闭；
5. sequential CPU offload 只作为诊断或最后兜底，因为它可能极慢，不得作为正常交互路径。

禁止静默改变用户请求。任何降分辨率、关闭 ControlNet、从 `high` 降为 `preview` 或更换模型路径，都必须：

- 在任务提交前由路由器明确拒绝，或在用户允许自动适配时执行；
- 在响应的 `warnings` 和参数快照中记录；
- 在 UI 中展示实际质量档位、输出尺寸和能力降级。

### 26.4 冷启动与暖启动

时间统计必须拆分：

- 首次模型准备：权重下载、校验和本地缓存，可能为数 GB 到数十 GB，耗时取决于网络，不计入生成 SLA；
- Worker 冷启动：从本地 SSD 加载模型和可选 offload，工程预算约 30–180 秒，必须单独记录；
- 暖态生成：模型已加载后的端到端处理时间，是 UI 预计时间和性能验收的主要指标；
- 重复风格：命中版本化 embedding 缓存时，应省去重复风格编码，但不能声称消除扩散推理成本。

本地交互模式可以在应用启动时预热默认 Provider。生产模式则应通过 readiness、队列调度和自动扩缩容处理冷启动，不能让 API 进程同步等待模型加载。

### 26.5 快速预览的技术选择

V1 优先验证 LCM-LoRA-SDXL，因为它仍使用 SDXL 底座，官方模型说明给出了 2–8 步推理。默认组合只要求 LCM-LoRA + IP-Adapter + img2img；ControlNet 组合属于单独实验，不阻塞 8GB V1。IP-Adapter 只激活风格相关 block，避免风格图布局过多污染内容图。

参考资料：

- Diffusers 内存优化与 CPU offload：https://huggingface.co/docs/diffusers/optimization/memory
- Diffusers IP-Adapter 分层 scale：https://huggingface.co/docs/diffusers/using-diffusers/ip_adapter
- LCM-LoRA-SDXL：https://huggingface.co/latent-consistency/lcm-lora-sdxl
- SDXL-Lightning：https://huggingface.co/ByteDance/SDXL-Lightning
- SDXL-Turbo 模型限制和许可证：https://huggingface.co/stabilityai/sdxl-turbo

### 26.6 强制基准程序

在给用户展示 ETA 或宣称“快速生成”前，必须提供 `benchmark_local.py` 或等效命令，至少覆盖：

- GPU 型号、显存、驱动、CUDA、PyTorch、Diffusers 和 xFormers/attention backend 版本；
- 系统内存、CPU、操作系统和磁盘类型；
- 冷启动时间、首次暖态生成、连续 3 次暖态生成的 P50/P95；
- 512、640、768 px；4–8 步加速预览和基础 10–24 步路径；
- IP-Adapter + img2img 默认组合，以及单独标记的 IP-Adapter + ControlNet 实验组合；
- 峰值显存、峰值系统内存、是否 offload、是否 VAE tiling；
- 输出有效性、内容相似度、风格相似度和失败/OOM 状态；
- 结果写入 JSON 和人类可读 Markdown 报告。

路由器读取最近一次匹配当前模型版本和硬件指纹的基准结果来生成 ETA。没有有效基准时只展示区间和“待实测”，不得生成精确倒计时。

8GB feasibility gate 必须在大规模编码前完成：

1. 默认链路峰值显存不得超过实际可用显存，并连续生成 10 张而不 OOM；
2. 512–640 px 暖态预览在参考部署机达到 P50 ≤ 60 秒、P95 ≤ 120 秒；
3. 输出通过基础有效性检查，并达到人工可接受的内容保持和风格相似度；
4. 若失败，依次尝试 512 px、关闭所有附加结构模型、确认 model CPU offload 和 VAE tiling；
5. 若仍失败或 P95 明显超过 120 秒，暂停 SDXL 默认实现，写 ADR 比较 SD 1.5 + IP-Adapter 512 px 与其他轻量底座；选择更轻底座后再继续业务服务开发。不得为保留 SDXL 名义而交付不可用的本地体验。

### 26.7 通用性能约束

- Worker 常驻模型；
- 单 GPU 初始推理并发为 1；
- API 创建任务 P95 不应依赖模型推理；
- 不因单个超大图片拖垮 Worker；
- OOM 后 Worker 能恢复服务并给出稳定错误码；
- embedding 缓存应减少重复风格图编码；
- 所有阶段有超时；
- 高质量模式允许更长队列等待，但不能阻塞 API。

## 27. 本地开发与部署

必须同时提供两个本地入口：

1. `local-dev`：无 GPU 也能运行的 Fake Provider 开发环境；
2. `local-gpu`：同一台电脑上的真实 NVIDIA GPU Worker 环境。

`local-dev` 提供 Docker Compose，至少包括：

- API；
- Redis；
- PostgreSQL；
- MinIO；
- Fake Worker。

`local-gpu` 必须允许 API/Redis/数据库/对象存储在 Docker 中运行，而 GPU Worker 通过宿主机 Python 环境或 WSL2 单独启动；不能强制 Windows 用户先解决 GPU 容器化才能运行。也可以提供经过验证的 GPU Docker profile，但它属于并列方案，不是唯一方案。

个人单机模式允许 SQLite + 本地文件 AssetStore，以减少 PostgreSQL 和 MinIO 的常驻开销；队列和 Provider 接口必须保持不变，生产模式仍使用 Redis、PostgreSQL 和 S3 兼容存储。Windows 本地 Worker 并发固定为 1，并使用项目验证过的启动方式。

Worker 启动时生成 `hardware_report.json`，执行显存探测并选择 `local_8gb` 建议参数；自动选择只生成建议，不得未经用户允许静默降低能力。无 GPU 开发者应能：

1. 启动依赖；
2. 运行迁移；
3. 启动 API 和 Fake Worker；
4. 提交一项测试任务；
5. 查询并下载 Fake 结果；
6. 运行非 GPU 测试。

有支持 GPU 的开发者还应能：

1. 运行模型准备命令并离线校验所需文件；
2. 启动单 GPU Worker 并看到硬件档位、预估显存和预热状态；
3. 运行一次 `local_8gb.preview` 冒烟测试；
4. 运行本地 benchmark 并取得 JSON/Markdown 报告；
5. 在模型不适配或显存不足时收到可操作的错误，而不是 Worker 崩溃。

README 必须分别给出 Windows 11 + NVIDIA CUDA 和 Linux + NVIDIA CUDA 的最短路径，并把模型下载时间、Worker 冷启动和暖态生成时间分开说明。

## 28. 实施阶段

### Milestone 0：工程骨架和决策记录

交付：

- 项目目录；
- `pyproject.toml`；
- 配置系统；
- 代码质量工具；
- 架构说明；
- 关键 ADR；
- 基础 CI；
- `.env.example`。

验收：

- 安装成功；
- lint、type check、unit test 能运行；
- 不需要 GPU 和网络。

### Milestone 0A：目标 8GB 机器可行性 Spike

此阶段必须先于 Milestone 1 和 Milestone 2 的大规模业务编码。只实现隔离的硬件探测与最小推理基准，不在此阶段搭建完整服务。

交付：

- 实际目标机器的 `hardware_report.json`；
- SDXL + LCM-LoRA + IP-Adapter + img2img 的最小 512/640 px 基准；
- FP16、SDPA/xFormers、VAE tiling 和 model CPU offload 的峰值显存与时延记录；
- 连续 10 张稳定性测试；
- 一组固定内容图/风格图的人工质量对比；
- pass/fail ADR；失败时补充 SD 1.5 + IP-Adapter 或其他轻量底座对比。

验收：

- 通过第 26.6 节的 8GB feasibility gate 后，才确认 `sdxl_ip_adapter_8gb_v1` 为 V1 默认 Provider；
- 未通过时，先在 ADR 中选定通过 gate 的轻量 Provider，再继续后续 Milestone；
- 不允许在没有实际 8GB 基准的情况下完成此阶段。

### Milestone 1：领域契约、API 和 Fake Provider

交付：

- API schema；
- Job 状态机；
- 数据库迁移；
- AssetStore 接口；
- Fake Provider；
- 创建、查询、取消；
- 幂等请求；
- 错误码；
- Agent Skill Manifest 和 adapter。

验收：

- 从上传/引用输入到 Fake 输出全流程可用；
- 取消、失败、超时和重复请求测试通过。

### Milestone 2：队列可靠性和安全

交付：

- Celery Worker；
- 进度更新；
- 心跳和 stale job 恢复；
- 输入图片安全；
- URL 安全；
- EXIF 移除；
- Moderation 接口；
- 数据 TTL；
- 结构化日志和指标。

验收：

- Worker 崩溃和重复投递不会产生不可控状态；
- SSRF、超大图和畸形图测试通过。

### Milestone 3：真实 8GB Provider（默认候选 SDXL）

交付：

- Model Manifest；
- 模型准备脚本；
- 模型常驻加载；
- 内容和风格预处理；
- IP-Adapter 风格层注入；
- img2img；
- 默认关闭的 ControlNet Tile 实验开关；
- 多质量档位；
- LCM-LoRA 快速预览 spike、feature flag 和基础路径回退；
- 8GB 本地硬件探测、`local_8gb` 参数路由和 feasibility gate；
- VAE tiling、model CPU offload 和 attention backend 配置；
- embedding 缓存；
- 参数快照；
- GPU 冒烟测试。

验收：

- 内容图和风格图可产生有效输出；
- 非正方形比例正确；
- 固定 seed 可复现；
- 连续请求之间无模型状态污染；
- 快速预览同时启用 LCM-LoRA、IP-Adapter 与 img2img 时已完成兼容性和质量验证；
- ControlNet 未通过 8GB 组合基准时默认不加载，且不影响基础路径；
- 显存不足时能拒绝或按用户允许的策略降级，不静默改写请求；
- 模型 revision 和许可证记录完整。

### Milestone 4：质量、运维和交付

交付：

- 基础质量检查；
- 最多一次自动重试；
- benchmark 脚本；
- `hardware_report.json` 和 JSON/Markdown 性能报告；
- Docker 镜像；
- Compose 开发环境；
- 宿主机/WSL2 GPU Worker 启动方式；
- API、模型准备和运维文档；
- 第三方声明；
- 完整测试报告。

验收：

- Definition of Done 全部满足；
- 新环境可依照 README 完成本地 Fake 流程；
- GPU 环境可依照模型文档完成真实冒烟测试。
- 在实际目标 8GB GPU 上记录冷启动、暖态预览、标准档、峰值显存和连续 10 张稳定性基准；GPU 型号必须写入报告。

## 29. Definition of Done

V1 只有在以下条件全部满足时才算完成：

- [ ] API 和 Skill Manifest 契约稳定；
- [ ] 支持创建、查询、取消异步任务；
- [ ] Job 状态机不存在无法终止的正常路径；
- [ ] Fake Provider 完整可用；
- [ ] 经 Milestone 0A gate 选定的真实 8GB Provider 可生成图片；
- [ ] 内容图与 1–3 张风格图验证正确；
- [ ] 三种质量档位可用；
- [ ] `local_8gb.preview`、`local_8gb.standard`、`local_8gb.high` 可选择，未验证硬件会明确提示；
- [ ] LCM-LoRA + IP-Adapter + img2img 快速预览已通过组合验证，或已按 gate 切换到有 ADR 记录的轻量底座；
- [ ] 512/640/768 px、冷启动和暖态时延有可复现基准报告；
- [ ] 峰值显存、系统内存、offload 和 VAE tiling 状态写入报告；
- [ ] 实际 8GB 目标机器默认路径连续生成 10 张无 OOM；另有故障注入测试验证 OOM 后 Worker 能恢复且任务进入终态；
- [ ] `preview` 在目标机器达到 P50 ≤ 60 秒、P95 ≤ 120 秒；未达到时已执行轻量底座 gate，不能带着失败基准验收；
- [ ] 两种模式可用；
- [ ] seed、模型版本和参数快照被保存；
- [ ] 非正方形图片不被静默裁切；
- [ ] 风格 embedding 有版本化缓存；
- [ ] 输入文件、URL 和解码安全测试通过；
- [ ] EXIF 被移除；
- [ ] Moderation 接口存在且生产配置不能默认为 AllowAll；
- [ ] 取消、超时、OOM 和 Provider 失败有稳定错误码；
- [ ] 普通测试无需 GPU、模型和外网；
- [ ] GPU 冒烟测试可单独运行；
- [ ] 结构化日志不泄露敏感数据；
- [ ] 基础指标可用；
- [ ] 数据 TTL 和删除策略存在；
- [ ] 第三方代码和模型许可证已记录；
- [ ] 生产环境不会在请求时自动下载模型；
- [ ] README 能指导新开发者运行 Fake 流程；
- [ ] 模型准备文档能指导 GPU 环境运行真实流程。

## 30. Codex 工作规则

Codex 在实施本项目时必须遵守：

1. 先阅读本说明书和仓库内所有 `AGENTS.md`、README、配置及现有代码；
2. 在修改代码前输出分阶段计划；
3. 按 Milestone 实施，不一次性生成无法验证的大量代码；
4. 优先完成领域契约和 Fake Provider，再接入真实模型；
5. 每个 Milestone 都要运行对应测试；
6. 不得为普通测试下载模型或依赖 CUDA；
7. 不得提交模型权重、用户图片、密钥或 `.env`；
8. 不得硬编码本机绝对路径；
9. 不得把 prompt、URL 或用户元数据拼入 shell 命令；
10. 不得绕过 Provider 抽象直接在 API route 中调用 Diffusers；
11. 不得以宽泛 `except Exception` 吞掉任务错误；
12. 不得实现无限重试；
13. 不得在未经说明的情况下改变用户图片宽高比；
14. 不得复制无明确许可证仓库的代码；
15. 新增依赖前说明用途、维护状态和许可证；
16. 对已有用户修改保持谨慎，不覆盖无关内容；
17. 所有重要权衡写入 ADR 或文档；
18. 如真实模型无法在当前环境运行，应完成可测试的接口、Fake 实现和 GPU 测试入口，并明确报告未验证部分，不能伪称测试通过；
19. 每次交付说明修改文件、验证命令、测试结果、已知限制和下一步；
20. 若本说明与用户后续明确指令冲突，以用户后续指令为准，并同步更新本文档。

## 31. 后续 Provider 预留

V1 完成后可按同一协议扩展：

### StyleSSPProvider

- 定位：高内容保持、低风格内容泄漏；
- 特性：需要反演，耗时更长；
- 运行方式：异步高质量任务；
- 接入前提：完成显存、冷启动和依赖许可证审计。

### USOProvider

- 定位：统一内容、风格和重新构图；
- 特性：内容图加一至两张风格图，质量高；
- 接入前提：取得或确认 FLUX.1-dev 的生产/商业授权；
- 不得因 USO 代码为 Apache-2.0 而忽略底座模型许可证。

### SplitFluxProvider

- 定位：可复用内容/风格资产；
- 特性：按参考图训练 LoRA，不是即时 Provider；
- 接口应扩展为训练 Job 和生成 Job；
- 接入前提：仓库授权明确、FLUX 授权明确，并建立 Adapter 生命周期管理。

## 32. 默认决策与待确认项

为避免阻塞，Codex 默认采用以下决定：

- Python 3.11；
- FastAPI；
- Pydantic v2；
- SQLAlchemy 2 + Alembic；
- Celery + Redis；
- PostgreSQL，测试使用 SQLite 或临时数据库；
- S3 兼容存储，测试使用内存或临时目录实现；
- pytest；
- ruff；
- mypy 或 pyright，选择一种并保持严格度可执行；
- OpenTelemetry 接口和 Prometheus 指标；
- JSON 结构化日志；
- Docker Compose 本地开发；
- 单机轻量配置允许 SQLite + 本地文件 AssetStore；
- Windows/Linux NVIDIA GPU Worker 可在宿主机启动；
- GPU Worker 单进程、单任务并发；
- V1 真实 GPU 验收目标为约 8GB NVIDIA 显存、推荐 32GB 系统内存；
- 默认最长边 768 px，ControlNet 默认关闭；
- 默认 Provider 为 Fake，只有显式配置才启用真实模型；
- 默认不允许任意公网 URL；
- 默认不保存调试中间图片；
- 默认不在请求时下载模型。

如仓库已有明确技术选型，应优先与现有栈保持一致，并在 ADR 中说明偏离本文默认值的原因。

---

本说明书的核心交付思想是：先生成一个可靠、可测试、可替换模型的业务 Skill，再逐步提高模型质量。不要把某个研究仓库的演示脚本直接包装成生产 API，也不要让上层 Agent 感知具体模型实现。
