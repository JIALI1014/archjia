# ArchJIA 发行契约、更新源与签名

本版是 `0.4.9-preview`。发行构建同时核对内容、版本、兼容范围、测试冻结记录和最终文件字节。签名更新工具已经提供；自有生产 HTTPS 更新源、发行者身份证明和正式软件签名尚未配置。

| 能力 | 当前证据与状态 |
|---|---|
| 发布契约 | `release-contract.json` 和 `release-contract.schema.json` 描述规则；`scripts/release_contract.py` 执行检查 |
| 代码及测试绑定 | 核对本版测试摘要与入包源码 SHA-256；跳过项单独记录，不算通过 |
| 最终完整性 | 封存后核对实际文件、精确清单、checksums、SBOM；不会相信包内写着“已通过”的字段 |
| RSA 更新 feed | Windows 系统加密提供程序可使用用户提供的私钥签名；公钥验签、轮换、吊销及拒绝重放有隔离测试 |
| 自有生产 HTTPS 服务 | `NOT_CONFIGURED`；隔离测试使用的下载适配器不等于真实 HTTPS 运营 |
| 发行者身份 | `NOT_INDEPENDENTLY_VERIFIED`；临时 RSA 自测不能证明发行者是谁 |
| ArchJIA Authenticode | `UNSIGNED`；本机 `Get-AuthenticodeSignature` 对两个 PowerShell 入口的观察为 `NotSigned` |
| SketchUp 官方 RBZ 签名 | `UNSIGNED`；自包含九成员附件及 SHA-256不等于官方扩展签名 |
| 正式 stable 通道 | 当前构建器阻断；不能修改一份 JSON 或自行填写通过标志来晋升 |

运行当前状态检查：

```powershell
runtime/python/python.exe -B scripts/release_signing.py status
runtime/python/python.exe -B scripts/release_contract.py validate-contract
```

`NotSigned` 是签名观察结果，不是“已经安装失败”的判断。PowerShell 是否允许运行还取决于当前机器和组织的执行策略；本项目不借此修改用户全局信任或执行策略。

## 构建与封存

唯一维护的契约源位于源码的 `assets/distribution/release-contract.json`；发行覆盖层将其放到配置包根。源码目录检查命令可自动回退读取该源；已解压的发行包从自身根读取契约。

构建提供 `full`、`core`、`optional-interop`、`optional-engineering`、`optional-scene` 和 `optional-render` 六种内容范围。可选包只包含固定命名空间和明确列出的文件，不能自行扩展到核心代码。工程包依赖同版 interop 包；版本、`cp313-win_amd64` ABI 与依赖均须匹配。统一分组由 `scripts/package_layout.py` 管理。`providers/presentation` 随 full/scene 提供固定本地 PptxGenJS 后端、原始许可、npm 锁和逐文件内容 pin；core 保留技能及 Python 调度入口，缺少这组依赖时不报告 PPTX 后端就绪。

构建前的 `release-evidence.json` 来自实际完整回归及源码冻结记录。它包含代码测试数、失败/错误/跳过、日志回执 SHA-256 和入包源码哈希。不要手工填写“测试通过”作为发布凭据。自有 JS/MJS/CJS 入口与 provider 的 package/source 锁必须在回归前冻结；node_modules 由 source-lock 的 SHA-256/bytes 与 npm package-lock 的版本/许可独立核对，发行时不冒充重新下载并验证 npm tarball。预览构建会拒绝缺少必需文件、版本/协议/运行时不匹配、源码测试后漂移、缺少验收摘要、私钥或凭据内容。私钥检查包括大文件、嵌套 JSON、camelCase 字段和私有 JWK，不会因为文件大于 16 MiB 就跳过。

下面是构建器的直接入口示例；`--evidence` 应指向当前版本实际生成、已经审阅的冻结记录。输出目录和 ZIP 必须全新，不能覆盖既有发行物。

```powershell
runtime/python/python.exe -B scripts/build_distribution.py build --flavor core --version 0.4.9-preview --overlay assets/distribution --evidence D:\ArchJIA-发行记录\release-evidence.json --output-dir D:\ArchJIA-releases\ArchJIA-core-0.4.9-preview --zip D:\ArchJIA-releases\ArchJIA-core-0.4.9-preview.zip
```

最终发布检查在包封存后运行，直接读取原始、尚未初始化的发行目录：

```powershell
runtime/python/python.exe -B scripts/release_contract.py verify-artifact --root D:\ArchJIA-releases\ArchJIA-core-0.4.9-preview --manifest-sha256 REVIEWED_MANIFEST_SHA256
```

先运行安装前完整性检查，再初始化收件副本。初始化会生成私有 state 和本机配置，因此不能把安装后的活动目录当成未修改的原始发行目录来比较精确清单。只有哈希一致仍不能证明发行者身份，也不能代替第二台干净 Windows、AI 客户端加载或宿主文档验收。

正式通道还需要独立 Windows、原生宿主矩阵、真实 HTTPS 运营和发行签名证据。本版明确维持预览状态，不自动晋升。

## 使用自己的发布密钥和源

项目不提供生产私钥，也不会自动建立一个发行身份。准备生产发行时，应由你控制域名、HTTPS 服务、私钥存储、证书及公钥分发渠道。私钥应放在项目与发行目录之外；不要把它写入包、Git、日志或用户配置模板。本版 Windows feed 签名入口接受你提供的 RSA XML 私钥文件，使用系统 RSA 提供程序，不把私钥内容放入 JSON 输出。

公钥文件只有 `modulus_base64` 和 `exponent_base64` 两个字段；信任文件不接受私有参数。`KEY_ID_SHA256` 是这两个公钥参数的规范 JSON 的 SHA-256。RSA 签名采用 SHA-256 和 PKCS#1 v1.5 编码，规则见 [RFC 8017](https://www.rfc-editor.org/rfc/rfc8017.html)。它是 ArchJIA feed 的签名，不是 Authenticode 或 SketchUp 官方签名。

