# 5.3. Çok Kanallı Durum Makineleri (Stateful Multi-Channel FSM)

> *"Bir karar verici E-posta'dan 'İlgileniyorum, Perşembe görüşelim' diye yanıt verdikten 2 saat sonra, LinkedIn otomasyonunuzun ona 'İlk mesajımı gördünüz mü?' diye takip mesajı atması, GTM mühendisliğindeki en utanç verici dağıtık sistem hatasıdır (distributed state inconsistency)."*

---

## 1. Neden Basit Zamanlayıcılar (Cron Cadences) Yetersizdir?

Geleneksel satış araçları çok kanallı dizileri (sequences) birbirinden habersiz bağımsız zamanlayıcılar olarak yürütür: "1. gün e-posta at, 3. gün LinkedIn isteği gönder, 5. gün arama görevi aç." Bu mimari üç ölümcül hata üretir:

1. **Kanallar Arası Yarış Durumu (Cross-Channel Race Condition):** Alıcı bir kanaldan yanıt verdiğinde veya abonelikten çıktığında diğer kanallardaki kuyruğa alınmış işler zamanında iptal edilemez.
2. **Bağlamsız OOO (Out-of-Office) Yönetimi:** Alıcı "15 Mayıs'a kadar tatildeyim" otomatik yanıtı verdiğinde sistem bunu ya gerçek yanıt sanıp diziyi kapatır ya da tatil boyunca 3 takip mesajı daha yığar.
3. **Çift Gönderim (Duplicate Dispatch):** Ağ hatası veya webhook tekrarı nedeniyle aynı adıma iki kez girilir.

Çözüm, her `(prospect_id, campaign_id)` çiftini **Olay Kaynaklı bir Sonlu Durum Makinesi (Event-Sourced Finite State Machine — FSM)** olarak modellemektir.

---

## 2. Çok Kanallı Durum Diyagramı (State Machine Topology)

```text
                                 ┌──────────────────┐
                                 │     ENROLLED     │
                                 └────────┬─────────┘
                                          │ (schedule_step_1)
                                          ▼
                                 ┌──────────────────┐
                     ┌──────────►│  EMAIL_STEP_1    │◄──────────┐
                     │           └────────┬─────────┘           │
                     │                    │ (no_reply_72h)      │ (ooo_resume_at)
                     │                    ▼                     │
             (ooo_detected)      ┌──────────────────┐    ┌──────┴───────┐
                     │           │ LINKEDIN_CONNECT │    │  PAUSED_OOO  │
                     │           └────────┬─────────┘    └──────▲───────┘
                     │                    │ (accepted / 48h)    │
                     │                    ▼                     │
                     │           ┌──────────────────┐           │
                     │           │  PHONE_OR_EMAIL2 │───────────┘
                     │           └────────┬─────────┘
                     │                    │
     ═══════════════ GLOBAL PREEMPTION (HERHANGİ BİR AKTİF DURUMDAN) ═══════════════
                     │                    │                    │
         (reply_received)          (hard_bounce)        (unsubscribe_or_dnc)
                     ▼                    ▼                    ▼
          ┌────────────────┐   ┌──────────────────┐   ┌────────────────────┐
          │ REPLIED_STOPPED│   │ BOUNCED_TERMINAL │   │ SUPPRESSED_GLOBAL  │
          └────────────────┘   └──────────────────┘   └────────────────────┘
```

### Durum Kategorileri
* **Aktif Yürütme Durumları:** `ENROLLED`, `EMAIL_STEP_1`, `LINKEDIN_CONNECT`, `LINKEDIN_DM`, `PHONE_TASK`, `EMAIL_STEP_2`.
* **Askıya Alınmış Durumlar:** `PAUSED_OOO` (dönüş tarihine kadar bekleme), `PAUSED_MANUAL` (AE devraldı).
* **Terminal Durumlar (Geri Dönüşsüz Çıkış):** `REPLIED_POSITIVE`, `REPLIED_NEGATIVE`, `BOUNCED_TERMINAL`, `SUPPRESSED_GLOBAL`, `COMPLETED_NO_REPLY`.

---

## 3. Olay Kaynaklı (Event-Sourced) Veritabanı Şeması

Durum değişikliklerini yalnızca `UPDATE prospects SET status = ...` ile ezmek, sistemin neden o duruma geçtiğini (denetim izi / audit trail) yok eder. Bunun yerine **append-only olay günlüğü (`sequence_events`)** ve **iyimser kilitlemeli (optimistic locking) anlık durum tablosu (`sequence_enrollments`)** birlikte kullanılır:

```sql
CREATE TABLE sequence_enrollments (
    enrollment_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    prospect_id         UUID NOT NULL,
    campaign_id         UUID NOT NULL,
    current_state       TEXT NOT NULL,
    state_version       INT NOT NULL DEFAULT 1,         -- Optimistic concurrency control
    next_action_at      TIMESTAMPTZ,
    ooo_resume_at       TIMESTAMPTZ,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (prospect_id, campaign_id)
);

CREATE TABLE sequence_events (
    event_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enrollment_id       UUID NOT NULL REFERENCES sequence_enrollments(enrollment_id),
    idempotency_key     TEXT NOT NULL UNIQUE,           -- Tekrarlanan webhook koruması
    event_type          TEXT NOT NULL,                  -- 'EMAIL_SENT', 'REPLY_RECEIVED', 'OOO_DETECTED', 'HARD_BOUNCE', 'UNSUBSCRIBED'
    channel             TEXT NOT NULL,                  -- 'email', 'linkedin', 'phone', 'system'
    from_state          TEXT NOT NULL,
    to_state            TEXT NOT NULL,
    payload             JSONB NOT NULL DEFAULT '{}'::jsonb,
    occurred_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Bekleyen kanallar arası görev kuyruğu (Preemption anında toplu iptal edilir)
CREATE TABLE scheduled_channel_jobs (
    job_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enrollment_id       UUID NOT NULL REFERENCES sequence_enrollments(enrollment_id),
    channel             TEXT NOT NULL,                  -- 'email', 'linkedin', 'phone'
    status              TEXT NOT NULL DEFAULT 'PENDING',-- 'PENDING', 'DISPATCHED', 'CANCELLED'
    scheduled_for       TIMESTAMPTZ NOT NULL,
    cancelled_reason    TEXT,
    idempotency_key     TEXT NOT NULL UNIQUE
);

CREATE INDEX idx_jobs_pending ON scheduled_channel_jobs (scheduled_for)
    WHERE status = 'PENDING';
```

---

## 4. Kanallar Arası Anlık Kesme (Cross-Channel Preemption)

Bir karar vericiden **herhangi bir kanaldan** yanıt (`REPLY_RECEIVED`), abonelik iptali (`UNSUBSCRIBED`) veya sert geri dönme (`HARD_BOUNCE`) sinyali geldiğinde, durum geçişi ve diğer tüm kanallardaki bekleyen işlerin iptali **tek bir ACID veritabanı işlemi (transaction)** içinde gerçekleşir.

Ayrıca, her gönderim işçisi (worker) dış API'yi çağırmadan hemen önce **Just-in-Time (JIT) Durum Kontrolü** yapar; böylece Redis/Celery kuyruğunda bekleyen eski bir iş asla çalıştırılmaz.

```python
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
from typing import Callable

class State(str, Enum):
    ENROLLED = "ENROLLED"
    EMAIL_STEP_1 = "EMAIL_STEP_1"
    LINKEDIN_CONNECT = "LINKEDIN_CONNECT"
    EMAIL_STEP_2 = "EMAIL_STEP_2"
    PAUSED_OOO = "PAUSED_OOO"
    REPLIED_STOPPED = "REPLIED_STOPPED"
    BOUNCED_TERMINAL = "BOUNCED_TERMINAL"
    SUPPRESSED_GLOBAL = "SUPPRESSED_GLOBAL"
    COMPLETED = "COMPLETED"

class Event(str, Enum):
    STEP_TIMEOUT = "STEP_TIMEOUT"
    REPLY_RECEIVED = "REPLY_RECEIVED"
    OOO_DETECTED = "OOO_DETECTED"
    OOO_EXPIRED = "OOO_EXPIRED"
    HARD_BOUNCE = "HARD_BOUNCE"
    UNSUBSCRIBED = "UNSUBSCRIBED"

TERMINAL_STATES = {
    State.REPLIED_STOPPED,
    State.BOUNCED_TERMINAL,
    State.SUPPRESSED_GLOBAL,
    State.COMPLETED,
}

# Global kesme (preemption) olayları: hangi aktif durumda olursa olsun anında durdurur
GLOBAL_PREEMPTIONS: dict[Event, State] = {
    Event.REPLY_RECEIVED: State.REPLIED_STOPPED,
    Event.HARD_BOUNCE: State.BOUNCED_TERMINAL,
    Event.UNSUBSCRIBED: State.SUPPRESSED_GLOBAL,
}

NORMAL_TRANSITIONS: dict[tuple[State, Event], State] = {
    (State.ENROLLED, Event.STEP_TIMEOUT): State.EMAIL_STEP_1,
    (State.EMAIL_STEP_1, Event.STEP_TIMEOUT): State.LINKEDIN_CONNECT,
    (State.LINKEDIN_CONNECT, Event.STEP_TIMEOUT): State.EMAIL_STEP_2,
    (State.EMAIL_STEP_2, Event.STEP_TIMEOUT): State.COMPLETED,
    (State.EMAIL_STEP_1, Event.OOO_DETECTED): State.PAUSED_OOO,
    (State.EMAIL_STEP_2, Event.OOO_DETECTED): State.PAUSED_OOO,
    (State.PAUSED_OOO, Event.OOO_EXPIRED): State.EMAIL_STEP_2,
}

@dataclass
class TransitionResult:
    from_state: State
    to_state: State
    cancel_all_pending_jobs: bool
    reason: str

def compute_transition(current: State, event: Event) -> TransitionResult:
    # Terminal durumlar değiştirilemez (yalnızca global suppression her şeyin üstündedir)
    if current in TERMINAL_STATES:
        if event == Event.UNSUBSCRIBED and current != State.SUPPRESSED_GLOBAL:
            return TransitionResult(current, State.SUPPRESSED_GLOBAL, True, "GLOBAL_OPT_OUT")
        return TransitionResult(current, current, False, "NOOP_TERMINAL_STATE")

    if event in GLOBAL_PREEMPTIONS:
        target = GLOBAL_PREEMPTIONS[event]
        return TransitionResult(current, target, True, f"PREEMPTED_BY_{event.value}")

    if (current, event) in NORMAL_TRANSITIONS:
        target = NORMAL_TRANSITIONS[(current, event)]
        cancel_jobs = (target == State.PAUSED_OOO)
        return TransitionResult(current, target, cancel_jobs, "SCHEDULED_TRANSITION")

    return TransitionResult(current, current, False, f"IGNORED_EVENT_{event.value}")
```

