# 1.2. Olay Güdümlü Gelir Döngüleri (Funnel'dan Flywheel'e Geçiş)

> *"Bir dağıtık sistemde bileşenler birbirini doğrudan çağırıyorsa, tek bir yavaş API tüm gelir motorunuzu kilitler. Gevşek bağlılık (loose coupling) yalnızca ölçeklenebilirlik değil, hayatta kalma meselesidir."*  
> — **Dağıtık GTM Sistemleri Prensibi**

Geleneksel satış ve pazarlama mimarisi, doğrusal ve tek yönlü bir **huni (funnel)** varsayımına dayanır: *Lead Toplama → CSV İçe Aktarma → Zenginleştirme → CRM'e Yükleme → E-posta Dizisine Ekleme*. Bu doğrusal boru hattı (batch-and-blast) yaklaşımı iki ölümcül yapısal kusur taşır:

1. **Yüksek Gecikme (Latency) ve Bağlam Kaybı:** Bir şirketin kariyer sayfasında kritik bir ilan açılması ile satış ekibinin bundan haberdar olması arasında günler veya haftalar geçer. Oysa B2B niyet sinyallerinin yarı ömrü kısadır.
2. **Kırılgan Senkron Bağımlılıklar:** No-code otomasyon araçlarında (Zapier/Make) kurulan senkron zincirlerde 4. adımdaki bir API zaman aşımına uğradığında, durum kaybolur, veri kısmen yazılır veya tekrar denendiğinde aynı karar vericiye iki kez e-posta gönderilir.

**Olay Güdümlü Gelir Döngüsü (Event-Driven Revenue Flywheel)**, tüm GTM operasyonlarını asenkron olay akışları (**Event Streams**), değiştirilemez olay şemaları (**Immutable Event Schemas**) ve eşgüçlü (**Idempotent**) tüketici işçiler (Workers) üzerine inşa eder.

---

## 1. Lineer Huni vs. Olay Güdümlü Döngü Topolojisi

```text
[GELENEKSEL LİNEER HUNİ — Kırılgan & Senkron]
CSV Upload ──► Enrichment Tool ──► CRM ──► Sequencing Tool ──► (Geri besleme yok / Sızıntı)


[OLAY GÜDÜMLÜ GELİR DÖNGÜSÜ — Asenkron & Kapalı Devre]

   ┌──────────────────┐     ┌──────────────────┐     ┌──────────────────┐
   │  Sinyal Üretici  │     │   Ürün Telemetri │     │   CRM Webhook    │
   │ (Scraper / CDC)  │     │   (PLG Events)   │     │ (Stage Changes)  │
   └────────┬─────────┘     └────────┬─────────┘     └────────┬─────────┘
            │                        │                        │
            ▼                        ▼                        ▼
  ========================================================================
  ||         EVENT BUS (Redis Streams / Apache Kafka Topics)            ||
  ||  [gtm.signals.raw] [gtm.entities.enriched] [gtm.outreach.dispatch] ||
  ========================================================================
       │                      │                         │           ▲
       ▼                      ▼                         ▼           │ (Kapalı Devre
 ┌───────────┐         ┌─────────────┐          ┌─────────────┐     │  Geri Besleme:
 │ Waterfall │────────►│ ICP & Agent │─────────►│  Delivery   │─────┘  Reply / Bounce /
 │  Worker   │         │   Worker    │          │   Worker    │        Closed-Won)
 └─────┬─────┘         └──────┬──────┘          └──────┬──────┘
       │ (Hata > MaxRetry)    │                        │
       ▼                      ▼                        ▼
  ========================================================================
  ||                 DEAD-LETTER QUEUE (gtm.dlq.events)                 ||
  ========================================================================
```

---

## 2. Olay Şeması Tasarımı (Event Envelope & Pydantic Sözleşmesi)

