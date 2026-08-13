# XMAX 离线 API 参考

> 本文档记录 XMAX 离线视频生成 API 的完整调用方式（本项目实测验证）。
> 参考官方文档：https://platform.xmaxai.com/docs/capabilities/offline-video/api-reference

## 1. 基本信息

| 项 | 值 |
|---|---|
| Base URL | `https://api.xmaxai.com/open/api/v1` |
| 备用域名 | `https://cloud.xmax.22duck.cn/open/api/v1`（两者共享同一 COS bucket，可互换） |
| 认证 | Header `X-Api-Key: <api_key>` |
| 响应信封 | `{"success": true, "code": 0, "message": "", "data": {...}}` |
| 内容类型 | `Content-Type: application/json` |

## 2. 素材上传（COS STS）

离线 API 的素材必须是可以**公网访问的 URL**（本地 `127.0.0.1` 不可达）。

```bash
# 1) 获取 STS 临时凭证
curl -X GET "$BASE/cos/sts" -H "X-Api-Key: $KEY"
# 返回: { bucket, region, prefix, credentials:{ accessKeyId, secretAccessKey, sessionToken } }

# 2) 用 COS SDK 直传（Node.js）
#    bucket = xmax-nj-1256661457, region = ap-nanjing
#    Key = `${prefix}${Date.now()}_${文件名}`
#    上传后 URL = https://${bucket}.cos.${region}.myqcloud.com/${key}
```

**要点**：
- 使用 `cos-nodejs-sdk-v5`（npm 包，v3.x）`putObject` 上传，Body 用 `fs.createReadStream`；
- STS 有效期约 30 分钟，脚本缓存 25 分钟自动刷新（见 `runner_offline.mjs` 的 `getCosClient`）；
- Content-Type：`.mp4 → video/mp4`，`.jpg → image/jpeg`，`.png → image/png`；
- 上传 URL 缓存到 `offline_upload_cache.json`（键=本地绝对路径，值=COS URL），`--skip-upload` 可复用。

## 3. 提交任务

```
POST /offline-task
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `prompt` | 是 | 1-1024 字符文字描述 |
| `refVideoPath` | 是 | 源视频公网 URL（**< 1 秒会被拒绝**） |
| `refImagePath` | 否 | 参考图公网 URL（换装/换人时用 prompt 素材图） |
| `quality` | 是 | `sd` 或 `hd` |
| `fps` | 否 | 帧率 |

返回：`data.uid`（任务唯一标识）。

## 4. 查询任务状态

```
GET /offline-task/{taskUid}
POST /offline-task/batch-query     # body: {"taskUids":[...]}，最多 100 个
GET /offline-task/page?pageNumber=1&pageSize=20&status=processing
```

任务状态：`submitted | processing | completed | error`

完成后的结果字段：
- `result.result_url`：结果视频 COS URL，可直接下载；
- `chargePoints`：扣费点数；
- `billableDurationSeconds`：计费秒数。

## 5. 计费规则

```
credits = max( floor( quality_factor × resolved_fps / 24 × billable_seconds ), 5 )
```

| 档位 | quality_factor |
|---|---|
| sd | 1.0 |
| hd | 1.5 |

- 单个任务计费上限 600 秒；
- 实测（hd 档）：8.17s 视频 ≈ 15 credits；15-22s ≈ 15-33 credits；
- 每用户最多 **100 个 submitted + processing 任务**，超出报错，必须分批。

## 6. 错误码速查

| 错误码 | 含义 | 处理 |
|---|---|---|
| 46001 / 46002 | 认证/参数错误 | 检查 `X-Api-Key`、body 字段 |
| 46017 | 信用不足 | 充值 |
| 46018 / 46019 | 素材 URL 无法访问 | 确认已上传 COS 且 URL 公网可达 |
| 46026 | `quality` 非法 | 只能 `sd`/`hd` |
| 46027 | `fps` 非法 | 检查数值范围 |
| 40032-40039 | 参数校验失败 | 检查 prompt 长度、URL 格式等 |
| 40045 | 活跃任务超 100 | 减小并发，分批提交 |

## 7. 实测调用示例（curl 冒烟）

```bash
BASE=https://api.xmaxai.com/open/api/v1
KEY=$(cat xmax-test/api_key.txt)

# 上传素材得到公网 URL（略，用 cos-nodejs-sdk-v5 或控制台）

# 提交
curl -X POST "$BASE/offline-task" \
  -H "X-Api-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"prompt":"视频中人物衣服替换成参考图中衣服","refVideoPath":"https://xmax-nj-1256661457.cos.ap-nanjing.myqcloud.com/<key>.mp4","refImagePath":"https://xmax-nj-1256661457.cos.ap-nanjing.myqcloud.com/<key>.jpg","quality":"hd"}'
# → {"data":{"uid":"..."}}

# 查询
curl -X GET "$BASE/offline-task/<uid>" -H "X-Api-Key: $KEY"
# → {"data":{"status":"completed","result":{"result_url":"https://..."},"chargePoints":15,...}}
```

## 8. 与在线 API 的区别（迁移要点）

| 维度 | 在线（原） | 离线（现用） |
|---|---|---|
| 素材 | 本地/回传 URL | 必须公网 URL（COS） |
| 提交 | 实时流式 | `POST /offline-task` 异步 |
| 结果 | 实时返回 | 轮询状态后下载 `result_url` |
| 计费 | 即时 | 完成后 `chargePoints` |
| SDK | `@xmaxai/sdk`（仅实时，无离线） | 直接 REST 调用 |

## 9. vibex 类玩法的特殊处理

涉及原视频选帧逻辑的功能（运镜/对口型/手势舞/舞蹈(全身)/舞蹈/换动作/搞怪），
feed 视频需要**先随机截一帧**作为参考图：

- `refVideoPath` = prompt 素材视频 URL；
- `refImagePath` = feed 视频截图 URL（`capture_file`，用 ffmpeg 或浏览器抽帧）；
- `prompt` = 文字 prompt。

实现：生成 test_plan 时给 combo 加 `capture_file` 字段；runner 上传时把截图一并传 COS 并作为 `refImagePath` 提交（`runner_offline.mjs` 已支持 `capture_file` 路径收集）。
