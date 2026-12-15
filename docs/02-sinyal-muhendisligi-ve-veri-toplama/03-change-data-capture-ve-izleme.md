# 2.3. Değişiklik Veri Yakalama (Change Data Capture — CDC) ve İzleme

> *"Bir şirketin statik hali size kim olduğunu söyler; zaman içindeki türevi (değişimi) ise nereye gittiğini ve neye para harcayacağını söyler."*  
> — **Sinyal Mühendisliği Birinci Yasası**

Veritabanı dünyasında **Change Data Capture (CDC)**, bir tablodaki satır ekleme/güncelleme/silme işlemlerini yakalayıp olay akışına dönüştürme tekniğidir. **Dış Kaynaklı GTM CDC (External CDC)** ise aynı mühendislik kavramını açık web ve DNS/kod altyapısına uygular: Hedef şirketlerin fiyatlandırma sayfaları, kariyer portalları, DNS/MX/SPF/TXT kayıtları ve kamusal GitHub depoları periyodik olarak izlenir; **yalnızca anlamlı bir durum değişikliği (state delta)** gerçekleştiğinde sisteme yüksek öncelikli bir sinyal olayı yayınlanır.

---

## 1. Yüksek Değerli Dış CDC Hedefleri ve Sinyal Anlamları

| CDC Hedefi | İzleme Sıklığı | Yakalanan Somut Değişiklik (Delta) | GTM / Satış Anlamı |
| :--- | :--- | :--- | :--- |
| **DNS TXT / MX / CNAME Kayıtları** | Haftalık (veya günlük) | `v=spf1` içine yeni SaaS include eklenmesi, `google-site-verification` veya `hubspot`/`marketo`/`okta`/`datadog` TXT kaydı görünmesi | Şirket yeni bir kurumsal yazılım satın aldı veya mevcut aracından göç ediyor. |
| **Fiyatlandırma Sayfası (`/pricing`)** | Haftalık | "Enterprise / Custom" katmanı eklenmesi, SOC2/SSO rozeti gelmesi, fiyat modelinin seat-based'den usage-based'e dönmesi | Şirket yukarı pazara (upmarket) çıkıyor; kurumsal altyapı ve uyumluluk bütçesi açılmış. |
| **Kariyer Sayfası (`/careers`)** | Günlük | Yeni açılan roller (diff: `added_jobs`) veya aniden kapanan roller (`removed_jobs`) | Yeni bütçe onayı, yeni teknik inisiyatif (örn. AI Platform, Security, RevOps) veya liderlik değişimi. |
| **Kamusal GitHub Organizasyonu** | Günlük / Haftalık | Yeni SDK/API deposu açılması, `package.json`/`pyproject.toml` içine yeni bağımlılık eklenmesi, yıldız/katkıcı ivmesi | Ürün stratejisi değişimi ve mühendislik yığını geçişi. |
| **Güvenlik / Uyumluluk Sayfası (`/security`, `/trust`)** | Aylık | Yeni alt işlemci (subprocessor) listesine rakip veya tamamlayıcı bir sağlayıcının eklenmesi | Doğrulanmış teknoloji yığını kanıtı (sıfır tahmin, %100 kesinlik). |

---

## 2. DOM Normalizasyonu ve SHA-256 İçerik Özeti (Content Hashing)

Ham HTML üzerinde doğrudan `sha256(html)` almak **felaket derecede gürültülüdür**. Çünkü neredeyse her modern web sayfası her istekte şunları değiştirir:
* CSRF token'ları, session nonce'ları ve `<meta>` build ID'leri
* Dinamik zaman damgaları (`© 2026`, `"2 minutes ago"`)
* A/B testi CSS sınıf isimleri (`css-1a2b3c4`) ve reklam/analitik script'leri
* Rastgele sıralanan referans logoları

Bu nedenle **Deterministik Normalizasyon → Kanonik Hash → Yapısal Diff** boru hattı kurulur:

```text
  [Yeni Snapshot] ──► [1. DOM & Metin Normalizasyonu] ──► [2. SHA-256 Hash]
                             • script/style/nonce sil             │
                             • tarih/sayı maskele                 ▼
                             • boşlukları sıkıştır       [Önceki Hash ile Eşit mi?]
                                                           │                    │
                                                         (EVET)               (HAYIR)
                                                           │                    ▼
                                                       [Dur / No-Op]    [3. Yapısal Diff +
                                                                         Anlamsal Gürültü Filtresi]
                                                                                │
                                                                    (Anlamlı Değişiklik mi?)
                                                                       │                │
                                                                    (HAYIR)           (EVET)
                                                                       │                ▼
                                                                   [Hash Güncelle]  [Sinyal Yayınla:
                                                                                     gtm.signals.raw]
```

---

## 3. Üretim Seviyesi Uygulama: Web + DNS CDC Motoru (Python)

### 3.1. DOM Normalizasyon, SHA-256 Hash ve Gürültü Filtreli Diff Boru Hattı

```python
from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass
from typing import List, Optional

from bs4 import BeautifulSoup

# Her sayfa yüklemesinde değişebilen gürültülü örüntüler
NOISE_PATTERNS = [
    re.compile(r"\b\d+\s+(seconds?|minutes?|hours?|days?)\s+ago\b", re.IGNORECASE),
    re.compile(r"\b20\d{2}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?\b"),
    re.compile(r"nonce=[a-zA-Z0-9_-]+", re.IGNORECASE),
    re.compile(r"v=\d+\.\d+\.\d+", re.IGNORECASE),
]


def normalize_html_to_canonical_text(html: str, css_selector: Optional[str] = None) -> str:
    """
    HTML'den yalnızca anlamlı metin omurgasını çıkarır; dinamik token ve
    biçimlendirme gürültüsünü deterministik olarak temizler.
    """
    soup = BeautifulSoup(html, "html.parser")

    # Yalnızca hedef bölgeyi izle (örn. pricing tablosu veya main bölümü)
    root = soup.select_one(css_selector) if css_selector else soup.body or soup
    if root is None:
        return ""

    for tag in root(["script", "style", "noscript", "svg", "iframe", "header", "footer", "nav"]):
        tag.decompose()

    lines: List[str] = []
    for raw_line in root.get_text("\n", strip=True).splitlines():
        line = " ".join(raw_line.split())
        for pattern in NOISE_PATTERNS:
            line = pattern.sub("<MASKED>", line)
        if len(line) >= 3:
            lines.append(line)

    return "\n".join(lines)


def compute_content_hash(canonical_text: str) -> str:
    return hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()


@dataclass
class PageChangeReport:
    changed: bool
    is_meaningful: bool
    new_hash: str
    change_ratio: float
    added_lines: List[str]
    removed_lines: List[str]


def detect_meaningful_page_change(
    previous_text: str,
    previous_hash: str,
    new_html: str,
    css_selector: Optional[str] = None,
    min_changed_chars: int = 25,
    max_change_ratio_for_redesign_alert: float = 0.85,
) -> PageChangeReport:
    canonical_new = normalize_html_to_canonical_text(new_html, css_selector=css_selector)
    new_hash = compute_content_hash(canonical_new)

    if new_hash == previous_hash:
        return PageChangeReport(
            changed=False,
            is_meaningful=False,
            new_hash=new_hash,
            change_ratio=0.0,
            added_lines=[],
            removed_lines=[],
        )

    old_lines = previous_text.splitlines()
    new_lines = canonical_new.splitlines()

    diff = list(difflib.unified_diff(old_lines, new_lines, lineterm="", n=0))
    added = [l[1:] for l in diff if l.startswith("+") and not l.startswith("+++")]
    removed = [l[1:] for l in diff if l.startswith("-") and not l.startswith("---")]

    changed_chars = sum(len(x) for x in added) + sum(len(x) for x in removed)
    similarity = difflib.SequenceMatcher(None, old_lines, new_lines).ratio()
    change_ratio = round(1.0 - similarity, 4)

    # Çok küçük kozmetik farkları (< 25 karakter) ve tamamen bozuk/hata sayfalarını (change_ratio > 0.85) ayır
    is_meaningful = (changed_chars >= min_changed_chars) and (
        change_ratio <= max_change_ratio_for_redesign_alert
    )

    return PageChangeReport(
        changed=True,
        is_meaningful=is_meaningful,
        new_hash=new_hash,
        change_ratio=change_ratio,
        added_lines=added[:50],
        removed_lines=removed[:50],
    )
```

