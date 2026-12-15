# Lab 04: Olay Güdümlü (Event-Driven) CRM Senkronizasyonu ve Veri Tutarlılığı

Bu lab, modern GTM mühendisliğinde zenginleştirilmiş (enriched) müşteri adayı olaylarını CRM sistemlerine **tam olarak bir kez (exact-once)**, **yarış durumlarına (race condition) dayanıklı** ve **hata toleranslı** biçimde yazan olay güdümlü senkronizasyon servisini uygular.

## Mimari Genel Bakış

```
  Webhook Kaynağı (Enrichment / Reply)
                 │
                 ▼
       ┌───────────────────┐
       │   FastAPI Ingress │  (Idempotency-Key + Pydantic v2 Doğrulama)
       └─────────┬─────────┘
                 │
                 ▼
       ┌───────────────────┐
       │   CRMSyncWorker   │  (Deterministik Birleştirme + Üstel Geri Çekilme)
       └─────────┬─────────┘
                 │
       ┌─────────┴────────────────────────┐
       ▼                                  ▼
┌──────────────────────────────┐   ┌──────────────────────────┐
│  crm_contacts (Optimistic    │   │  dead_letter_queue (DLQ) │
│  Lock: WHERE id=? AND ver=?) │   │  retry_count + replay    │
└──────────────────────────────┘   └──────────────────────────┘
```

## Temel Mühendislik Kalıpları

- **Idempotency Keys (`idempotency_keys`)**: Aynı `Idempotency-Key` başlığı veya `event_id` ile tekrar gelen webhook'lar çift yazım yapmaz; ilk işlemin önbelleğe alınmış `SyncResult` yanıtını döndürür.
- **Optimistic Locking (`version` sütunu)**: Eşzamanlı güncellemelerde `UPDATE crm_contacts SET ..., version = version + 1 WHERE id = ? AND version = ?` sorgusu ile çakışma tespit edilir (`ConcurrencyConflictError`) ve üstel geri çekilme (exponential backoff) ile yeniden denenir.
- **Çok Kanallı Sekans Yönetimi (`SequenceState`)**: Gelen yanıt olayı (`POST /webhooks/reply-event`) aktif `IN_SEQUENCE` durumundaki kontağı anında `REPLIED` durumuna geçirir ve bekleyen sekans adımlarını (`pending_steps`) sıfırlar.
- **Dead Letter Queue (DLQ)**: Kalıcı hata veya maksimum deneme aşımında olaylar `dead_letter_queue` tablosuna kaydedilir; `GET /dlq` ile incelenip `POST /dlq/{item_id}/replay` ile yeniden oynatılabilir.

## Bileşenler

- `src/models.py`: Pydantic v2 veri modelleri (`EnrichedLeadEvent`, `ReplyEvent`, `CRMContactRecord`, `SyncResult`, `SyncStatus`, `DeadLetterItem`, `SequenceState`).
- `src/storage.py`: PostgreSQL uyumlu SQL şemasına sahip, iş parçacığı güvenli SQLite tabanlı `CRMRepository`.
- `src/worker.py`: Çakışma çözümü, üstel geri çekilmeli yeniden deneme, DLQ yönlendirmesi ve yanıt önceliklendirmesi yapan `CRMSyncWorker`.
- `src/api.py`: `POST /webhooks/enriched-lead`, `POST /webhooks/reply-event`, `GET /crm/contacts/{email}`, `GET /dlq`, `POST /dlq/{item_id}/replay` ve `GET /health` uç noktalarını sunan FastAPI uygulaması.
- `demo.py`: `TestClient` üzerinden idempotent tekrar oynatma, sürümlü güncelleme, yanıt ile sekans durdurma ve DLQ tekrar oynatma akışlarını gösteren CLI demosu.

## Kurulum

```bash
cd labs/04-event-driven-crm-sync
pip install -r requirements.txt
```

## Kullanım

CLI demosunu çalıştırın:

```bash
python demo.py
```

Sunucuyu yerelde başlatmak için:

```bash
uvicorn src.api:app --reload
```

## Testler

```bash
pytest -v
```
