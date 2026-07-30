# Canvas 上传与提交作业：实现经验和排障手册

本文记录 `sjtuclaw` 接入 SJTU Canvas 时，文件上传和作业提交实际遇到的问题。供后续 Agent 修改 `CanvasClient`、排查 HTTP 500 或处理用户提交请求时参考。

## 一、首先区分“上传文件”和“提交作业”

这两个动作不是一回事：

1. `canvas_upload_submission_file` 把本地文件上传到 Canvas，返回 Canvas `file_id`。
2. `canvas_submit_assignment` 使用该 `file_id`，以 `online_upload` 类型正式提交作业。

除非用户明确要求提交，否则完成上传后必须停止，不能自动调用提交工具。上传失败后也不能绕过错误，擅自选择旧文件或已有提交记录。

当前实现刻意使用个人文件入口：

```text
POST /api/v1/users/self/files
```

文件上传成功后，再显式调用：

```text
POST /api/v1/courses/{course_id}/assignments/{assignment_id}/submissions
```

不要轻易改回作业 submission 专用的文件入口。它会把“文件上传”和“作业提交上下文”重新耦合；部分 Canvas 部署的行为存在差异，曾出现 HTTP 500 和文件被意外关联到提交的情况。

## 二、Canvas 文件上传是三步握手

### 第一步：申请上传

向 Canvas API 发送文件元数据：

```text
POST /api/v1/users/self/files
```

常用参数：

- `name`
- `size`
- `content_type`
- `on_duplicate=rename`

`on_duplicate=rename` 很重要：不要覆盖用户个人文件区中已有的同名文件。

Canvas 返回：

```json
{
  "upload_url": "由 Canvas 返回的临时地址",
  "upload_params": {
    "不透明参数": "不透明值"
  }
}
```

### 第二步：上传文件字节

必须把第一步返回的全部 `upload_params` 原样放入 `multipart/form-data`，再把 `file` 作为最后一个表单字段发送到 `upload_url`。

关键限制：

- 不得增删或修改 `upload_params`。
- 不得向签名上传地址发送 Canvas Bearer Token。
- 不要自动跟随重定向，否则可能丢失用于第三步的 `Location`。
- `.7z` 通常使用 `application/x-7z-compressed`，未知类型才回退到 `application/octet-stream`。

第二步可能直接返回文件 JSON，也可能返回 `201`/`3xx` 和 `Location`。

### 第三步：确认上传完成

收到 `Location` 后必须访问它，否则文件可能一直处于 pending 状态，不会出现在文件列表中。

Canvas 官方文档正文要求使用 GET，但同一文档的示例仍使用空 POST。SJTU Canvas 实际出现过：

```text
GET /api/v1/files/{file_id}/create_success?... -> HTTP 500
```

因此当前兼容策略是：

1. 优先 GET `Location`，遵循官方的前向兼容建议。
2. GET 返回 HTTP 错误后，先读取 `/api/v1/files/{file_id}`。
3. 如果文件已经存在，说明服务器完成了写入，只是在返回结果时失败，直接使用该文件。
4. 如果文件尚不存在，再对 `Location` 发送空 POST。
5. POST 仍报错时再次检查文件；只有确认文件确实不可用才返回错误。

该逻辑位于 `CanvasClient._confirmUploadLocation()`。修改时必须保留“失败后先探测文件”的步骤，避免重复完成已经成功的确认操作。

## 三、为什么曾经一直只看到通用 HTTP 500

旧的 `_getJson()` 错误信息没有包含 HTTP 方法和端点：

```text
Canvas request failed: HTTP 500
```

这无法区分错误发生在：

- 上传初始化；
- 上传确认；
- 确认后的文件查询；
- 其他 Canvas GET 请求。

现在错误信息必须保留方法和安全化端点，例如：

```text
Canvas POST /api/v1/users/self/files failed: HTTP 500: ...
Canvas GET https://oc.sjtu.edu.cn/api/v1/files/123/create_success failed: HTTP 500: ...
Canvas upload confirmation failed with both GET and POST at ...
```

`Location` 可能带有 `uuid` 等签名参数。错误消息和日志只能显示问号前的地址，不得记录完整查询参数。

## 四、排查顺序

出现上传失败时按以下顺序检查：

1. 确认应用启动日志中的 `upload_strategy` 与源码一致，排除未重启或启动了另一个安装副本。
2. 检查本地文件是否存在、是否为普通文件，并记录精确字节数，不要只依赖 `ls -lh` 的近似值。
3. 读取 assignment 详情，确认：
   - `submission_types` 包含 `online_upload`；
   - 扩展名符合 `allowed_extensions`；
   - 作业未锁定；
   - 剩余提交次数允许再次提交；
   - 目标 assignment 没有选错。
4. 读取个人文件配额：

   ```text
   GET /api/v1/users/self/files/quota
   ```

5. 根据错误里的 HTTP 方法和端点判断失败阶段。
6. 如果错误来自 `create_success`，检查对应 `file_id` 是否已经可读。
7. 上传成功后，核对返回文件的名称、大小和类型；不要仅凭同名旧文件判断成功。
8. 只有用户明确授权提交时，才把本次上传返回的 `file_id` 交给 `canvas_submit_assignment`。
9. 提交后重新读取 assignment/submission，核对 attempt、状态和附件，不能只相信 POST 的成功响应。

只读排查期间不得发送上传初始化、确认或提交请求，因为这些接口会改变 Canvas 状态。

## 五、测试要求

上传流程应使用 `httpx.MockTransport` 测试，不要在自动化测试中访问真实 Canvas。至少覆盖：

- 初始化使用个人文件入口，且包含 `on_duplicate=rename`。
- 签名上传请求不携带 Bearer Token。
- 第二步不自动跟随重定向。
- GET 确认成功。
- GET 确认返回 500，但文件实际上已经创建。
- GET 确认失败、文件尚不可用、空 POST 确认成功。
- 初始化和确认错误包含具体端点。
- 错误信息不会泄露 `uuid` 等签名查询参数。
- 上传工具只上传，提交工具才正式提交。

修改后至少运行：

```bash
python -m unittest tests.test_canvas -v
python -m unittest discover -s tests -v
git diff --check
```

## 六、安全注意事项

- Canvas Token 只能从 `config/canvas.json` 加载，禁止打印、写入 session、错误消息或测试快照。
- `upload_url` 和 `Location` 中可能包含临时签名，不要完整记录。
- 不要为了测试而真实上传或提交用户作业。
- 不要把已有同名文件的 ID 当成本次文件 ID，除非已核对内容或至少核对精确大小并获得用户确认。
- 正式提交属于外部写操作，应继续受权限审批和用户明确意图约束。

## 七、官方资料

- [Canvas：Uploading Files](https://canvas.instructure.com/doc/api/file.file_uploads.html)
- [Canvas：Submissions API](https://canvas.instructure.com/doc/api/submissions.html)
- [Canvas：Files API](https://canvas.instructure.com/doc/api/files.html)