### Atomik SQL Preemption Sorgusu

```sql
BEGIN;

-- 1. İyimser kilitleme ile durumu güncelle
UPDATE sequence_enrollments
SET current_state = 'REPLIED_STOPPED',
    state_version = state_version + 1,
    next_action_at = NULL,
    updated_at = NOW()
WHERE enrollment_id = $1
  AND state_version = $2;

-- 2. Tüm kanallardaki (Email, LinkedIn, Phone) bekleyen işleri milisaniyeler içinde iptal et
UPDATE scheduled_channel_jobs
SET status = 'CANCELLED',
    cancelled_reason = 'PREEMPTED_BY_REPLY_RECEIVED'
WHERE enrollment_id = $1
  AND status = 'PENDING';

-- 3. Değişmez olay günlüğüne (Event Log) mühürle
INSERT INTO sequence_events (enrollment_id, idempotency_key, event_type, channel, from_state, to_state, payload)
VALUES ($1, $3, 'REPLY_RECEIVED', $4, $5, 'REPLIED_STOPPED', $6)
ON CONFLICT (idempotency_key) DO NOTHING;

COMMIT;
```

---

## 5. Yanıt Sınıflandırma (Intent Classification) ve OOO Ayrıştırması

Gelen her yanıtın doğrudan `REPLIED_STOPPED` yapılıp bırakılması eksik bir çözümdür; yanıtın **türüne** göre farklı alt akışlar tetiklenir:

| Yanıt Sınıfı | Tespit Yöntemi | FSM Eylemi | CRM / Ekip Aksiyonu |
| :--- | :--- | :--- | :--- |
| **Pozitif / İlgili** | Küçük LLM sınıflandırıcı | `REPLIED_STOPPED` + tüm kanalları iptal | Slack/CRM anlık bildirim, AE'ye atama (< 5 dk SLA) |
| **İtiraz / Zamanlama** | LLM sınıflandırıcı | `REPLIED_STOPPED` + kanalları iptal | 60–90 gün sonrasına yeniden tetikleme görevi |
| **OOO (Ofis Dışı)** | `Auto-Submitted` başlığı + Regex/LLM tarih çıkarımı | `PAUSED_OOO` (dönüş tarihi + 2 iş günü) | Dönüşte diziyi kaldığı yerden devam ettir |
| **Yanlış Kişi / Yönlendirme** | LLM + isim/e-posta çıkarımı | `REPLIED_STOPPED` | Önerilen yeni kişiyi zenginleştirme hattına sok |
| **Abonelik İptali (Opt-Out)** | Anahtar kelime + LLM | `SUPPRESSED_GLOBAL` | Global DNC (Do Not Contact) tablosuna kalıcı ekle |

---

## 6. Mühendislik Kontrol Listesi

- [ ] **Tek Gerçeklik Kaynağı (Single Source of Truth):** Email, LinkedIn ve telefon kanalları ayrı durum tabloları değil, tek bir merkezi `sequence_enrollments` durum makinesini okur.
- [ ] **Atomik Preemption:** Yanıt, bounce veya opt-out geldiğinde durum güncellemesi ve bekleyen tüm kanal işlerinin iptali tek veritabanı transaction'ında yapılır.
- [ ] **Idempotency Koruması:** Her webhook ve gönderim adımı benzersiz `idempotency_key` ile işlenir; tekrar eden olaylar çift gönderime yol açmaz.
- [ ] **Just-in-Time (JIT) Kontrol:** Kuyruktan iş alan her kanal işçisi, dış API çağrısından hemen önce `enrollment.current_state` değerinin hâlâ aktif olduğunu doğrular.
- [ ] **OOO Tarih Çıkarımı:** Otomatik ofis dışı yanıtları gerçek yanıtla karıştırılmıyor; alıcının dönüş tarihine göre `PAUSED_OOO` durumuna alınıyor.
- [ ] **Hesap Düzeyi (Account-Level) Çarpışma Koruması:** Aynı şirketten bir karar vericiyle aktif toplantı aşamasına geçildiğinde, aynı şirketteki diğer paydaşlara giden soğuk diziler otomatik olarak duraklatılıyor veya bağlamı güncelleniyor.