Olay güdümlü bir GTM sisteminde her mesaj, taşıdığı iş yükünden (`payload`) bağımsız olarak standart bir **zarf (Envelope)** yapısına sahip olmalıdır. Bu zarf; izlenebilirlik (`trace_id`), sıralama (`occurred_at`), şema evrimi (`schema_version`) ve tekrar işleme koruması (`idempotency_key`) sağlar.

```python
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class EventTopic(str, Enum):
    SIGNALS_RAW = "gtm.signals.raw"
    ENTITIES_ENRICHED = "gtm.entities.enriched"
    DECISIONS_SCORED = "gtm.decisions.scored"
    OUTREACH_DISPATCH = "gtm.outreach.dispatch"
    OUTREACH_OUTCOME = "gtm.outreach.outcome"
    DLQ = "gtm.dlq.events"


class EventEnvelope(BaseModel):
    event_id: UUID = Field(default_factory=uuid4)
    trace_id: UUID = Field(default_factory=uuid4)
    schema_version: Literal["1.0"] = "1.0"
    event_type: str = Field(..., examples=["signal.job_posting.detected", "outreach.email.sent"])
    source_service: str = Field(..., examples=["careers-cdc-watcher", "waterfall-worker"])
    entity_key: str = Field(..., description="Partition/routing anahtarı (örn. canonical domain)")
    idempotency_key: str = Field(..., min_length=16, max_length=128)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    payload: Dict[str, Any]

    @staticmethod
    def build_idempotency_key(namespace: str, entity_key: str, discriminator: str) -> str:
        """Deterministik SHA-256 tabanlı idempotency anahtarı üretir."""
        raw = f"{namespace}:{entity_key.lower().strip()}:{discriminator}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


# Örnek Olay Üretimi
signal_event = EventEnvelope(
    event_type="signal.job_posting.detected",
    source_service="careers-cdc-watcher",
    entity_key="acme.io",
    idempotency_key=EventEnvelope.build_idempotency_key(
        namespace="job_signal",
        entity_key="acme.io",
        discriminator="senior-data-engineer-2026-W50",
    ),
    payload={
        "role_title": "Senior Data Engineer (Snowflake & dbt)",
        "department": "Data Platform",
        "posting_url": "https://acme.io/careers/senior-data-engineer",
        "confidence": 0.94,
    },
)
```

### Partitioning (Bölümleme) Stratejisi

Kafka veya Redis Streams'de **aynı şirkete (`entity_key = canonical_domain`) ait tüm olaylar aynı bölüme (partition)** yönlendirilmelidir. Aksi takdirde bir işçi `acme.io` için zenginleştirme yaparken, başka bir işçi paralel olarak aynı şirket için CRM kaydı açmaya çalışır ve **yarış durumu (race condition)** oluşur.

---

## 3. Redis Streams vs. Apache Kafka: Mimari Seçim Matrisi

| Kriter | Redis Streams | Apache Kafka / Redpanda | Ne Zaman Seçilmeli? |
| :--- | :--- | :--- | :--- |
| **Operasyonel Karmaşıklık** | Çok düşük (tek Redis örneği) | Orta-Yüksek (Broker, Partition, Raft/KRaft) | Erken/Orta ölçekli GTM ekipleri (< 500k olay/gün) için **Redis Streams**. |
| **Gecikme (Latency)** | < 2 ms | 5–20 ms | Gerçek zamanlı PLG tetiklemelerinde her ikisi de fazlasıyla yeterlidir. |
| **Veri Saklama (Retention)** | Bellek sınırlı (`MAXLEN ~`) | Disk tabanlı, sınırsız/aylarca replay | Tüm olay geçmişini tekrar oynatmak (Event Replay) gerekiyorsa **Kafka/Redpanda**. |
| **Tüketici Grupları** | `XGROUP` / `XREADGROUP` / `XACK` | Consumer Groups + Offset Commit | Her ikisi de yatay ölçekleme ve en az bir kez (at-least-once) teslimat sunar. |

---

## 4. Eşgüçlülük (Idempotency), Geri Basınç (Backpressure) ve Dead-Letter Queue