### 3.2. DNS / MX / SPF Teknoloji Geçişi CDC İzleyicisi

Web kazımaya hiç ihtiyaç duymadan, yalnızca standart DNS sorgularıyla bir şirketin hangi kurumsal araçları kullandığını ve ne zaman değiştirdiğini %100 kesinlikle yakalayabilirsiniz.

```python
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Dict, Set

import dns.asyncresolver

# DNS TXT / MX imzalarından teknoloji tespiti sözlüğü
DNS_TECH_SIGNATURES: Dict[str, str] = {
    "aspmx.l.google.com": "google_workspace",
    "mail.protection.outlook.com": "microsoft_365",
    "spf.protection.outlook.com": "microsoft_365",
    "include:mktomail.com": "marketo",
    "include:spf.hubspotemail.net": "hubspot",
    "hubspot-developer-verification": "hubspot",
    "atlassian-domain-verification": "atlassian",
    "docusign=": "docusign",
    "stripe-verification=": "stripe",
    "openai-domain-verification=": "openai_enterprise",
    "anthropic-domain-verification=": "anthropic_enterprise",
    "MS=ms": "microsoft_365",
    "zendeskverification=": "zendesk",
    "mixpanel-domain-verify=": "mixpanel",
    "snowflake": "snowflake",
}


@dataclass
class DNSDelta:
    domain: str
    added_tech: Set[str]
    removed_tech: Set[str]
    current_tech: Set[str]


async def inspect_domain_dns_stack(domain: str) -> Set[str]:
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = 5.0
    detected: Set[str] = set()
    raw_records: list[str] = []

    for rtype in ("MX", "TXT"):
        try:
            answers = await resolver.resolve(domain, rtype)
            for rdata in answers:
                raw_records.append(rdata.to_text().lower())
        except Exception:
            continue

    combined = "\n".join(raw_records)
    for signature, tech_name in DNS_TECH_SIGNATURES.items():
        if signature.lower() in combined:
            detected.add(tech_name)

    return detected


async def diff_dns_stack(domain: str, previous_tech: Set[str]) -> DNSDelta:
    current_tech = await inspect_domain_dns_stack(domain)
    return DNSDelta(
        domain=domain,
        added_tech=current_tech - previous_tech,
        removed_tech=previous_tech - current_tech,
        current_tech=current_tech,
    )
```

---

## 4. CDC Snapshot Saklama Şeması (PostgreSQL)

CDC motorunun durumunu (state) hafif ve sorgulanabilir tutmak için yalnızca son snapshot'ı ve değişiklik geçmişini ayıran bir tablo yapısı kullanılır:

```sql
CREATE TABLE gtm.cdc_monitors (
    monitor_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    account_id          UUID NOT NULL,
    target_type         VARCHAR(32) NOT NULL CHECK (target_type IN ('PRICING', 'CAREERS', 'SECURITY', 'DNS', 'GITHUB')),
    target_url_or_key   TEXT NOT NULL,
    css_selector        TEXT,
    check_interval_hrs  INTEGER NOT NULL DEFAULT 24,
    last_content_hash   CHAR(64),
    last_canonical_body TEXT,
    last_checked_at     TIMESTAMPTZ,
    next_check_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    consecutive_errors  SMALLINT NOT NULL DEFAULT 0,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (account_id, target_type, target_url_or_key)
);

-- Zamanı gelen izleme görevlerini çekmek için kritik indeks
CREATE INDEX idx_cdc_monitors_due
    ON gtm.cdc_monitors (next_check_at ASC)
    WHERE is_active = TRUE;
```

