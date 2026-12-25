# CrossBorder · 跨境电商订单工作台

一个用 FastAPI 和 SQLAlchemy 实现的商品、订单与支付状态管理示例。浏览器工作台和 OpenAPI 文档共用同一套接口。默认使用 SQLite，无需配置外部服务即可体验下单流程。

## 运营助手 · v0.3

在工作台使用商品资料生成上架文案、翻译卖点或拟写客服回复。支持中文、英文、日文和西班牙文。草稿可编辑、复制，不会自动发布或发送给客户。

| 在工作台试一试 | 默认离线演示 | 配置本地模型后 |
| --- | --- | --- |
| 保存“无线耳机”，特点填“轻巧便携，含充电盒”，生成英文文案 | 用词库和单价拼装商品卡 | 依据商品资料生成标题和简短介绍 |
| 选择日语，点“试用翻译示例” | 翻译已收录的短语，遇到未知词会提示 | 支持自由文本翻译 |
| 选择商品，用中文问“多少钱？” | 从数据库引用单价，其他问题引导人工确认 | 根据商品信息拟写回复，需人工复核 |

### 可选 · 启用 Ollama

在本机安装 [Ollama](https://ollama.com/)，启动服务，在 PowerShell 执行 `ollama pull qwen2.5:3b`。随后在项目根目录的 .env 中添加 `OLLAMA_MODEL=qwen2.5:3b` 并重启应用。也可填写其他已安装的本地对话模型名称。留空使用离线演示。

`GET /assistant/mode` 返回配置。设置模型后，`POST /assistant` 调用本机 127.0.0.1:11434/api/chat，失败时返回 503。翻译只传入原文，文案与客服可使用商品名称、描述和单价。请勿输入个人信息。模型可能生成不准确的内容，请核实后再使用。

## 本地运行

使用 Python 3.13，在仓库根目录执行以下 PowerShell 命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app
```

打开 [订单工作台](http://127.0.0.1:8000/dashboard)，新增 Wireless Earbuds，单价填 29.90 美元。选择该商品，下单 2 件。新订单金额应为 **59.80 美元**，待付款订单增加 1，已收款不变。刷新页面后数据保存在本地 demo.db。

[接口文档](http://127.0.0.1:8000/docs) · [数据库健康检查](http://127.0.0.1:8000/health)

## 订单与支付

| 接口 | 行为 |
| --- | --- |
| GET /health | 执行 SELECT 1，连接异常时返回 503 |
| GET、POST /products | 查询或新增商品，单价为正数，最多两位小数 |
| GET、POST /orders | 查询或创建订单，服务端读取商品价格并保存下单单价 |
| POST /payments/checkout/{order_id} | 为待付款订单创建 Stripe 测试结账页面 |
| POST /webhooks/stripe | 验签并核对订单、付款状态、币种及金额，重复通知不会再次改变已付款状态 |

支付成功跳转页仅展示提示。订单状态由服务端回调更新，可避免仅凭浏览器跳转就记为收款。

## 可选配置

复制 .env.example 为 .env。定义 DB_HOST 后使用 MySQL，填写其余 DB 字段，并提前创建空数据库。在新库执行以下命令建表。

```powershell
.\.venv\Scripts\python.exe -c "import app.models; from app.database import Base, engine; Base.metadata.create_all(engine)"
```

测试支付需要 Stripe 测试密钥和 webhook 签名密钥，并将测试事件转发至 /webhooks/stripe。配置缺失时结账接口返回 503。请勿提交 .env。

## 自动化测试

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_api
```

测试在随机本地端口启动 Uvicorn，使用独立临时 SQLite 文件，覆盖页面与接口可用性、输入校验、金额计算和模拟支付回调。测试不访问 Stripe 或业务数据库。另覆盖四语词库、商品价格、未知问题、模拟模型响应和超时。模型测试使用模拟响应，不衡量实际生成质量。

## 适用范围

仅用于本地演示。尚未实现身份认证、用户隔离和生产级支付对账。金额沿用原始浮点字段，正式上线前应迁移到整数分或定点小数。