Dağıtık mesaj kuyrukları **"En Az Bir Kez Teslimat" (At-Least-Once Delivery)** garantisi verir; yani ağ kesintisi veya işçi çökmesi durumunda aynı mesaj bir tüketiciye iki kez gelebilir. GTM sistemlerinde bir e-postanın iki kez gönderilmesi kabul edilemez bir itibar felaketidir. Bu nedenle **tüketici tarafında atomik eşgüçlülük (Consumer-Side Idempotency)** zorunludur.

### 4.1. Redis Streams Tüketici İşçisi (Idempotency + Backpressure + DLQ)

```python
from __future__ import annotations

import asyncio
import json
import logging
from typing import Awaitable, Callable

import redis.asyncio as redis

logger = logging.getLogger("gtm.event_worker")


class ResilientStreamWorker:
    def __init__(
        self,
        redis_client: redis.Redis,
        stream_key: str,
        dlq_stream_key: str,
        group_name: str,
        consumer_name: str,
        handler: Callable[[dict], Awaitable[None]],
        max_concurrency: int = 10,
        max_retries: int = 3,
        idempotency_ttl_seconds: int = 86400 * 7,
    ):
        self.r = redis_client
        self.stream = stream_key
        self.dlq_stream = dlq_stream_key
        self.group = group_name
        self.consumer = consumer_name
        self.handler = handler
        self.sem = asyncio.Semaphore(max_concurrency)  # Backpressure kontrolü
        self.max_retries = max_retries
        self.idem_ttl = idempotency_ttl_seconds

    async def ensure_group(self) -> None:
        try:
            await self.r.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except redis.ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def _acquire_idempotency_lock(self, idem_key: str) -> bool:
        """
        Atomik SET NX EX: Anahtar daha önce işlendiyse False döner.
        Üretimde kalıcı iz için PostgreSQL UNIQUE constraint ile desteklenmelidir.
        """
        lock_key = f"gtm:idem:{self.group}:{idem_key}"
        acquired = await self.r.set(lock_key, "1", ex=self.idem_ttl, nx=True)
        return bool(acquired)

    async def _process_single(self, msg_id: str, fields: dict) -> None:
        async with self.sem:
            raw_payload = fields.get("data", "{}")
            event = json.loads(raw_payload)
            idem_key = event.get("idempotency_key", msg_id)

            if not await self._acquire_idempotency_lock(idem_key):
                logger.info("Duplicate event skipped | idempotency_key=%s", idem_key)
                await self.r.xack(self.stream, self.group, msg_id)
                return

            attempt = 0
            while attempt < self.max_retries:
                attempt += 1
                try:
                    await self.handler(event)
                    await self.r.xack(self.stream, self.group, msg_id)
                    return
                except Exception as exc:
                    logger.warning(
                        "Handler failed (attempt %d/%d) | msg_id=%s err=%s",
                        attempt,
                        self.max_retries,
                        msg_id,
                        exc,
                    )
                    if attempt < self.max_retries:
                        await asyncio.sleep(2 ** attempt)  # Exponential backoff
                    else:
                        # Max retry aşıldı -> Dead-Letter Queue'ya taşı ve ana akışı tıkama
                        await self.r.xadd(
                            self.dlq_stream,
                            {
                                "original_stream": self.stream,
                                "original_msg_id": msg_id,
                                "error": repr(exc),
                                "data": raw_payload,
                            },
                            maxlen=100_000,
                            approximate=True,
                        )
                        # Başarısız işlemde idempotency kilidini serbest bırak (replay için)
                        await self.r.delete(f"gtm:idem:{self.group}:{idem_key}")
                        await self.r.xack(self.stream, self.group, msg_id)

    async def run_forever(self) -> None:
        await self.ensure_group()
        while True:
            # Backpressure: Semaphore doluysa yeni batch çekmeden bekle
            if self.sem.locked():
                await asyncio.sleep(0.1)
                continue

            entries = await self.r.xreadgroup(
                groupname=self.group,
                consumername=self.consumer,
                streams={self.stream: ">"},
                count=10,
                block=2000,
            )
            if not entries:
                continue

            tasks = []
            for _stream_name, messages in entries:
                for msg_id, fields in messages:
                    tasks.append(asyncio.create_task(self._process_single(msg_id, fields)))

            if tasks:
                await asyncio.gather(*tasks)
```

