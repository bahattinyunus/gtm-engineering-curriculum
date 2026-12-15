# 3.1. Kimlik Çözümleme (Entity Resolution) ve Altın Kayıt (Golden Record)

> *"Çöp girerse, çöp çıkar (Garbage In, Garbage Out). Yapay zeka çağında kalitesiz veri, yalnızca daha ikna edici halüsinasyonlar üretir."*  
> — **George Fuechsel**

Bir GTM veri boru hattı olgunlaştıkça aynı şirket ve aynı karar verici hakkında 5 ila 10 farklı kaynaktan parçalı kayıtlar akmaya başlar:
* Web kazıyıcıdan: `https://www.acme.io/careers` — `"Acme"`
* CRM'den: `ACME CORP.` — `sales@acme.io`
* Zenginleştirme API'sinden: `Acme Technologies, Inc.` — `linkedin.com/company/acme-inc`
* Ürün telemetrisinden: `ali.yilmaz@eu.acme.io`

Eğer bu kayıtları deterministik ve olasılıksal kurallarla tek bir **Altın Kayıt (Golden Record)** altında birleştiremezseniz; aynı şirkete iki farklı satış temsilcisi aynı gün ulaşır, sinyal skorları bölünür (fragmentation) ve atribüsyon zinciri kopar.

Bu bölümde; **alan adı kanonikleştirme (domain canonicalization)**, **engelleme anahtarları (blocking keys)** ile $O(N^2)$ karmaşıklıktan kaçınma, **deterministik vs. olasılıksal eşleştirme (Jaro-Winkler, Levenshtein)** ve alan bazlı **hayatta kalma kuralları (Survivorship Rules)** ile üretim seviyesi bir Entity Resolution motoru inşa edeceğiz.

---

## 1. Entity Resolution Boru Hattı Mimarisi

```text
  [Ham Kaynaklar: CRM, Scraper, APIs, PLG]
                     │
                     ▼
  ┌──────────────────────────────────────────┐
  │ 1. Normalizasyon & Kanonikleştirme       │
  │   • Domain root çıkarımı (eTLD+1)        │
  │   • Hukuki sonek temizliği (Inc/Ltd/A.Ş.)│
  │   • Unicode NFKC + lowercase             │
  └──────────────────┬───────────────────────┘
                     ▼
  ┌──────────────────────────────────────────┐
  │ 2. Deterministik Eşleştirme (Exact)      │
  │   • canonical_domain / email / linkedin  │
  └───────┬──────────────────────────┬───────┘
     (Eşleşti)                  (Eşleşmedi)
          │                          ▼
          │        ┌─────────────────────────────────┐
          │        │ 3. Blocking + Olasılıksal Eşl.  │
          │        │   • Blocking Key (O(N^2) -> O(N))│
          │        │   • Jaro-Winkler + Token Jaccard│
          │        └───────┬──────────────────┬──────┘
          │         (Skor >= 0.90)      (0.75 - 0.89)
          ▼                ▼                  ▼
  ┌─────────────────────────────┐     [İnsan / LLM
  │ 4. Survivorship & Merge     │      İnceleme Kuyruğu]
  │   (Kaynak Önceliği + Tazelik)│
  └──────────────┬──────────────┘
                 ▼
      [Golden Record (SSOT)]
```

---

## 2. Alan Adı Kanonikleştirme ve Şirket Adı Normalizasyonu

B2B kimlik çözümlemede en güçlü birincil anahtar **kök alan adıdır (`eTLD+1` — effective Top-Level Domain + 1)**. Ancak ham URL'ler ve e-posta adresleri dikkatle temizlenmelidir:

* `https://app.eu.acme.co.uk/login?ref=1` → `acme.co.uk` (yalnızca `.split('.')[-2:]` yapmak `co.uk` için **yanlıştır**; Public Suffix List / `tldextract` kullanılmalıdır).
* Ücretsiz e-posta sağlayıcıları (`gmail.com`, `outlook.com`, `yahoo.com`, `icloud.com`, `proton.me`) **asla şirket anahtarı olarak kullanılmamalıdır**; aksi halde 10.000 farklı bireysel kullanıcı tek bir `gmail.com` şirket kaydı altında birleşir.
* Çok uluslu şirketlerin bölgesel alan adları (`acme.de`, `acme.fr` → `acme.com`) bir **alias tablosu** (`account_domain_aliases`) veya HTTP `301/302` kalıcı yönlendirme hedefi üzerinden ana şirkete bağlanır.

---

## 3. Deterministik vs. Olasılıksal Eşleştirme ve Blocking

$N = 500.000$ kayıtlık bir veri ambarında her kaydı diğer tüm kayıtlarla karşılaştırmak $\frac{N(N-1)}{2} \approx 1.25 \times 10^{11}$ karşılaştırma ($O(N^2)$) gerektirir ve imkansızdır.

### 3.1. Blocking Keys (Aday Kümesi Daraltma)

Kayıtlar, yalnızca aynı "blok" içine düşen adaylarla karşılaştırılır:
* **Şirketler için Blocking Keys:** `(country_code, normalized_name[:4])` veya `(domain_sld_prefix)` veya `(phonetic_metaphone)`
* **Kişiler için Blocking Keys:** `(account_id, last_name_soundex)` veya `(email_local_part_normalized)`

Blocking sayesinde karşılaştırma sayısı $O(N^2)$'den pratikte $O(N \cdot k)$'ya ($k \ll N$, tipik olarak $k < 25$) düşer.

### 3.2. Benzerlik Metrikleri (String Similarity)

| Algoritma | Çalışma Mantığı | GTM Kullanım Alanı |
| :--- | :--- | :--- |
| **Levenshtein (Edit Distance)** | Bir dizeyi diğerine dönüştürmek için gereken minimum ekleme/silme/değiştirme sayısı | Yazım hataları (`Saleforce` vs `Salesforce`), alan adı benzerliği |
| **Jaro-Winkler** | Ortak karakterler ve transpozisyonlara bakarak **ön ek (prefix)** eşleşmelerine ekstra ağırlık verir | Şirket ve kişi isimleri (`Acme Technologies` vs `Acme Tech`, `Mehmet` vs `Mehmed`) |
| **Token Set / Jaccard** | Kelime sırasından bağımsız küme kesişimi ($\frac{|A \cap B|}{|A \cup B|}$) | Sırası değişen adlar (`Cloud Data Systems` vs `Data Cloud Systems`) |

---

## 4. Hayatta Kalma Kuralları (Survivorship Rules)

İki veya daha fazla kaynak aynı varlık (`account_id`) altında birleştiğinde, **çakışan alanlarda hangi değerin kazanacağı** deterministik **Survivorship Kuralları** ile belirlenir. "Son yazan kazanır (Last-Write-Wins)" yaklaşımı tehlikelidir; çünkü eski bir CSV yüklemesi, doğrulanmış canlı CRM veya SMTP verisini ezebilir.

Her alan için ayrı bir hayatta kalma stratejisi tanımlanır:

| Alan | Survivorship Stratejisi | Öncelik Sırası (Yüksek → Düşük) |
| :--- | :--- | :--- |
| `email` & `email_status` | **Doğrulama Öncelikli + Tazelik** | `smtp_verified` > `crm_manual_verified` > `provider_a` > `provider_b` |
| `employee_count` | **Kaynak Güven Önceliği + Tazelik Ağırlığı** | `linkedin_official` > `pdl` > `clearbit` > `scraper_estimate` |
| `tech_stack` | **Küme Birleşimi (Set Union) + TTL (180 gün)** | Tüm doğrulanmış kaynakların birleşimi; 180 gündür gözlenmeyenler düşürülür |
| `job_title` | **En Güncel Doğrulanmış Kaynak (Most Recent)** | En yeni `observed_at` damgalı yüksek güvenilirlikli kayıt |
| `is_suppressed` | **Sticky Boolean (OR Mantığı)** | Herhangi bir kaynak `TRUE` dediyse **asla** otomatik olarak `FALSE` yapılamaz |

