# 2.2. Dayanıklı Web Kazıma Mimarisi ve Hız Yönetimi

> *"Kırılgan bir kazıyıcı (scraper) hafta sonu sessizce bozulur ve Pazartesi sabahı tüm satış ekibinizi boş bir kuyrukla baş başa bırakır. Dayanıklı bir kazıyıcı ise hataları izole eder, sınırlara saygı duyar ve kendi sağlığını telemetri ile raporlar."*  
> — **Veri Toplama Mühendisliği İlkesi**

Üçüncü taraf (3P) sinyallerin en değerlileri — kariyer sayfaları, fiyatlandırma tabloları, teknoloji dokümantasyonları, müşteri referans sayfaları ve basın bültenleri — genellikle hazır bir REST API üzerinden sunulmaz. Bu kamusal verileri güvenilir biçimde toplamak için **dayanıklı (resilient), kibar (polite) ve gözlemlenebilir (observable)** bir web toplama mimarisi gerekir.

Bu bölümde; yasal/etik sınırlar ve `robots.txt` uyumluluğu, **Playwright** ile modern SPA/JS sayfalarının işlenmesi, **Token Bucket** tabanlı hız sınırlama, **BeautifulSoup + Pydantic/LLM** hibrit çıkarım katmanı, **Jitter'lı Üstel Geri Çekilme (Retry with Jitter)**, **Devre Kesici (Circuit Breaker)** deseni ve üretim gözlemlenebilirlik metriklerini ele alacağız.

---

## 1. Yasal, Etik ve Protokol Sınırları (First-Principles Compliance)

Üretim seviyesinde çalışan bir GTM veri toplama hattı asla "agresif kazıma" yapmaz; hedef sunuculara zarar vermeyen ve kurumsal uyumluluğu (compliance) koruyan katı kurallarla çalışır:

1. **Kamusal Veri İlkesi:** Yalnızca kimlik doğrulaması (login) gerektirmeyen, kamuya açık kurumsal veriler (kariyer, fiyatlandırma, basın bülteni, teknik blog) toplanır. Kişisel verilerde (PII) GDPR/KVKK meşru menfaat ve saklama süresi sınırları uygulanır.
2. **`robots.txt` ve `Crawl-Delay` Uyumluluğu:** Her alan adına istek göndermeden önce `https://<domain>/robots.txt` dosyası önbellekli olarak okunur ve `Disallow` kuralları ile `Crawl-Delay` yönergesine uyulur.
3. **Resmi API ve Besleme Önceliği:** Hedef site bir RSS/Atom beslemesi, JSON-LD yapısal verisi, `sitemap.xml` veya kamusal ATS API'si (Greenhouse, Lever, Ashby kamusal JSON uç noktaları) sunuyorsa, ağır tarayıcı otomasyonu yerine her zaman bu hafif protokoller tercih edilir.
4. **Erişim Kontrollerine ve Bot Korumalarına Saygı:** Bir hedef kaynak HTTP `403`/`429`, erişim duvarı veya bot/insan doğrulama kapısı (CAPTCHA / challenge) ile yanıt veriyorsa, sistem bu kapıları aşmaya çalışmaz; alan adını **Circuit Breaker** ile duraklatır, olayı loglar ve alternatif kamusal/API kaynaklarına yönlendirir.

---

## 2. Dayanıklı Kazıma Boru Hattı Mimarisi