先从最终 ZIP 及其清单生成待签名请求，再使用你已经持有的私钥签名。示例中的 HTTPS 地址只是占位示例；本项目没有在这些地址运营服务。

```powershell
runtime/python/python.exe -B scripts/release_signing.py prepare-feed --artifact D:\ArchJIA-releases\ArchJIA-full-0.4.9-preview.zip --url https://downloads.example/release.zip --version 0.4.9-preview --channel developer-preview --sequence 1 --key-id KEY_ID_SHA256 --manifest-sha256 REVIEWED_MANIFEST_SHA256 --flavor full --output D:\ArchJIA-发行记录\feed-request.json
runtime/python/python.exe -B scripts/release_signing.py sign-feed --request D:\ArchJIA-发行记录\feed-request.json --private-key E:\ArchJIA-发行私钥\publisher.xml --public-key D:\ArchJIA-发行记录\publisher-public.json --output D:\ArchJIA-发行记录\signed-feed.json
```

签名输出会立即用给定公钥复验；私钥与公钥不匹配就拒绝。工具不会上传请求、发布文件或设置真实更新源。

## 显式信任、轮换与吊销

`archjia-release-trust/1` 文档包含产品、递增 revision、明确的 `feed_url`、裸主机名 `artifact_hosts`、允许通道，以及公钥 ID 到 `public_key`/`state` 的映射。每个 key 的状态为 `active` 或 `revoked`。文档必须保持 `automatic_apply:false` 和 `publisher_identity_independently_verified:false`；这些字段不能作为自行认证身份的开关。

先审阅信任变更计划，再给出该计划的确切 SHA-256：

```powershell
runtime/python/python.exe -B scripts/release_signing.py plan-trust --trust D:\ArchJIA-发行记录\release-trust.json --desired D:\ArchJIA-发行记录\desired-trust.json --output D:\ArchJIA-发行记录\trust-plan.json
runtime/python/python.exe -B scripts/release_signing.py apply-trust --plan D:\ArchJIA-发行记录\trust-plan.json --sha256 REVIEWED_PLAN_SHA256 --confirmed
```

首次 revision 为 1；以后每次恰好递增一。轮换时保留旧 key ID 并明确标为撤销，不删除历史记录。已撤销 ID 不能在后续计划中改回 active。计划之后有人改动当前信任文件，会在写入前拒绝。应用留下先前文档、审阅计划和回执。

将签名 feed 和对应 ZIP 部署到自己控制的 HTTPS 服务后，接收方还需通过可信渠道核对公钥，明确选择这个信任文件。单纯收到公钥或网址不等于已经核实发行者。

## 检查、下载与序列回执

```powershell
runtime/python/python.exe -B scripts/release_signing.py check --trust D:\ArchJIA-发行记录\release-trust.json --state D:\ArchJIA-发行记录\sequence.json
runtime/python/python.exe -B scripts/release_signing.py download --trust D:\ArchJIA-发行记录\release-trust.json --state D:\ArchJIA-发行记录\sequence.json --output D:\ArchJIA-下载审阅\release.zip --confirmed
```

下载会验证当前有效公钥、feed 签名、通道、时效、每通道序列、明确主机白名单、体积上限和 SHA-256。feed 有界为 1 MiB；完整/可选制品有界为 512 MiB。HTTPS 重定向也不能离开允许主机。网络请求期间发生公钥吊销或信任变更时，不保存制品作为已核验成功结果。大小/哈希不符不写下载目标。下载与应用是两个动作，不自动启动安装或宿主。

制品应继续经过完整发行契约检查及相应安装计划。`acknowledge` 只确认签名制品的字节、清单版本/范围和本地序列回执，不执行安装，不认证软件可用，也不证明已经联合回滚成功。

```powershell
runtime/python/python.exe -B scripts/release_signing.py acknowledge --trust D:\ArchJIA-发行记录\release-trust.json --state D:\ArchJIA-发行记录\sequence.json --feed D:\ArchJIA-发行记录\signed-feed.json --artifact D:\ArchJIA-下载审阅\release.zip --confirmed
```

序列状态按 feed 来源和通道记录。已接受的序列不能换内容，旧序列和较低版本被拒绝；重复只读检查可以返回“已经确认”，重复写回执会拒绝。这个记录不是针对恶意本机管理员的不可回滚存储，也不能代替完整的跨通道发布治理。

既有 `scripts/maintenance.py` 的更新入口是独立的受审代码更新路线，上限 64 MiB，不覆盖 Python/Node/native 运行时。完整应用升级使用托管版本槽和联合健康/回退流程；上述 512 MiB 下载工具只把制品交给后续审阅，不把旧代码更新入口变成完整运行时升级。

## 验收与尚未具备的条件

隔离测试实际调用 Windows RSA 提供程序生成临时测试密钥并完成签名/验签，覆盖篡改、错公钥、错主机、过期、错误体积/哈希、请求中途吊销、显式轮换、撤销和序列拒绝；临时密钥不作为生产发行密钥保留。下载失败注入使用受控适配器，不能将其写成真实公网 HTTPS 通过。

本轮未配置真实生产信任，未发布公网服务，未取得或使用 ArchJIA Authenticode 证书，也未调用 SketchUp 官方签名服务。未来具备这些资源后，应另行验收真实 HTTPS 下载、证书链、吊销/轮换、渠道晋升和失败恢复，并附原始回执。Windows 路径预检还拒绝保留设备名（包括带扩展名和上标数字的 COM/LPT 名），依据 [Microsoft 文件命名规则](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file)。
