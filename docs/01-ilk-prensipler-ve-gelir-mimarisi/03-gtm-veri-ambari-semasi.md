# 1.3. Modern GTM Veri Yığını ve Veri Ambarı Şeması

> *"CRM bir veri tabanı değil, bir iş akışı arayüzüdür. CRM'i veri ambarı gibi kullanmaya çalışmak, bir uçağın kokpitini kargo ambarına çevirmeye benzer."*  
> — **Modern GTM Veri Mimarisi Aksiyomu**

Çoğu B2B şirketinde Salesforce veya HubSpot, zamanla her şeyin içine döküldüğü devasa ve kontrolsüz bir çöplüğe dönüşür: ham kazıma verileri, geçici zenginleştirme logları, milyonlarca ürün telemetri olayı ve yinelenen (duplicate) kişi kayıtları. CRM sistemleri yüksek hacimli analitik sorgular, zaman serisi sinyalleri veya çoklu sağlayıcı veri soyu (data lineage) tutmak için tasarlanmamıştır; API hız limitleri katıdır ve depolama maliyetleri yüksektir.

**Modern GTM Veri Yığını (Modern GTM Data Stack)**, sorumlulukları dört net mimari katmana ayırır ve **Merkezi Veri Ambarını (Central Data Warehouse)** tek doğru kaynak (**Single Source of Truth — SSOT**) olarak konumlandırır.

---

## 1. Modern GTM Veri Yığını Topolojisi

```text
  [VERİ KAYNAKLARI]                  [MERKEZİ VERİ AMBARI (SSOT)]           [OPERASYONEL ARAÇLAR]
  • Web Scrapers / CDC               (PostgreSQL / Snowflake / BigQuery)    
  • Enrichment APIs     ──(ELT)──►   ┌─────────────────────────────────┐
  • Product Telemetry                │  1. Raw / Staging Katmanı       │
  • CRM (Bi-Dir Sync)                │  2. Entity Resolution & SCD2    │ ──(Reverse ETL)──► CRM (Salesforce/HubSpot)
  • ESP / SMTP Logs                  │  3. Golden Record & FeatureMart │ ──(Event Bus)────► Engagement / Sequencer
                                     │  4. Attribution & Telemetry DB  │ ──(BI / ML)──────► Closed-Loop Scoring
                                     └─────────────────────────────────┘
```

### Katmanların Sorumluluk Matrisi

| Katman | Örnek Teknolojiler | Temel Sorumluluk | Ne YAPMAMALI? |
| :--- | :--- | :--- | :--- |
| **Veri Ambarı (Warehouse / SSOT)** | PostgreSQL, DuckDB, Snowflake, BigQuery | Tüm ham sinyaller, geçmiş versiyonlar (SCD2), kimlik çözümleme, skorlama ve atribüsyon | Son kullanıcı (AE/SDR) operasyonel arayüzü olmamalı |
| **Kayıt Sistemi (CRM)** | Salesforce, HubSpot, Attio | Yalnızca nitelikli hesaplar, aktif fırsatlar, satış ekibi notları ve sözleşme aşamaları | Ham sinyal deposu veya zenginleştirme önbelleği olmamalı |
| **Etkileşim Sistemi (Engagement)** | Smartlead, Instantly, Outreach, Özel SMTP Motoru | Çok kanallı sekans yürütme, gönderim planlama, yanıt yakalama | Ana kişi/hesap verisinin tek kaynağı olmamalı |
| **Tersine ETL (Reverse ETL)** | Census, Hightouch, Özel Idempotent Sync Worker | Ambar'daki Golden Record ve skorları yalnızca değişen satırlar (diff) bazında CRM/Engagement'a itmek | Ağır iş mantığı veya kimlik birleştirme yapmamalı |

---

## 2. Üretim Seviyesi PostgreSQL Veri Ambarı Şeması (DDL)

Aşağıdaki şema, bir otonom GTM motorunun ihtiyaç duyduğu 6 çekirdek tabloyu üretime hazır standartlarda tanımlar:

1. **`accounts` (SCD Type 2):** Şirketlerin zaman içindeki değişimini (çalışan sayısı artışı, yeni teknoloji geçişi, yatırım turu) tarihsel olarak saklar.
2. **`contacts`:** Karar vericilerin Altın Kayıt (Golden Record) ve doğrulama durumlarını tutar.
3. **`signals`:** 1P/2P/3P niyet sinyallerini zaman damgalı ve ağırlıklı olarak depolar.
4. **`enrichment_runs`:** Şelale zenginleştirme maliyet, gecikme ve kaynak denetim (audit/lineage) kayıtlarını tutar.
5. **`outreach_events`:** Gönderilen her mesajı ve geri dönen telemetriyi (sent, opened, replied, bounced) idempotent olarak kaydeder.
6. **`attribution_touches`:** Sinyalden kazanılmış gelire kadar çok temaslı atribüsyon zincirini bağlar.