---

## 5. Python ile Entity Resolution ve Survivorship Motoru

```python
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from pydantic import BaseModel, Field

FREE_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com",
    "yahoo.com", "icloud.com", "proton.me", "protonmail.com", "yandex.com",
}

LEGAL_SUFFIXES = re.compile(
    r"\b(inc|incorporated|llc|ltd|limited|corp|corporation|gmbh|ag|sa|sas|bv|plc|a\.s\.|a\.ş\.|ltd\.?\s*şti\.?)\b\.?",
    re.IGNORECASE,
)


def canonicalize_domain(raw_input: str) -> Optional[str]:
    """URL veya e-posta adresinden temiz kök alan adı çıkarır (ücretsiz sağlayıcıları eler)."""
    if not raw_input:
        return None
    s = raw_input.strip().lower()
    if "@" in s:
        host = s.split("@")[-1]
    else:
        if "://" not in s:
            s = f"https://{s}"
        host = urlparse(s).netloc or urlparse(s).path.split("/")[0]

    host = host.split(":")[0].strip(".")
    if host.startswith("www."):
        host = host[4:]

    # Üretimde 'tldextract' kütüphanesi ile Public Suffix List (co.uk, com.tr) çözümlenir.
    parts = host.split(".")
    if len(parts) < 2:
        return None
    if len(parts) >= 3 and parts[-2] in {"co", "com", "org", "net", "gov"} and len(parts[-1]) == 2:
        root = ".".join(parts[-3:])
    else:
        root = ".".join(parts[-2:])

    return None if root in FREE_EMAIL_DOMAINS else root


def normalize_company_name(name: str) -> str:
    """Unicode normalizasyonu, hukuki sonek ve noktalama temizliği."""
    s = unicodedata.normalize("NFKC", name).lower().strip()
    s = LEGAL_SUFFIXES.sub("", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return " ".join(s.split())


def jaro_winkler_similarity(s1: str, s2: str, prefix_weight: float = 0.1) -> float:
    """Standart Jaro-Winkler benzerlik skoru [0.0, 1.0]."""
    if s1 == s2:
        return 1.0
    len1, len2 = len(s1), len(s2)
    if len1 == 0 or len2 == 0:
        return 0.0

    match_dist = max(len1, len2) // 2 - 1
    s1_matches = [False] * len1
    s2_matches = [False] * len2
    matches = 0

    for i in range(len1):
        start = max(0, i - match_dist)
        end = min(i + match_dist + 1, len2)
        for j in range(start, end):
            if s2_matches[j] or s1[i] != s2[j]:
                continue
            s1_matches[i] = s2_matches[j] = True
            matches += 1
            break

    if matches == 0:
        return 0.0

    transpositions = 0
    k = 0
    for i in range(len1):
        if not s1_matches[i]:
            continue
        while not s2_matches[k]:
            k += 1
        if s1[i] != s2[k]:
            transpositions += 1
        k += 1

    jaro = (matches / len1 + matches / len2 + (matches - transpositions / 2) / matches) / 3.0
    prefix = 0
    for c1, c2 in zip(s1[:4], s2[:4]):
        if c1 == c2:
            prefix += 1
        else:
            break
    return jaro + prefix * prefix_weight * (1.0 - jaro)


def company_match_score(
    name_a: str, domain_a: Optional[str], country_a: Optional[str],
    name_b: str, domain_b: Optional[str], country_b: Optional[str],
) -> Tuple[float, str]:
    """Deterministik öncelikli, ardından ağırlıklı olasılıksal eşleştirme."""
    dom_a, dom_b = canonicalize_domain(domain_a or ""), canonicalize_domain(domain_b or "")
    if dom_a and dom_b and dom_a == dom_b:
        return 1.0, "DETERMINISTIC_DOMAIN"

    norm_a, norm_b = normalize_company_name(name_a), normalize_company_name(name_b)
    jw = jaro_winkler_similarity(norm_a, norm_b)

    tokens_a, tokens_b = set(norm_a.split()), set(norm_b.split())
    jaccard = len(tokens_a & tokens_b) / len(tokens_a | tokens_b) if (tokens_a | tokens_b) else 0.0
    geo_bonus = 0.08 if (country_a and country_b and country_a.upper() == country_b.upper()) else 0.0

    score = min(1.0, 0.60 * jw + 0.32 * jaccard + geo_bonus)
    return round(score, 4), "PROBABILISTIC_FUZZY"


class SourceClaim(BaseModel):
    source: str
    value: Any
    observed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


# Alan bazlı kaynak güven sıralaması (küçük sayı = daha yüksek öncelik)
SOURCE_PRIORITY: Dict[str, List[str]] = {
    "employee_count": ["linkedin_official", "pdl", "clearbit", "apollo", "web_scraper"],
    "company_name": ["crm_verified", "linkedin_official", "clearbit", "web_scraper"],
    "estimated_arr_usd": ["crm_verified", "pitchbook", "clearbit", "apollo"],
}


def resolve_field_survivorship(
    field_name: str, claims: List[SourceClaim], max_age_days: int = 180
) -> Optional[SourceClaim]:
    """
    Kaynak önceliği + tazelik (recency) dengesi ile kazanan alanı seçer.
    Çok eski (> max_age_days) yüksek öncelikli kayıt, taze bir ikincil kayda yenilir.
    """
    valid_claims = [c for c in claims if c.value not in (None, "", [])]
    if not valid_claims:
        return None

    priority_list = SOURCE_PRIORITY.get(field_name, [])
    now = datetime.now(timezone.utc)

    def rank_key(claim: SourceClaim) -> Tuple[int, int, float]:
        age_days = (now - claim.observed_at).total_seconds() / 86400.0
        is_stale = 1 if age_days > max_age_days else 0
        prio = priority_list.index(claim.source) if claim.source in priority_list else 999
        # Önce tazelik (0=taze, 1=bayat), sonra kaynak önceliği, sonra en yeni zaman damgası
        return (is_stale, prio, -claim.observed_at.timestamp())

    return min(valid_claims, key=rank_key)
```