```text
  [URL Kuyruğu]
        │
        ▼
  ┌───────────────────────────┐
  │ 1. Robots.txt & Policy    │──(Disallow)──► Skip & Log Policy Event
  └─────────────┬─────────────┘
                ▼
  ┌───────────────────────────┐
  │ 2. Per-Domain TokenBucket │ (Alan adı başına max RPS + Crawl-Delay)
  │    + Circuit Breaker      │──(OPEN)──────► Defer to Backoff Queue
  └─────────────┬─────────────┘
                ▼
  ┌───────────────────────────┐
  │ 3. Fetcher Katmanı        │
  │  Tier A: httpx (Hafif)    │──(JS Gerekli)──► Tier B: Playwright (Headless)
  └─────────────┬─────────────┘
                ▼
  ┌───────────────────────────┐
  │ 4. Hibrit Çıkarım Motoru  │
  │  A: JSON-LD / CSS / BS4   │──(DOM Değişti)─► B: Temiz HTML -> LLM + Pydantic
  └─────────────┬─────────────┘
                ▼
  [Event Bus: gtm.signals.raw]  +  [Prometheus/OTel Metrikleri]
```

### Neden İki Katmanlı Fetcher (Tier A `httpx` → Tier B `Playwright`)?

Her sayfayı Chromium/Playwright ile açmak CPU ve RAM maliyetini 20–50 kat artırır. Önce hafif bir asenkron HTTP istemcisi (`httpx`) ile sayfa çekilir; yanıt gövdesinde beklenen içerik yoksa (örneğin yalnızca `<div id="root"></div>` dönen bir React/Next.js SPA ise) yalnızca o zaman Playwright havuzuna yükseltilir.

---

## 3. Üretim Seviyesi Çekirdek Bileşenler (Python)

### 3.1. Alan Adı Bazlı Token Bucket Hız Sınırlayıcı ve Circuit Breaker

```python
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser


class CircuitState(str, Enum):
    CLOSED = "CLOSED"        # Normal çalışma
    OPEN = "OPEN"            # Hata eşiği aşıldı, istekler durduruldu
    HALF_OPEN = "HALF_OPEN"  # Soğuma bitti, tek bir deneme isteğine izin ver


@dataclass
class DomainCircuitBreaker:
    failure_threshold: int = 4
    recovery_timeout_sec: float = 300.0
    state: CircuitState = CircuitState.CLOSED
    consecutive_failures: int = 0
    opened_at: float = 0.0

    def allow_request(self) -> bool:
        if self.state == CircuitState.CLOSED:
            return True
        if self.state == CircuitState.OPEN:
            if (time.monotonic() - self.opened_at) >= self.recovery_timeout_sec:
                self.state = CircuitState.HALF_OPEN
                return True
            return False
        return True  # HALF_OPEN

    def record_success(self) -> None:
        self.consecutive_failures = 0
        self.state = CircuitState.CLOSED

    def record_failure(self, trip_immediately: bool = False) -> None:
        self.consecutive_failures += 1
        if trip_immediately or self.consecutive_failures >= self.failure_threshold:
            self.state = CircuitState.OPEN
            self.opened_at = time.monotonic()


@dataclass
class TokenBucket:
    rate_per_sec: float  # Örn. 0.5 => her 2 saniyede 1 istek
    capacity: float = 2.0
    tokens: float = 2.0
    last_refill: float = field(default_factory=time.monotonic)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = time.monotonic()
                elapsed = now - self.last_refill
                self.tokens = min(self.capacity, self.tokens + elapsed * self.rate_per_sec)
                self.last_refill = now
                if self.tokens >= 1.0:
                    self.tokens -= 1.0
                    return
                wait_time = (1.0 - self.tokens) / self.rate_per_sec
                await asyncio.sleep(wait_time)


class PoliteCrawlController:
    """Alan adı başına robots.txt, token bucket ve circuit breaker orkestrasyonu."""

    def __init__(self, user_agent: str = "GTMResearchBot/1.0 (+https://example.com/bot)"):
        self.user_agent = user_agent
        self._buckets: Dict[str, TokenBucket] = {}
        self._breakers: Dict[str, DomainCircuitBreaker] = {}
        self._robots: Dict[str, RobotFileParser] = {}

    def get_domain(self, url: str) -> str:
        return urlparse(url).netloc.lower()

    def register_robots_txt(self, domain: str, robots_content: str) -> None:
        rp = RobotFileParser()
        rp.parse(robots_content.splitlines())
        self._robots[domain] = rp
        crawl_delay = rp.crawl_delay(self.user_agent)
        if crawl_delay and crawl_delay > 0:
            self._buckets[domain] = TokenBucket(rate_per_sec=1.0 / float(crawl_delay), capacity=1.0)

    def is_allowed_by_robots(self, url: str) -> bool:
        domain = self.get_domain(url)
        rp = self._robots.get(domain)
        return rp.can_fetch(self.user_agent, url) if rp else True

    def breaker_for(self, domain: str) -> DomainCircuitBreaker:
        if domain not in self._breakers:
            self._breakers[domain] = DomainCircuitBreaker()
        return self._breakers[domain]

    async def wait_turn(self, domain: str) -> None:
        if domain not in self._buckets:
            # Varsayılan kibar hız: alan adı başına en fazla 0.5 RPS (2 saniyede 1 istek)
            self._buckets[domain] = TokenBucket(rate_per_sec=0.5, capacity=2.0)
        await self._buckets[domain].acquire()


def compute_backoff_with_jitter(attempt: int, base_sec: float = 1.5, cap_sec: float = 60.0) -> float:
    """Full Jitter stratejisi: Thundering Herd problemini önler."""
    exp_delay = min(cap_sec, base_sec * (2 ** attempt))
    return random.uniform(0.0, exp_delay)
```