```sql
CREATE SCHEMA IF NOT EXISTS gtm;

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "citext";

-- ============================================================================
-- 1. ACCOUNTS (Slowly Changing Dimension - SCD Type 2)
-- Bir şirketin zaman içindeki firmografik ve teknografik değişimini izler.
-- ============================================================================
CREATE TABLE gtm.accounts (
    account_sk          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_id          UUID NOT NULL,                      -- Değişmez mantıksal varlık kimliği
    canonical_domain    CITEXT NOT NULL,                    -- Normalize edilmiş alan adı (örn. acme.io)
    company_name        TEXT NOT NULL,
    country_code        CHAR(2),
    industry_code       VARCHAR(64),
    employee_count      INTEGER CHECK (employee_count >= 0),
    eng_growth_6m       NUMERIC(6, 4),
    estimated_arr_usd   NUMERIC(14, 2),
    tech_stack          JSONB NOT NULL DEFAULT '[]'::JSONB, -- ["snowflake", "aws", "dbt"]
    icp_score           NUMERIC(5, 2) CHECK (icp_score BETWEEN 0 AND 100),
    icp_tier            VARCHAR(16) NOT NULL DEFAULT 'UNSCORED',
    has_soc2_or_iso     BOOLEAN NOT NULL DEFAULT FALSE,
    is_competitor       BOOLEAN NOT NULL DEFAULT FALSE,
    crm_external_id     VARCHAR(128),                       -- Salesforce/HubSpot ID
    record_hash         CHAR(64) NOT NULL,                  -- SCD2 değişiklik tespiti için SHA-256
    valid_from          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    valid_to            TIMESTAMPTZ,                        -- NULL ise aktif kayıt
    is_current          BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Her canonical_domain için aynı anda yalnızca BİR aktif kayıt olabilir
CREATE UNIQUE INDEX uq_accounts_current_domain
    ON gtm.accounts (canonical_domain)
    WHERE is_current = TRUE;

CREATE UNIQUE INDEX uq_accounts_current_id
    ON gtm.accounts (account_id)
    WHERE is_current = TRUE;

CREATE INDEX idx_accounts_tier_score
    ON gtm.accounts (icp_tier, icp_score DESC)
    WHERE is_current = TRUE;

-- JSONB içindeki teknoloji yığını aramaları için GIN indeksi
CREATE INDEX idx_accounts_tech_stack_gin
    ON gtm.accounts USING GIN (tech_stack jsonb_path_ops)
    WHERE is_current = TRUE;

-- ============================================================================
-- 2. CONTACTS (Karar Verici Altın Kayıt Tablosu)
-- ============================================================================
CREATE TABLE gtm.contacts (
    contact_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_id          UUID NOT NULL,                      -- Mantıksal account_id referansı
    email               CITEXT UNIQUE,
    email_status        VARCHAR(24) NOT NULL DEFAULT 'UNKNOWN'
                        CHECK (email_status IN ('VERIFIED', 'CATCH_ALL', 'RISKY', 'INVALID', 'UNKNOWN')),
    email_verified_at   TIMESTAMPTZ,
    first_name          TEXT,
    last_name           TEXT,
    job_title           TEXT,
    seniority_level     VARCHAR(32),                        -- C_LEVEL, VP, DIRECTOR, MANAGER, IC
    department          VARCHAR(64),
    linkedin_url        TEXT UNIQUE,
    is_suppressed       BOOLEAN NOT NULL DEFAULT FALSE,     -- Unsubscribe / Hard Bounce / Opt-out
    suppression_reason  VARCHAR(64),
    source_lineage      JSONB NOT NULL DEFAULT '{}'::JSONB, -- Alan bazlı kaynak öncelik kaydı
    crm_external_id     VARCHAR(128),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_contacts_account_active
    ON gtm.contacts (account_id, seniority_level)
    WHERE is_suppressed = FALSE AND email_status IN ('VERIFIED', 'CATCH_ALL');

-- ============================================================================
-- 3. SIGNALS (1P / 2P / 3P Niyet Sinyalleri Zaman Serisi)
-- ============================================================================
CREATE TABLE gtm.signals (
    signal_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_id          UUID NOT NULL,
    contact_id          UUID REFERENCES gtm.contacts(contact_id),
    signal_party        CHAR(2) NOT NULL CHECK (signal_party IN ('1P', '2P', '3P')),
    signal_type         VARCHAR(64) NOT NULL,               -- örn. 'job_posting', 'pricing_visit', 'dns_mx_change'
    base_weight         NUMERIC(5, 2) NOT NULL CHECK (base_weight > 0),
    half_life_days      NUMERIC(6, 2) NOT NULL CHECK (half_life_days > 0),
    confidence_score    NUMERIC(4, 3) NOT NULL CHECK (confidence_score BETWEEN 0 AND 1),
    idempotency_key     VARCHAR(128) NOT NULL UNIQUE,
    raw_evidence        JSONB NOT NULL,                     -- Kazınan URL, diff, metin kanıtı
    occurred_at         TIMESTAMPTZ NOT NULL,
    ingested_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_signals_account_recent
    ON gtm.signals (account_id, occurred_at DESC);

CREATE INDEX idx_signals_type_time
    ON gtm.signals (signal_type, occurred_at DESC);

-- ============================================================================
-- 4. ENRICHMENT_RUNS (Şelale Zenginleştirme Maliyet ve Denetim Günlüğü)
-- ============================================================================
CREATE TABLE gtm.enrichment_runs (
    run_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity_type         VARCHAR(16) NOT NULL CHECK (entity_type IN ('ACCOUNT', 'CONTACT')),
    entity_id           UUID NOT NULL,
    provider_name       VARCHAR(64) NOT NULL,               -- örn. 'apollo', 'clearbit', 'pdl', 'hunter'
    waterfall_step      SMALLINT NOT NULL,
    status              VARCHAR(24) NOT NULL
                        CHECK (status IN ('HIT', 'MISS', 'RATE_LIMITED', 'ERROR', 'CACHE_HIT')),
    cost_usd            NUMERIC(10, 5) NOT NULL DEFAULT 0.0,
    latency_ms          INTEGER NOT NULL,
    response_payload    JSONB,
    executed_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_enrichment_entity_time
    ON gtm.enrichment_runs (entity_id, executed_at DESC);

CREATE INDEX idx_enrichment_provider_cost
    ON gtm.enrichment_runs (provider_name, executed_at DESC)
    INCLUDE (status, cost_usd, latency_ms);

-- ============================================================================
-- 5. OUTREACH_EVENTS (İletim ve Yanıt Telemetrisi)
-- ============================================================================
CREATE TABLE gtm.outreach_events (
    event_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    idempotency_key     VARCHAR(128) NOT NULL UNIQUE,
    account_id          UUID NOT NULL,
    contact_id          UUID NOT NULL REFERENCES gtm.contacts(contact_id),
    campaign_id         VARCHAR(64) NOT NULL,
    channel             VARCHAR(24) NOT NULL CHECK (channel IN ('EMAIL', 'LINKEDIN', 'PHONE', 'IN_APP')),
    event_type          VARCHAR(32) NOT NULL
                        CHECK (event_type IN ('QUEUED', 'SENT', 'DELIVERED', 'OPENED', 'CLICKED',
                                              'REPLIED_POSITIVE', 'REPLIED_NEGATIVE', 'BOUNCED_SOFT',
                                              'BOUNCED_HARD', 'UNSUBSCRIBED')),
    sender_domain       CITEXT,
    message_hash        CHAR(64),
    metadata            JSONB NOT NULL DEFAULT '{}'::JSONB,
    occurred_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_outreach_contact_time
    ON gtm.outreach_events (contact_id, occurred_at DESC);

CREATE INDEX idx_outreach_domain_health
    ON gtm.outreach_events (sender_domain, event_type, occurred_at DESC);

-- ============================================================================
-- 6. ATTRIBUTION_TOUCHES (Çok Temaslı Gelir Atribüsyonu)
-- ============================================================================
CREATE TABLE gtm.attribution_touches (
    touch_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    opportunity_id      VARCHAR(128) NOT NULL,              -- CRM Opportunity / Deal ID
    account_id          UUID NOT NULL,
    contact_id          UUID REFERENCES gtm.contacts(contact_id),
    source_signal_id    UUID REFERENCES gtm.signals(signal_id),
    outreach_event_id   UUID REFERENCES gtm.outreach_events(event_id),
    touch_channel       VARCHAR(32) NOT NULL,
    touch_weight        NUMERIC(5, 4) CHECK (touch_weight BETWEEN 0 AND 1),
    attributed_arr_usd  NUMERIC(14, 2),
    touched_at          TIMESTAMPTZ NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_attribution_opp
    ON gtm.attribution_touches (opportunity_id, touched_at ASC);
```