---

## Mühendislik Kontrol Listesi

- [ ] Alan adı kanonikleştirmede Public Suffix List (`tldextract`) kullanılıyor ve ücretsiz e-posta sağlayıcıları (`gmail.com` vb.) şirket birleştirmeden dışlanıyor mu?
- [ ] Olasılıksal eşleştirme öncesinde $O(N^2)$ darboğazını önleyen Blocking Key stratejisi uygulandı mı?
- [ ] Eşik değerler 3 banda ayrıldı mı: Otomatik Birleştirme ($\ge 0.90$), İnceleme Kuyruğu ($0.75 - 0.89$), Ayrı Varlık ($< 0.75$)?
- [ ] Golden Record güncellemelerinde "Last-Write-Wins" yerine alan bazlı Survivorship kuralları ve `source_lineage` denetim izi tutuluyor mu?
- [ ] `is_suppressed` (opt-out / hard bounce) gibi uyumluluk bayrakları "Sticky OR" kuralıyla korunuyor mu (hiçbir yeni zenginleştirme bunu `FALSE` yapamıyor mu)?

---

**Önceki Modül:** [2.3. Değişiklik Veri Yakalama (CDC) ve İzleme](../02-sinyal-muhendisligi-ve-veri-toplama/03-change-data-capture-ve-izleme.md)  
**Sonraki Bölüm:** [3.2. Şelale Zenginleştirme (Waterfall Enrichment) Algoritmaları](./02-waterfall-enrichment-algoritmalari.md)