### 3.2. Playwright Kaynak Engelleme + BeautifulSoup & Pydantic/LLM Hibrit Çıkarım

Playwright kullanırken gereksiz medya dosyalarını (resim, font, video, analitik script'leri) ağ katmanında (`page.route`) engellemek bant genişliğini **%70–85** azaltır ve sayfa yükleme süresini 3 kat hızlandırır.

```python
from __future__ import annotations

from typing import List, Optional

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright
from pydantic import BaseModel, Field


class ExtractedJobPosting(BaseModel):
    title: str = Field(..., min_length=2)
    department: Optional[str] = None
    location: Optional[str] = None
    url: str


class CareersExtractionResult(BaseModel):
    company_domain: str
    extraction_method: str  # "deterministic_bs4" veya "llm_fallback"
    postings: List[ExtractedJobPosting] = Field(default_factory=list)


BLOCKED_RESOURCE_TYPES = {"image", "media", "font", "stylesheet"}


async def fetch_rendered_html(url: str, user_agent: str, timeout_ms: int = 20_000) -> tuple[int, str]:
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(user_agent=user_agent, java_script_enabled=True)
        page = await context.new_page()

        # Bant genişliği ve CPU optimizasyonu: yalnızca belge + XHR/JS izinli
        await page.route(
            "**/*",
            lambda route: route.abort()
            if route.request.resource_type in BLOCKED_RESOURCE_TYPES
            else route.continue_(),
        )

        response = await page.goto(url, wait_until="networkidle", timeout=timeout_ms)
        status_code = response.status if response else 0
        html = await page.content()

        await context.close()
        await browser.close()
        return status_code, html


def clean_html_for_extraction(html: str) -> BeautifulSoup:
    """Gürültülü etiketleri (script, style, svg, nav, footer) temizler."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "footer"]):
        tag.decompose()
    return soup


def extract_jobs_deterministic(
    html: str, company_domain: str, base_url: str
) -> CareersExtractionResult:
    """
    Aşama 1 (Sıfır LLM Maliyeti): Yapısal seçiciler ve semantik bağlantılarla çıkarım.
    """
    soup = clean_html_for_extraction(html)
    postings: List[ExtractedJobPosting] = []

    for link in soup.select("a[href]"):
        href = str(link.get("href", "")).strip()
        text = " ".join(link.get_text(" ", strip=True).split())
        if len(text) < 4 or len(text) > 120:
            continue
        if any(k in href.lower() for k in ("/jobs/", "/careers/", "/positions/", "/openings/")):
            full_url = href if href.startswith("http") else f"{base_url.rstrip('/')}/{href.lstrip('/')}"
            postings.append(ExtractedJobPosting(title=text, url=full_url))

    # Tekrarları URL bazında temizle
    dedup = {p.url: p for p in postings}
    return CareersExtractionResult(
        company_domain=company_domain,
        extraction_method="deterministic_bs4",
        postings=list(dedup.values()),
    )
```

> **LLM Fallback Deseni:** Eğer `extract_jobs_deterministic` 0 kayıt döndürürse ancak temizlenmiş metin uzunluğu > 500 karakter ise (yani hedef site HTML yapısını değiştirdiyse), yalnızca o zaman temizlenmiş Markdown/metin çıktısı küçük ve ucuz bir modele (`gpt-4o-mini` / `gemini-2.5-flash`) katı `CareersExtractionResult` JSON şeması zorlamasıyla (`response_schema`) gönderilir. Böylece çıkarım maliyeti %95 oranında sıfırda tutulurken, DOM değişikliklerinde boru hattı kırılmaz.

---

## 4. Gözlemlenebilirlik ve Sağlık Metrikleri (Observability)

Bir veri toplama kümesi, metrikleri olmadan kördür. Aşağıdaki 5 Prometheus/OpenTelemetry metriği her kazıma işçisi tarafından mutlaka yayınlanmalıdır:

| Metrik Adı | Tip | Alarm Eşiği (SLO) | Mühendislik Anlamı |
| :--- | :--- | :--- | :--- |
| `scraper_requests_total{domain, status_class}` | Counter | `4xx/5xx` oranı > %15 (15 dk) | Hedef erişim kısıtı, DNS arızası veya yanlış URL şablonu |
| `scraper_circuit_breaker_open_total{domain}` | Gauge | Herhangi bir kritik alan adı > 1 saat | Hedef sunucu erişilebilir değil veya erişim engeli mevcut |
| `scraper_extraction_empty_rate{source}` | Gauge | > %25 ani sıçrama | Hedef site DOM yapısını değiştirmiş (**Silent Failure** yakalayıcı!) |
| `scraper_llm_fallback_ratio` | Gauge | > %20 | Deterministik seçicilerin güncellenmesi gerekiyor (maliyet uyarısı) |
| `scraper_fetch_duration_seconds{tier}` | Histogram | `p95 > 12s` (Playwright) | Bellek sızıntısı, kaynak engelleme hatası veya ağır SPA beklemesi |

---

## Mühendislik Kontrol Listesi

- [ ] Her alan adı için `robots.txt` önbelleklemesi ve `Crawl-Delay` uyumluluğu zorunlu kılındı mı?
- [ ] Resmi JSON/RSS/Sitemap veya ATS uç noktaları mevcutsa, Playwright yerine doğrudan hafif HTTP istemcisi mi kullanılıyor?
- [ ] Alan adı bazlı Token Bucket hız sınırlayıcı ve Circuit Breaker (403/429/5xx durumunda otomatik duraklatma) devrede mi?
- [ ] Retry mekanizması sabit bekleme yerine **Full Jitter'lı üstel geri çekilme** kullanıyor mu?
- [ ] Playwright oturumlarında resim/font/stil dosyaları ağ katmanında engelleniyor ve her işlem sonunda `context.close()` + `browser.close()` ile bellek sızıntısı önleniyor mu?
- [ ] Deterministik çıkarım başarısız olduğunda `scraper_extraction_empty_rate` alarmı tetikleniyor ve şema-doğrulanmış LLM fallback yalnızca gerekli durumlarda devreye giriyor mu?

---

**Önceki Bölüm:** [2.1. Aktif ve Pasif Sinyal Taksonomisi](./01-aktif-ve-pasif-sinyal-taksonomisi.md)  
**Sonraki Bölüm:** [2.3. Değişiklik Veri Yakalama (Change Data Capture) ve İzleme](./03-change-data-capture-ve-izleme.md)