---

## 5. Yanlış Pozitif (False-Positive) Gürültüsünü Azaltma Teknikleri

Üretim CDC sistemlerinde en büyük tehlike "değişiklik yorgunluğu"dur (alert fatigue). Gürültüyü %90'ın üzerinde azaltmak için şu 4 kural uygulanır:

1. **İki Ardışık Doğrulama (Double-Check / Flap Suppression):** Bir fiyatlandırma veya kariyer sayfası anlık CDN önbelleği veya geçici 503 sayfası nedeniyle değişmiş görünebilir. Büyük bir değişiklik (`change_ratio > 0.50`) tespit edildiğinde hemen sinyal üretmek yerine 30 dakika sonra ikinci bir kontrol (verification poll) yapılır; yalnızca değişiklik kalıcıysa olay yayınlanır.
2. **Bölgesel CSS İzolasyonu:** Tüm `<body>` yerine yalnızca `main`, `#pricing-grid` veya `#open-roles` gibi hedefli konteynerleri hash'leyin. Üst menüdeki duyuru bandı (banner) değişiklikleri tüm izleme havuzunuzu tetiklememelidir.
3. **Semantik Sınıflandırma Kapısı (Semantic Gate):** Hash değiştiğinde ve metin diff'i çıktığında, diff'i doğrudan satış ekibine iletmeyin. Yalnızca `added_lines` ve `removed_lines` satırlarını hafif bir sınıflandırıcıya (veya anahtar kelime/LLM filtresine) vererek `"COSMETIC_COPY_EDIT"` ile `"MATERIAL_PRICING_OR_TIER_CHANGE"` ayrımını yapın.
4. **Hiyerarşik Kontrol Sıklığı (Tiered Polling):** Tier 1 hesaplar günlük, Tier 2 hesaplar haftalık, Tier 3 hesaplar aylık taranır. Bu strateji hem hesaplama maliyetini hem de hedef sunuculara giden toplam trafik yükünü %80 düşürür.

---

## Mühendislik Kontrol Listesi

- [ ] Hash karşılaştırması ham HTML yerine normalize edilmiş ve dinamik token'ları maskelenmiş kanonik metin üzerinden mi yapılıyor?
- [ ] Aşırı büyük değişikliklerde (`change_ratio > 0.85`, örn. geçici hata sayfası veya tam yeniden tasarım) yanlış sinyal üretmemek için flap koruması (double-check) mevcut mu?
- [ ] DNS MX/TXT/SPF izlemesi, sıfır kazıma maliyetiyle kesin teknografik değişiklik tespiti için CDC boru hattına dahil edildi mi?
- [ ] `gtm.cdc_monitors` tablosu `next_check_at` kısmi indeksi ile ölçeklenebilir bir zamanlayıcı (scheduler) kuyruğu olarak çalışıyor mu?
- [ ] Kozmetik metin düzenlemelerini gerçek iş sinyallerinden ayıran anlamsal bir diff sınıflandırma kapısı mevcut mu?

---

**Önceki Bölüm:** [2.2. Dayanıklı Web Kazıma Mimarisi ve Hız Yönetimi](./02-dayanikli-web-kazima-ve-anti-bot.md)  
**Sonraki Modül:** [3.1. Kimlik Çözümleme (Entity Resolution) ve Altın Kayıt (Golden Record)](../03-veri-zenginlestirme-ve-kimlik-cozumleme/01-entity-resolution-ve-golden-record.md)
