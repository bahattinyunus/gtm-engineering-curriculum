# 3.2. Şelale Zenginleştirme (Waterfall Enrichment) Algoritmaları

> *"Hiçbir tekil veri sağlayıcısı evrenin %100'ünü kapsayamaz. Tek sağlayıcıya bağımlı bir GTM motoru ya yüksek maliyet öder ya da potansiyel pazarının yarısını göremez."*  
> — **Veri Zenginleştirme Mühendisliği Aksiyomu**

B2B veri sağlayıcıları (Apollo, People Data Labs, Clearbit/Breeze, Hunter, Prospeo, Findymail, Lusha vb.) farklı coğrafyalarda, sektörlerde ve şirket büyüklüklerinde son derece değişken kapsama (**coverage**) ve doğruluk (**accuracy**) profillerine sahiptir. Örneğin bir sağlayıcı ABD teknoloji şirketlerinde %72 doğrulanmış e-posta bulurken, Avrupa sanayi şirketlerinde %28'e düşebilir; diğer bir sağlayıcı ise tam tersi bir profile sahip olabilir.

**Şelale Zenginleştirme (Waterfall Enrichment)**; tek bir pahalı sağlayıcıya tüm trafiği atmak yerine, birden fazla veri kaynağını **maliyet, kapsama olasılığı, gecikme (latency) ve hız sınırı** kriterlerine göre optimize edilmiş bir sırayla sorgulayan asenkron bir durum makinesidir.

---

## 1. Şelale Optimizasyon Matematiği

$k$ adet veri sağlayıcımız olduğunu varsayalım: $P_1, P_2, \dots, P_k$. Her sağlayıcının birim sorgu maliyeti $c_i$ (USD) ve koşullu bulma (hit) olasılığı $p_i \in (0, 1)$ olsun.

Sağlayıcılar $(1, 2, \dots, k)$ sırasında çağrıldığında ve ilk başarılı sonuçta (`HIT` + doğrulama geçer) durulduğunda:

1. **Toplam Kümülatif Kapsama (Cumulative Coverage):** (Bağımsızlık yaklaşımı altında)
   $$R_{\text{total}} = 1 - \prod_{i=1}^{k} (1 - p_i)$$
   *Örnek:* Üç sağlayıcının tekil kapsamaları sırasıyla $\%45, \%40, \%35$ olsun. Kümülatif kapsama: $1 - (0.55 \times 0.60 \times 0.65) = 1 - 0.2145 = \mathbf{\%78.55}$.

2. **Kayıt Başına Beklenen Maliyet (Expected Cost per Record):**
   $$\mathbb{E}[\text{Cost}] = c_1 + (1 - p_1) c_2 + (1 - p_1)(1 - p_2) c_3 + \dots + c_k \prod_{j=1}^{k-1} (1 - p_j)$$

