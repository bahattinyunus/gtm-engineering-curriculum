# Lab 01: Intent Signal Scraper & CDC Pipeline

Hedef hesapların kariyer sayfalarını ve teknoloji yığınlarını (tech stack) izleyerek **satın alma niyeti (buying intent)** sinyalleri üreten, **Change Data Capture (CDC)** ile gereksiz tekrarları önleyen asenkron GTM veri toplama hattı.

## Mimari

```
TargetCompany[]
      │
      ▼
PageFetcher (PlaywrightPageFetcher | StaticHtmlFetcher)
      │  (asyncio.Semaphore ile sınırlı eşzamanlılık)
      ▼
ContentHashStore (DOM Normalizasyonu + SHA-256 CDC)
      │  ──► Değişiklik yoksa: SKIP (0 event)
      ▼  ──► Değişiklik varsa:
IntentExtractor (BeautifulSoup + Ağırlıklı Anahtar Kelime & Üstel Zaman Azalması)
      │  ──► Skor < eşik: SKIP
      ▼  ──► Skor >= eşik:
IntentSignalEvent (Deterministik SHA-256 idempotency_key)
      │
      ▼
EventPublisher (RedisStreamPublisher XADD | InMemoryStreamPublisher)
```

### Temel Bileşenler
- [`src/models.py`](src/models.py): Pydantic v2 veri modelleri (`TargetCompany`, `JobPosting`, `TechStackIndicator`, `IntentSignalEvent`, `SignalSeverity`) ve deterministik `idempotency_key` üretimi.
- [`src/cdc.py`](src/cdc.py): `script`/`style` temizliği ve boşluk normalizasyonu sonrası SHA-256 hash karşılaştırması yapan bellek içi / JSON destekli `ContentHashStore`.
- [`src/extractor.py`](src/extractor.py): Kariyer ilanı ve `<script>` etiketlerinden `SOC2`, `Data Engineer`, `RevOps`, `Kubernetes`, `Salesforce`, `Migration` gibi yüksek niyetli sinyalleri çıkaran `IntentExtractor`, üstel zaman azalması (`apply_exponential_decay`) ve isteğe bağlı `PlaywrightPageFetcher`.
- [`src/publisher.py`](src/publisher.py): Redis Streams (`XADD`) tabanlı `RedisStreamPublisher` ve test/demo için `InMemoryStreamPublisher`.
- [`src/pipeline.py`](src/pipeline.py): `asyncio.Semaphore` ile eşzamanlılık kontrollü `IntentSignalPipeline` ve çalışma telemetrisi (`PipelineRunTelemetry`).

## Kurulum

```bash
cd labs/01-intent-signal-scraper
pip install -r requirements.txt
# (Opsiyonel - yalnızca canlı tarayıcı taraması için)
# playwright install chromium
```

## Kullanım (Çevrimdışı CLI Demo)

Harici ağ veya Redis gerektirmeden örnek kariyer sayfaları üzerinde ilk tarama, CDC tekilleştirme ve delta sinyal üretimini görmek için:

```bash
python demo.py
```

## Testler

Tüm testler tamamen çevrimdışı ve deterministik olarak çalışır:

```bash
pytest -v
```