### 4.2. Geri Basınç (Backpressure) Neden Kritiktir?

Sinyal kazıyıcınız bir sabah 50.000 yeni iş ilanı yakalayabilir. Ancak alt akıştaki (downstream) zenginleştirme API'si saniyede yalnızca 10 isteğe (`10 RPS`), LLM ajanınız ise dakikada 200.000 token'a izin verir.

* **Backpressure yoksa:** Tüketici tüm mesajları belleğe çeker, HTTP 429 (`Too Many Requests`) fırtınası başlar, tüm mesajlar DLQ'ya dökülür ve bellek taşar (OOM Kill).
* **Backpressure varsa:** Kuyruk (Redis Streams/Kafka) doğal bir **şok emici (buffer)** görevi görür. Tüketici işçiler yalnızca kendi `Semaphore` kapasiteleri ve token-bucket hız sınırları elverdiği hızda mesaj çeker (`pull-based consumption`).

---

## 5. Kapalı Devre Geri Besleme (Closed-Loop Feedback Events)

Huni ile döngü arasındaki en belirleyici fark, çıktıların tekrar girdi olarak sisteme dönmesidir:

| Geri Besleme Olayı (`event_type`) | Tetikleyen Kaynak | Sistem Üzerindeki Otomatik Etki |
| :--- | :--- | :--- |
| `outreach.email.bounced_hard` | SMTP / ESP Webhook | Kişi `invalid` işaretlenir, sekans anında durdurulur, doğrulama katmanına negatif eğitim sinyali gider. |
| `outreach.reply.positive` | Inbox Listener / IMAP | Tüm kanallardaki (LinkedIn, E-posta) bekleyen görevler milisaniyeler içinde iptal edilir, CRM'de fırsat açılır. |
| `crm.opportunity.closed_won` | Salesforce / HubSpot Webhook | Şirketin sinyal geçmişi ve ICP vektörü, ağırlık kalibrasyon (Feature Store) tablosuna pozitif etiketle yazılır. |
| `outreach.unsubscribe` | Tracking Endpoint | Küresel baskılama listesine (`global_suppression_list`) kalıcı olarak eklenir; gelecekteki tüm kampanyalardan dışlanır. |

---

## Mühendislik Kontrol Listesi

- [ ] Sistemdeki her olay standart bir zarf (`event_id`, `trace_id`, `schema_version`, `idempotency_key`, `occurred_at`) içeriyor mu?
- [ ] Aynı şirkete/kişiye ait olaylar yarış durumlarını önlemek için tutarlı bir `entity_key` ile bölümleniyor (partitioned) mu?
- [ ] Tüm dış etkili (side-effect) işlemler — özellikle CRM yazma ve e-posta gönderimi — deterministik `idempotency_key` ile korunuyor mu?
- [ ] Üçüncü parti API limitlerine (HTTP 429) karşı tüketici tarafında `Semaphore` veya token-bucket tabanlı backpressure mekanizması aktif mi?
- [ ] Zehirli mesajların (poison pills) kuyruğu kilitlemesini önlemek için `max_retries` sonrası mesajları izole eden bir Dead-Letter Queue (DLQ) ve alarm mekanizması kurulu mu?
- [ ] İşçi çökmelerinde yarım kalmış mesajları (Pending Entries List — PEL) geri alacak bir `XAUTOCLAIM` veya offset kurtarma süreci tanımlandı mı?

---

**Önceki Bölüm:** [1.1. İdeal Müşteri Profili (ICP) ve TAM'ın Matematiksel Modellemesi](./01-icp-ve-tam-veri-modelleme.md)  
**Sonraki Bölüm:** [1.3. Modern GTM Veri Yığını ve Veri Ambarı Şeması](./03-gtm-veri-ambari-semasi.md)