3. **Optimal Sıralama Kuralı (Smith's Rule / Cost-to-Hit Ratio):**  
   Beklenen toplam maliyeti minimize etmek için sağlayıcılar, **maliyet / hit olasılığı oranına ($\frac{c_i}{p_i}$)** göre **küçükten büyüğe** sıralanmalıdır:
   $$\frac{c_1}{p_1} \le \frac{c_2}{p_2} \le \dots \le \frac{c_k}{p_k}$$

### Somut Maliyet Karşılaştırması (10.000 Kişilik Liste)

| Sağlayıcı | Birim Maliyet ($c_i$) | Hit Oranı ($p_i$) | Oran ($c_i / p_i$) | Sıra |
| :--- | :--- | :--- | :--- | :--- |
| **Yerel Önbellek (Redis/PG)** | \$0.0000 | %25 | 0.000 | **0. Adım (Zorunlu)** |
| **Sağlayıcı A (Hızlı/Ucuz)** | \$0.004 | %45 | 0.0089 | **1. Adım** |
| **Sağlayıcı B (Orta Segment)** | \$0.015 | %40 | 0.0375 | **2. Adım** |
| **Sağlayıcı C (Premium/Niş)** | \$0.050 | %35 | 0.1429 | **3. Adım** |

* **Sadece Sağlayıcı C kullanılsaydı:** Maliyet = \$500, Kapsama = %35.
* **Optimize Waterfall ile:** 10.000 kaydın 2.500'ü önbellekten \$0'a döner; kalan 7.500 kayıt şelaleye girer → Toplam maliyet ≈ **\$187**, Kümülatif kapsama ≈ **%84**. (**%62 daha düşük maliyet, 2.4x daha yüksek kapsama.**)

---

## 2. Şelale Durum Makinesi ve Önbellekleme Katmanları

```text
  [Girdi: (first_name, last_name, canonical_domain)]
                         │
                         ▼
          ┌──────────────────────────────┐
          │ L1: Redis Hot Cache (TTL 7g) │──(HIT)──► Sonucu Döndür ($0, <2ms)
          └──────────────┬───────────────┘
                      (MISS)
                         ▼
          ┌──────────────────────────────┐
          │ L2: PostgreSQL SSOT (90g)    │──(HIT)──► L1'e Yaz & Döndür ($0, <10ms)
          └──────────────┬───────────────┘
                      (MISS)
                         ▼
          ┌──────────────────────────────┐
          │ Bütçe & Günlük Kota Kontrolü │──(AŞILDI)─► Defer / BudgetExceeded
          └──────────────┬───────────────┘
                         ▼
     ┌────────────────────────────────────────┐
     │  Şelale Döngüsü (i = 1 .. N)           │
     │  1. Rate-Limit kontrolü (HTTP 429?)    │──(Doluysa)──► Sonraki Sağlayıcıya Atla
     │  2. Async httpx sorgusu (Timeout 5s)   │
     │  3. Sonuç bulunduysa Inline Verify     │──(INVALID)──► MISS say, devam et!
     │  4. enrichment_runs tablosuna logla    │
     └───────────────────┬────────────────────┘
                         ▼
          (VALID HIT) ──► L1 + L2 Cache Yaz ──► Çıktı
          (ALL MISS)  ──► Negative Cache (TTL 14g: tekrar para yakma!)
```

> **Kritik Mühendislik Detayı — Negatif Önbellekleme (Negative Caching):**  
> Tüm şelaleden `MISS` dönen bir kayıt ertesi gün başka bir sinyal yüzünden tekrar kuyruğa girebilir. Negatif önbellekleme (örn. 14 gün TTL) kullanmazsanız, bulunamayan aynı kayıtlar için her hafta tekrar tekrar API kredisi yakarsınız.

---

## 3. Üretim Seviyesi Asenkron Şelale Motoru (`asyncio` + `httpx`)

```python
from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import httpx
from pydantic import BaseModel


class EnrichmentRequest(BaseModel):
    entity_id: str
    first_name: str
    last_name: str
    canonical_domain: str
    max_budget_usd: float = 0.08  # Tek kayıt için azami harcama tavanı


class ProviderHit(BaseModel):
    email: Optional[str] = None
    confidence: float = 0.0
    raw_payload: Dict = {}


class WaterfallResult(BaseModel):
    entity_id: str
    found: bool
    email: Optional[str] = None
    winning_provider: Optional[str] = None
    total_cost_usd: float = 0.0
    total_latency_ms: int = 0
    audit_trail: List[Dict] = []


class EnrichmentProvider(ABC):
    name: str
    unit_cost_usd: float
    expected_hit_rate: float
    max_rps: float

    def __init__(self) -> None:
        self._sem = asyncio.Semaphore(max(1, int(self.max_rps)))
        self._cooldown_until: float = 0.0

    @property
    def cost_to_hit_ratio(self) -> float:
        return self.unit_cost_usd / max(self.expected_hit_rate, 0.01)

    def is_available(self) -> bool:
        return time.monotonic() >= self._cooldown_until

    def trip_rate_limit_cooldown(self, retry_after_sec: float = 30.0) -> None:
        self._cooldown_until = time.monotonic() + retry_after_sec

    @abstractmethod
    async def lookup(self, client: httpx.AsyncClient, req: EnrichmentRequest) -> Optional[ProviderHit]:
        ...


class MockHttpProvider(EnrichmentProvider):
    """Üretimde her sağlayıcı (Apollo, PDL, Hunter, Prospeo) bu arayüzü uygular."""

    def __init__(self, name: str, endpoint: str, api_key: str, cost: float, hit_rate: float, max_rps: float):
        self.name = name
        self.endpoint = endpoint
        self.api_key = api_key
        self.unit_cost_usd = cost
        self.expected_hit_rate = hit_rate
        self.max_rps = max_rps
        super().__init__()

    async def lookup(self, client: httpx.AsyncClient, req: EnrichmentRequest) -> Optional[ProviderHit]:
        async with self._sem:
            resp = await client.post(
                self.endpoint,
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "first_name": req.first_name,
                    "last_name": req.last_name,
                    "domain": req.canonical_domain,
                },
                timeout=5.0,
            )
            if resp.status_code == 429:
                retry_after = float(resp.headers.get("Retry-After", "30"))
                self.trip_rate_limit_cooldown(retry_after)
                raise RuntimeError(f"RATE_LIMITED:{retry_after}s")
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            data = resp.json()
            email = data.get("email")
            if not email:
                return None
            return ProviderHit(email=email.lower().strip(), confidence=float(data.get("confidence", 0.8)), raw_payload=data)


class WaterfallOrchestrator:
    def __init__(
        self,
        providers: List[EnrichmentProvider],
        inline_verifier=None,  # Modül 3.3'teki SMTP/MX doğrulayıcı fonksiyonu
        daily_budget_cap_usd: float = 150.0,
    ):
        # Smith's Rule: cost / hit_rate oranına göre otomatik optimal sıralama
        self.providers = sorted(providers, key=lambda p: p.cost_to_hit_ratio)
        self.inline_verifier = inline_verifier
        self.daily_budget_cap_usd = daily_budget_cap_usd
        self._daily_spent_usd = 0.0
        self._budget_lock = asyncio.Lock()
        self._cache: Dict[str, Optional[str]] = {}  # Üretimde Redis + PostgreSQL

    def _cache_key(self, req: EnrichmentRequest) -> str:
        return f"{req.first_name.lower()}:{req.last_name.lower()}:{req.canonical_domain.lower()}"

    async def _reserve_budget(self, amount: float) -> bool:
        async with self._budget_lock:
            if self._daily_spent_usd + amount > self.daily_budget_cap_usd:
                return False
            self._daily_spent_usd += amount
            return True

    async def enrich_one(self, client: httpx.AsyncClient, req: EnrichmentRequest) -> WaterfallResult:
        t0 = time.monotonic()
        ckey = self._cache_key(req)

        # L1/L2 Cache (Pozitif veya Negatif Cache)
        if ckey in self._cache:
            cached_email = self._cache[ckey]
            return WaterfallResult(
                entity_id=req.entity_id,
                found=cached_email is not None,
                email=cached_email,
                winning_provider="CACHE_HIT" if cached_email else "NEGATIVE_CACHE",
                total_cost_usd=0.0,
                total_latency_ms=int((time.monotonic() - t0) * 1000),
            )

        spent_for_record = 0.0
        audit: List[Dict] = []

        for step_idx, provider in enumerate(self.providers, start=1):
            if not provider.is_available():
                audit.append({"step": step_idx, "provider": provider.name, "status": "SKIPPED_COOLDOWN"})
                continue

            if spent_for_record + provider.unit_cost_usd > req.max_budget_usd:
                audit.append({"step": step_idx, "provider": provider.name, "status": "RECORD_BUDGET_CAP"})
                break

            if not await self._reserve_budget(provider.unit_cost_usd):
                audit.append({"step": step_idx, "provider": provider.name, "status": "DAILY_BUDGET_EXHAUSTED"})
                break

            step_start = time.monotonic()
            try:
                hit = await provider.lookup(client, req)
                spent_for_record += provider.unit_cost_usd
                latency_ms = int((time.monotonic() - step_start) * 1000)

                if hit and hit.email:
                    # Inline Doğrulama Kapısı: Sağlayıcı bulsa bile geçersizse şelale devam eder!
                    is_valid = True
                    if self.inline_verifier is not None:
                        is_valid = await self.inline_verifier(hit.email)

                    if is_valid:
                        audit.append({
                            "step": step_idx, "provider": provider.name, "status": "HIT",
                            "cost_usd": provider.unit_cost_usd, "latency_ms": latency_ms,
                        })
                        self._cache[ckey] = hit.email
                        return WaterfallResult(
                            entity_id=req.entity_id,
                            found=True,
                            email=hit.email,
                            winning_provider=provider.name,
                            total_cost_usd=round(spent_for_record, 5),
                            total_latency_ms=int((time.monotonic() - t0) * 1000),
                            audit_trail=audit,
                        )
                    else:
                        audit.append({
                            "step": step_idx, "provider": provider.name, "status": "REJECTED_BY_VERIFIER",
                            "cost_usd": provider.unit_cost_usd, "latency_ms": latency_ms,
                        })
                        continue

                audit.append({
                    "step": step_idx, "provider": provider.name, "status": "MISS",
                    "cost_usd": provider.unit_cost_usd, "latency_ms": latency_ms,
                })
            except Exception as exc:
                audit.append({
                    "step": step_idx, "provider": provider.name, "status": "ERROR",
                    "error": str(exc), "latency_ms": int((time.monotonic() - step_start) * 1000),
                })

        # Hiçbir sağlayıcı geçerli sonuç bulamadı -> Negative Cache yaz
        self._cache[ckey] = None
        return WaterfallResult(
            entity_id=req.entity_id,
            found=False,
            total_cost_usd=round(spent_for_record, 5),
            total_latency_ms=int((time.monotonic() - t0) * 1000),
            audit_trail=audit,
        )
```

---

## 4. Dinamik Sağlayıcı Yeniden Sıralama (Segment-Aware Routing)

Statik bir şelale sırası her segment için optimal değildir. `gtm.enrichment_runs` tablosundan her hafta çekilen metriklerle coğrafya ve şirket büyüklüğüne göre dinamik rota seçilebilir:

```sql
-- Son 30 günde sağlayıcı bazlı efektif maliyet (bulunan geçerli kayıt başına USD)
SELECT
    provider_name,
    COUNT(*) AS total_calls,
    COUNT(*) FILTER (WHERE status = 'HIT') AS total_hits,
    ROUND(100.0 * COUNT(*) FILTER (WHERE status = 'HIT') / NULLIF(COUNT(*), 0), 2) AS hit_rate_pct,
    ROUND(SUM(cost_usd) / NULLIF(COUNT(*) FILTER (WHERE status = 'HIT'), 0), 5) AS effective_cost_per_hit_usd,
    PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_latency_ms
FROM gtm.enrichment_runs
WHERE executed_at >= NOW() - INTERVAL '30 days'
GROUP BY provider_name
ORDER BY effective_cost_per_hit_usd ASC NULLS LAST;
```

---

## Mühendislik Kontrol Listesi

- [ ] Sağlayıcılar keyfi olarak değil, `unit_cost_usd / expected_hit_rate` (Smith's Rule) oranına göre sıralandı mı?
- [ ] L1 (Redis) + L2 (PostgreSQL) önbellekleme ve tekrarlı kredi yanmasını önleyen **Negative Caching** devrede mi?
- [ ] Bir sağlayıcıdan dönen e-posta, şelaleden çıkmadan önce satır içi (inline) doğrulamadan geçiyor; geçersizse şelale bir sonraki sağlayıcıya devam ediyor mu?
- [ ] HTTP 429 (`Rate Limited`) dönen sağlayıcı tüm boru hattını bloklamak yerine geçici soğumaya (`cooldown`) alınıp trafik anında sıradaki sağlayıcıya aktarılıyor mu?
- [ ] Hem kayıt bazlı (`max_budget_usd`) hem de günlük küresel (`daily_budget_cap_usd`) harcama kesicileri (budget guardrails) aktif mi?
- [ ] Her şelale adımı maliyet, durum ve gecikme bilgisiyle `gtm.enrichment_runs` tablosuna kaydediliyor mu?

---

**Önceki Bölüm:** [3.1. Kimlik Çözümleme (Entity Resolution) ve Altın Kayıt](./01-entity-resolution-ve-golden-record.md)  
**Sonraki Bölüm:** [3.3. Veri Hijyeni ve Protokol Seviyesinde SMTP Doğrulama](./03-veri-hijyeni-ve-smtp-dogrulama.md)