---

## 3. SCD Type 2 Güncelleme Deseni (Tarihsel İzlenebilirlik)

Bir şirketin çalışan sayısı 120'den 210'a çıktığında veya teknoloji yığınına `snowflake` eklendiğinde eski satırı `UPDATE` ile ezerseniz, **büyüme hızını ve teknoloji geçiş tarihini sonsuza dek kaybedersiniz**. SCD Type 2 (Slowly Changing Dimension), yalnızca öznitelik hash'i (`record_hash`) değiştiğinde eski kaydı kapatıp yeni bir aktif satır açar:

```sql
-- Atomik SCD Type 2 Upsert Örneği (PostgreSQL CTE)
WITH incoming AS (
    SELECT
        'acme.io'::CITEXT AS canonical_domain,
        'Acme Inc.'::TEXT AS company_name,
        210::INTEGER AS employee_count,
        '["aws", "snowflake", "dbt"]'::JSONB AS tech_stack,
        encode(digest('Acme Inc.|210|["aws", "snowflake", "dbt"]', 'sha256'), 'hex') AS new_hash
),
closed_old AS (
    UPDATE gtm.accounts a
    SET valid_to = NOW(),
        is_current = FALSE
    FROM incoming i
    WHERE a.canonical_domain = i.canonical_domain
      AND a.is_current = TRUE
      AND a.record_hash <> i.new_hash
    RETURNING a.account_id
)
INSERT INTO gtm.accounts (
    account_id, canonical_domain, company_name, employee_count, tech_stack, record_hash
)
SELECT
    COALESCE(
        (SELECT account_id FROM closed_old LIMIT 1),
        gen_random_uuid()
    ),
    i.canonical_domain,
    i.company_name,
    i.employee_count,
    i.tech_stack,
    i.new_hash
FROM incoming i
WHERE NOT EXISTS (
    SELECT 1 FROM gtm.accounts a
    WHERE a.canonical_domain = i.canonical_domain
      AND a.is_current = TRUE
      AND a.record_hash = i.new_hash
);
```

