# fund：场外基金估值（HTML + FastAPI + WebSocket）

## 运行

1. 安装依赖

```bash
pip install -r requirements.txt
```

2. 启动服务

```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

3. 打开页面

- http://localhost:8000/

## 使用

- 在输入框里填入基金代码（逗号/空格分隔）
  - 示例：`004752`
- 点击“应用”后，会通过 WebSocket 订阅并每 2 秒刷新一次
- 点击列表中的某一行，可查看该基金的最新披露持仓（前 N）

## 说明

- 场外基金没有真正的实时净值，页面展示的是基金估值（以估值与最新净值计算涨跌）
- 数据源：天天基金估值接口（服务端拉取后推送给前端）
- 持仓数据来自基金定期披露（通常按季度更新），并非实时持仓；“持仓推算涨跌”是基于披露权重与成分股实时涨跌的近似
- 如遇到 WebSocket 不可用，确认已安装 requirements.txt（其中包含 websockets）

