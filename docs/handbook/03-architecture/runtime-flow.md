# Runtime 請求流

```mermaid
sequenceDiagram
  participant UI as UI / CLI
  participant S as runtime.server
  participant C as SaiCore
  participant E as EventPublisher
  participant R as ModelRouter
  UI->>S: POST /v1/chat
  S->>C: handle(SaiRequest)
  C->>E: core.run.started …
  C->>R: generate_request
  R-->>C: ModelResponse
  C->>E: model.* / core.run.completed
  C-->>S: SaiResponse
  S-->>UI: JSON（已 scrub secrets）
```

**問題這張圖回答：** 瀏覽器會不會直接拿著 API key 去打 OpenAI？

答：不會。金鑰只在本機 runtime 行程。

持久化事件：`data/events/runtime/*.jsonl`；完整性：`data/events/runtime-integrity/`。