---

## 4. İndeksleme ve Ölçekleme Stratejisi

GTM veri ambarlarında sorgu desenleri iki uca ayrılır: **OLTP (nokta sorguları ve idempotent yazmalar)** ve **OLAP (sinyal birleştirme ve atribüsyon)**.

1. **Kısmi İndeksler (Partial Indexes):** `WHERE is_current = TRUE` ve `WHERE is_suppressed = FALSE` koşullu kısmi indeksler, tablo milyonlarca tarihsel SCD2 satırına ulaşsa bile aktif çalışma kümesini RAM'de tutar.
2. **Zaman Bazlı Bölümleme (Declarative Partitioning):** `gtm.signals` ve `gtm.outreach_events` tabloları aylık (`PARTITION BY RANGE (occurred_at)`) bölümlenmelidir. 12 aydan eski düşük öncelikli ham sinyaller tek bir `DROP TABLE` veya S3/Parquet arşivlemesiyle sisteme yük bindirmeden temizlenebilir.
3. **Covering Indexes (`INCLUDE`):** Maliyet raporlaması yapan `idx_enrichment_provider_cost` gibi indekslerde `INCLUDE (status, cost_usd, latency_ms)` kullanarak PostgreSQL'in tabloya gitmeden **Index-Only Scan** yapması sağlanır.
4. **Reverse ETL Diff Deseni:** CRM'e her gece tüm tabloyu basmak yerine, `updated_at > last_sync_watermark` veya `record_hash` karşılaştırması ile yalnızca değişen kayıtlar CRM'e senkronize edilir.

---

## Mühendislik Kontrol Listesi

- [ ] Merkezi veri ambarı (PostgreSQL/Snowflake/BigQuery) tek doğru kaynak (SSOT) olarak konumlandırıldı mı?
- [ ] `accounts` tablosu SCD Type 2 ile tarihsel değişiklikleri (`record_hash`, `valid_from`, `valid_to`, `is_current`) saklıyor mu?
- [ ] E-posta ve alan adı sütunları büyük/küçük harf duyarsız (`CITEXT` veya normalize edilmiş lowercase `TEXT`) tanımlandı mı?
- [ ] `signals` ve `outreach_events` tablolarında mükerrer kayıtları veritabanı seviyesinde engelleyen `UNIQUE (idempotency_key)` kısıtları mevcut mu?
- [ ] Baskılama (`is_suppressed`) kontrolü tüm dışa aktarım ve Reverse ETL görünümlerinde (Views) varsayılan filtre olarak zorunlu kılındı mı?
- [ ] `enrichment_runs` tablosu sağlayıcı bazlı maliyet (`cost_usd`), isabet oranı (`HIT`/`MISS`) ve gecikme (`latency_ms`) metriklerini eksiksiz kaydediyor mu?

---

**Önceki Bölüm:** [1.2. Olay Güdümlü Gelir Döngüleri](./02-olay-gudumlu-gelir-donguleri.md)  
**Sonraki Modül:** [2.1. Aktif ve Pasif Sinyal Taksonomisi](../02-sinyal-muhendisligi-ve-veri-toplama/01-aktif-ve-pasif-sinyal-taksonomisi.md)
