# Lab 02: Waterfall Enrichment Engine & Entity Resolution

Maliyet optimizasyonlu **şelale (waterfall) veri zenginleştirme motoru**, **Golden Record** varlık çözümleme (domain kanonizasyonu + Jaro-Winkler benzerliği), **TTL önbellekleme**, **Token Bucket hız sınırlama** ve **Circuit Breaker** dayanıklılık katmanı.

## Mimari & Maliyet Optimizasyonu

Tek bir premium veri sağlayıcısına ($0.050/lead) her kayıt için istek atmak yerine, motor sağlayıcıları birim maliyetine göre artan sırada çalıştırır ve güven eşiği (`confidence_threshold`) + e-posta doğrulama (`EmailVerifier`) geçildiği anda zinciri kısa devre yapar:

```
LeadInput
   │
   ▼
canonicalize_domain() ──► TTLCache / RedisCacheAdapter ($0.000)
                                 │ (Cache Miss)
                                 ▼
   ┌──────────────────────────────────────────────────────────────┐
   │ Tier 1: Directory Provider    ($0.001) ──► Hit? Verify & Stop│
   │ Tier 2: Pattern Provider      ($0.005) ──► Hit? Verify & Stop│
   │ Tier 3: Data Broker Provider  ($0.015) ──► Hit? Verify & Stop│
   │ Tier 4: Premium Provider      ($0.050) ──► Hit? Verify & Stop│
   └──────────────────────────────────────────────────────────────┘
      * Her adımda: CircuitBreaker (CLOSED/OPEN/HALF_OPEN)
                    + TokenBucketRateLimiter + Bütçe Limiti
```

### Temel Bileşenler
- [`src/models.py`](src/models.py): Pydantic v2 modelleri (`LeadInput`, `EnrichmentResult`, `ProviderResponse`, `WaterfallTrace`, `VerificationStatus`).
- [`src/entity_resolution.py`](src/entity_resolution.py): `canonicalize_domain()` (`https://www.Acme.io/about` -> `acme.io`), Jaro-Winkler benzerlik algoritması ve `resolve_company_identity()` Golden Record tekilleştirme.
- [`src/rate_limiter.py`](src/rate_limiter.py): Asenkron `TokenBucketRateLimiter` ve `CLOSED`/`OPEN`/`HALF_OPEN` durum makinesine sahip `CircuitBreaker`.
- [`src/cache.py`](src/cache.py): Bellek içi `TTLCache` ve üretim için `RedisCacheAdapter`.
- [`src/verifier.py`](src/verifier.py): Sözdizimi, tek kullanımlık domain (disposable) ve rol bazlı adres denetimi yapan `HygieneEmailVerifier` + takılabilir MX/SMTP kancası.
- [`src/providers.py`](src/providers.py): 4 kademeli sağlayıcı (`Tier1DirectoryProvider`..`Tier4PremiumProvider`) ve gerçek REST API'ler için `httpx.AsyncClient` tabanlı `HttpJsonProvider`.
- [`src/engine.py`](src/engine.py): Maliyet, tasarruf yüzdesi ve sağlayıcı dağılımı telemetrisi üreten `WaterfallEnrichmentEngine`.

## Kurulum

```bash
cd labs/02-waterfall-enrichment-engine
pip install -r requirements.txt
```

## Kullanım (Çevrimdışı CLI Demo)

Örnek bir lead grubunu zenginleştirip tek sağlayıcı referans maliyetine göre sağlanan tasarrufu görmek için:

```bash
python demo.py
```

## Testler

Tüm testler harici ağ, Redis veya Postgres gerektirmeden çevrimdışı çalışır:

```bash
pytest -v
```
