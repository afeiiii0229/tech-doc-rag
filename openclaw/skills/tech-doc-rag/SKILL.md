---
name: tech-doc-rag
description: 回答任何關於 NVIDIA NVOS、NVLink 交換器、交換器設定、CLI 指令、功能與規格的問題時，一律先用本機 RAG 服務檢索原文。這是這類問題唯一的資料來源——不要靠自己的記憶、也不要上網。
metadata:
  {
    "openclaw":
      {
        "emoji": "📘",
        "requires": { "bins": ["curl", "jq"] }
      }
  }
---

# 何時使用

只要使用者的問題牽涉 **NVIDIA NVOS、NVLink 交換器、交換器設定、CLI 指令、功能、規格、版本相依資訊**，
**一律先用這個 Skill 檢索**。這是回答這類問題的**唯一正確來源**。

**絕對不要**：憑自己的記憶作答、或嘗試用 web 搜尋（那會答錯或過期）。本機 RAG 服務裡是該手冊的權威原文。

# 怎麼做

第一步永遠是用 shell 呼叫本機 RAG 檢索服務（只綁本機 127.0.0.1:8000）：

```bash
curl -s http://127.0.0.1:8000/search \
  -H 'Content-Type: application/json' \
  -d '{"query": "<把使用者問題或改寫後的查詢放這裡>"}' | jq .
```

回傳 `results` 陣列，每筆含 `text`(原文)、`source`(檔名)、`page`(頁碼)、分數。

# 作答規則

1. **只根據 `results` 的 `text` 作答**，不得補腦或臆測。
2. 片段不足以回答時，明說「文件中查無此資訊」，不要硬掰，也不要改用其他來源。
3. 每個結論後標註來源，格式：`[來源: <source> p.<page>]`。
4. 問題含糊時，先改寫成更精準的查詢再檢索（例如補上版本號、元件名）。
5. 必要時可改變 query 多查幾次（換關鍵字）以涵蓋不同段落。

# 疑難排解

- `curl` 回 connection refused → RAG 容器沒起來，提醒使用者在專案目錄跑 `docker compose up -d`。
- `results` 為空 → 可能尚未建索引，提醒使用者跑 `curl -X POST http://127.0.0.1:8000/embed`。
